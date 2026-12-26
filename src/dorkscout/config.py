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

from slowapi import Limiter
from slowapi.util import get_remote_address

from .store import DiscoveryStore
from .scheduler import AlertScheduler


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
    ENABLE_RATE_LIMIT: bool = True
    RATE_LIMIT: str = Field(default="20/minute")
    ENABLE_API_KEY_AUTH: bool = False
    DORKSCOUT_API_KEY: Optional[str] = None
    CORS_ORIGINS: List[str] = Field(default_factory=lambda: ["*"])


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached settings instance."""
    return Settings()


@lru_cache(maxsize=1)
def get_limiter() -> Limiter:
    """Return cached Limiter instance (no default limits - per-route only)."""
    return Limiter(key_func=get_remote_address)


def get_rate_limit() -> str:
    """Return the configured rate-limit string for protected endpoints."""
    return get_settings().RATE_LIMIT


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
def get_store() -> DiscoveryStore:
    """Return cached DiscoveryStore instance."""
    settings = get_settings()
    return DiscoveryStore(db_path=settings.DB_PATH)


@lru_cache(maxsize=1)
def get_scheduler() -> AlertScheduler:
    """Return cached AlertScheduler instance."""
    return AlertScheduler(store=get_store())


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
    "get_limiter",
    "get_rate_limit",
    "get_store",
    "get_scheduler",
]
