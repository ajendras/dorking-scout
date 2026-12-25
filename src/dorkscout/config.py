"""Configuration settings for Dork Scout using Pydantic.

This module defines settings, constants, and helper functions.
The Pydantic Settings class validates environment variables and provides
type-safe configuration. Helper functions maintain backward compatibility
with the rest of the codebase (including dorks.py and tests).
"""

import copy
import json
import os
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
            "target",
            "aliexpress",
            "shopify.com",
            "bigcommerce",
            "woocommerce",
            "squareup.com",
            "paypal.com",
            "marketplace",
            "amazonaws.com",
        ]
    )
    ALERT_CONFIG: Dict[str, Any] = Field(
        default_factory=lambda: {
            "smtp": {
                "enabled": False,
                "host": "smtp.gmail.com",
                "port": 587,
                "username": "",
                "password": "",
                "from_email": "",
                "use_tls": True,
            },
            "webhook": {
                "enabled": False,
                "url": "",
                "format": "slack",
            },
            "telegram": {
                "enabled": False,
                "bot_token": "",
                "parse_mode": "HTML",
            },
        }
    )
    ENABLE_API_KEY_AUTH: bool = False
    DORKSCOUT_API_KEY: Optional[str] = None
    PROXY_URL: Optional[str] = None
    DEFAULT_USER_AGENT: str = (
        "Mozilla/5.0 (compatible; DorkScout/0.1.0; "
        "+https://github.com/ajendras/dorking-scout)"
    )
    REQUEST_TIMEOUT: float = 12.0
    MAX_RESULTS_PER_ENGINE: int = 30
    METADATA_CACHE_TTL_DAYS: int = 7
    QUERY_CACHE_TTL_HOURS: int = 24


settings = Settings()


# Default dork database (curated; deep-merged with dorks.json if present).
# Kept minimal here but matches the shape expected by tests/dorks.py and
# the full catalog described in README.
DEFAULT_DORK_DB: Dict[str, Any] = {
    "payment_gateways": {
        "Stripe": [
            '"powered by stripe"',
            "inurl:checkout.stripe.com",
            "stripe.com/checkout",
        ],
        "PayPal": ['"powered by paypal"', "paypal.com"],
        "Braintree": ["braintree", "braintreepayments.com"],
    },
    "platforms": {
        "Shopify": ['"powered by shopify"', ".myshopify.com", "shopify"],
        "WordPress": ["wp-content", "wp-includes", "wordpress"],
        "WooCommerce": ["woocommerce", "wc-"],
    },
    "niches": {
        "coffee": ['coffee (shop OR store) -site:amazon.com'],
    },
    "documents": {
        "financial": ['filetype:pdf ("financial report" OR "balance sheet")'],
    },
    "tech_to_category": {
        "Stripe": "payment_gateways",
        "PayPal": "payment_gateways",
        "Braintree": "payment_gateways",
        "Shopify": "platforms",
        "WordPress": "platforms",
        "WooCommerce": "platforms",
    },
}


def get_big_brand_keywords() -> List[str]:
    """Return copy of big-brand list for relevance scoring (used by detector)."""
    return list(settings.BIG_BRAND_KEYWORDS)


def get_alert_config() -> Dict[str, Any]:
    """Return a deep copy of alert configuration (SMTP, webhook, Telegram).

    Respects TELEGRAM_BOT_TOKEN from environment. Used by scheduler,
    API routes and alert delivery.
    """
    config = copy.deepcopy(settings.ALERT_CONFIG)
    token = os.getenv("TELEGRAM_BOT_TOKEN") or settings.TELEGRAM_BOT_TOKEN
    if token:
        config.setdefault("telegram", {})["bot_token"] = token
        config["telegram"]["enabled"] = True
    return config


@lru_cache(maxsize=1)
def get_store() -> "DiscoveryStore":
    """Return (cached) DiscoveryStore singleton.

    Uses string forward reference and local import to avoid circular
    dependencies with store.py / scheduler.py.
    """
    from .store import DiscoveryStore

    store = DiscoveryStore(db_path=settings.DB_PATH)
    return store


@lru_cache(maxsize=1)
def get_scheduler() -> "AlertScheduler":
    """Return (cached) AlertScheduler singleton.

    The scheduler is started by the FastAPI lifespan / main.create_app().
    """
    from .scheduler import AlertScheduler

    scheduler = AlertScheduler(
        store=get_store(),
        alert_config=get_alert_config(),
    )
    return scheduler


# Backward-compatibility aliases used by older code and tests
SEARCH_ENGINES = settings.SEARCH_ENGINES
DB_PATH = settings.DB_PATH
OLLAMA_URL = settings.OLLAMA_URL
OLLAMA_MODEL = settings.OLLAMA_MODEL


def get_dorks_json_path() -> Path:
    """Return the path to the optional custom dorks.json.

    Checks for config/dorks.json (used by Docker volume) before falling
    back to settings. This was restored to fix the ImportError in
    dorks.py and test collection after the Pydantic migration.
    """
    config_path = Path("config/dorks.json")
    if config_path.exists():
        return config_path
    return settings.DORKS_JSON_PATH


def get_ollama_config() -> Dict[str, str]:
    """Return Ollama configuration (url and model).

    Restored for backward compatibility with dorks.py (and tests that
    exercise generate_dorks_for_tech) after the Pydantic Settings
    migration. Matches the shape expected by the LLM helper.
    """
    return {
        "url": settings.OLLAMA_URL,
        "model": settings.OLLAMA_MODEL,
    }


def get_search_engines() -> List[str]:
    """Return the configured search engines.

    Restored for backward compatibility with dorks.py (which imports
    it directly at line 15) after the Pydantic Settings migration.
    """
    return list(settings.SEARCH_ENGINES)


@lru_cache(maxsize=1)
def load_dorks() -> Dict[str, Any]:
    """Load, merge and validate the dork database.

    Loads DEFAULT_DORK_DB then performs a deep merge with any custom
    dorks.json (new techs/patterns are added, duplicates skipped).
    Result is cached process-wide (maxsize=1) for performance.
    Validation is run automatically. This restores the function that
    dorks.py and tests expect after the Pydantic migration.
    """
    db = copy.deepcopy(DEFAULT_DORK_DB)
    json_path = get_dorks_json_path()
    if json_path.exists():
        try:
            with open(json_path, encoding="utf-8") as f:
                custom: Dict[str, Any] = json.load(f)
            for category, techs in custom.items():
                if category == "tech_to_category":
                    db.setdefault("tech_to_category", {}).update(techs)
                    continue
                if not isinstance(techs, dict):
                    continue
                db.setdefault(category, {})
                for tech, patterns in techs.items():
                    if not isinstance(patterns, list):
                        continue
                    db[category].setdefault(tech, [])
                    existing = set(db[category][tech])
                    for pattern in patterns:
                        if pattern not in existing:
                            db[category][tech].append(pattern)
                            existing.add(pattern)
        except Exception as exc:  # noqa: BLE001
            print(f"Warning: Could not load custom dorks from {json_path}: {exc}")
    validate_dork_database(db)
    return db


def validate_dork_database(db: Dict[str, Any]) -> None:
    """Validate the loaded dork database for consistency.

    Ensures required keys, consistent tech-to-category mapping,
    non-empty pattern lists and valid string patterns.
    Raises ValueError on failure. Used by load_dorks() and tests.
    """
    if "tech_to_category" not in db or not isinstance(
        db["tech_to_category"], dict
    ):
        raise ValueError("Dork database must contain a 'tech_to_category' mapping")
    tech_to_category = db["tech_to_category"]
    for category, technologies in db.items():
        if category == "tech_to_category":
            continue
        if not isinstance(technologies, dict):
            raise ValueError(f"Category {category} must map to a dict of technologies")
        for tech, patterns in technologies.items():
            if not isinstance(patterns, list) or len(patterns) < 1:
                raise ValueError(f"{tech} in {category} must have at least one pattern")
            for p in patterns:
                if not isinstance(p, str) or not p.strip():
                    raise ValueError(f"Invalid pattern for {tech}: {p}")
    for tech, expected_cat in tech_to_category.items():
        if expected_cat not in db or tech not in db.get(expected_cat, {}):
            raise ValueError(
                f"tech_to_category maps '{tech}' to '{expected_cat}' but no patterns found"
            )
