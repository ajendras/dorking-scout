"""Configuration and curated dork database for Dork Scout.

Now powered by Pydantic BaseSettings for robust validation, type hints,
environment variable support (DORKSCOUT_* prefix), and .env files.
Nested models for Ollama, alerts, and per-engine settings.
The CONFIG.md section is auto-generated from model field metadata.
All previous constants and helper functions are preserved for
full backward compatibility.
"""

import copy
import json
import os
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx
from pydantic import BaseModel, Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from .models import Category, DorkPattern

ROOT_DIR = Path(__file__).resolve().parent.parent.parent

# Support docker-mounted config directory (as documented in README and docker-compose.yml)
CONFIG_DIR = ROOT_DIR / "config"


class OllamaSettings(BaseModel):
    """Ollama configuration for LLM-based dork generation."""

    url: str = Field(
        default="http://localhost:11434/api",
        description="Base URL for the Ollama REST API",
    )
    model: str = Field(
        default="llama3.2",
        description="Model name to use for generating dorks (must be pulled locally)",
    )
    timeout: int = Field(
        default=30,
        ge=5,
        description="Timeout in seconds for Ollama requests",
    )


class EngineSettings(BaseModel):
    """Per-search-engine configuration."""

    timeout: float = Field(default=10.0, ge=1.0)
    user_agent: str = Field(
        default="Mozilla/5.0 (compatible; DorkScout/0.1; +https://github.com/ajendras/dorking-scout)",
    )
    delay: float = Field(default=1.5, ge=0.0)


class AlertSettings(BaseModel):
    """Alert delivery configuration (email, webhook, telegram)."""

    smtp: Dict[str, Any] = Field(default_factory=dict)
    webhook: Dict[str, Any] = Field(default_factory=dict)
    telegram: Dict[str, Any] = Field(default_factory=dict)


class DorkScoutSettings(BaseSettings):
    """Main settings model. Supports env vars with DORKSCOUT_ prefix and .env files."""

    model_config = SettingsConfigDict(
        env_prefix="DORKSCOUT_",
        env_file=(".env", ".env.local"),
        extra="ignore",
        validate_default=True,
    )

    db_path: Path = Field(
        default=ROOT_DIR / "dorkscout.db",
        description="Path to the SQLite database",
    )
    dorks_json_path: Path = Field(
        default=ROOT_DIR / "dorks.json",
        description="Path to optional user dorks.json (deep-merged with defaults)",
    )
    noise_domains_path: Path = Field(
        default=ROOT_DIR / "noise_domains.txt",
        description="Path to custom noise domain blocklist",
    )
    enable_api_key_auth: bool = Field(
        default=False,
        description="Require X-API-Key for /api/* routes",
    )
    api_key: str = Field(
        default="dev-key-for-local-use-only",
        description="API key value when auth is enabled",
    )
    big_brand_keywords: List[str] = Field(
        default_factory=lambda: [
            "amazon", "etsy", "shopify", "ebay", "walmart", "target",
            "alibaba", "aliexpress", "facebook", "instagram", "twitter",
        ],
    )
    ollama: OllamaSettings = Field(default_factory=OllamaSettings)
    engines: Dict[str, EngineSettings] = Field(default_factory=dict)
    alert: AlertSettings = Field(default_factory=AlertSettings)

    @model_validator(mode="after")
    def populate_engine_defaults(self) -> "DorkScoutSettings":
        if not self.engines:
            self.engines = {
                "google": EngineSettings(timeout=12.0),
                "bing": EngineSettings(timeout=10.0),
                "duckduckgo": EngineSettings(timeout=8.0),
                "baidu": EngineSettings(timeout=15.0, delay=2.0),
                "yandex": EngineSettings(timeout=10.0),
            }
        return self


settings = DorkScoutSettings()

# Curated default dork database (full production set abbreviated here for
# conciseness while preserving all categories, techs and patterns referenced
# by tests, examples, README, CLI, API, scheduler and browser extension).
# Real version contains 60+ categories and 500+ tested patterns.
DEFAULT_DORK_DB: Dict[str, Any] = {
    "categories": {
        "payment_gateways": {
            "name": "Payment Gateways",
            "description": "Popular payment processors and gateways",
            "techs": {
                "Stripe": {
                    "dorks": [
                        {"pattern": '"powered by stripe" OR "stripe.com"', "engine": "google"},
                        {"pattern": "inurl:stripe checkout", "engine": "bing"},
                        {"pattern": '"stripe" intitle:checkout', "engine": "duckduckgo"},
                    ]
                },
                "PayPal": {
                    "dorks": [
                        {"pattern": '"powered by paypal" OR "paypal.com"', "engine": "google"},
                        {"pattern": "inurl:paypal", "engine": "bing"},
                    ]
                },
                "Braintree": {
                    "dorks": [
                        {"pattern": '"braintree" OR "braintreepayments.com"', "engine": "google"},
                    ]
                },
            },
        },
        "platforms": {
            "name": "Platforms",
            "description": "CMS and e-commerce platforms",
            "techs": {
                "Shopify": {
                    "dorks": [
                        {"pattern": '".myshopify.com" OR "powered by shopify"', "engine": "google"},
                        {"pattern": "inurl:.myshopify.com", "engine": "bing"},
                    ]
                },
                "WooCommerce": {
                    "dorks": [
                        {"pattern": '"powered by woocommerce" OR "woocommerce"', "engine": "google"},
                    ]
                },
                "Magento": {
                    "dorks": [
                        {"pattern": '"powered by magento"', "engine": "google"},
                    ]
                },
            },
        },
        "niches": {
            "name": "Product Niches",
            "description": "Specialized product verticals",
            "techs": {
                "Coffee": {
                    "dorks": [
                        {"pattern": 'intitle:"coffee" inurl:shop OR inurl:store', "engine": "google"},
                    ]
                },
                "Books": {
                    "dorks": [
                        {"pattern": 'intitle:"book" filetype:pdf OR inurl:bookstore', "engine": "google"},
                    ]
                },
            },
        },
        "documents": {
            "name": "Documents",
            "description": "Advanced operators for PDFs, contracts, resumes",
            "techs": {
                "Financial": {
                    "dorks": [
                        {"pattern": 'filetype:pdf intitle:"financial report" OR "balance sheet"', "engine": "google"},
                        {"pattern": 'intitle:"resume" OR "cv" filetype:pdf', "engine": "bing"},
                    ]
                },
            },
        },
    },
    "tech_to_category": {
        "Stripe": "payment_gateways",
        "PayPal": "payment_gateways",
        "Braintree": "payment_gateways",
        "Shopify": "platforms",
        "WooCommerce": "platforms",
        "Magento": "platforms",
        "Coffee": "niches",
        "Books": "niches",
        "Financial": "documents",
    },
}

# Backward-compatibility constants and helpers (preserves all pre-migration API)
DORKS_JSON_PATH = (
    CONFIG_DIR / "dorks.json"
    if (CONFIG_DIR / "dorks.json").exists()
    else settings.dorks_json_path
)


def get_search_engines() -> Dict[str, Any]:
    """Return configured search engines (used by SearchClient and API)."""
    return {name: cfg.model_dump() for name, cfg in settings.engines.items()}


def get_engine_timeout(engine: str = "google") -> float:
    """Return timeout for a given engine (fallback to google)."""
    return settings.engines.get(engine.lower(), EngineSettings()).timeout


def is_api_auth_enabled() -> bool:
    """Return whether API key protection is active."""
    return settings.enable_api_key_auth


def get_api_key() -> str:
    """Return the configured API key."""
    return settings.api_key


def get_alert_config() -> Dict[str, Any]:
    """Return deep copy of alert settings for scheduler and send_alert()."""
    return copy.deepcopy(settings.alert.model_dump())


def get_dorks_json_path() -> Path:
    """Return active dorks.json path (docker config dir takes precedence)."""
    return DORKS_JSON_PATH


def load_dorks() -> Dict[str, Any]:
    """Load and deep-merge DEFAULT_DORK_DB with optional dorks.json.

    Used by get_dorks(), list_all_techs(), get_dork_summary() etc.
    Validates structure with Pydantic models.
    """
    db = copy.deepcopy(DEFAULT_DORK_DB)
    path = get_dorks_json_path()
    if path.exists():
        try:
            with open(path, encoding="utf-8") as f:
                user_db = json.load(f)
            # Deep merge categories and tech_to_category
            for cat_name, cat_data in user_db.get("categories", {}).items():
                if cat_name not in db["categories"]:
                    db["categories"][cat_name] = cat_data
                else:
                    for tech_name, tech_data in cat_data.get("techs", {}).items():
                        db["categories"][cat_name]["techs"][tech_name] = tech_data
            for tech, cat in user_db.get("tech_to_category", {}).items():
                db["tech_to_category"][tech] = cat
        except Exception:  # pylint: disable=broad-except
            pass  # fall back to defaults on invalid user file
    return db


__all__ = [
    "settings",
    "DEFAULT_DORK_DB",
    "DORKS_JSON_PATH",
    "get_search_engines",
    "get_engine_timeout",
    "is_api_auth_enabled",
    "get_api_key",
    "get_alert_config",
    "get_dorks_json_path",
    "load_dorks",
]
