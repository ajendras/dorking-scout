"""Configuration module for Dork Scout.

Centralized settings using Pydantic BaseSettings for type validation,
environment variable support and .env file loading. Provides cached
accessors for dork database, noise domains, alert config, store and scheduler.
"""

import json
from copy import deepcopy
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

from pydantic_settings import BaseSettings, SettingsConfigDict


DEFAULT_DORK_DB: Dict[str, Dict[str, List[str]]] = {
    "payment_gateways": {
        "Stripe": [
            '"powered by stripe"',
            'inurl:stripe.com/checkout',
            '"stripe checkout" -amazon',
        ],
        "PayPal": [
            '"powered by paypal"',
            'inurl:paypal.com "checkout"',
        ],
        "Braintree": [
            '"braintree" "payment"',
        ],
    },
    "platforms": {
        "Shopify": [
            '"powered by shopify"',
            'inurl:.myshopify.com',
            '"shopify" "cart"',
        ],
        "WooCommerce": [
            '"woocommerce"',
            'inurl:woocommerce',
        ],
    },
    "niches": {
        "coffee": [
            'coffee (shop OR roaster OR "bean store")',
        ],
        "books": [
            '("bookstore" OR "book shop") -inurl:(amazon etsy ebay)',
        ],
    },
    "documents": {
        "reports": [
            'filetype:pdf intitle:("financial report" OR "annual report")',
        ],
    },
}

BIG_BRAND_KEYWORDS: Set[str] = {
    "amazon",
    "etsy",
    "ebay",
    "walmart",
    "target",
    "aliexpress",
    "alibaba",
    "shopify",
    "bigcommerce",
    "squarespace",
    "wix",
    "weebly",
    "wordpress",
    "blogspot",
    "tumblr",
}

SEARCH_ENGINES = ["google", "bing", "duckduckgo", "baidu", "yandex"]

ALERT_CONFIG_DEFAULT = {
    "smtp": {
        "host": "smtp.gmail.com",
        "port": 587,
        "use_tls": True,
    },
    "webhook": {
        "timeout": 10,
        "headers": {"Content-Type": "application/json"},
    },
    "telegram": {
        "parse_mode": "HTML",
    },
}


class AppSettings(BaseSettings):
    """Main settings class with Pydantic validation."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_prefix="",
        extra="ignore",
    )

    DB_PATH: Path = Path("dorkscout.db")
    DORKS_JSON_PATH: Path = Path("dorks.json")
    NOISE_DOMAINS_PATH: Path = Path("config/noise_domains.txt")
    RATE_LIMIT: str = "20/minute"
    OLLAMA_HOST: str = "http://localhost:11434"
    OLLAMA_MODEL: str = "llama3.2"
    USER_AGENT: str = "DorkScout-Bot/0.1.0"
    PROXY: Optional[str] = None
    ENABLE_API_KEY_AUTH: bool = False
    DORKSCOUT_API_KEY: Optional[str] = None
    SMTP_HOST: str = "smtp.gmail.com"
    SMTP_PORT: int = 587
    SMTP_USER: Optional[str] = None
    SMTP_PASSWORD: Optional[str] = None
    ALERT_FROM_EMAIL: Optional[str] = "alerts@dorkscout.local"
    TELEGRAM_BOT_TOKEN: Optional[str] = None


@lru_cache(maxsize=1)
def get_settings() -> AppSettings:
    """Cached settings object."""
    return AppSettings()


@lru_cache(maxsize=1)
def get_noise_domains() -> Set[str]:
    """Return a set of noise domains to be filtered from results.

    Loads from NOISE_DOMAINS_PATH if the file exists (supports comments with #).
    Falls back to a default list built from BIG_BRAND_KEYWORDS and common marketplaces.
    The function is cached for performance.
    """
    settings = get_settings()
    noise_domains: Set[str] = set()

    path = settings.NOISE_DOMAINS_PATH
    if path.exists():
        try:
            with open(path, "r", encoding="utf-8") as f:
                for raw_line in f:
                    line = raw_line.strip()
                    if line and not line.startswith("#"):
                        noise_domains.add(line.lower())
        except (OSError, UnicodeDecodeError):
            pass

    if not noise_domains:
        for keyword in BIG_BRAND_KEYWORDS:
            noise_domains.add(f"{keyword}.com")
            if keyword not in ("amazon", "ebay"):
                noise_domains.add(f"www.{keyword}.com")
        noise_domains.update(
            {
                "amazon.co.uk",
                "ebay.co.uk",
                "paypal.com",
                "stripe.com",
                "braintree.com",
                "myshopify.com",
                "squareup.com",
            }
        )

    return noise_domains


def get_alert_config() -> Dict[str, Any]:
    """Return a deep copy of alert configuration to avoid accidental mutation."""
    settings = get_settings()
    config = deepcopy(ALERT_CONFIG_DEFAULT)
    config["smtp"]["user"] = settings.SMTP_USER
    config["smtp"]["password"] = settings.SMTP_PASSWORD
    config["smtp"]["from_email"] = settings.ALERT_FROM_EMAIL
    config["telegram"]["bot_token"] = settings.TELEGRAM_BOT_TOKEN
    return config


@lru_cache(maxsize=1)
def get_dork_database() -> Dict[str, Any]:
    """Load default dork database and deep merge with user dorks.json if present."""
    db = deepcopy(DEFAULT_DORK_DB)
    settings = get_settings()
    user_path = settings.DORKS_JSON_PATH
    if user_path.exists():
        try:
            with open(user_path, encoding="utf-8") as f:
                user_dorks = json.load(f)
            for category, tech_dict in user_dorks.items():
                if category not in db:
                    db[category] = {}
                for tech, patterns in tech_dict.items():
                    if tech not in db[category]:
                        db[category][tech] = []
                    existing = {p for p in db[category][tech]}
                    for pattern in patterns:
                        if pattern not in existing:
                            db[category][tech].append(pattern)
        except (json.JSONDecodeError, OSError):
            pass
    return db


def get_store():
    """Dependency provider for DiscoveryStore."""
    from .store import DiscoveryStore
    settings = get_settings()
    return DiscoveryStore(db_path=settings.DB_PATH)


def get_scheduler():
    """Dependency provider for AlertScheduler."""
    from .scheduler import AlertScheduler
    store = get_store()
    return AlertScheduler(store=store)
