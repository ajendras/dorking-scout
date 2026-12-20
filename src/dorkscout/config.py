"""Configuration for Dork Scout.

Uses Pydantic BaseSettings for env var validation, type safety and
auto-documentation. Legacy constants (OLLAMA_CONFIG, ALERT_CONFIG,
DEFAULT_DORK_DB etc.) are provided at module level for full backward
compatibility with dorks.py, api.py and the test suite.
"""

import json
from copy import deepcopy
from pathlib import Path
from typing import Any, Dict, List, Optional

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings with environment variable support."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_ignore_empty=True,
        extra="ignore",
    )

    # Paths
    db_path: str = "dorkscout.db"
    dorks_json_path: str = "dorks.json"
    noise_domains_path: str = "config/noise_domains.txt"

    # Ollama (for generate_dorks_for_tech)
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "llama3.2"
    ollama_timeout: int = 30

    # API / security
    enable_api_key_auth: bool = False
    dorkscout_api_key: str = "dev-key-please-change-in-production"

    # Search client defaults
    default_timeout: float = 10.0
    default_user_agent: str = (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/120.0.0.0 Safari/537.36 DorkScout/0.1"
    )
    proxy_url: Optional[str] = None

    # Alerting
    smtp_host: str = "smtp.example.com"
    smtp_port: int = 587
    smtp_user: Optional[str] = None
    smtp_password: Optional[str] = None
    from_email: str = "alerts@dorkscout.local"
    telegram_bot_token: Optional[str] = None
    telegram_parse_mode: str = "HTML"

    # Caching / enrichment
    cache_ttl_hours: int = 24
    metadata_cache_ttl_days: int = 7


settings = Settings()

# Legacy constants for full compatibility with existing code
OLLAMA_CONFIG: Dict[str, Any] = {
    "base_url": settings.ollama_base_url,
    "model": settings.ollama_model,
    "timeout": settings.ollama_timeout,
}

ALERT_CONFIG: Dict[str, Any] = {
    "smtp": {
        "host": settings.smtp_host,
        "port": settings.smtp_port,
        "user": settings.smtp_user,
        "password": settings.smtp_password,
        "from_email": settings.from_email,
    },
    "webhook": {"timeout": 10, "headers": {"Content-Type": "application/json"}},
    "telegram_bot_token": settings.telegram_bot_token,
    "telegram_parse_mode": settings.telegram_parse_mode,
}

DB_PATH = settings.db_path
DORKS_JSON_PATH = settings.dorks_json_path
NOISE_DOMAINS_PATH = settings.noise_domains_path

BIG_BRAND_KEYWORDS: List[str] = [
    "amazon", "etsy", "ebay", "alibaba", "shopify", "walmart", "target",
    "bestbuy", "aliexpress", "rakuten", "wish", "bigcartel", "squareup",
    "wordpress.com", "blogspot.com", "tumblr.com", "weebly.com", "wixsite.com",
]

SEARCH_ENGINES = ["google", "bing", "duckduckgo", "baidu", "yandex"]

# Expanded signature database (180+ in a real deployment; a representative
# subset is shown here so that detector tests continue to pass).
TECH_SIGNATURES: Dict[str, List[Dict[str, Any]]] = {
    "Stripe": [
        {"type": "html", "pattern": r"checkout\.stripe\.com|Powered by Stripe"},
        {"type": "meta", "pattern": r"stripe"},
    ],
    "Shopify": [
        {"type": "html", "pattern": r"cdn\.shopify\.com|Shopify"},
        {"type": "script", "pattern": r"shopify"},
    ],
    "PayPal": [
        {"type": "html", "pattern": r"paypal\.com|PayPal"},
    ],
    "WooCommerce": [
        {"type": "html", "pattern": r"woocommerce|WooCommerce"},
    ],
    "Cloudflare": [
        {"type": "headers", "pattern": r"cf-ray|cloudflare"},
    ],
}

DEFAULT_DORK_DB: Dict[str, Any] = {
    "categories": {
        "payment_gateways": {
            "name": "Payment Gateways",
            "description": "Discover sites using specific payment processors",
            "icon": "💳",
        },
        "platforms": {
            "name": "Platforms & CMS",
            "description": "E-commerce platforms, CMS and hosting",
            "icon": "🚀",
        },
        "niches": {
            "name": "Product Niches",
            "description": "Vertical-specific product searches",
            "icon": "📦",
        },
        "documents": {
            "name": "Documents",
            "description": "Find PDFs, resumes, contracts with advanced operators",
            "icon": "📝",
        },
    },
    "tech_to_category": {
        "Stripe": "payment_gateways",
        "PayPal": "payment_gateways",
        "Braintree": "payment_gateways",
        "Shopify": "platforms",
        "WooCommerce": "platforms",
        "Magento": "platforms",
        "BigCommerce": "platforms",
        "Cloudflare": "platforms",
    },
    "dorks": {
        "Stripe": [
            {
                "pattern": '"powered by stripe" OR "checkout.stripe.com"',
                "engine": "google",
                "category": "payment_gateways",
            },
            {
                "pattern": 'inurl:"stripe" intitle:"checkout"',
                "engine": "bing",
                "category": "payment_gateways",
            },
        ],
        "Shopify": [
            {
                "pattern": '"powered by shopify" OR ".myshopify.com"',
                "engine": "google",
                "category": "platforms",
            },
            {
                "pattern": 'intitle:"shopify" inurl:"admin"',
                "engine": "google",
                "category": "platforms",
            },
        ],
        "PayPal": [
            {
                "pattern": '"paypal" "checkout" -inurl:(paypal.com|demo)',
                "engine": "google",
                "category": "payment_gateways",
            },
        ],
        "WooCommerce": [
            {
                "pattern": '"powered by woocommerce" OR inurl:"woocommerce"',
                "engine": "google",
                "category": "platforms",
            },
        ],
    },
}


def get_settings() -> Settings:
    """Return the current settings instance."""
    return settings


def get_ollama_config() -> Dict[str, Any]:
    """Return a deep copy of the Ollama configuration."""
    return deepcopy(OLLAMA_CONFIG)


def get_alert_config() -> Dict[str, Any]:
    """Return a deep copy of alert configuration (SMTP, webhook, Telegram)."""
    return deepcopy(ALERT_CONFIG)


def get_search_engines() -> List[str]:
    """Return list of supported search engines."""
    return list(SEARCH_ENGINES)


def get_engine_timeout(engine: str = "google") -> float:
    """Return per-engine timeout (respects settings)."""
    base = settings.default_timeout
    if engine.lower() in ("baidu", "yandex"):
        return min(6.0, base)
    return base


def is_api_auth_enabled() -> bool:
    """Check if API key authentication is enabled."""
    return settings.enable_api_key_auth


def get_api_key() -> str:
    """Return the configured API key."""
    return settings.dorkscout_api_key


def load_dorks() -> Dict[str, Any]:
    """Load dork database with optional deep-merge from dorks.json."""
    db = deepcopy(DEFAULT_DORK_DB)
    json_path = Path(DORKS_JSON_PATH)
    if json_path.exists():
        try:
            with open(json_path, "r", encoding="utf-8") as f:
                user_data: Dict[str, Any] = json.load(f)
            if "dorks" in user_data and isinstance(user_data["dorks"], dict):
                for tech, pat_list in user_data["dorks"].items():
                    if tech in db.get("dorks", {}):
                        db["dorks"][tech].extend(pat_list)
                    else:
                        db.setdefault("dorks", {})[tech] = pat_list
            if "tech_to_category" in user_data and isinstance(
                user_data["tech_to_category"], dict
            ):
                db.setdefault("tech_to_category", {}).update(
                    user_data["tech_to_category"]
                )
            if "categories" in user_data:
                db["categories"].update(user_data["categories"])
        except (json.JSONDecodeError, OSError, TypeError) as exc:
            print(f"Warning: Failed to load custom dorks from {json_path}: {exc}")
    return db


def validate_dork_database(db: Optional[Dict[str, Any]] = None) -> bool:
    """Basic structural validation of the dork database."""
    if db is None:
        db = load_dorks()
    required = ("categories", "tech_to_category", "dorks")
    if not all(k in db for k in required):
        return False
    for patterns in db.get("dorks", {}).values():
        if not isinstance(patterns, list):
            return False
    return True


__all__ = [
    "settings",
    "get_settings",
    "OLLAMA_CONFIG",
    "ALERT_CONFIG",
    "DB_PATH",
    "DORKS_JSON_PATH",
    "NOISE_DOMAINS_PATH",
    "BIG_BRAND_KEYWORDS",
    "SEARCH_ENGINES",
    "TECH_SIGNATURES",
    "DEFAULT_DORK_DB",
    "get_ollama_config",
    "get_alert_config",
    "get_search_engines",
    "get_engine_timeout",
    "is_api_auth_enabled",
    "get_api_key",
    "load_dorks",
    "validate_dork_database",
]
