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
    },
    "niches": {
        "Coffee": {
            "dorks": ['coffee (shop OR store) -site:amazon.com -site:etsy.com'],
            "engine": "google",
        },
    },
    "documents": {
        "Financial": {
            "dorks": ['filetype:pdf ("financial report" OR "balance sheet")'],
            "engine": "google",
        },
    },
    "tech_to_category": {
        "Stripe": "payment_gateways",
        "PayPal": "payment_gateways",
        "Shopify": "platforms",
        "Coffee": "niches",
        "Financial": "documents",
    },
}


BIG_BRAND_KEYWORDS_DEFAULT: List[str] = [
    "amazon",
    "etsy",
    "ebay",
    "alibaba",
    "walmart",
    "target",
    "bestbuy",
    "shopify",
    "bigcartel",
    "squarespace",
    "wix",
    "wordpress.com",
    "facebook",
    "instagram",
    "tiktok",
    "youtube",
    "twitter",
]


class Settings(BaseSettings):
    """Pydantic v2 settings (replaces older config dict)."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_ignore_empty=True,
        extra="ignore",
    )

    DB_PATH: Path = Field(
        default=Path("dorkscout.db"),
        json_schema_extra={"env": "DB_PATH"},
    )
    DORKS_JSON_PATH: Path = Field(
        default=Path("dorks.json"),
        json_schema_extra={"env": "DORKS_JSON_PATH"},
    )
    NOISE_DOMAINS_PATH: Path = Field(
        default=Path("noise_domains.txt"),
        json_schema_extra={"env": "NOISE_DOMAINS_PATH"},
    )
    TELEGRAM_BOT_TOKEN: Optional[str] = Field(
        default=None,
        json_schema_extra={"env": "TELEGRAM_BOT_TOKEN"},
    )
    SEARCH_ENGINES: List[str] = Field(
        default_factory=lambda: ["google", "bing", "duckduckgo", "baidu", "yandex"],
        json_schema_extra={"env": "SEARCH_ENGINES"},
    )
    RATE_LIMIT: str = Field(
        default="20/minute",
        json_schema_extra={"env": "RATE_LIMIT"},
    )
    OLLAMA_URL: str = Field(
        default="http://localhost:11434",
        json_schema_extra={"env": "OLLAMA_URL"},
    )
    PROXY: Optional[str] = Field(
        default=None,
        json_schema_extra={"env": "PROXY"},
    )
    ENABLE_API_KEY_AUTH: bool = Field(
        default=False,
        json_schema_extra={"env": "ENABLE_API_KEY_AUTH"},
    )
    DORKSCOUT_API_KEY: Optional[str] = Field(
        default=None,
        json_schema_extra={"env": "DORKSCOUT_API_KEY"},
    )
    BIG_BRAND_KEYWORDS: List[str] = Field(
        default_factory=lambda: BIG_BRAND_KEYWORDS_DEFAULT,
        json_schema_extra={"env": "BIG_BRAND_KEYWORDS"},
    )


settings = Settings()


@lru_cache(maxsize=1)
def get_search_engines() -> List[str]:
    """Return the list of search engines from settings.

    This helper was inadvertently dropped during the Pydantic BaseSettings
    migration; restoring it fixes the import in search.py (and therefore
    test collection).
    """
    return settings.SEARCH_ENGINES


@lru_cache(maxsize=1)
def get_big_brand_keywords() -> set[str]:
    """Return set of big-brand keywords used for relevance scoring / noise filtering."""
    return set(settings.BIG_BRAND_KEYWORDS)


@lru_cache(maxsize=1)
def get_store() -> "DiscoveryStore":
    """Return DiscoveryStore singleton (lazy import avoids circular imports)."""
    from .store import DiscoveryStore

    return DiscoveryStore(db_path=settings.DB_PATH)


@lru_cache(maxsize=1)
def get_scheduler() -> "AlertScheduler":
    """Return AlertScheduler singleton."""
    from .scheduler import AlertScheduler

    return AlertScheduler()


def get_alert_config() -> Dict[str, Any]:
    """Return a deep copy of alert configuration (SMTP, webhook, Telegram)."""
    config: Dict[str, Any] = {
        "smtp": {
            "host": "smtp.gmail.com",
            "port": 587,
            "user": "",
            "password": "",
            "from_email": "alerts@dorkscout.local",
            "tls": True,
        },
        "webhook": {"timeout": 10, "headers": {}},
        "telegram": {"parse_mode": "HTML", "timeout": 10},
    }
    return copy.deepcopy(config)


# Global rate limiter (used by main.py and api.py)
limiter = Limiter(
    key_func=get_remote_address,
    default_limits=[settings.RATE_LIMIT],
)
