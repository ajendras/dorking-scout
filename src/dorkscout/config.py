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
                "inurl:shopify.com",
            ],
            "engine": "google",
        },
    },
    "niches": {
        "coffee": {
            "dorks": ['"coffee" intitle:"shop" OR "store" -site:amazon.com'],
            "engine": "google",
        },
    },
    "documents": {
        "financial": {
            "dorks": ['filetype:pdf "financial report" OR "balance sheet"'],
            "engine": "google",
        },
    },
}

# Map tech to its category for quick lookup (extended by user dorks.json)
TECH_TO_CATEGORY: Dict[str, str] = {
    "Stripe": "payment_gateways",
    "PayPal": "payment_gateways",
    "Shopify": "platforms",
}

# Default big-brand / marketplace keywords used for relevance scoring
# and noise-domain filtering. Extended by custom noise_domains.txt.
BIG_BRAND_KEYWORDS: List[str] = [
    "amazon",
    "amazon.com",
    "etsy",
    "etsy.com",
    "ebay",
    "ebay.com",
    "walmart",
    "target",
    "alibaba",
    "aliexpress",
    "shopify",
    "bigcartel",
    "squarespace",
    "wix",
    "wordpress.com",
    "blogspot",
    "tumblr",
    "weebly",
    "bigcommerce",
    "magento",
    "prestashop",
    "joomla",
    "marketplace",
    "fiverr",
]

SEARCH_ENGINES: List[str] = ["google", "bing", "duckduckgo", "baidu", "yandex"]

# Default alert configuration (SMTP, webhook, Telegram)
ALERT_CONFIG: Dict[str, Any] = {
    "smtp": {
        "server": "smtp.gmail.com",
        "port": 587,
        "username": "",
        "password": "",
        "from": "dorkscout@example.com",
        "tls": True,
    },
    "webhook": {
        "timeout": 10,
        "headers": {"Content-Type": "application/json"},
    },
    "telegram": {
        "parse_mode": "HTML",
        "timeout": 10,
    },
}

OLLAMA_CONFIG: Dict[str, Any] = {
    "host": "http://localhost:11434",
    "model": "llama3.2",
    "timeout": 30.0,
}


class DorkScoutSettings(BaseSettings):
    """Pydantic settings for Dork Scout (validated from env / .env)."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_ignore_empty=True,
        extra="ignore",
        case_sensitive=False,
    )

    db_path: Path = Field(
        default=Path("dorkscout.db"), alias="DB_PATH", env="DB_PATH"
    )
    dorks_json_path: Path = Field(
        default=Path("dorks.json"), alias="DORKS_JSON_PATH"
    )
    noise_domains_path: Path = Field(
        default=Path("config/noise_domains.txt"), alias="NOISE_DOMAINS_PATH"
    )
    rate_limit: str = Field(default="20/minute", alias="RATE_LIMIT")
    ollama_host: str = Field(
        default="http://localhost:11434", alias="OLLAMA_HOST"
    )
    enable_api_key_auth: bool = Field(default=False, alias="ENABLE_API_KEY_AUTH")
    dorkscout_api_key: Optional[str] = Field(
        default=None, alias="DORKSCOUT_API_KEY"
    )


@lru_cache(maxsize=1)
def get_settings() -> DorkScoutSettings:
    """Return cached settings instance."""
    return DorkScoutSettings()


@lru_cache(maxsize=1)
def get_noise_domains() -> set[str]:
    """Return set of noise domains (built-in BIG_BRAND_KEYWORDS + optional custom file).

    The custom file (default: config/noise_domains.txt) supports one entry per line;
    lines starting with # are treated as comments. The result is cached.
    Used by search.py for deduplication against marketplaces and big brands.
    """
    settings = get_settings()
    noise: set[str] = {kw.lower() for kw in BIG_BRAND_KEYWORDS}

    path = settings.noise_domains_path
    if path.exists():
        try:
            with open(path, encoding="utf-8") as f:
                for line in f:
                    cleaned = line.strip().lower()
                    if cleaned and not cleaned.startswith("#"):
                        # support domains or simple keywords
                        token = cleaned.split()[0]
                        if token:
                            noise.add(token)
        except (OSError, UnicodeDecodeError) as exc:
            # graceful fallback - do not break startup
            print(f"Warning: could not read noise domains from {path}: {exc}")
    return noise


@lru_cache(maxsize=1)
def load_dorks() -> Dict[str, Any]:
    """Load built-in dorks and deep-merge optional user dorks.json."""
    base = copy.deepcopy(DEFAULT_DORK_DB)
    dorks_path = get_settings().dorks_json_path
    if dorks_path.exists():
        try:
            with open(dorks_path, encoding="utf-8") as f:
                user_dorks: Dict[str, Any] = json.load(f)
            for category, techs in user_dorks.items():
                if category not in base:
                    base[category] = {}
                for tech, data in techs.items():
                    base[category][tech] = data
        except Exception as exc:  # pragma: no cover
            print(f"Warning: failed to load user dorks from {dorks_path}: {exc}")
    return base


def get_alert_config() -> Dict[str, Any]:
    """Return a deep copy of the alert configuration (SMTP/webhook/Telegram)."""
    return copy.deepcopy(ALERT_CONFIG)


# Limiter is instantiated once (rate_limit pulled from settings at import time)
limiter = Limiter(
    key_func=get_remote_address, default_limits=[get_settings().rate_limit]
)


def get_limiter() -> Limiter:
    """Return the shared SlowAPI limiter instance."""
    return limiter


# Avoid circular imports with store/scheduler by lazy init
_store: Optional[Any] = None
_scheduler: Optional[Any] = None


def get_store() -> Any:  # DiscoveryStore
    """Return (cached) DiscoveryStore instance."""
    global _store
    if _store is None:
        from .store import DiscoveryStore

        _store = DiscoveryStore(db_path=get_settings().db_path)
    return _store


def get_scheduler() -> Any:  # AlertScheduler
    """Return AlertScheduler instance (initialised with store)."""
    global _scheduler
    if _scheduler is None:
        from .scheduler import AlertScheduler

        _scheduler = AlertScheduler(store=get_store())
    return _scheduler


__all__ = [
    "DEFAULT_DORK_DB",
    "TECH_TO_CATEGORY",
    "BIG_BRAND_KEYWORDS",
    "SEARCH_ENGINES",
    "ALERT_CONFIG",
    "OLLAMA_CONFIG",
    "get_settings",
    "get_noise_domains",
    "load_dorks",
    "get_alert_config",
    "get_limiter",
    "get_store",
    "get_scheduler",
]
