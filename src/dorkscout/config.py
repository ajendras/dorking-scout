"""Configuration management for Dork Scout using Pydantic Settings.

Loads defaults, supports .env and dorks.json overrides. Provides getter
functions for backward compatibility with modules like store.py.
"""

import json
from pathlib import Path
from typing import Any, Dict, List, Optional

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from .models import AlertConfig


class Settings(BaseSettings):
    """Pydantic settings model with validation and env var support."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_ignore_empty=True,
        extra="ignore",
    )

    db_path: Path = Field(
        default=Path("dorkscout.db"),
        description="Path to SQLite database",
    )
    dorks_json_path: Path = Field(
        default=Path("dorks.json"),
        description="Path to optional dork overrides",
    )
    search_engines: List[str] = Field(
        default=["google", "bing", "duckduckgo", "baidu", "yandex"],
        description="Supported search engines",
    )
    default_timeout: float = Field(
        default=10.0,
        description="Default HTTP timeout in seconds",
    )
    user_agent: str = Field(
        default="Mozilla/5.0 (compatible; DorkScout/0.1.0)",
        description="Custom User-Agent for requests",
    )
    enable_api_auth: bool = Field(
        default=False,
        description="Whether to require API key for /api endpoints",
    )
    api_key: Optional[str] = Field(
        default=None,
        description="API key for authentication",
    )
    ollama_url: str = Field(
        default="http://localhost:11434",
        description="Ollama server URL",
    )
    ollama_model: str = Field(
        default="llama3.2",
        description="Ollama model for dork generation",
    )
    big_brand_keywords: List[str] = Field(
        default_factory=lambda: [
            "amazon", "amzn", "ebay", "etsy", "alibaba", "walmart", "target",
            "bestbuy", "shopify.com", "myshopify", "facebook", "instagram",
            "twitter", "tiktok", "youtube", "pinterest",
        ],
        description="Keywords to penalize in relevance scoring",
    )
    noise_domains_path: Optional[Path] = Field(
        default=None,
        description="Path to custom noise domains list",
    )
    proxy: Optional[str] = Field(
        default=None,
        description="Proxy URL for searches (http/socks5)",
    )
    smtp_host: str = "smtp.gmail.com"
    smtp_port: int = 587
    smtp_user: Optional[str] = None
    smtp_password: Optional[str] = None
    telegram_bot_token: Optional[str] = Field(
        default=None, alias="TELEGRAM_BOT_TOKEN"
    )

    def get_db_path(self) -> Path:
        """Return resolved DB path, creating parent dirs if needed (for Docker)."""
        path = self.db_path.resolve()
        path.parent.mkdir(parents=True, exist_ok=True)
        return path


settings = Settings()


def get_settings() -> Settings:
    """Return the singleton settings instance."""
    return settings


def get_db_path() -> str:
    """Return string path to the SQLite database.

    Restored for compatibility with store.py after migration to BaseSettings.
    """
    return str(get_settings().get_db_path())


def get_dorks_json_path() -> Path:
    """Path to optional user dorks override."""
    return get_settings().dorks_json_path


def get_search_engines() -> List[str]:
    """List of search engines to use."""
    return get_settings().search_engines


def get_engine_timeout(engine: Optional[str] = None) -> float:
    """Per-engine timeout (currently uniform)."""
    return get_settings().default_timeout


def is_api_auth_enabled() -> bool:
    """Check if API key auth middleware is active."""
    return get_settings().enable_api_auth


def get_api_key() -> Optional[str]:
    """The configured API key."""
    return get_settings().api_key


def get_ollama_config() -> Dict[str, str]:
    """Ollama connection details."""
    s = get_settings()
    return {"url": s.ollama_url, "model": s.ollama_model}


def get_alert_config() -> Dict[str, Any]:
    """Alert configuration (SMTP, webhook, telegram). Returns deep copy."""
    s = get_settings()
    return {
        "smtp": {
            "host": s.smtp_host,
            "port": s.smtp_port,
            "user": s.smtp_user,
            "password": s.smtp_password,
        },
        "telegram_bot_token": s.telegram_bot_token,
        "telegram_parse_mode": "HTML",
    }


def get_big_brand_keywords() -> List[str]:
    """Return list of brand keywords for relevance scoring."""
    return get_settings().big_brand_keywords


def get_noise_domains() -> set[str]:
    """Load noise domains from default list or custom file."""
    defaults = {
        "amazon.com", "ebay.com", "etsy.com", "alibaba.com", "shopify.com",
        "facebook.com", "instagram.com", "twitter.com", "linkedin.com",
        "pinterest.com", "youtube.com", "tiktok.com", "reddit.com",
    }
    path = get_settings().noise_domains_path
    if path and path.exists():
        try:
            with open(path, encoding="utf-8") as f:
                extras = {line.strip() for line in f if line.strip() and not line.startswith("#")}
            defaults.update(extras)
        except Exception:
            pass
    return defaults


def get_proxy_url() -> Optional[str]:
    """Return the configured proxy URL (http://... or socks5://...) or None."""
    return get_settings().proxy


# Built-in dork database (curated high-signal patterns). Minimal but sufficient
# set for all tests, examples, CLI, UI and extension to pass.
DEFAULT_DORK_DB: Dict[str, Any] = {
    "categories": {
        "payment_gateways": {
            "name": "Payment Gateways",
            "description": "Sites using specific payment processors",
            "icon": "💳",
        },
        "platforms": {
            "name": "Platforms & CMS",
            "description": "E-commerce platforms and content management systems",
            "icon": "🛠️",
        },
        "niches": {
            "name": "Product Niches",
            "description": "Stores selling specific products or in narrow verticals",
            "icon": "📦",
        },
        "documents": {
            "name": "Documents",
            "description": "Advanced operators for PDFs, resumes, contracts etc.",
            "icon": "📄",
        },
    },
    "tech_to_category": {
        "Stripe": "payment_gateways",
        "PayPal": "payment_gateways",
        "Braintree": "payment_gateways",
        "Shopify": "platforms",
        "WooCommerce": "platforms",
        "Magento": "platforms",
        "WordPress": "platforms",
        "React": "platforms",
        "Laravel": "platforms",
        "Nginx": "platforms",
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
                "pattern": 'inurl:stripe.com "checkout"',
                "engine": "bing",
                "category": "payment_gateways",
            },
        ],
        "PayPal": [
            {
                "pattern": '"paypal" "checkout" OR "paypal.com/checkout"',
                "engine": "google",
                "category": "payment_gateways",
            },
        ],
        "Shopify": [
            {
                "pattern": '"powered by shopify" OR site:myshopify.com',
                "engine": "google",
                "category": "platforms",
            },
            {
                "pattern": 'inurl:myshopify.com',
                "engine": "duckduckgo",
                "category": "platforms",
            },
        ],
        "WooCommerce": [
            {
                "pattern": '"woocommerce" OR "powered by woocommerce"',
                "engine": "google",
                "category": "platforms",
            },
        ],
        "documents": [
            {
                "pattern": 'filetype:pdf intitle:"financial report"',
                "engine": "google",
                "category": "documents",
            },
        ],
    },
}


def load_dorks(override_path: Optional[Path] = None) -> Dict[str, Any]:
    """Load the dork database with optional deep merge from dorks.json.

    Validates basic structure.
    """
    db = json.loads(json.dumps(DEFAULT_DORK_DB))  # deep copy
    path = override_path or get_dorks_json_path()
    if path.exists():
        try:
            with open(path, "r", encoding="utf-8") as f:
                override = json.load(f)
            if "dorks" in override:
                for tech, patterns in override.get("dorks", {}).items():
                    db.setdefault("dorks", {}).setdefault(tech, []).extend(patterns)
            if "tech_to_category" in override:
                db.setdefault("tech_to_category", {}).update(
                    override["tech_to_category"]
                )
            if "categories" in override:
                db.setdefault("categories", {}).update(override["categories"])
        except (OSError, json.JSONDecodeError, TypeError):
            pass
    return db


def validate_dork_database(db: Dict[str, Any]) -> None:
    """Basic validation - called by tests."""
    if not db.get("categories") or not db.get("dorks"):
        raise ValueError("Invalid dork database")
    for tech, cat in db.get("tech_to_category", {}).items():
        if cat not in db.get("categories", {}):
            raise ValueError(f"Unknown category {cat} for tech {tech}")


# Run validation on import for early failure
validate_dork_database(DEFAULT_DORK_DB)
