"""Configuration settings for Dork Scout using Pydantic.

This module defines settings, constants, and helper functions.
The Pydantic Settings class validates environment variables and provides
type-safe configuration. Helper functions maintain backward compatibility
with the rest of the codebase (including dorks.py and tests).
"""

import copy
import json
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Pydantic settings with environment variable support."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_prefix="",
        extra="ignore",
    )

    DB_PATH: Path = Path("dorkscout.db")
    DORKS_JSON_PATH: Path = Path("dorks.json")
    NOISE_DOMAINS_PATH: Path = Path("config/noise_domains.txt")
    OLLAMA_URL: str = "http://127.0.0.1:11434"
    OLLAMA_MODEL: str = "llama3.2"
    TELEGRAM_BOT_TOKEN: Optional[str] = None
    SEARCH_ENGINES: List[str] = Field(
        default_factory=lambda: ["google", "bing", "duckduckgo", "baidu", "yandex"]
    )
    BIG_BRAND_KEYWORDS: List[str] = Field(
        default_factory=lambda: [
            "amazon",
            "etsy",
            "ebay",
            "walmart",
            "alibaba",
            "shopify",
            "bigcartel",
            "squareup",
            "paypal",
            "marketplace",
        ]
    )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached settings instance."""
    return Settings()


DEFAULT_DORK_DB: Dict[str, Any] = {
    "payment_gateways": {
        "Stripe": [
            {"pattern": '"powered by stripe" OR inurl:stripe', "engine": "google"},
            {"pattern": 'intitle:"checkout" "stripe"', "engine": "google"},
        ],
        "PayPal": [
            {"pattern": '"paypal" inurl:cart OR inurl:checkout', "engine": "google"},
        ],
    },
    "platforms": {
        "Shopify": [
            {"pattern": 'inurl:.myshopify.com OR "powered by shopify"', "engine": "google"},
            {"pattern": 'intitle:"shopify" "cart"', "engine": "google"},
        ],
        "WooCommerce": [
            {"pattern": 'inurl:"woocommerce" OR "powered by woocommerce"', "engine": "google"},
        ],
    },
    "niches": {
        "Coffee": [
            {"pattern": 'inurl:coffee OR intitle:coffee "shop"', "engine": "google"},
        ],
    },
    "documents": {
        "Reports": [
            {"pattern": 'filetype:pdf intitle:"financial report"', "engine": "google"},
        ],
    },
}


def get_dorks_json_path() -> Path:
    """Return path to dorks.json (supports override via env)."""
    return get_settings().DORKS_JSON_PATH


def get_noise_domains() -> set[str]:
    """Load custom noise domains from config file (cached)."""
    settings = get_settings()
    noise: set[str] = set()
    if settings.NOISE_DOMAINS_PATH.exists():
        with open(settings.NOISE_DOMAINS_PATH, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#"):
                    noise.add(line.lower())
    return noise


def get_alert_config() -> Dict[str, Any]:
    """Return deep-copied alert configuration (respects env vars)."""
    settings = get_settings()
    config: Dict[str, Any] = {
        "smtp": {
            "enabled": False,
            "host": "smtp.gmail.com",
            "port": 587,
            "user": "",
            "password": "",
            "from": "",
        },
        "webhook": {"enabled": False, "url": "", "type": "slack"},
        "telegram": {
            "enabled": bool(settings.TELEGRAM_BOT_TOKEN),
            "bot_token": settings.TELEGRAM_BOT_TOKEN,
            "parse_mode": "HTML",
        },
    }
    return copy.deepcopy(config)


@lru_cache(maxsize=1)
def load_dorks(override_path: Optional[Path] = None) -> Dict[str, Any]:
    """Backward-compatibility wrapper (delegates to dorks.py implementation)."""
    from .dorks import load_dorks as _impl

    return _impl(override_path)


__all__ = [
    "Settings",
    "get_settings",
    "DEFAULT_DORK_DB",
    "get_dorks_json_path",
    "get_noise_domains",
    "get_alert_config",
    "load_dorks",
]
