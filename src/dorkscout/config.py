"""Configuration for Dork Scout using Pydantic BaseSettings.

Loads environment variables, provides DEFAULT_DORK_DB (merged with optional
dorks.json), proxy settings, alert config, and getter functions used
across the codebase.
"""

import json
from pathlib import Path
from typing import Any, Dict, List, Optional

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


DEFAULT_DORK_DB: Dict[str, Any] = {
    "categories": {
        "payment_gateways": {
            "name": "Payment Gateways",
            "techs": ["Stripe", "PayPal", "Braintree"],
            "description": "Sites using specific payment processors",
        },
        "platforms": {
            "name": "Platforms",
            "techs": ["Shopify", "WordPress", "React"],
            "description": "Common CMS and frontend platforms",
        },
        "niches": {
            "name": "Product Niches",
            "techs": ["Coffee", "Books", "Shoes"],
            "description": "Vertical-specific product stores",
        },
        "documents": {
            "name": "Documents",
            "techs": ["PDF", "Resume"],
            "description": "Advanced operators for document hunting",
        },
    },
    "tech_to_category": {
        "Stripe": "payment_gateways",
        "PayPal": "payment_gateways",
        "Braintree": "payment_gateways",
        "Shopify": "platforms",
        "WordPress": "platforms",
        "Coffee": "niches",
        "Books": "niches",
    },
    "dorks": {
        "Stripe": [
            {"pattern": '"powered by stripe" OR "checkout.stripe.com"', "engine": "google"},
            {"pattern": 'inurl:stripe "checkout"', "engine": "bing"},
        ],
        "Shopify": [
            {"pattern": '"powered by shopify" OR ".myshopify.com"', "engine": "google"},
            {"pattern": 'inurl:myshopify.com', "engine": "duckduckgo"},
        ],
        "PayPal": [
            {"pattern": '"paypal" "checkout"', "engine": "google"},
        ],
    },
}


class Settings(BaseSettings):
    """Pydantic settings with environment variable support."""

    model_config = SettingsConfigDict(
        env_prefix="DORKSCOUT_",
        env_file=(".env", ".env.local"),
        env_ignore_empty=True,
        extra="ignore",
    )

    db_path: Path = Field(
        default=Path("dorkscout.db"),
        alias="DB_PATH",
        description="Path to SQLite database",
    )
    dorks_json_path: Optional[Path] = Field(
        default=None,
        alias="DORKS_JSON_PATH",
        description="Optional JSON file with additional dorks (deep-merged)",
    )
    proxy_url: Optional[str] = Field(
        default=None,
        alias="PROXY_URL",
        description="Proxy URL (http://, https://, socks4://, socks5://). Applied to all SearchClient requests.",
    )
    search_engines: List[str] = Field(
        default=["google", "bing", "duckduckgo", "baidu", "yandex"],
        alias="SEARCH_ENGINES",
    )
    engine_timeout: float = Field(
        default=10.0,
        alias="ENGINE_TIMEOUT",
        ge=1.0,
        le=30.0,
    )
    user_agent: str = Field(
        default="Mozilla/5.0 (compatible; DorkScout/0.1; +https://github.com/ajendras/dorking-scout)",
        alias="USER_AGENT",
    )
    api_key: Optional[str] = Field(
        default=None,
        alias="API_KEY",
    )
    enable_api_auth: bool = Field(
        default=False,
        alias="ENABLE_API_AUTH",
    )
    ollama_host: str = Field(
        default="http://localhost:11434",
        alias="OLLAMA_HOST",
    )
    alert_config: Dict[str, Any] = Field(
        default_factory=lambda: {
            "smtp": {
                "host": "smtp.example.com",
                "port": 587,
                "user": "",
                "password": "",
                "from": "dorkscout@example.com",
            },
            "webhook": {"timeout": 5},
        },
        alias="ALERT_CONFIG",
    )
    big_brand_keywords: List[str] = Field(
        default=[
            "amazon", "amazon.com", "ebay", "ebay.com", "etsy", "etsy.com",
            "shopify.com", "wordpress.com", "wix.com", "bigcartel.com",
            "facebook.com", "twitter.com", "linkedin.com", "instagram.com",
        ],
        alias="BIG_BRAND_KEYWORDS",
    )
    noise_domains_path: Optional[Path] = Field(
        default=None,
        alias="NOISE_DOMAINS_PATH",
    )
    metadata_cache_ttl_days: int = Field(default=7, alias="METADATA_CACHE_TTL_DAYS")


settings = Settings()


def get_proxy_url() -> Optional[str]:
    """Return configured proxy URL (supports HTTP and SOCKS)."""
    return settings.proxy_url


def get_search_engines() -> List[str]:
    """Return list of enabled search engines."""
    return settings.search_engines


def get_engine_timeout(engine: Optional[str] = None) -> float:
    """Return timeout (per-engine config can be added later)."""
    return settings.engine_timeout


def get_user_agent(engine: Optional[str] = None) -> str:
    """Return User-Agent string (can be per-engine)."""
    return settings.user_agent


def is_api_auth_enabled() -> bool:
    """Whether API key authentication is required for /api endpoints."""
    return settings.enable_api_auth


def get_api_key() -> Optional[str]:
    """Return the configured API key."""
    return settings.api_key


def get_alert_config() -> Dict[str, Any]:
    """Return a deep copy of alert configuration (SMTP, webhook, Telegram)."""
    import copy
    return copy.deepcopy(settings.alert_config)


def get_db_path() -> Path:
    """Return path to SQLite database file."""
    return settings.db_path


def get_big_brand_keywords() -> List[str]:
    """Return list of brand keywords used for relevance scoring."""
    return settings.big_brand_keywords[:]


def load_noise_domains() -> set[str]:
    """Load custom noise domains from file or return built-in set."""
    noise = {
        "facebook.com", "twitter.com", "linkedin.com", "instagram.com",
        "youtube.com", "pinterest.com", "tiktok.com", "reddit.com",
    }
    path = settings.noise_domains_path or Path("config/noise_domains.txt")
    if path.exists():
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#"):
                    noise.add(line.lower())
    return noise


def load_dorks() -> Dict[str, Any]:
    """Load default dork database and deep-merge optional dorks.json."""
    db = json.loads(json.dumps(DEFAULT_DORK_DB))  # deep copy
    json_path = settings.dorks_json_path or Path("dorks.json")
    if json_path.exists():
        with open(json_path, encoding="utf-8") as f:
            override = json.load(f)
            for key, value in override.items():
                if key in db and isinstance(db[key], dict):
                    db[key].update(value)
                else:
                    db[key] = value
    return db


def validate_dork_database(db: Dict[str, Any]) -> None:
    """Basic validation (used by tests and on load)."""
    if "categories" not in db or "dorks" not in db:
        raise ValueError("Invalid dork database structure")
    for tech, patterns in db.get("dorks", {}).items():
        for p in patterns:
            if not p.get("pattern") or not p.get("engine"):
                raise ValueError(f"Invalid pattern for {tech}")


__all__ = [
    "DEFAULT_DORK_DB",
    "get_proxy_url",
    "get_search_engines",
    "get_engine_timeout",
    "get_user_agent",
    "is_api_auth_enabled",
    "get_api_key",
    "get_alert_config",
    "get_db_path",
    "get_big_brand_keywords",
    "load_noise_domains",
    "load_dorks",
    "validate_dork_database",
    "settings",
]
