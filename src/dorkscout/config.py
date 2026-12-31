"""Dork Scout configuration and settings.

Uses Pydantic BaseSettings for type-safe, environment-driven config.
All public getters are memoized with lru_cache(maxsize=1) for performance.
Exposes BIG_BRAND_KEYWORDS (used by relevance scoring in detector.py)
via a dedicated getter to keep tests and callers stable.
"""

from functools import lru_cache
import copy
import json
from pathlib import Path
from typing import Any, Dict, List, Optional

from pydantic_settings import BaseSettings, SettingsConfigDict

from .models import ScheduledJob


class Settings(BaseSettings):
    """Typed settings. Can be overridden via env vars (with or without DORKSCOUT_ prefix)."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_ignore_empty=True,
        extra="ignore",
    )

    DB_PATH: str = "dorkscout.db"
    RATE_LIMIT: str = "20/minute"
    SEARCH_ENGINES: List[str] = ["google", "bing", "duckduckgo", "baidu", "yandex"]
    OLLAMA_HOST: str = "http://localhost:11434"
    OLLAMA_MODEL: str = "llama3.2"
    ENABLE_API_KEY_AUTH: bool = False
    DORKSCOUT_API_KEY: Optional[str] = None
    DORKS_JSON_PATH: Optional[str] = None
    NOISE_DOMAINS_PATH: Optional[str] = None

    BIG_BRAND_KEYWORDS: List[str] = [
        "amazon",
        "amazon.com",
        "ebay",
        "etsy",
        "etsy.com",
        "alibaba",
        "shopify",
        "shopify.com",
        "bigcommerce",
        "squarespace",
        "wix",
        "walmart",
        "target",
        "bestbuy",
        "marketplace",
        "wordpress.com",
        "blogspot.com",
        "tumblr.com",
        "weebly",
    ]

    ALERT_CONFIG: Dict[str, Any] = {
        "smtp": {
            "host": "smtp.gmail.com",
            "port": 587,
            "user": "",
            "password": "",
            "from_email": "",
        },
        "webhook": {
            "headers": {"Content-Type": "application/json"},
            "timeout": 10,
        },
        "telegram": {
            "parse_mode": "HTML",
        },
    }


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached settings singleton."""
    return Settings()


@lru_cache(maxsize=1)
def get_big_brand_keywords() -> List[str]:
    """Return big-brand/marketplace keywords used for relevance penalization.

    Restored as a public getter so that tests/test_search.py (and any
    detector callers) continue to work after the Pydantic BaseSettings
    migration. The list is defined in Settings and can be overridden
    via the BIG_BRAND_KEYWORDS environment variable or .env file.
    """
    return get_settings().BIG_BRAND_KEYWORDS


def get_alert_config() -> Dict[str, Any]:
    """Return a deep copy of the alert configuration (SMTP, webhook, Telegram)."""
    return copy.deepcopy(get_settings().ALERT_CONFIG)


@lru_cache(maxsize=1)
def get_store() -> "DiscoveryStore":
    """Return memoized DiscoveryStore (uses DB_PATH from settings)."""
    from .store import DiscoveryStore

    return DiscoveryStore(db_path=get_settings().DB_PATH)


@lru_cache(maxsize=1)
def get_scheduler() -> "AlertScheduler":
    """Return memoized AlertScheduler and reload persisted jobs from store."""
    from .scheduler import AlertScheduler

    scheduler = AlertScheduler()
    store = get_store()
    for job in store.get_scheduled_jobs():
        if job.is_active:
            scheduler.add_job(job)
    return scheduler


@lru_cache(maxsize=1)
def load_dorks() -> Dict[str, Any]:
    """Load built-in dorks and deep-merge any custom dorks.json."""
    # Built-in defaults (abbreviated; full version lives in dorks.json for easy editing)
    dorks = {
        "payment_gateways": {
            "Stripe": [
                {"pattern": '"powered by stripe" OR "checkout.stripe.com"', "engine": "google"},
                {"pattern": 'inurl:stripe checkout', "engine": "bing"},
            ],
            "PayPal": [
                {"pattern": '"powered by paypal"', "engine": "google"},
            ],
        },
        "platforms": {
            "Shopify": [
                {"pattern": '"powered by shopify" OR ".myshopify.com"', "engine": "google"},
            ],
        },
        "niches": {
            "coffee": [
                {"pattern": 'intitle:coffee (shop OR store)', "engine": "google"},
            ],
        },
        "documents": {
            "reports": [
                {"pattern": 'filetype:pdf intitle:"financial report"', "engine": "google"},
            ],
        },
    }

    custom_path = get_settings().DORKS_JSON_PATH
    if custom_path and Path(custom_path).exists():
        with open(custom_path, encoding="utf-8") as f:
            custom = json.load(f)
            for category, tech_map in custom.items():
                if category in dorks:
                    dorks[category].update(tech_map)
                else:
                    dorks[category] = tech_map
    return dorks


# Convenience constants for direct import (backward compatibility)
BIG_BRAND_KEYWORDS = get_big_brand_keywords()


__all__ = [
    "get_settings",
    "get_big_brand_keywords",
    "get_alert_config",
    "get_store",
    "get_scheduler",
    "load_dorks",
    "BIG_BRAND_KEYWORDS",
    "Settings",
]
