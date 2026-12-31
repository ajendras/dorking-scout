import json
import os
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

# Built-in curated dork database (community extensions via dorks.json are deep-merged).
# This constant is restored for tests, dorks.py and documentation consistency.
DEFAULT_DORK_DB: Dict[str, Dict[str, List[Dict[str, str]]]] = {
    "payment_gateways": {
        "Stripe": [
            {"pattern": '"powered by stripe" OR "checkout.stripe.com"', "engine": "google"},
            {"pattern": 'inurl:"stripe" checkout', "engine": "google"},
        ],
        "PayPal": [
            {"pattern": '"powered by paypal" OR "paypal.com/checkout"', "engine": "google"},
        ],
        "Braintree": [
            {"pattern": 'braintree OR "braintree gateway"', "engine": "google"},
        ],
    },
    "platforms": {
        "Shopify": [
            {"pattern": '".myshopify.com" OR "powered by shopify"', "engine": "google"},
        ],
        "WooCommerce": [
            {"pattern": '"powered by woocommerce" OR inurl:/wc-', "engine": "google"},
        ],
    },
    "niches": {
        "coffee": [
            {"pattern": 'coffee (shop OR store) (intitle:"powered by" OR inurl:shop)', "engine": "google"},
        ],
        "books": [
            {"pattern": 'books (ebook OR bookstore) filetype:pdf', "engine": "google"},
        ],
    },
    "documents": {
        "financial": [
            {"pattern": 'filetype:pdf (financial OR "balance sheet" OR invoice)', "engine": "google"},
            {"pattern": 'intitle:"confidential" filetype:pdf', "engine": "google"},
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

BIG_BRAND_KEYWORDS: List[str] = [
    "amazon", "etsy", "ebay", "walmart", "target", "alibaba",
    "shopify.com", "myshopify.com", "bigcartel",
]

NOISE_DOMAINS_DEFAULT: Set[str] = {
    "amazon.com", "amazon.co.uk", "etsy.com", "ebay.com", "walmart.com",
    "shopify.com", "myshopify.com", "github.com", "wordpress.com",
    "bigcartel.com",
}


class Settings(BaseSettings):
    """Pydantic v2 settings with environment variable support and validation."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_prefix="DORKSCOUT_",
        extra="ignore",
        env_ignore_empty=True,
    )

    db_path: str = Field(default="dorkscout.db", alias="DB_PATH")
    dorks_json_path: Optional[str] = Field(default="dorks.json", alias="DORKS_JSON_PATH")
    noise_domains_path: Optional[str] = Field(
        default="config/noise_domains.txt", alias="NOISE_DOMAINS_PATH"
    )
    rate_limit: str = Field(default="20/minute", alias="RATE_LIMIT")
    search_engines: List[str] = Field(
        default=["google", "bing", "duckduckgo", "baidu", "yandex"],
        alias="SEARCH_ENGINES",
    )
    ollama_base_url: str = Field(
        default="http://localhost:11434", alias="OLLAMA_BASE_URL"
    )
    ollama_model: str = Field(default="llama3.2", alias="OLLAMA_MODEL")
    alert_smtp: Dict[str, Any] = Field(
        default_factory=lambda: {
            "host": "smtp.gmail.com",
            "port": 587,
            "user": "",
            "password": "",
            "from_email": "alerts@dorkscout.local",
        }
    )
    enable_api_key_auth: bool = Field(default=False, alias="ENABLE_API_KEY_AUTH")
    api_key: Optional[str] = Field(default=None, alias="DORKSCOUT_API_KEY")


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached singleton settings instance (Pydantic validated)."""
    return Settings()


def get_noise_domains() -> Set[str]:
    """Return noise domains from defaults + optional user-provided file."""
    noise = NOISE_DOMAINS_DEFAULT.copy()
    settings = get_settings()
    path_str = settings.noise_domains_path
    if path_str:
        path = Path(path_str)
        if path.exists():
            try:
                with open(path, encoding="utf-8") as f:
                    for line in f:
                        line = line.strip()
                        if line and not line.startswith("#"):
                            noise.add(line.lower())
            except Exception:
                pass  # graceful fallback to defaults
    return noise


def get_alert_config() -> Dict[str, Any]:
    """Return a deep-copied alert configuration for scheduler/API use."""
    settings = get_settings()
    return {
        "smtp": dict(settings.alert_smtp),  # copy
        "webhook": {"timeout": 10, "headers": {}},
        "telegram": {
            "bot_token": os.getenv("TELEGRAM_BOT_TOKEN", ""),
            "parse_mode": "HTML",
        },
    }


@lru_cache(maxsize=1)
def get_store() -> "DiscoveryStore":
    """Return cached DiscoveryStore singleton."""
    from .store import DiscoveryStore

    settings = get_settings()
    return DiscoveryStore(db_path=settings.db_path)


@lru_cache(maxsize=1)
def get_scheduler() -> "AlertScheduler":
    """Return cached AlertScheduler singleton (loads persisted jobs)."""
    from .scheduler import AlertScheduler

    store = get_store()
    scheduler = AlertScheduler(store=store)
    for job in store.get_scheduled_jobs():
        if job.is_active:
            scheduler.add_job(job)
    return scheduler


__all__ = [
    "DEFAULT_DORK_DB",
    "TECH_TO_CATEGORY",
    "BIG_BRAND_KEYWORDS",
    "get_settings",
    "get_noise_domains",
    "get_alert_config",
    "get_store",
    "get_scheduler",
    "Settings",
]
