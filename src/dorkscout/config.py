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
                'inurl:shopify "cart"',
            ],
            "engine": "google",
        },
    },
    "niches": {
        "coffee": {
            "dorks": ['"coffee" "shopify" OR "woocommerce"'],
            "engine": "google",
        },
    },
    "documents": {
        "reports": {
            "dorks": ['filetype:pdf intitle:"financial report"'],
            "engine": "google",
        },
    },
    "tech_to_category": {
        "Stripe": "payment_gateways",
        "PayPal": "payment_gateways",
        "Shopify": "platforms",
    },
}


class Settings(BaseSettings):
    """Typed settings with environment variable support."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_ignore_empty=True,
        extra="ignore",
    )

    db_path: Path = Field(default=Path("dorkscout.db"), alias="DB_PATH")
    dorks_json_path: Optional[Path] = Field(None, alias="DORKS_JSON_PATH")
    search_engines: List[str] = Field(
        default_factory=lambda: ["google", "bing", "duckduckgo"]
    )
    rate_limit: str = Field("20/minute", alias="RATE_LIMIT")
    ollama_base_url: str = Field(
        "http://localhost:11434", alias="OLLAMA_BASE_URL"
    )
    ollama_model: str = Field("llama3.2", alias="OLLAMA_MODEL")
    ollama_timeout: float = Field(45.0, alias="OLLAMA_TIMEOUT")
    big_brand_keywords: List[str] = Field(
        default_factory=lambda: [
            "amazon",
            "etsy",
            "ebay",
            "shopify.com",
            "walmart",
        ]
    )
    enable_api_key_auth: bool = Field(False, alias="ENABLE_API_KEY_AUTH")
    dorkscout_api_key: Optional[str] = Field(None, alias="DORKSCOUT_API_KEY")
    proxy_url: Optional[str] = Field(None, alias="PROXY_URL")


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached settings instance."""
    return Settings()


@lru_cache(maxsize=1)
def get_limiter() -> Limiter:
    """Return SlowAPI limiter (cached)."""
    return Limiter(key_func=get_remote_address)


def get_ollama_config() -> Dict[str, Any]:
    """Return Ollama configuration (backward-compat helper)."""
    settings = get_settings()
    return {
        "base_url": settings.ollama_base_url,
        "model": settings.ollama_model,
        "timeout": settings.ollama_timeout,
    }


def load_dorks_json(path: Optional[Path] = None) -> Dict[str, Any]:
    """Load and merge optional user dorks.json."""
    if not path:
        path = get_settings().dorks_json_path or Path("dorks.json")
    if not path.exists():
        return {}
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def get_noise_domains() -> set[str]:
    """Return set of noisy domains to filter."""
    return {
        "amazon.com",
        "etsy.com",
        "ebay.com",
        "facebook.com",
        "twitter.com",
    }


__all__ = [
    "DEFAULT_DORK_DB",
    "get_settings",
    "get_limiter",
    "get_ollama_config",
    "load_dorks_json",
    "get_noise_domains",
]
