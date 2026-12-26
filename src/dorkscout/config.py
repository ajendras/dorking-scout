"""Configuration settings for Dork Scout using Pydantic.

This module defines settings, constants, and helper functions.
The Pydantic Settings class validates environment variables and provides
type-safe configuration. Helper functions maintain backward compatibility
with the rest of the codebase (including dorks.py and tests).
"""

from __future__ import annotations

import copy
import json
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from slowapi import Limiter
from slowapi.util import get_remote_address


# Built-in default dork database (curated, high-signal patterns).
# Community extensions via dorks.json are deep-merged on top.
DEFAULT_DORK_DB: Dict[str, Any] = {
    "payment_gateways": {
        "Stripe": {
            "dorks": [
                '"powered by stripe" OR "checkout.stripe.com"',
                'inurl:stripe.com "donate" OR "cart"',
            ],
            "engine": "google",
        },
        "PayPal": {
            "dorks": [
                '"powered by paypal" OR "paypal.com/checkout"',
                'inurl:paypal "shop" OR "buy"',
            ],
            "engine": "google",
        },
        "Braintree": {
            "dorks": ['"braintree" inurl:checkout OR "powered by braintree"'],
            "engine": "google",
        },
    },
    "platforms": {
        "Shopify": {
            "dorks": [
                '"powered by shopify" OR ".myshopify.com"',
                'inurl:shopify "cart" OR "checkout"',
            ],
            "engine": "google",
        },
        "WooCommerce": {
            "dorks": ['"powered by woocommerce" OR "woocommerce.com"'],
            "engine": "google",
        },
    },
    "niches": {
        "Coffee": {
            "dorks": ['"coffee" (roast OR beans) (shop OR store) -site:amazon.com'],
            "engine": "google",
        },
    },
    "documents": {
        "Financial": {
            "dorks": ['filetype:pdf (financial OR "balance sheet") intitle:report'],
            "engine": "google",
        },
    },
}


class Settings(BaseSettings):
    """Pydantic settings with environment variable support."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_prefix="",
        extra="ignore",
    )

    DB_PATH: Path = Field(default=Path("dorkscout.db"), env="DB_PATH")
    DORKS_JSON_PATH: Path = Field(default=Path("dorks.json"), env="DORKS_JSON_PATH")
    NOISE_DOMAINS_PATH: Path = Field(
        default=Path("config/noise_domains.txt"), env="NOISE_DOMAINS_PATH"
    )
    OLLAMA_URL: str = "http://127.0.0.1:11434"
    OLLAMA_MODEL: str = "llama3.2"
    TELEGRAM_BOT_TOKEN: Optional[str] = Field(default=None, env="TELEGRAM_BOT_TOKEN")
    SEARCH_ENGINES: List[str] = Field(
        default_factory=lambda: ["google", "bing", "duckduckgo", "baidu", "yandex"]
    )
    RATE_LIMIT: str = "20/minute"
    BIG_BRAND_KEYWORDS: List[str] = Field(
        default_factory=lambda: [
            "amazon",
            "etsy",
            "ebay",
            "walmart",
            "shopify",
            "bigcartel",
            "wordpress.com",
            "blogspot",
            "tumblr",
            "squarespace",
        ]
    )
    ALERT_CONFIG: Dict[str, Any] = Field(default_factory=dict)
    ENABLE_API_KEY_AUTH: bool = False
    DORKSCOUT_API_KEY: Optional[str] = None


@lru_cache
def get_settings() -> Settings:
    """Return cached settings instance."""
    return Settings()


@lru_cache
def get_db_path() -> Path:
    """Return path to SQLite database."""
    return get_settings().DB_PATH


@lru_cache
def get_dorks_json_path() -> Path:
    """Return path to optional dorks override file."""
    return get_settings().DORKS_JSON_PATH


@lru_cache
def get_noise_domains() -> set[str]:
    """Load noise domains from file (or defaults)."""
    path = get_settings().NOISE_DOMAINS_PATH
    noise: set[str] = set()
    if path.exists():
        try:
            with open(path, encoding="utf-8") as f:
                for line in f:
                    line = line.strip().lower()
                    if line and not line.startswith("#"):
                        noise.add(line)
        except Exception:
            pass
    if not noise:
        noise = {"amazon.com", "etsy.com", "ebay.com", "shopify.com", "walmart.com"}
    return noise


@lru_cache
def get_big_brand_keywords() -> List[str]:
    """Return list of big brand keywords for relevance scoring."""
    return get_settings().BIG_BRAND_KEYWORDS


def get_alert_config() -> Dict[str, Any]:
    """Return deep copy of alert configuration (SMTP, webhook, telegram)."""
    cfg = get_settings().ALERT_CONFIG or {
        "smtp": {
            "host": "smtp.gmail.com",
            "port": 587,
            "user": "",
            "password": "",
            "from": "dorkscout@example.com",
        },
        "webhook": {},
        "telegram": {},
    }
    return copy.deepcopy(cfg)


@lru_cache(maxsize=1)
def get_store() -> DiscoveryStore:  # type: ignore[name-defined]
    """Return cached DiscoveryStore instance (local import avoids cycle)."""
    from .store import DiscoveryStore

    return DiscoveryStore(db_path=get_db_path())


@lru_cache(maxsize=1)
def get_scheduler() -> AlertScheduler:  # type: ignore[name-defined]
    """Return cached AlertScheduler instance (local import avoids cycle)."""
    from .scheduler import AlertScheduler

    return AlertScheduler(store=get_store())


@lru_cache(maxsize=1)
def get_limiter() -> Limiter:
    """Return rate limiter configured from settings."""
    settings = get_settings()
    return Limiter(
        key_func=get_remote_address,
        default_limits=[settings.RATE_LIMIT],
    )


@lru_cache(maxsize=1)
def load_dorks() -> Dict[str, Any]:
    """Load built-in dorks and deep-merge optional dorks.json override."""
    dorks = copy.deepcopy(DEFAULT_DORK_DB)
    json_path = get_dorks_json_path()
    if json_path.exists():
        try:
            with open(json_path, encoding="utf-8") as f:
                user_dorks: Dict[str, Any] = json.load(f)
            for category, tech_dict in user_dorks.items():
                if category not in dorks:
                    dorks[category] = {}
                for tech, data in tech_dict.items():
                    dorks[category][tech] = data
        except (OSError, json.JSONDecodeError, TypeError):
            pass  # fall back to defaults
    return dorks
