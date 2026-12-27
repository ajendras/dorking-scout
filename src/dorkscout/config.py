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
        "Braintree": {
            "dorks": [
                '"braintree" "powered by"',
                'inurl:braintree checkout',
            ],
            "engine": "google",
        },
    },
    "platforms": {
        "Shopify": {
            "dorks": [
                'inurl:.myshopify.com',
                '"powered by shopify"',
                'site:myshopify.com',
            ],
            "engine": "google",
        },
        "WooCommerce": {
            "dorks": [
                '"woocommerce" "powered by"',
                'inurl:woocommerce',
            ],
            "engine": "google",
        },
    },
    "niches": {
        "coffee": {
            "dorks": [
                '("coffee shop" OR "coffee store") (buy OR order)',
            ],
            "engine": "google",
        },
        "books": {
            "dorks": [
                'intitle:"rare books" OR "first edition" bookstore',
            ],
            "engine": "google",
        },
    },
    "documents": {
        "reports": {
            "dorks": [
                'filetype:pdf ("financial report" OR "annual report")',
                'intitle:"confidential" filetype:pdf',
            ],
            "engine": "google",
        },
    },
}

TECH_TO_CATEGORY: Dict[str, str] = {
    "Stripe": "payment_gateways",
    "PayPal": "payment_gateways",
    "Braintree": "payment_gateways",
    "Shopify": "platforms",
    "WooCommerce": "platforms",
}

SEARCH_ENGINES: List[str] = ["google", "bing", "duckduckgo", "baidu", "yandex"]

OLLAMA_CONFIG: Dict[str, Any] = {
    "host": "http://localhost:11434",
    "model": "llama3.2",
    "timeout": 45,
}

ALERT_CONFIG: Dict[str, Any] = {
    "smtp": {
        "server": "smtp.example.com",
        "port": 587,
        "username": "user@example.com",
        "password": "",
        "from_email": "dorkscout@example.com",
        "use_tls": True,
    },
    "webhook": {
        "timeout": 10.0,
        "headers": {"Content-Type": "application/json"},
    },
    "telegram": {
        "bot_token": "",
        "parse_mode": "HTML",
    },
}

BIG_BRAND_KEYWORDS: List[str] = [
    "amazon", "etsy", "ebay", "walmart", "target", "aliexpress",
    "shopify", "bigcartel", "wordpress.com", "blogspot", "tumblr",
    "facebook.com", "instagram.com", "twitter.com",
]

RATE_LIMIT: str = "20/minute"


class Settings(BaseSettings):
    """Pydantic settings for Dork Scout."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_prefix="",
        extra="ignore",
    )

    db_path: Path = Field(default=Path("./dorkscout.db"), alias="DB_PATH")
    dorks_json_path: Optional[Path] = Field(
        default=None, alias="DORKS_JSON_PATH"
    )
    rate_limit: str = Field(default=RATE_LIMIT, alias="RATE_LIMIT")
    ollama_host: str = Field(default=OLLAMA_CONFIG["host"], alias="OLLAMA_HOST")
    ollama_model: str = Field(default=OLLAMA_CONFIG["model"], alias="OLLAMA_MODEL")
    alert_smtp: Dict[str, Any] = Field(default_factory=dict)
    enable_api_key_auth: bool = False
    dorkscout_api_key: Optional[str] = None


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()


def get_dorks_json_path() -> Path:
    """Return path to optional dorks.json (for community extensions).

    Looks for DORKS_JSON_PATH env, then config/dorks.json, then dorks.json.
    This helper was added to maintain compatibility after the Pydantic
    migration of config.
    """
    settings = get_settings()
    if settings.dorks_json_path is not None:
        return settings.dorks_json_path

    env_path = os.getenv("DORKS_JSON_PATH")
    if env_path:
        return Path(env_path)

    config_path = Path("config") / "dorks.json"
    root_path = Path("dorks.json")
    for p in (config_path, root_path):
        if p.exists():
            return p

    return config_path


def get_alert_config() -> Dict[str, Any]:
    """Return alert configuration (deep copied)."""
    cfg = copy.deepcopy(ALERT_CONFIG)
    settings = get_settings()
    if settings.alert_smtp:
        cfg["smtp"] = settings.alert_smtp
    return cfg


@lru_cache(maxsize=1)
def get_store() -> "DiscoveryStore":
    """Singleton for the discovery store."""
    from .store import DiscoveryStore

    return DiscoveryStore(db_path=get_settings().db_path)


@lru_cache(maxsize=1)
def get_scheduler() -> "AlertScheduler":
    """Singleton for the alert scheduler."""
    from .scheduler import AlertScheduler

    store = get_store()
    scheduler = AlertScheduler(store=store)
    return scheduler


def get_limiter() -> Limiter:
    """Return rate limiter instance using configured limit."""
    settings = get_settings()
    return Limiter(
        key_func=get_remote_address,
        default_limits=[settings.rate_limit],
    )


__all__ = [
    "DEFAULT_DORK_DB",
    "TECH_TO_CATEGORY",
    "SEARCH_ENGINES",
    "OLLAMA_CONFIG",
    "ALERT_CONFIG",
    "BIG_BRAND_KEYWORDS",
    "RATE_LIMIT",
    "get_dorks_json_path",
    "get_settings",
    "get_alert_config",
    "get_store",
    "get_scheduler",
    "get_limiter",
]
