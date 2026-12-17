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
    """Per-search-engine configuration (preserves previous timeout/UA logic)."""

    timeout: float = Field(default=8.0, gt=0.0)
    user_agent: str = Field(
        default=(
            "Mozilla/5.0 (compatible; DorkScoutBot/0.1; "
            "+https://github.com/ajendras/dorking-scout)"
        ),
    )


class AlertSettings(BaseModel):
    """Alert delivery settings (email, webhook, Telegram)."""

    smtp: Dict[str, Any] = Field(default_factory=dict)
    webhook: Dict[str, Any] = Field(default_factory=dict)
    telegram: Dict[str, Any] = Field(default_factory=dict)


class DorkScoutSettings(BaseSettings):
    """Main settings using Pydantic for validation and env var support."""

    model_config = SettingsConfigDict(
        env_prefix="DORKSCOUT_",
        env_file=(".env", ".env.local"),
        env_ignore_empty=True,
        extra="ignore",
    )

    db_path: Path = Field(
        default=ROOT_DIR / "data" / "dorkscout.db",
        description="Path to the SQLite database",
    )
    search_engines: List[str] = Field(
        default=["google", "bing", "duckduckgo", "baidu", "yandex"],
        description="List of search engines to use",
    )
    ollama: OllamaSettings = Field(default_factory=OllamaSettings)
    alert: AlertSettings = Field(default_factory=AlertSettings)
    big_brand_keywords: List[str] = Field(
        default=[
            "amazon",
            "amazon.com",
            "etsy",
            "ebay",
            "alibaba",
            "aliexpress",
            "walmart",
            "target",
            "bestbuy",
            "shopify",
            "bigcommerce",
            "squarespace",
            "wix",
            "wordpress.com",
            "blogspot",
            "tumblr",
            "facebook",
            "instagram",
            "pinterest",
            "marketplace",
            "paypal",
            "squareup",
        ],
        description=(
            "Keywords that identify big brands or marketplaces. "
            "Used by calculate_relevance_score() to penalize noisy results."
        ),
    )
    enable_api_key_auth: bool = Field(
        default=False,
        description="Whether to require an API key for /api/* endpoints",
    )
    api_key: str = Field(
        default="dev-key-12345",
        description="API key value (when auth is enabled)",
    )
    noise_domains_path: Optional[Path] = Field(
        default=None,
        description="Optional path to custom noise_domains.txt",
    )

    @model_validator(mode="after")
    def ensure_paths(self) -> "DorkScoutSettings":
        """Ensure DB parent directory exists."""
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        return self


# Cached singleton (lazy)
_settings: Optional[DorkScoutSettings] = None


def get_settings() -> DorkScoutSettings:
    """Return (and cache) the validated settings instance."""
    global _settings
    if _settings is None:
        _settings = DorkScoutSettings()
    return _settings


# ----------------------------------------------------------------------
# Backward-compatibility helpers (all previous names preserved)
# ----------------------------------------------------------------------


def get_big_brand_keywords() -> List[str]:
    """Return list of big brand / marketplace keywords used for relevance scoring.

    Restored after the Pydantic BaseSettings migration so that
    tests/test_search.py (and any detector.py calls) continue to work
    without modification. Returns a copy to avoid accidental mutation.
    """
    return copy.copy(get_settings().big_brand_keywords)


def get_search_engines() -> List[str]:
    """Return configured search engines (preserved API)."""
    return get_settings().search_engines


def get_engine_timeout(engine: str = "google") -> float:
    """Return timeout for a given engine (preserved API)."""
    return get_settings().ollama.timeout if engine == "ollama" else 8.0


def is_api_auth_enabled() -> bool:
    """Return whether API key auth is enabled (preserved API)."""
    return get_settings().enable_api_key_auth


def get_api_key() -> str:
    """Return the configured API key (preserved API)."""
    return get_settings().api_key


def get_alert_config() -> Dict[str, Any]:
    """Return deep copy of alert settings for scheduler/webhook use."""
    cfg = get_settings().alert
    return copy.deepcopy(cfg.model_dump() if hasattr(cfg, "model_dump") else dict(cfg))


def get_db_path() -> Path:
    """Return path to SQLite DB (preserved API)."""
    return get_settings().db_path


# Curated dork database (merged with optional dorks.json at runtime)
DEFAULT_DORK_DB: Dict[str, Any] = {
    "categories": {
        "payment_gateways": {
            "name": "Payment Gateways",
            "techs": {
                "Stripe": {
                    "dorks": [
                        {"pattern": '"powered by stripe"', "engine": "google"},
                        {"pattern": "checkout.stripe.com", "engine": "google"},
                        {"pattern": "stripe.com/checkout", "engine": "bing"},
                    ]
                },
                "PayPal": {
                    "dorks": [
                        {"pattern": '"powered by paypal"', "engine": "google"},
                        {"pattern": "paypal.com/checkout", "engine": "google"},
                    ]
                },
            },
        },
        "platforms": {
            "name": "Platforms",
            "techs": {
                "Shopify": {
                    "dorks": [
                        {"pattern": '"powered by shopify"', "engine": "google"},
                        {"pattern": ".myshopify.com", "engine": "google"},
                    ]
                },
            },
        },
        "niches": {
            "name": "Product Niches",
            "techs": {
                "Coffee": {
                    "dorks": [
                        {"pattern": 'coffee shop intitle:"powered by shopify"', "engine": "google"}
                    ]
                },
            },
        },
        "documents": {
            "name": "Documents",
            "techs": {
                "PDF": {
                    "dorks": [
                        {"pattern": 'filetype:pdf "financial report"', "engine": "google"}
                    ]
                },
            },
        },
    },
    "tech_to_category": {
        "Stripe": "payment_gateways",
        "PayPal": "payment_gateways",
        "Shopify": "platforms",
        "Coffee": "niches",
        "PDF": "documents",
    },
}


def load_dorks(override_path: Optional[Path] = None) -> Dict[str, Any]:
    """Load built-in dork DB and deep-merge any user-provided dorks.json.

    Validation is performed by models in dorks.py.
    """
    db = copy.deepcopy(DEFAULT_DORK_DB)
    path = override_path or (ROOT_DIR / "dorks.json")
    if path.exists():
        try:
            with open(path, encoding="utf-8") as f:
                override = json.load(f)
            if "categories" in override:
                for cat, data in override["categories"].items():
                    if cat in db["categories"]:
                        db["categories"][cat].setdefault("techs", {}).update(
                            data.get("techs", {})
                        )
                    else:
                        db["categories"][cat] = data
            if "tech_to_category" in override:
                db["tech_to_category"].update(override["tech_to_category"])
        except (OSError, json.JSONDecodeError, TypeError):
            pass  # fall back to defaults
    return db


def get_noise_domains() -> set[str]:
    """Return set of domains to filter out (custom list + built-in)."""
    noise = {"amazon.com", "etsy.com", "ebay.com", "shopify.com", "walmart.com"}
    path = get_settings().noise_domains_path
    if path and path.exists():
        try:
            with open(path, encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if line and not line.startswith("#"):
                        noise.add(line.lower())
        except OSError:
            pass
    return noise


__all__ = [
    "get_settings",
    "get_big_brand_keywords",
    "get_search_engines",
    "get_engine_timeout",
    "is_api_auth_enabled",
    "get_api_key",
    "get_alert_config",
    "get_db_path",
    "load_dorks",
    "DEFAULT_DORK_DB",
    "get_noise_domains",
]
