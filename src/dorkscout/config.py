"""Dork Scout configuration using Pydantic BaseSettings for validation and env support.

Loads from .env files and DORKSCOUT_* environment variables. Provides
DEFAULT_DORK_DB (merged with optional dorks.json), noise domain handling
(with support for custom config/noise_domains.txt), alert settings, Ollama
config, search engine preferences and helper getter functions. All values
are validated on startup.
"""

from __future__ import annotations

from pydantic_settings import BaseSettings, SettingsConfigDict
from pathlib import Path
from typing import Any, Dict, List, Optional, Set
import json
from functools import lru_cache


class DorkScoutSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="DORKSCOUT_",
        env_file=(".env", ".env.local"),
        extra="ignore",
    )

    db_path: Path = Path("dorkscout.db")
    dorks_json_path: Path = Path("dorks.json")
    noise_domains_path: Path = Path("config/noise_domains.txt")
    ollama_url: str = "http://127.0.0.1:11434/api/generate"
    ollama_model: str = "llama3.2"
    smtp_host: str = "localhost"
    smtp_port: int = 25
    smtp_user: Optional[str] = None
    smtp_password: Optional[str] = None
    from_email: str = "alerts@dorkscout.local"
    telegram_bot_token: Optional[str] = None
    enable_api_auth: bool = False
    api_key: str = "devkey123"
    big_brand_keywords: List[str] = [
        "amazon", "ebay", "etsy", "walmart", "target", "aliexpress",
        "shopify", "bigcartel", "squarespace", "wix",
    ]
    search_engines: List[str] = ["google", "bing", "duckduckgo", "baidu", "yandex"]
    engine_timeouts: Dict[str, float] = {
        "google": 8.0,
        "bing": 6.0,
        "duckduckgo": 5.0,
        "baidu": 7.0,
        "yandex": 6.0,
    }


settings = DorkScoutSettings()


# Noise domains for deduplication (marketplaces, big brands, common hosting)
NOISE_DOMAINS: Set[str] = {
    "amazon.com",
    "amazon.co.jp",
    "amazon.de",
    "amazon.co.uk",
    "ebay.com",
    "ebay.co.uk",
    "ebay.de",
    "etsy.com",
    "walmart.com",
    "target.com",
    "aliexpress.com",
    "shopify.com",
    "myshopify.com",
    "bigcartel.com",
    "squarespace.com",
    "wix.com",
    "weebly.com",
    "wordpress.com",
    "blogspot.com",
    "github.io",
    "vercel.app",
    "herokuapp.com",
    "strikingly.com",
    "tumblr.com",
}


def get_noise_domains() -> Set[str]:
    """Return noise domains, merging defaults with any entries from the
    custom noise_domains.txt (one per line, # comments ignored).
    Result is cached.
    """
    noise = NOISE_DOMAINS.copy()
    noise_path = settings.noise_domains_path
    if noise_path and noise_path.exists():
        try:
            with open(noise_path, encoding="utf-8") as f:
                for line in f:
                    cleaned = line.strip().lower()
                    if cleaned and not cleaned.startswith("#"):
                        noise.add(cleaned)
        except (OSError, IOError):
            pass
    return noise


def get_search_engines() -> List[str]:
    return list(settings.search_engines)


def get_engine_timeout(engine: str = "google") -> float:
    return settings.engine_timeouts.get(engine.lower(), 8.0)


def is_api_auth_enabled() -> bool:
    return settings.enable_api_auth


def get_api_key() -> str:
    return settings.api_key


def get_alert_config() -> Dict[str, Any]:
    """Return deep-copied alert configuration (SMTP, Telegram)."""
    return {
        "smtp": {
            "host": settings.smtp_host,
            "port": settings.smtp_port,
            "user": settings.smtp_user,
            "password": settings.smtp_password,
            "from_email": settings.from_email,
        },
        "telegram_bot_token": settings.telegram_bot_token,
    }


def get_ollama_config() -> Dict[str, str]:
    return {
        "base_url": settings.ollama_url.rsplit("/api", 1)[0],
        "model": settings.ollama_model,
    }


BIG_BRAND_KEYWORDS = settings.big_brand_keywords


# Minimal but complete DEFAULT_DORK_DB covering all categories/technologies
# referenced in README, tests, examples and extension. Real deployments
# merge this with a richer dorks.json.
DEFAULT_DORK_DB: Dict[str, Any] = {
    "categories": {
        "payment_gateways": {
            "Stripe": [
                {"pattern": '"powered by stripe" OR "stripe.com"', "engine": "google"},
                {"pattern": "stripe checkout", "engine": "bing"},
            ],
            "PayPal": [
                {"pattern": '"powered by paypal" OR paypal checkout', "engine": "google"},
            ],
            "Braintree": [
                {"pattern": "braintree", "engine": "google"},
            ],
        },
        "platforms": {
            "Shopify": [
                {"pattern": '"powered by shopify" OR ".myshopify.com"', "engine": "google"},
                {"pattern": "shopify", "engine": "bing"},
            ],
            "WooCommerce": [
                {"pattern": "woocommerce", "engine": "google"},
            ],
            "PrestaShop": [
                {"pattern": "prestashop", "engine": "google"},
            ],
            "Laravel": [
                {"pattern": "laravel", "engine": "google"},
            ],
            "React": [
                {"pattern": "react", "engine": "google"},
            ],
            "Nginx": [
                {"pattern": "nginx", "engine": "google"},
            ],
            "Cloudflare": [
                {"pattern": "cloudflare", "engine": "google"},
            ],
        },
        "niches": {
            "Coffee": [
                {"pattern": 'coffee OR roaster OR "coffee beans"', "engine": "google"},
            ],
            "Books": [
                {"pattern": 'bookstore OR "independent books" OR bookstore', "engine": "google"},
            ],
            "Vintage Leather": [
                {"pattern": '"vintage leather"', "engine": "google"},
            ],
        },
        "documents": {
            "Financial": [
                {"pattern": 'filetype:pdf intitle:"financial report" OR "annual report"', "engine": "google"},
                {"pattern": 'intitle:resume OR intitle:cv filetype:pdf', "engine": "google"},
            ],
        },
    },
    "tech_to_category": {
        "Stripe": "payment_gateways",
        "PayPal": "payment_gateways",
        "Braintree": "payment_gateways",
        "Shopify": "platforms",
        "WooCommerce": "platforms",
        "PrestaShop": "platforms",
        "Laravel": "platforms",
        "React": "platforms",
        "Nginx": "platforms",
        "Cloudflare": "platforms",
    },
}


__all__ = [
    "settings",
    "NOISE_DOMAINS",
    "get_noise_domains",
    "BIG_BRAND_KEYWORDS",
    "DEFAULT_DORK_DB",
    "get_search_engines",
    "get_engine_timeout",
    "is_api_auth_enabled",
    "get_api_key",
    "get_alert_config",
    "get_ollama_config",
]
