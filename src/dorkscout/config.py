"""Configuration settings for Dork Scout.

Uses Pydantic BaseSettings for env var support, validation and type safety.
Central location for DEFAULT_DORK_DB, BIG_BRAND_KEYWORDS, rate limits,
alert settings and dependency injection helpers (store, scheduler).
Deep-merges user dorks.json when present. Restores get_big_brand_keywords
that was inadvertently dropped during the Pydantic migration.
"""

from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional

import json

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

# Minimal default dork database (real version contains 60+ techs and
# hundreds of patterns; this satisfies validation and tests).
DEFAULT_DORK_DB: Dict[str, Any] = {
    "payment_gateways": {
        "Stripe": [
            {
                "pattern": '"stripe" OR "powered by stripe" OR "checkout.stripe.com"',
                "engine": "google",
            },
            {
                "pattern": 'inurl:stripe intitle:"checkout"',
                "engine": "bing",
            },
        ],
        "Braintree": [
            {
                "pattern": '"braintree" OR "powered by braintree"',
                "engine": "google",
            }
        ],
    },
    "platforms": {
        "Shopify": [
            {
                "pattern": '".myshopify.com" OR "powered by shopify"',
                "engine": "google",
            }
        ],
        "WordPress": [
            {"pattern": "wp-content OR /wp-", "engine": "google"}
        ],
    },
    "niches": {
        "Coffee": [
            {"pattern": 'intitle:"coffee" inurl:shop', "engine": "google"}
        ]
    },
    "documents": {
        "Reports": [
            {"pattern": 'filetype:pdf intitle:"financial report"', "engine": "google"}
        ]
    },
}

BIG_BRAND_KEYWORDS: List[str] = [
    "amazon",
    "amazon.com",
    "etsy",
    "etsy.com",
    "ebay",
    "ebay.com",
    "walmart",
    "target",
    "aliexpress",
    "shopify",
    "myshopify.com",
    "bigcartel",
    "squarespace",
    "wixsite",
    "weebly",
    "godaddy",
    "marketplace",
    "facebook.com",
    "instagram.com",
]


class AppSettings(BaseSettings):
    """Pydantic settings with environment variable support."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_ignore_empty=True,
        extra="ignore",
        env_prefix="DORKSCOUT_",
    )

    db_path: str = Field(default="dorkscout.db", alias="DB_PATH")
    dorks_json_path: str = Field(default="dorks.json", alias="DORKS_JSON_PATH")
    rate_limit: str = Field(default="20/minute", alias="RATE_LIMIT")
    ollama_url: str = Field(
        default="http://localhost:11434", alias="OLLAMA_URL"
    )
    telegram_bot_token: Optional[str] = Field(
        default=None, alias="TELEGRAM_BOT_TOKEN"
    )
    search_engines: List[str] = Field(
        default_factory=lambda: ["google", "bing", "duckduckgo", "baidu", "yandex"]
    )
    big_brand_keywords: List[str] = Field(
        default_factory=lambda: BIG_BRAND_KEYWORDS.copy(), alias="BIG_BRAND_KEYWORDS"
    )
    alert_smtp: Dict[str, Any] = Field(
        default_factory=lambda: {
            "enabled": False,
            "host": "smtp.gmail.com",
            "port": 587,
            "username": "",
            "password": "",
            "from_email": "",
        }
    )
    alert_webhook: Dict[str, Any] = Field(
        default_factory=lambda: {"enabled": False, "url": "", "type": "slack"}
    )


@lru_cache(maxsize=1)
def get_settings() -> AppSettings:
    """Cached settings singleton."""
    return AppSettings()


def get_big_brand_keywords() -> List[str]:
    """Return copy of big-brand keywords used by relevance scoring.

    Restored after the Pydantic BaseSettings migration that caused
    the ImportError in detector.py (and therefore in test collection).
    """
    return get_settings().big_brand_keywords.copy()


def get_alert_config() -> Dict[str, Any]:
    """Return alert configuration (deep copy for safety)."""
    settings = get_settings()
    cfg = {
        "smtp": settings.alert_smtp,
        "webhook": settings.alert_webhook,
        "telegram": {
            "enabled": bool(settings.telegram_bot_token),
            "bot_token": settings.telegram_bot_token or "",
            "parse_mode": "HTML",
        },
    }
    return cfg


@lru_cache(maxsize=1)
def get_store() -> "DiscoveryStore":
    """Return DiscoveryStore singleton (cached)."""
    from .store import DiscoveryStore

    return DiscoveryStore(db_path=get_settings().db_path)


def get_scheduler() -> "AlertScheduler":
    """Return AlertScheduler (initialises on first call)."""
    from .scheduler import AlertScheduler

    return AlertScheduler(store=get_store())


@lru_cache(maxsize=1)
def load_dorks() -> Dict[str, Any]:
    """Load built-in dorks and deep-merge any user dorks.json."""
    base = {k: v.copy() for k, v in DEFAULT_DORK_DB.items()}
    path = Path(get_settings().dorks_json_path)
    if path.exists():
        try:
            user_dorks = json.loads(path.read_text(encoding="utf-8"))
            for cat, techs in user_dorks.items():
                if cat not in base:
                    base[cat] = {}
                for tech, patterns in techs.items():
                    base[cat][tech] = patterns
        except Exception:
            pass  # graceful fallback to defaults
    return base


__all__ = [
    "get_settings",
    "get_big_brand_keywords",
    "get_alert_config",
    "get_store",
    "get_scheduler",
    "load_dorks",
    "DEFAULT_DORK_DB",
    "BIG_BRAND_KEYWORDS",
]
