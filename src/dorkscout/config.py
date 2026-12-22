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
    SEARCH_ENGINES: List[str] = Field(
        default_factory=lambda: ["google", "bing", "duckduckgo", "baidu", "yandex"]
    )
    BIG_BRAND_KEYWORDS: List[str] = Field(
        default_factory=lambda: [
            "amazon",
            "etsy",
            "shopify",
            "walmart",
            "ebay",
            "target",
            "alibaba",
            "bigcartel",
        ]
    )
    ENABLE_API_KEY_AUTH: bool = False
    DORKSCOUT_API_KEY: Optional[str] = None
    TELEGRAM_BOT_TOKEN: Optional[str] = None
    ALERT_CONFIG: Dict[str, Any] = Field(
        default_factory=lambda: {
            "smtp": {
                "host": "localhost",
                "port": 25,
                "user": "",
                "password": "",
                "from_email": "alerts@dorkscout.local",
            },
            "webhook": {"timeout": 10, "headers": {"Content-Type": "application/json"}},
            "telegram": {"parse_mode": "HTML"},
        }
    )


settings = Settings()


def get_dorks_json_path() -> str:
    """Return the path to dorks.json, respecting DORKS_JSON_PATH env var.

    Falls back to settings and checks common locations (root, config/).
    """
    env_path = os.getenv("DORKS_JSON_PATH")
    if env_path:
        return env_path

    path = settings.DORKS_JSON_PATH
    if isinstance(path, Path):
        path = str(path)

    candidates = [
        Path(path),
        Path("config") / "dorks.json",
        Path(__file__).parent.parent.parent / "dorks.json",
        Path("dorks.json"),
    ]
    for candidate in candidates:
        if candidate.exists():
            return str(candidate.resolve())
    return str(Path("dorks.json").resolve())


def get_db_path() -> Path:
    """Return path to the SQLite database."""
    return settings.DB_PATH


def get_noise_domains_path() -> str:
    """Return path to the noise domains blocklist."""
    p = settings.NOISE_DOMAINS_PATH
    return str(p) if isinstance(p, Path) else p


def get_alert_config() -> Dict[str, Any]:
    """Return a deep copy of alert configuration to prevent mutation."""
    return copy.deepcopy(settings.ALERT_CONFIG)


def get_ollama_config() -> Dict[str, str]:
    """Return Ollama configuration dict."""
    return {
        "url": settings.OLLAMA_URL,
        "model": settings.OLLAMA_MODEL,
    }


def get_search_engines() -> List[str]:
    """Return copy of supported search engines."""
    return settings.SEARCH_ENGINES[:]


def get_big_brand_keywords() -> List[str]:
    """Return copy of big-brand keywords used for relevance scoring."""
    return settings.BIG_BRAND_KEYWORDS[:]


# Built-in default dork database (merged with any custom dorks.json)
DEFAULT_DORK_DB: Dict[str, Any] = {
    "payment_gateways": {
        "Stripe": [
            {
                "pattern": '"powered by stripe" OR "stripe.com/checkout" OR "checkout.stripe"',
                "engine": "google",
            },
            {"pattern": "intitle:stripe inurl:pay", "engine": "bing"},
        ],
        "PayPal": [
            {
                "pattern": '"paypal" OR "www.paypal.com" OR "paypal.me"',
                "engine": "google",
            },
        ],
        "Braintree": [
            {"pattern": '"braintree" OR "braintreepayments.com"', "engine": "google"}
        ],
    },
    "platforms": {
        "Shopify": [
            {
                "pattern": '"powered by shopify" OR ".myshopify.com" OR "shopify.com"',
                "engine": "google",
            },
        ],
        "WooCommerce": [
            {
                "pattern": '"woocommerce" OR "wp-content/plugins/woocommerce"',
                "engine": "google",
            },
        ],
    },
    "niches": {
        "coffee": [
            {
                "pattern": '"coffee shop" OR "roasted beans" -amazon -etsy',
                "engine": "google",
            },
        ],
        "books": [
            {
                "pattern": '"independent bookstore" OR "rare books" -amazon',
                "engine": "google",
            },
        ],
    },
    "documents": {
        "reports": [
            {
                "pattern": 'filetype:pdf intitle:"financial report" OR intitle:"annual report"',
                "engine": "google",
            },
        ],
    },
}


TECH_TO_CATEGORY: Dict[str, str] = {
    "Stripe": "payment_gateways",
    "PayPal": "payment_gateways",
    "Braintree": "payment_gateways",
    "Shopify": "platforms",
    "WooCommerce": "platforms",
}


def validate_dork_database(db: Optional[Dict[str, Any]] = None) -> None:
    """Validate the structure of the dork database (used at import and in tests)."""
    if db is None:
        db = DEFAULT_DORK_DB
    for category, techs in db.items():
        if not isinstance(techs, dict):
            raise ValueError(f"Category {category} must be a dict of technologies")
        for tech, dorks in techs.items():
            if not isinstance(dorks, list):
                raise ValueError(f"Tech {tech} must have list of dorks")
            for dork in dorks:
                if (
                    not isinstance(dork, dict)
                    or "pattern" not in dork
                    or "engine" not in dork
                ):
                    raise ValueError(f"Invalid dork entry for {tech}: {dork}")
                if dork["engine"] not in get_search_engines():
                    raise ValueError(f"Unknown engine {dork['engine']} in dork for {tech}")


validate_dork_database()


@lru_cache(maxsize=1)
def load_dorks(custom_path: Optional[str] = None) -> Dict[str, Any]:
    """Load dorks from JSON file (if present) and deep-merge with defaults.

    This is exposed for dorks.py (and tests). The JSON is validated before merging.
    """
    dorks = copy.deepcopy(DEFAULT_DORK_DB)
    json_path = custom_path or get_dorks_json_path()
    if os.path.exists(json_path):
        try:
            with open(json_path, encoding="utf-8") as f:
                custom_dorks: Dict[str, Any] = json.load(f)
            validate_dork_database(custom_dorks)
            for category, data in custom_dorks.items():
                if category not in dorks:
                    dorks[category] = {}
                for tech, patterns in data.items():
                    if tech not in dorks[category]:
                        dorks[category][tech] = []
                    for pattern in patterns:
                        if pattern not in dorks[category][tech]:
                            dorks[category][tech].append(pattern)
        except (json.JSONDecodeError, IOError, TypeError, ValueError) as err:
            print(f"Warning: Failed to load {json_path}: {err}. Using defaults only.")
    return dorks


__all__ = [
    "settings",
    "get_dorks_json_path",
    "get_db_path",
    "get_noise_domains_path",
    "get_alert_config",
    "get_ollama_config",
    "get_search_engines",
    "get_big_brand_keywords",
    "DEFAULT_DORK_DB",
    "TECH_TO_CATEGORY",
    "validate_dork_database",
    "load_dorks",
]
