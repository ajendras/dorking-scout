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
                'inurl:shopify "cart" OR "store"',
            ],
            "engine": "google",
        },
        "WooCommerce": {
            "dorks": [
                '"powered by woocommerce" OR "wc-ajax"',
                'inurl:woocommerce "checkout"',
            ],
            "engine": "google",
        },
    },
    "niches": {
        "Coffee": {
            "dorks": [
                'intitle:"coffee" (shop OR store OR roaster) -inurl:(amazon|etsy)',
            ],
            "engine": "google",
        },
    },
    "documents": {
        "Financial": {
            "dorks": [
                'filetype:pdf ( "financial report" OR "balance sheet" OR invoice )',
                'intitle:"confidential" filetype:pdf',
            ],
            "engine": "google",
        },
    },
}

class DorkScoutSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_ignore_empty=True,
        extra="ignore",
    )

    db_path: str = Field(default="dorkscout.db", alias="DB_PATH")
    dorks_json_path: str = Field(default="dorks.json", alias="DORKS_JSON_PATH")
    rate_limit: str = Field(default="20/minute", alias="RATE_LIMIT")
    ollama_url: str = Field(default="http://localhost:11434", alias="OLLAMA_URL")
    ollama_model: str = Field(default="llama3.2", alias="OLLAMA_MODEL")
    search_engines: List[str] = Field(
        default=["google", "bing", "duckduckgo", "baidu", "yandex"],
        alias="SEARCH_ENGINES",
    )
    big_brand_keywords: List[str] = Field(
        default=[
            "amazon",
            "etsy",
            "ebay",
            "walmart",
            "target",
            "aliexpress",
            "alibaba",
            "shopify.com",
            "bigcartel",
            "squarespace",
            "weebly",
            "wix",
            "tumblr",
            "blogspot",
            "wordpress.com",
            "godaddy",
            "hostgator",
            "bluehost",
        ],
        alias="BIG_BRAND_KEYWORDS",
        description="Keywords identifying big brands/marketplaces to penalize in relevance scoring",
    )
    alert_config: Dict[str, Any] = Field(
        default_factory=lambda: {
            "smtp": {
                "host": "smtp.gmail.com",
                "port": 587,
                "user": "",
                "password": "",
                "from_email": "",
            },
            "webhook": {"headers": {}},
            "telegram": {
                "bot_token": os.getenv("TELEGRAM_BOT_TOKEN", ""),
                "parse_mode": "HTML",
            },
        },
        alias="ALERT_CONFIG",
    )
    enable_api_key_auth: bool = Field(default=False, alias="ENABLE_API_KEY_AUTH")
    dorkscout_api_key: str = Field(default="dev-key", alias="DORKSCOUT_API_KEY")
    proxy_url: Optional[str] = Field(default=None, alias="PROXY_URL")


settings = DorkScoutSettings()

limiter = Limiter(key_func=get_remote_address, default_limits=[settings.rate_limit])


@lru_cache(maxsize=1)
def get_big_brand_keywords() -> List[str]:
    """Return copy of big-brand keywords used for relevance scoring and noise filtering.

    Penalizes marketplaces and large brands so independent sites rank higher.
    """
    return settings.big_brand_keywords.copy()


@lru_cache(maxsize=1)
def get_search_engines() -> List[str]:
    """Return list of supported search engines."""
    return settings.search_engines.copy()


def get_alert_config() -> Dict[str, Any]:
    """Return a deep copy of alert configuration (SMTP, webhook, telegram)."""
    return copy.deepcopy(settings.alert_config)


@lru_cache(maxsize=1)
def get_store() -> "DiscoveryStore":
    """Return DiscoveryStore singleton (lazy import avoids circular imports)."""
    from .store import DiscoveryStore
    return DiscoveryStore(db_path=settings.db_path)


@lru_cache(maxsize=1)
def get_scheduler() -> "AlertScheduler":
    """Return AlertScheduler singleton (loads persisted jobs from store)."""
    from .scheduler import AlertScheduler
    return AlertScheduler(store=get_store())


def merge_dorks(base: Dict[str, Any], override: Dict[str, Any]) -> Dict[str, Any]:
    """Deep-merge custom dorks.json into DEFAULT_DORK_DB."""
    result = copy.deepcopy(base)
    for cat, techs in override.items():
        if cat not in result:
            result[cat] = {}
        for tech, data in techs.items():
            result[cat][tech] = data
    return result


@lru_cache(maxsize=1)
def load_dorks() -> Dict[str, Any]:
    """Load built-in dorks and deep-merge any custom dorks.json (if present)."""
    path = Path(settings.dorks_json_path)
    if path.exists():
        try:
            with open(path, encoding="utf-8") as f:
                custom = json.load(f)
            return merge_dorks(DEFAULT_DORK_DB, custom)
        except Exception:
            pass  # fall back to defaults on any parse error
    return DEFAULT_DORK_DB
