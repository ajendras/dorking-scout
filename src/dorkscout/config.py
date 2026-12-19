"""Configuration for Dork Scout using Pydantic BaseSettings.

Supports environment variables (DORKSCOUT_* prefix), .env files, validation,
and legacy top-level constants for backward compatibility with dorks.py,
tests, and the rest of the codebase.
"""

import json
from copy import deepcopy
from pathlib import Path
from typing import Any, Dict, List, Optional

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Main settings model. All values can be overridden via env vars or .env."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_prefix="DORKSCOUT_",
        extra="ignore",
        validate_default=True,
    )

    db_path: Path = Path("dorkscout.db")
    dorks_json_path: Path = Path("dorks.json")
    noise_domains_path: Path = Path("config/noise_domains.txt")
    ollama_url: str = "http://localhost:11434/api/generate"
    ollama_model: str = "llama3.2"
    enable_api_key_auth: bool = False
    api_key: str = "change-me-in-production"
    search_engines: List[str] = ["google", "bing", "duckduckgo", "baidu", "yandex"]
    default_timeout: int = 10
    big_brand_keywords: List[str] = [
        "amazon",
        "etsy",
        "ebay",
        "walmart",
        "target",
        "alibaba",
        "shopify.com",
        "bigcartel",
        "squareup",
        "paypal.com",
        "stripe.com",
    ]
    alert: Dict[str, Any] = {
        "smtp": {
            "host": "smtp.gmail.com",
            "port": 587,
            "user": "",
            "password": "",
            "from_email": "alerts@dorkscout.local",
        },
        "webhook": {},
    }
    telegram_bot_token: str = ""


settings = Settings()

# Legacy constants exported for compatibility with dorks.py, tests, API, scheduler, etc.
DORKS_JSON_PATH: str = str(settings.dorks_json_path)
DB_PATH: str = str(settings.db_path)
BIG_BRAND_KEYWORDS: List[str] = settings.big_brand_keywords
OLLAMA_CONFIG: Dict[str, str] = {
    "url": settings.ollama_url,
    "model": settings.ollama_model,
}
ALERT_CONFIG: Dict[str, Any] = settings.alert
DEFAULT_DORK_DB: Dict[str, Any] = {
    "categories": {
        "payment_gateways": {
            "name": "Payment Gateways",
            "techs": {
                "Stripe": {
                    "dorks": [
                        {"pattern": '"powered by stripe" OR "checkout.stripe"', "engine": "google"},
                        {"pattern": 'intitle:"stripe" "payment"', "engine": "bing"},
                    ]
                },
                "PayPal": {
                    "dorks": [
                        {"pattern": '"paypal" "checkout" -site:paypal.com', "engine": "google"},
                    ]
                },
                "Braintree": {
                    "dorks": [
                        {"pattern": '"braintree" OR "braintreepayments"', "engine": "google"},
                    ]
                },
            },
        },
        "platforms": {
            "name": "Platforms",
            "techs": {
                "Shopify": {
                    "dorks": [
                        {"pattern": '".myshopify.com" OR "powered by shopify"', "engine": "google"},
                    ]
                },
                "WordPress": {
                    "dorks": [
                        {"pattern": '"/wp-content/" OR "wordpress"', "engine": "google"},
                    ]
                },
            },
        },
        "niches": {
            "name": "Product Niches",
            "techs": {
                "Coffee": {
                    "dorks": [
                        {"pattern": 'coffee shop -site:starbucks.com', "engine": "google"},
                    ]
                },
            },
        },
        "documents": {
            "name": "Documents",
            "techs": {
                "Reports": {
                    "dorks": [
                        {"pattern": 'filetype:pdf intitle:"report" OR intitle:"financial"', "engine": "google"},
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
        "WordPress": "platforms",
        "Coffee": "niches",
        "Reports": "documents",
    },
}


def get_alert_config() -> Dict[str, Any]:
    """Return a deep copy of alert settings (SMTP, webhook, Telegram)."""
    return deepcopy(ALERT_CONFIG)


def get_search_engines() -> List[str]:
    """Return list of supported search engines (configurable via env)."""
    return list(settings.search_engines)


def get_engine_timeout(engine: Optional[str] = None) -> int:
    """Return timeout for an engine (or global default)."""
    return settings.default_timeout


def is_api_auth_enabled() -> bool:
    """Check if API key auth middleware is active."""
    return settings.enable_api_key_auth


def get_api_key() -> str:
    """Return the configured API key (used by verify_api_key)."""
    return settings.api_key


def get_dorks_json_path() -> str:
    """Return path to optional user override dorks.json."""
    return DORKS_JSON_PATH


def load_dork_database() -> Dict[str, Any]:
    """Load built-in DEFAULT_DORK_DB and deep-merge any custom dorks.json."""
    db = deepcopy(DEFAULT_DORK_DB)
    json_path = Path(DORKS_JSON_PATH)
    if json_path.exists():
        try:
            with open(json_path, "r", encoding="utf-8") as f:
                user_db: Dict[str, Any] = json.load(f)
            for cat_name, cat_data in user_db.get("categories", {}).items():
                if cat_name in db["categories"]:
                    for t_name, t_data in cat_data.get("techs", {}).items():
                        if t_name in db["categories"][cat_name]["techs"]:
                            db["categories"][cat_name]["techs"][t_name]["dorks"].extend(
                                t_data.get("dorks", [])
                            )
                        else:
                            db["categories"][cat_name]["techs"][t_name] = t_data
                else:
                    db["categories"][cat_name] = cat_data
            db.setdefault("tech_to_category", {}).update(
                user_db.get("tech_to_category", {})
            )
        except Exception as exc:  # pylint: disable=broad-except
            print(f"Warning: failed to load custom dorks from {json_path}: {exc}")
    return db


def validate_dork_database(db: Dict[str, Any]) -> None:
    """Basic structural validation (used by load_dorks and tests)."""
    if "categories" not in db or "tech_to_category" not in db:
        raise ValueError("Invalid dork database: missing top-level keys")
    for cat_name, cat_data in db["categories"].items():
        if "techs" not in cat_data:
            raise ValueError(f"Category {cat_name} missing 'techs'")
        for tech_name, tech_data in cat_data["techs"].items():
            if "dorks" not in tech_data or not isinstance(tech_data["dorks"], list):
                raise ValueError(f"Tech {tech_name} missing dorks list")
    for tech, cat in db["tech_to_category"].items():
        if cat not in db["categories"]:
            raise ValueError(f"tech_to_category maps {tech} to unknown category {cat}")


__all__ = [
    "settings",
    "DORKS_JSON_PATH",
    "DEFAULT_DORK_DB",
    "ALERT_CONFIG",
    "OLLAMA_CONFIG",
    "BIG_BRAND_KEYWORDS",
    "get_alert_config",
    "get_search_engines",
    "get_engine_timeout",
    "is_api_auth_enabled",
    "get_api_key",
    "get_dorks_json_path",
    "load_dork_database",
    "validate_dork_database",
]
