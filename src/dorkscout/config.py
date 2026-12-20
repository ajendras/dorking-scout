"""Configuration for Dork Scout using Pydantic BaseSettings.

Provides type-safe settings with environment variable support (DORKSCOUT_ prefix),
validation, and a compatibility layer for existing code expecting module-level
constants and getter functions. This enables the auto-generated CONFIG.md and
keeps the public API stable.
"""

from copy import deepcopy
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Main application settings."""

    model_config = SettingsConfigDict(
        env_prefix="DORKSCOUT_",
        env_file=(".env", ".env.local"),
        extra="ignore",
    )

    db_path: Path = Path("dorkscout.db")
    dorks_json_path: Path = Path("dorks.json")
    noise_domains_path: Path = Path("noise_domains.txt")
    search_engines: List[str] = Field(
        default_factory=lambda: ["google", "bing", "duckduckgo", "baidu", "yandex"]
    )
    engine_timeout: int = 10
    user_agent: str = (
        "DorkScout/0.1.0 (+https://github.com/ajendras/dorking-scout)"
    )
    proxy: Optional[str] = None
    ollama_url: str = "http://localhost:11434"
    ollama_model: str = "llama3.2"
    enable_api_auth: bool = False
    api_key: Optional[str] = None
    big_brand_keywords: Set[str] = Field(
        default_factory=lambda: {
            "amazon",
            "etsy",
            "ebay",
            "walmart",
            "target",
            "aliexpress",
            "shopify",
            "bigcartel",
            "facebook",
            "instagram",
        }
    )
    alert_smtp_host: str = "smtp.gmail.com"
    alert_smtp_port: int = 587
    alert_smtp_user: Optional[str] = None
    alert_smtp_password: Optional[str] = None
    telegram_bot_token: Optional[str] = None


settings = Settings()

# Compatibility layer for existing imports and code (keeps public API stable)
DORKS_JSON_PATH: Path = settings.dorks_json_path
DB_PATH: Path = settings.db_path
SEARCH_ENGINES: List[str] = settings.search_engines
BIG_BRAND_KEYWORDS: Set[str] = settings.big_brand_keywords
ALERT_CONFIG: Dict[str, Any] = {
    "smtp": {
        "host": settings.alert_smtp_host,
        "port": settings.alert_smtp_port,
        "user": settings.alert_smtp_user,
        "password": settings.alert_smtp_password,
    },
    "telegram_bot_token": settings.telegram_bot_token,
}
NOISE_DOMAINS: Set[str] = {
    "amazon.com",
    "amazon.co.uk",
    "ebay.com",
    "etsy.com",
    "walmart.com",
    "target.com",
    "aliexpress.com",
    "shopify.com",
    ".myshopify.com",
    "bigcartel.com",
    "facebook.com",
    "instagram.com",
    "pinterest.com",
    "twitter.com",
    "t.co",
    "bit.ly",
}

DEFAULT_DORK_DB: Dict[str, Any] = {
    "categories": {
        "payment_gateways": {
            "name": "Payment Gateways",
            "description": "Popular payment processors and gateways",
            "techs": {
                "Stripe": {
                    "dorks": [
                        '"powered by stripe"',
                        'inurl:stripe',
                        '"checkout.stripe.com"',
                    ],
                    "engine": "google",
                },
                "PayPal": {
                    "dorks": ['"paypal" OR "powered by paypal"'],
                    "engine": "google",
                },
            },
        },
        "platforms": {
            "name": "Platforms & CMS",
            "description": "E-commerce platforms and content management systems",
            "techs": {
                "Shopify": {
                    "dorks": [
                        '"powered by shopify"',
                        'inurl:.myshopify.com',
                    ],
                    "engine": "google",
                },
                "WordPress": {
                    "dorks": ['"powered by wordpress"', 'inurl:wp-content'],
                    "engine": "google",
                },
            },
        },
        "niches": {
            "name": "Product Niches",
            "description": "Narrow vertical product and service niches",
            "techs": {
                "coffee": {
                    "dorks": ['"coffee" ("shop" OR "roaster" OR "cafe")'],
                    "engine": "google",
                },
                "books": {
                    "dorks": ['"book" ("store" OR "shop" OR "publisher") -amazon'],
                    "engine": "google",
                },
            },
        },
        "documents": {
            "name": "Document Hunting",
            "description": "Advanced operators for PDFs, contracts, resumes, etc.",
            "techs": {
                "pdf": {
                    "dorks": [
                        'filetype:pdf ("invoice" OR "contract" OR "resume" OR "financial")',
                        'intitle:"confidential" filetype:pdf',
                    ],
                    "engine": "google",
                },
            },
        },
    },
    "tech_to_category": {
        "Stripe": "payment_gateways",
        "PayPal": "payment_gateways",
        "Shopify": "platforms",
        "WordPress": "platforms",
        "coffee": "niches",
        "books": "niches",
        "pdf": "documents",
    },
}


def load_dorks(merge_custom: bool = True) -> Dict[str, Any]:
    """Load default dork DB and deep-merge optional dorks.json."""
    db = deepcopy(DEFAULT_DORK_DB)
    if merge_custom and DORKS_JSON_PATH.exists():
        try:
            with open(DORKS_JSON_PATH, encoding="utf-8") as f:
                custom = json.load(f)
            if "categories" in custom:
                for cat_name, cat_data in custom["categories"].items():
                    if cat_name in db["categories"]:
                        db["categories"][cat_name].setdefault("techs", {}).update(
                            cat_data.get("techs", {})
                        )
                    else:
                        db["categories"][cat_name] = cat_data
            if "tech_to_category" in custom:
                db["tech_to_category"].update(custom["tech_to_category"])
        except Exception as exc:  # pylint: disable=broad-except
            print(f"Warning: could not merge custom dorks.json: {exc}")
    return db


def get_noise_domains() -> Set[str]:
    """Return a copy of the noise domains (loaded from file or defaults)."""
    path = settings.noise_domains_path
    noise = NOISE_DOMAINS.copy()
    if path.exists():
        try:
            with open(path, encoding="utf-8") as f:
                for line in f:
                    cleaned = line.strip().lower()
                    if cleaned and not cleaned.startswith("#"):
                        noise.add(cleaned)
        except Exception:  # pylint: disable=broad-except
            pass
    return noise


def get_search_engines() -> List[str]:
    return list(settings.search_engines)


def get_engine_timeout(engine: Optional[str] = None) -> int:
    return settings.engine_timeout


def is_api_auth_enabled() -> bool:
    return settings.enable_api_auth


def get_api_key() -> Optional[str]:
    return settings.api_key


def get_alert_config() -> Dict[str, Any]:
    """Return deep copy of alert settings (SMTP, Telegram, etc.)."""
    return deepcopy(ALERT_CONFIG)


def get_ollama_config() -> Dict[str, str]:
    return {
        "url": settings.ollama_url,
        "model": settings.ollama_model,
    }


__all__ = [
    "settings",
    "DORKS_JSON_PATH",
    "NOISE_DOMAINS",
    "DEFAULT_DORK_DB",
    "DB_PATH",
    "SEARCH_ENGINES",
    "BIG_BRAND_KEYWORDS",
    "ALERT_CONFIG",
    "load_dorks",
    "get_noise_domains",
    "get_search_engines",
    "get_engine_timeout",
    "is_api_auth_enabled",
    "get_api_key",
    "get_alert_config",
    "get_ollama_config",
]
