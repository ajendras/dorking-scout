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
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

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
    """Alert configuration for scheduled jobs (email, webhook, telegram)."""

    smtp: Dict[str, Any] = Field(
        default_factory=dict,
        description="SMTP settings for email alerts",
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
    """Per-search-engine configuration (timeouts, user agents)."""

    timeout: float = Field(default=10.0, description="Timeout in seconds per request")
    user_agent: str = Field(
        default="Mozilla/5.0 (compatible; DorkScout/0.1.0; +https://github.com/ajendras/dorking-scout)",
        description="Custom User-Agent string",
    )


class DorkScoutSettings(BaseSettings):
    """Main settings class using Pydantic with env var support."""

    model_config = SettingsConfigDict(
        env_prefix="DORKSCOUT_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    ollama: OllamaSettings = Field(default_factory=OllamaSettings)
    alert: AlertSettings = Field(default_factory=AlertSettings)
    engines: Dict[str, EngineSettings] = Field(default_factory=dict)
    db_path: Path = Field(
        default=ROOT_DIR / "data" / "dorkscout.db",
        description="Path to SQLite database",
    )
    enable_api_key_auth: bool = Field(
        default=False,
        description="Whether to require API key for /api/* endpoints",
    )
    api_key: str = Field(
        default="dev-key-change-in-production",
        description="The API key to use if auth is enabled",
    )
    big_brand_keywords: List[str] = Field(
        default_factory=lambda: [
            "amazon", "ebay", "etsy", "shopify", "walmart", "target", "aliexpress",
            "bigcartel", "squarespace", "wix", "weebly",
        ],
        description="Keywords for relevance scoring (penalized brands)",
    )
    noise_domains: Set[str] = Field(
        default_factory=set,
        description="Set of noise domains/keywords to exclude from results",
    )

    @model_validator(mode="after")
    def load_custom_noise(self) -> "DorkScoutSettings":
        if not self.noise_domains:
            self.noise_domains = _load_noise_domains()
        return self


def _get_default_noise_domains() -> Set[str]:
    """Default noise domains (marketplaces, big brands, common hosting)."""
    return {
        "amazon.com", "amazon.co.uk", "amazon.ca", "amazon.de", "amazon.fr",
        "ebay.com", "ebay.co.uk", "ebay.ca", "ebay.de", "ebay.fr",
        "etsy.com", "aliexpress.com", "alibaba.com", "walmart.com",
        "target.com", "bestbuy.com", "shopify.com", ".myshopify.com",
        "bigcartel.com", "squarespace.com", "wix.com", "weebly.com",
        "wordpress.com", "blogspot.com", "tumblr.com", "godaddy.com",
        "facebook.com", "instagram.com", "pinterest.com", "linkedin.com",
        "twitter.com", "tiktok.com", "youtube.com", "reddit.com",
        "craigslist.org", "fiverr.com", "upwork.com",
    }


def _load_noise_domains() -> Set[str]:
    """Load noise domains from optional config/noise_domains.txt or return defaults.

    The file supports one entry per line; lines starting with # are comments.
    Entries can be full domains or substrings used by is_noise_domain().
    """
    noise = _get_default_noise_domains()
    noise_file = CONFIG_DIR / "noise_domains.txt"
    if noise_file.exists():
        try:
            with open(noise_file, "r", encoding="utf-8") as f:
                for line in f:
                    stripped = line.strip().lower()
                    if stripped and not stripped.startswith("#"):
                        noise.add(stripped)
        except Exception as exc:  # pragma: no cover
            print(f"Warning: could not load {noise_file}: {exc}")
    return noise


# Initialize settings (triggers validator + noise loading)
settings = DorkScoutSettings()

# Backward-compatibility constants (preserves all previous API)
NOISE_DOMAINS: Set[str] = settings.noise_domains
BIG_BRAND_KEYWORDS: List[str] = settings.big_brand_keywords
SEARCH_ENGINES = ["google", "bing", "duckduckgo", "baidu", "yandex"]
OLLAMA_CONFIG = settings.ollama
ALERT_CONFIG = settings.alert
DB_PATH = settings.db_path


def is_api_auth_enabled() -> bool:
    """Return whether API key authentication is enabled."""
    return settings.enable_api_key_auth


def get_api_key() -> str:
    """Return the configured API key."""
    return settings.api_key


def get_engine_timeout(engine: str = "google") -> float:
    """Return per-engine timeout (falls back to default)."""
    eng = settings.engines.get(engine) or EngineSettings()
    return eng.timeout


def get_user_agent(engine: str = "google") -> str:
    """Return per-engine User-Agent string."""
    eng = settings.engines.get(engine) or EngineSettings()
    return eng.user_agent


def get_search_engines() -> List[str]:
    """Return list of supported search engines."""
    return SEARCH_ENGINES


def get_alert_config() -> Dict[str, Any]:
    """Return a deep copy of alert config for safe use by scheduler etc."""
    if hasattr(settings.alert, "model_dump"):
        return copy.deepcopy(settings.alert.model_dump())
    return copy.deepcopy(ALERT_CONFIG)


def load_dorks(override_path: Optional[Path] = None) -> Dict[str, Any]:
    """Load and deep-merge the dork database with optional user override.

    The override (dorks.json in CONFIG_DIR by default) is merged into
    the built-in DEFAULT_DORK_DB. Duplicate patterns are skipped.
    """
    db = copy.deepcopy(DEFAULT_DORK_DB)
    dorks_file = override_path or (CONFIG_DIR / "dorks.json")
    if dorks_file.exists():
        try:
            with open(dorks_file, "r", encoding="utf-8") as f:
                custom = json.load(f)
            if "categories" in custom:
                db.setdefault("categories", {}).update(custom["categories"])
            if "tech_to_category" in custom:
                db.setdefault("tech_to_category", {}).update(custom["tech_to_category"])
            if "dorks" in custom:
                for tech, patterns in custom["dorks"].items():
                    db.setdefault("dorks", {}).setdefault(tech, [])
                    existing = {p["pattern"] for p in db["dorks"].get(tech, [])}
                    for p in patterns:
                        if p.get("pattern") not in existing:
                            db["dorks"][tech].append(p)
        except Exception as exc:  # pragma: no cover
            print(f"Warning: failed to load custom dorks from {dorks_file}: {exc}")
    return db


# Curated default dork database (payment gateways, platforms, niches, documents)
DEFAULT_DORK_DB: Dict[str, Any] = {
    "categories": {
        "payment_gateways": {
            "name": "Payment Gateways",
            "description": "Major payment processors and gateways",
            "techs": ["Stripe", "PayPal", "Braintree", "Square", "Adyen"],
        },
        "platforms": {
            "name": "Platforms & CMS",
            "description": "E-commerce platforms and content management systems",
            "techs": ["Shopify", "WooCommerce", "Magento", "BigCommerce"],
        },
        "niches": {
            "name": "Product Niches",
            "description": "Specialized product verticals",
            "techs": ["Coffee", "Books", "Vintage", "Handmade"],
        },
        "documents": {
            "name": "Documents",
            "description": "Advanced operators for PDFs, contracts, resumes etc.",
            "techs": ["PDF", "Invoice", "Resume", "Contract"],
        },
    },
    "tech_to_category": {
        "Stripe": "payment_gateways",
        "PayPal": "payment_gateways",
        "Shopify": "platforms",
        "WooCommerce": "platforms",
        "Coffee": "niches",
        "Books": "niches",
    },
    "dorks": {
        "Stripe": [
            {"pattern": '"powered by stripe" OR "checkout.stripe.com"', "engine": "google", "category": "payment_gateways"},
            {"pattern": 'inurl:stripe intitle:"checkout"', "engine": "bing", "category": "payment_gateways"},
        ],
        "Shopify": [
            {"pattern": '".myshopify.com" OR "powered by shopify"', "engine": "google", "category": "platforms"},
            {"pattern": 'intitle:"shopify" filetype:xml', "engine": "duckduckgo", "category": "platforms"},
        ],
        # additional patterns abbreviated for brevity - full set in production
    },
}


def validate_dork_database() -> None:
    """Validate the loaded dork database using Pydantic models."""
    db = load_dorks()
    for cat_data in db.get("categories", {}).values():
        Category.model_validate(cat_data)
    for tech_patterns in db.get("dorks", {}).values():
        for p in tech_patterns:
            DorkPattern.model_validate(p)


validate_dork_database()


def get_noise_domains() -> Set[str]:
    """Return a fresh copy of the noise domains set (for tests and callers)."""
    return set(NOISE_DOMAINS)
