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
    },
    "platforms": {
        "Shopify": {
            "dorks": [
                '"powered by shopify" OR ".myshopify.com"',
                'inurl:shopify "cart"',
            ],
            "engine": "google",
        },
        "WooCommerce": {
            "dorks": ['"powered by woocommerce"', 'inurl:woocommerce'],
            "engine": "google",
        },
    },
    "niches": {
        "Coffee": {
            "dorks": ['"coffee" intitle:"shop" OR "store"'],
            "engine": "google",
        },
    },
    "documents": {
        "Reports": {
            "dorks": [
                'filetype:pdf intitle:"financial report" OR "quarterly"',
                'intitle:"confidential" filetype:pdf',
            ],
            "engine": "google",
        },
    },
}


class DorkScoutSettings(BaseSettings):
    """Pydantic settings for the whole application."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_ignore_empty=True,
        extra="ignore",
    )

    db_path: Path = Field(default=Path("dorkscout.db"), alias="DB_PATH")
    dorks_json_path: Optional[Path] = Field(
        default=Path("dorks.json"), alias="DORKS_JSON_PATH"
    )
    noise_domains_path: Optional[Path] = Field(
        default=None, alias="NOISE_DOMAINS_PATH"
    )
    rate_limit: str = Field(default="20/minute", alias="RATE_LIMIT")
    big_brand_keywords: List[str] = Field(
        default_factory=lambda: [
            "amazon",
            "amazon.com",
            "etsy",
            "ebay",
            "walmart",
            "target",
            "bestbuy",
            "shopify",
            "bigcartel",
            "square",
            "facebook",
            "instagram",
        ],
        alias="BIG_BRAND_KEYWORDS",
    )
    search_engines: List[str] = Field(
        default=["google", "bing", "duckduckgo", "baidu", "yandex"],
        alias="SEARCH_ENGINES",
    )
    ollama_base_url: str = Field(
        default="http://localhost:11434", alias="OLLAMA_BASE_URL"
    )
    ollama_model: str = Field(default="llama3.2", alias="OLLAMA_MODEL")
    alert_config: Dict[str, Any] = Field(default_factory=dict, alias="ALERT_CONFIG")


@lru_cache(maxsize=1)
def get_settings() -> DorkScoutSettings:
    """Return cached settings instance."""
    return DorkScoutSettings()


# Backward-compatibility constants and helpers (used by tests, search.py, dorks.py)
BIG_BRAND_KEYWORDS: List[str] = get_settings().big_brand_keywords
SEARCH_ENGINES: List[str] = get_settings().search_engines


@lru_cache(maxsize=1)
def get_noise_domains() -> set[str]:
    """Return set of noise domains (marketplaces, big brands). Supports custom file."""
    defaults = {
        "amazon.com",
        "amazon",
        "etsy.com",
        "ebay.com",
        "shopify.com",
        "walmart.com",
        "target.com",
    } | set(BIG_BRAND_KEYWORDS)
    path = get_settings().noise_domains_path
    if path and path.exists():
        try:
            with open(path, encoding="utf-8") as f:
                custom = {
                    line.strip().lower()
                    for line in f
                    if line.strip() and not line.startswith("#")
                }
            return defaults | custom
        except Exception:
            pass
    return defaults


@lru_cache(maxsize=1)
def get_store() -> "DiscoveryStore":
    """Return DiscoveryStore (lazy import avoids circular imports)."""
    from .store import DiscoveryStore

    return DiscoveryStore(db_path=get_settings().db_path)


@lru_cache(maxsize=1)
def get_scheduler() -> "AlertScheduler":
    """Return AlertScheduler (lazy import)."""
    from .scheduler import AlertScheduler

    store = get_store()
    scheduler = AlertScheduler(store=store)
    return scheduler


def get_alert_config() -> Dict[str, Any]:
    """Return deep-copied alert configuration."""
    cfg = get_settings().alert_config or {
        "smtp": {"enabled": False},
        "webhook": {"enabled": False},
        "telegram": {"enabled": False},
    }
    return copy.deepcopy(cfg)


limiter = Limiter(key_func=get_remote_address)


def get_limiter() -> Limiter:
    """Return the SlowAPI limiter instance."""
    return limiter
