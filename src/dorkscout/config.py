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
                "inurl:shopify.com",
            ],
            "engine": "google",
        },
    },
    "niches": {
        "Coffee": {
            "dorks": [
                'intitle:"coffee" "shop" OR "roast"',
            ],
            "engine": "google",
        },
    },
    "documents": {
        "Financial": {
            "dorks": [
                'filetype:pdf "financial report"',
                'intitle:"balance sheet" filetype:pdf',
            ],
            "engine": "google",
        },
    },
    "tech_to_category": {
        "Stripe": "payment_gateways",
        "PayPal": "payment_gateways",
        "Shopify": "platforms",
        "Coffee": "niches",
    },
}


class DorkScoutSettings(BaseSettings):
    """Main settings for Dork Scout (Pydantic v2)."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_ignore_empty=True,
        extra="ignore",
    )

    db_path: Path = Field(
        default=Path("dorkscout.db"),
        description="Path to the SQLite database",
        validation_alias="DB_PATH",
    )
    dorks_json_path: Path = Field(
        default=Path("dorks.json"),
        description="Path to optional custom dorks override",
        validation_alias="DORKS_JSON_PATH",
    )
    search_engines: List[str] = Field(
        default=["google", "bing", "duckduckgo", "baidu", "yandex"],
        description="Search engines to query",
    )
    ollama_host: str = Field(
        default="localhost",
        description="Ollama server hostname",
        validation_alias="OLLAMA_HOST",
    )
    ollama_port: int = Field(
        default=11434,
        description="Ollama server port",
        validation_alias="OLLAMA_PORT",
    )
    ollama_model: str = Field(
        default="llama3.2",
        description="Default Ollama model for dork generation",
        validation_alias="OLLAMA_MODEL",
    )
    rate_limit: str = Field(
        default="20/minute",
        description="Rate limit string for SlowAPI",
        validation_alias="RATE_LIMIT",
    )
    big_brand_keywords: List[str] = Field(
        default_factory=lambda: [
            "amazon", "ebay", "etsy", "walmart", "target",
            "shopify.com", "wordpress.com", "blogspot.com", "wixsite.com",
            "facebook.com", "instagram.com",
        ],
        description="Domains/keywords penalised in relevance scoring",
    )
    smtp_host: Optional[str] = Field(
        default=None, validation_alias="SMTP_HOST"
    )
    smtp_port: int = Field(default=587, validation_alias="SMTP_PORT")
    smtp_user: Optional[str] = Field(
        default=None, validation_alias="SMTP_USER"
    )
    smtp_password: Optional[str] = Field(
        default=None, validation_alias="SMTP_PASSWORD"
    )
    telegram_bot_token: Optional[str] = Field(
        default=None, validation_alias="TELEGRAM_BOT_TOKEN"
    )

    def model_post_init(self, __context: Any) -> None:
        """Ensure DB parent directory exists."""
        self.db_path.parent.mkdir(parents=True, exist_ok=True)

    def get_alert_config(self) -> Dict[str, Any]:
        """Return alert configuration dict."""
        return {
            "smtp": {
                "host": self.smtp_host or "smtp.gmail.com",
                "port": self.smtp_port,
                "user": self.smtp_user,
                "password": self.smtp_password,
                "from": self.smtp_user,
            },
            "webhook": {},
            "telegram": {
                "bot_token": self.telegram_bot_token,
                "parse_mode": "HTML",
            },
        }


@lru_cache(maxsize=1)
def get_settings() -> DorkScoutSettings:
    """Return a cached settings instance."""
    return DorkScoutSettings()


# Backward-compatibility helpers (required by dorks.py, tests, api.py, etc.)

@lru_cache(maxsize=1)
def get_ollama_config() -> Dict[str, Any]:
    """Return Ollama configuration (restored for compatibility after Pydantic migration)."""
    settings = get_settings()
    return {
        "host": settings.ollama_host,
        "port": settings.ollama_port,
        "model": settings.ollama_model,
        "base_url": f"http://{settings.ollama_host}:{settings.ollama_port}",
        "timeout": 30.0,
    }


def load_dorks_json(path: Optional[Path] = None) -> Dict[str, Any]:
    """Load supplemental dorks from a JSON file (deep-merge ready)."""
    if path is None:
        path = get_settings().dorks_json_path
    if path and path.exists():
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    return {}


@lru_cache(maxsize=1)
def get_alert_config() -> Dict[str, Any]:
    """Return a deep copy of the alert configuration (for scheduler, etc.)."""
    settings = get_settings()
    return copy.deepcopy(settings.get_alert_config())


@lru_cache(maxsize=1)
def get_store() -> Any:  # DiscoveryStore
    """Return a DiscoveryStore instance (cached)."""
    from .store import DiscoveryStore

    settings = get_settings()
    return DiscoveryStore(db_path=settings.db_path)


@lru_cache(maxsize=1)
def get_scheduler() -> Any:  # AlertScheduler
    """Return an AlertScheduler instance (cached)."""
    from .scheduler import AlertScheduler

    store = get_store()
    return AlertScheduler(store=store)


# Global rate limiter (used by api.py)
limiter = Limiter(key_func=get_remote_address)
