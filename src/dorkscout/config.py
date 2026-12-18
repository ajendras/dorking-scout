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


class EngineConfig(BaseModel):
    """Per-search-engine configuration."""

    timeout: float = Field(default=12.0, description="Timeout in seconds for requests to this engine")
    user_agent: str = Field(
        default="Mozilla/5.0 (compatible; DorkScout/0.1; +https://github.com/ajendras/dorking-scout)",
        description="Custom User-Agent string",
    )


class AlertSettings(BaseModel):
    """Configuration for alert delivery (email, webhook, telegram)."""

    smtp: Dict[str, Any] = Field(
        default_factory=lambda: {
            "host": "smtp.gmail.com",
            "port": 587,
            "user": "",
            "password": "",
            "from_email": "dorkscout@example.com",
        },
        description="SMTP settings for email alerts",
    )
    webhook_timeout: int = Field(default=10, description="Timeout for webhook alerts")


class DorkScoutSettings(BaseSettings):
    """Main settings model. All fields can be overridden via env vars with DORKSCOUT_ prefix."""

    model_config = SettingsConfigDict(
        env_prefix="DORKSCOUT_",
        env_file=(".env", ".env.local"),
        env_nested_delimiter="__",
        extra="ignore",
    )

    ollama: OllamaSettings = Field(default_factory=OllamaSettings)
    engines: Dict[str, EngineConfig] = Field(
        default_factory=dict,
        description="Per-engine timeout and UA settings. Keys: google, bing, etc."
    )
    alert: AlertSettings = Field(default_factory=AlertSettings)
    db_path: Path = Field(
        default=ROOT_DIR / "data" / "dorkscout.db",
        description="Path to the SQLite database",
    )
    dorks_json_path: Path = Field(
        default=CONFIG_DIR / "dorks.json",
        description="Path to optional user dorks.json for deep merge",
    )
    noise_domains_path: Path = Field(
        default=CONFIG_DIR / "noise_domains.txt",
        description="Path to custom noise domains list (one per line)",
    )
    big_brand_keywords: List[str] = Field(
        default=[
            "amazon", "etsy", "ebay", "walmart", "target", "aliexpress",
            "shopify", "bigcartel", "wordpress.com", "blogspot.com",
            "facebook.com", "instagram.com",
        ],
        description="Keywords used for relevance scoring to penalize big brands/marketplaces",
    )
    search_engines: List[str] = Field(
        default=["google", "bing", "duckduckgo", "baidu", "yandex"],
        description="List of search engines to use",
    )
    enable_api_key_auth: bool = Field(
        default=False,
        description="Whether to require API key for /api/* endpoints",
    )
    api_key: str = Field(
        default="dev-key-123",
        description="The API key to use if auth is enabled",
    )

    @model_validator(mode="after")
    def create_config_dir(self) -> "DorkScoutSettings":
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        return self


# Instantiate settings (loads from env / .env automatically)
settings = DorkScoutSettings()

# === Backward compatibility for existing code, tests, docs and examples ===
# These preserve the old API exactly so no other files need changing.

DORKS_JSON_PATH = settings.dorks_json_path
DB_PATH = settings.db_path
SEARCH_ENGINES = settings.search_engines
OLLAMA_CONFIG = settings.ollama
ALERT_CONFIG = settings.alert
BIG_BRAND_KEYWORDS = settings.big_brand_keywords


def get_noise_domains() -> set[str]:
    """Return noise domains from the configured file or defaults.

    This is used by search.py for deduplication against marketplaces etc.
    """
    noise_path = settings.noise_domains_path
    noise: set[str] = set()
    if noise_path.exists():
        try:
            for line in noise_path.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if line and not line.startswith("#"):
                    noise.add(line.lower())
        except Exception:  # pylint: disable=broad-except
            pass
    else:
        # default noise from big brands
        defaults = {
            "amazon.com", "amazon.ca", "etsy.com", "ebay.com", "ebay.co.uk",
            "walmart.com", "target.com", "aliexpress.com", "shopify.com",
            "bigcartel.com", "square.site", "facebook.com", "instagram.com",
        }
        noise.update(defaults)
        # create a starter file for the user
        try:
            starter = "# Custom noise domains - one per line. Comments start with #\n" + "\n".join(sorted(defaults))
            noise_path.write_text(starter, encoding="utf-8")
        except Exception:  # pylint: disable=broad-except
            pass
    return noise


def get_search_engines() -> list[str]:
    """Return list of enabled search engines (backward compat)."""
    return SEARCH_ENGINES


def get_engine_timeout(engine: str = "google") -> float:
    """Return timeout for a given engine (backward compat)."""
    if engine in settings.engines:
        return settings.engines[engine].timeout
    return 10.0


def is_api_auth_enabled() -> bool:
    """Return whether API key auth is enabled (backward compat)."""
    return settings.enable_api_key_auth


def get_api_key() -> str:
    """Return the configured API key (backward compat)."""
    return settings.api_key


# The curated default database (kept for backward compat and when no dorks.json)
DEFAULT_DORK_DB: Dict[str, Any] = {
    "payment_gateways": {
        "Stripe": {
            "dorks": [
                '"powered by stripe"',
                'inurl:"stripe.com" intitle:"checkout"',
                '"stripe checkout" -site:stripe.com',
            ],
            "engine": "google",
        },
        "PayPal": {
            "dorks": [
                '"powered by paypal"',
                'inurl:"paypal.com" intitle:"checkout"',
            ],
            "engine": "google",
        },
    },
    "platforms": {
        "Shopify": {
            "dorks": [
                '".myshopify.com"',
                '"powered by shopify"',
                'inurl:"shopify" intitle:"store"',
            ],
            "engine": "google",
        },
    },
    "niches": {
        "Coffee": {
            "dorks": [
                'intitle:"coffee" inurl:"shop" "powered by shopify"',
            ],
            "engine": "google",
        },
    },
    "documents": {
        "PDF": {
            "dorks": [
                'filetype:pdf intitle:"financial report"',
            ],
            "engine": "google",
        },
    },
    "categories": {
        "payment_gateways": {"name": "Payment Gateways", "icon": "💳"},
        "platforms": {"name": "Platforms", "icon": "🛠"},
        "niches": {"name": "Product Niches", "icon": "📦"},
        "documents": {"name": "Documents", "icon": "📄"},
    },
    "tech_to_category": {
        "Stripe": "payment_gateways",
        "PayPal": "payment_gateways",
        "Shopify": "platforms",
        "Coffee": "niches",
    },
}


def load_dorks() -> Dict[str, Any]:
    """Load and merge default dorks with optional user dorks.json (deep merge)."""
    db = copy.deepcopy(DEFAULT_DORK_DB)
    if DORKS_JSON_PATH.exists():
        try:
            user_db = json.loads(DORKS_JSON_PATH.read_text(encoding="utf-8"))
            # simple deep merge for categories and techs
            for key in ("categories", "tech_to_category"):
                if key in user_db:
                    db.setdefault(key, {}).update(user_db[key])
            for cat, techs in user_db.get("payment_gateways", {}).items():
                db.setdefault("payment_gateways", {})[cat] = techs
            for cat, techs in user_db.get("platforms", {}).items():
                db.setdefault("platforms", {})[cat] = techs
            for cat, techs in user_db.get("niches", {}).items():
                db.setdefault("niches", {})[cat] = techs
            for cat, techs in user_db.get("documents", {}).items():
                db.setdefault("documents", {})[cat] = techs
        except Exception as exc:  # pylint: disable=broad-except
            print(f"Warning: could not load custom dorks from {DORKS_JSON_PATH}: {exc}")
    validate_dork_database(db)
    return db


def validate_dork_database(db: Dict[str, Any]) -> None:
    """Validate the structure of the dork database (used at import and in tests)."""
    required = ("categories", "tech_to_category")
    for key in required:
        if key not in db or not isinstance(db[key], dict):
            raise ValueError(f"Invalid dork database: missing or invalid '{key}'")
    for tech, cat in db["tech_to_category"].items():
        if cat not in db.get("categories", {}):
            raise ValueError(f"tech_to_category maps {tech} to unknown category {cat}")
    for patterns in db.get("payment_gateways", {}).values():
        if not isinstance(patterns.get("dorks", []), list):
            raise ValueError("Dork patterns must be a list")


# Ensure config directory exists on import
CONFIG_DIR.mkdir(parents=True, exist_ok=True)

__all__ = [
    "DORKS_JSON_PATH",
    "DEFAULT_DORK_DB",
    "DB_PATH",
    "SEARCH_ENGINES",
    "OLLAMA_CONFIG",
    "ALERT_CONFIG",
    "BIG_BRAND_KEYWORDS",
    "get_noise_domains",
    "get_search_engines",
    "get_engine_timeout",
    "is_api_auth_enabled",
    "get_api_key",
    "load_dorks",
    "validate_dork_database",
    "settings",
]
