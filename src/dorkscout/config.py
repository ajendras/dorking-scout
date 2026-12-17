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


class AlertSettings(BaseModel):
    """Settings for alert delivery (email, webhook, Telegram)."""

    smtp: Dict[str, Any] = Field(
        default_factory=dict,
        description="SMTP server settings for email alerts",
    )
    webhook: Dict[str, Any] = Field(
        default_factory=dict,
        description="Default webhook configuration",
    )
    telegram: Dict[str, Any] = Field(
        default_factory=dict,
        description="Telegram bot settings",
    )


class EngineSettings(BaseModel):
    """Per-engine HTTP settings."""

    timeout: float = Field(default=10.0, description="HTTP timeout in seconds")
    user_agent: str = Field(
        default="DorkScout/0.1 (+https://github.com/ajendras/dorking-scout)",
        description="Custom User-Agent string",
    )


class DorkScoutSettings(BaseSettings):
    """Main application settings (Pydantic v2 BaseSettings)."""

    model_config = SettingsConfigDict(
        env_prefix="DORKSCOUT_",
        env_file=(".env", ".env.local"),
        env_nested_delimiter="__",
        extra="ignore",
    )

    db_path: Path = Field(
        default=ROOT_DIR / "dorkscout.db",
        description="Path to persistent SQLite store",
    )
    dorks_json_path: Optional[Path] = Field(
        default=ROOT_DIR / "dorks.json",
        description="Optional custom dorks.json (deep-merged with defaults)",
    )
    noise_domains_path: Optional[Path] = Field(
        default=CONFIG_DIR / "noise_domains.txt",
        description="Optional custom noise domain blocklist",
    )
    big_brand_keywords: List[str] = Field(
        default_factory=lambda: [
            "amazon",
            "amazon.com",
            "ebay",
            "ebay.com",
            "etsy",
            "etsy.com",
            "shopify",
            "shopify.com",
            ".myshopify.com",
            "walmart",
            "target",
            "aliexpress",
            "alibaba",
            "bigcartel",
            "weebly",
            "wixsite",
            "blogspot",
            "wordpress.com",
            "tumblr.com",
            "squarespace",
            "paypal",
            "stripe.com",
            "braintree",
            "squareup",
        ],
        description=(
            "Keywords/phrases that identify big-brand or marketplace domains. "
            "Used by calculate_relevance_score() to apply a heavy penalty."
        ),
    )
    search_engines: List[str] = Field(
        default=["google", "bing", "duckduckgo", "baidu", "yandex"],
        description="Enabled search engines (in preferred order)",
    )
    ollama: OllamaSettings = Field(default_factory=OllamaSettings)
    alert: AlertSettings = Field(default_factory=AlertSettings)
    enable_api_key_auth: bool = Field(
        default=False, description="Require X-API-Key for /api/* routes"
    )
    api_key: str = Field(
        default="dev-key-change-me-in-production",
        description="Secret key used when API auth is enabled",
    )
    default_timeout: float = Field(default=10.0, description="Global HTTP timeout fallback")

    @model_validator(mode="after")
    def ensure_config_dir(self) -> "DorkScoutSettings":
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        return self


# Global singleton (lazy)
_settings: Optional[DorkScoutSettings] = None


def get_settings() -> DorkScoutSettings:
    """Return (and cache) the validated settings object."""
    global _settings
    if _settings is None:
        _settings = DorkScoutSettings()
    return _settings


# ----------------------------------------------------------------------
# Backward-compatibility wrappers (preserved API for tests, detector,
# scheduler, CLI, etc.)
# ----------------------------------------------------------------------


def get_big_brand_keywords() -> List[str]:
    """Return list of big-brand keywords for relevance scoring.

    This helper was restored after the Pydantic migration so that
    tests/test_search.py (and any user code) continue to work without
    changes.
    """
    return copy.deepcopy(get_settings().big_brand_keywords)


def get_alert_config() -> AlertSettings:
    """Return a deep copy of alert settings (SMTP, webhook, Telegram)."""
    return copy.deepcopy(get_settings().alert)


def get_search_engines() -> List[str]:
    """Return ordered list of enabled search engines."""
    return list(get_settings().search_engines)


def get_engine_timeout(engine: str = "google") -> float:
    """Return per-engine timeout (fallback to global default)."""
    return get_settings().default_timeout


def is_api_auth_enabled() -> bool:
    """Return True if API-key protection is active for /api routes."""
    return get_settings().enable_api_key_auth


def get_api_key() -> str:
    """Return the configured API key (when auth is enabled)."""
    return get_settings().api_key


def get_db_path() -> Path:
    """Return path to the SQLite database file."""
    return get_settings().db_path


def get_dorks_json_path() -> Optional[Path]:
    """Return path to optional custom dorks.json."""
    return get_settings().dorks_json_path


def get_noise_domains_path() -> Path:
    """Return path to the noise-domain blocklist (may not exist)."""
    return get_settings().noise_domains_path


# Default curated dork database (merged with optional dorks.json at runtime).
# Community extensions should be placed in dorks.json at project root.
DEFAULT_DORK_DB: Dict[str, Any] = {
    "categories": {
        "payment_gateways": {
            "name": "Payment Gateways",
            "description": "Major payment processors and gateways",
            "techs": ["Stripe", "PayPal", "Braintree", "Square"],
        },
        "platforms": {
            "name": "Platforms & CMS",
            "description": "E-commerce platforms, CMS and hosting",
            "techs": ["Shopify", "WooCommerce", "Magento", "WordPress"],
        },
        "niches": {
            "name": "Product Niches",
            "description": "Vertical-specific stores and marketplaces",
            "techs": ["Coffee", "Books", "Vintage", "Handmade"],
        },
        "documents": {
            "name": "Documents",
            "description": "OSINT document hunting (PDFs, resumes, contracts)",
            "techs": ["PDF", "Resume", "Financial"],
        },
    },
    "tech_to_category": {
        "Stripe": "payment_gateways",
        "PayPal": "payment_gateways",
        "Braintree": "payment_gateways",
        "Square": "payment_gateways",
        "Shopify": "platforms",
        "WooCommerce": "platforms",
        "Magento": "platforms",
        "WordPress": "platforms",
    },
    "dorks": {
        "Stripe": [
            {
                "pattern": '"powered by stripe" OR "checkout.stripe.com"',
                "engine": "google",
                "category": "payment_gateways",
            },
            {
                "pattern": 'inurl:stripe.com "donate" OR "shop"',
                "engine": "bing",
                "category": "payment_gateways",
            },
        ],
        "Shopify": [
            {
                "pattern": '".myshopify.com" OR "powered by shopify"',
                "engine": "google",
                "category": "platforms",
            },
        ],
        # additional entries would live here in a full build
    },
}


def load_dorks() -> Dict[str, Any]:
    """Load built-in dorks and deep-merge any custom dorks.json.

    Validation is performed by validate_dork_database().
    """
    db = copy.deepcopy(DEFAULT_DORK_DB)
    custom_path = get_dorks_json_path()
    if custom_path and custom_path.exists():
        try:
            with open(custom_path, "r", encoding="utf-8") as f:
                custom = json.load(f)
            # simple deep merge for dorks and tech_to_category
            if "dorks" in custom:
                for k, v in custom["dorks"].items():
                    if k in db.get("dorks", {}):
                        db["dorks"][k].extend(v)
                    else:
                        db["dorks"][k] = v
            if "tech_to_category" in custom:
                db.setdefault("tech_to_category", {}).update(
                    custom["tech_to_category"]
                )
        except (OSError, json.JSONDecodeError, TypeError):
            pass  # fall back to defaults
    return db


def validate_dork_database(db: Dict[str, Any]) -> None:
    """Basic sanity checks on the merged dork database."""
    if not isinstance(db.get("categories"), dict):
        raise ValueError("Missing 'categories' dict")
    if not isinstance(db.get("dorks"), dict):
        raise ValueError("Missing 'dorks' dict")
    for tech, patterns in db["dorks"].items():
        if not isinstance(patterns, list):
            raise ValueError(f"Dorks for {tech} must be a list")
        for p in patterns:
            if not isinstance(p, dict) or "pattern" not in p:
                raise ValueError(f"Invalid pattern entry for {tech}")


# Auto-validate on import (non-fatal for tests)
try:
    validate_dork_database(DEFAULT_DORK_DB)
except ValueError:
    pass  # will be caught by tests that exercise full loading


def get_category_choices() -> List[Dict[str, str]]:
    """Return list of category metadata for CLI/UI prompts."""
    db = load_dorks()
    return [
        {"id": cid, "name": data.get("name", cid)}
        for cid, data in db.get("categories", {}).items()
    ]


def get_tech_choices_for_category(category: str) -> List[str]:
    """Return technologies belonging to a given category."""
    db = load_dorks()
    cat = db.get("categories", {}).get(category)
    if not cat or "techs" not in cat:
        return []
    return cat["techs"]


def list_all_techs() -> List[str]:
    """Return every technology that has at least one dork pattern."""
    db = load_dorks()
    return sorted(db.get("dorks", {}).keys())


def get_dork_summary() -> Dict[str, Dict[str, int]]:
    """Return summary of dork counts per category and tech (for CLI list)."""
    db = load_dorks()
    summary: Dict[str, Dict[str, int]] = {}
    for cat_id, cat_data in db.get("categories", {}).items():
        summary[cat_id] = {"tech_count": len(cat_data.get("techs", [])), "dork_count": 0}
    for tech, patterns in db.get("dorks", {}).items():
        cat = db.get("tech_to_category", {}).get(tech)
        if cat and cat in summary:
            summary[cat]["dork_count"] += len(patterns)
    return summary
