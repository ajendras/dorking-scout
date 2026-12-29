"""Configuration settings for Dork Scout using Pydantic.

This module defines settings, constants, and helper functions.
The Pydantic Settings class validates environment variables and provides
type-safe configuration. Helper functions maintain backward compatibility
with the rest of the codebase (including dorks.py and tests).
"""

from __future__ import annotations

import copy
import json
import os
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
    },
    "platforms": {
        "Shopify": {
            "dorks": [
                '"powered by shopify" OR ".myshopify.com"',
                'inurl:shopify "cart"',
            ],
            "engine": "google",
        },
    },
    "niches": {
        "Coffee Shop": {
            "dorks": [
                '"coffee" (shop OR roaster) -site:starbucks.com',
            ],
            "engine": "google",
        },
    },
    "documents": {
        "Financial": {
            "dorks": [
                'filetype:pdf intitle:"financial report" OR "balance sheet"',
            ],
            "engine": "google",
        },
    },
}

TECH_TO_CATEGORY: Dict[str, str] = {
    "Stripe": "payment_gateways",
    "PayPal": "payment_gateways",
    "Shopify": "platforms",
    "Coffee Shop": "niches",
}

BIG_BRAND_KEYWORDS: List[str] = [
    "amazon", "etsy", "ebay", "walmart", "target", "bestbuy", "shopify.com"
]

# Default tech signatures (abbreviated; full set lives in detector.py)
TECH_SIGNATURES: Dict[str, List[Dict[str, str]]] = {
    "Stripe": [{"regex": r"stripe", "location": "script"}],
    "Shopify": [{"regex": r"shopify", "location": "meta"}],
}


class Settings(BaseSettings):
    """Pydantic settings for Dork Scout."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_ignore_empty=True,
        extra="ignore",
    )

    db_path: Path = Field(default=Path("./dorkscout.db"), alias="DB_PATH")
    dorks_json_path: Path = Field(
        default=Path("./dorks.json"), alias="DORKS_JSON_PATH"
    )
    noise_domains_path: Path = Field(
        default=Path("./config/noise_domains.txt"), alias="NOISE_DOMAINS_PATH"
    )
    ollama_host: str = Field(
        default="http://localhost:11434", alias="OLLAMA_HOST"
    )
    ollama_model: str = Field(default="llama3.2", alias="OLLAMA_MODEL")
    ollama_timeout: int = Field(default=60, alias="OLLAMA_TIMEOUT")
    search_engines: List[str] = Field(
        default_factory=lambda: ["google", "bing", "duckduckgo", "baidu", "yandex"]
    )
    rate_limit: str = Field(default="20/minute", alias="RATE_LIMIT")
    enable_api_key_auth: bool = Field(default=False, alias="ENABLE_API_KEY_AUTH")
    dorkscout_api_key: Optional[str] = Field(default=None, alias="DORKSCOUT_API_KEY")
    proxy: Optional[str] = Field(default=None, alias="PROXY")


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Cached settings instance."""
    return Settings()


def get_ollama_config() -> Dict[str, Any]:
    """Return Ollama configuration (for backward compatibility with dorks.py)."""
    settings = get_settings()
    return {
        "host": settings.ollama_host,
        "model": settings.ollama_model,
        "timeout": settings.ollama_timeout,
    }


def get_alert_config() -> Dict[str, Any]:
    """Return a deep copy of the alert configuration settings."""
    settings = get_settings()
    config = {
        "smtp": {
            "host": os.getenv("SMTP_HOST", "smtp.gmail.com"),
            "port": int(os.getenv("SMTP_PORT", "587")),
            "user": os.getenv("SMTP_USER"),
            "password": os.getenv("SMTP_PASSWORD"),
            "from_email": os.getenv("FROM_EMAIL", "alerts@dorkscout.local"),
        },
        "webhook": {
            "timeout": 10,
        },
        "telegram": {
            "bot_token": os.getenv("TELEGRAM_BOT_TOKEN"),
            "parse_mode": os.getenv("TELEGRAM_PARSE_MODE", "HTML"),
        },
    }
    return copy.deepcopy(config)


@lru_cache(maxsize=1)
def get_store() -> Any:  # DiscoveryStore
    """Return cached DiscoveryStore instance."""
    from .store import DiscoveryStore
    settings = get_settings()
    return DiscoveryStore(db_path=settings.db_path)


@lru_cache(maxsize=1)
def get_scheduler() -> Any:  # AlertScheduler
    """Return cached scheduler instance (starts background jobs)."""
    from .scheduler import AlertScheduler
    store = get_store()
    scheduler = AlertScheduler(store=store)
    return scheduler


def load_dorks_json(path: Optional[Path] = None) -> Dict[str, Any]:
    """Load dorks from a JSON file, returns empty dict if not found."""
    if path is None:
        path = get_settings().dorks_json_path
    try:
        if path.exists():
            with open(path, encoding="utf-8") as f:
                return json.load(f)
    except (OSError, json.JSONDecodeError, TypeError):
        pass
    return {}


# Global limiter for rate limiting middleware
limiter = Limiter(key_func=get_remote_address)

# Expose some constants for backward compatibility
SEARCH_ENGINES = get_settings().search_engines
RATE_LIMIT = get_settings().rate_limit
DB_PATH = str(get_settings().db_path)
DORKS_JSON_PATH = get_settings().dorks_json_path
OLLAMA_CONFIG = get_ollama_config()
