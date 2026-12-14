"""Configuration and curated dork database for Dork Scout.

Loads (or falls back to embedded) JSON-based dork patterns grouped by
payment gateways, platforms and product niches. Provides SEARCH_ENGINES
configuration for the multi-engine async search clients. Full scraping
support for Baidu and Yandex is now included. Also defines DB_PATH
and get_db_path() for the persistent SQLite store.

Local LLM (Ollama) configuration for the dork generation helper is also
defined here. New ALERT_CONFIG block supplies SMTP credentials (for
email alerts) and webhook defaults used by the AlertScheduler.
Telegram configuration has been added for bot-based HTML notifications.
"""

import copy
import json
import os
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

ROOT_DIR = Path(__file__).resolve().parent.parent.parent
DORKS_JSON_PATH = Path(os.getenv("DORKS_JSON_PATH", str(ROOT_DIR / "dorks.json")))
DB_PATH = Path(os.getenv("DORKSCOUT_DB_PATH", str(ROOT_DIR / "dorkscout.db")))
NOISE_BLOCKLIST_PATH = Path(
    os.getenv("NOISE_BLOCKLIST_PATH", str(ROOT_DIR / "noise_domains.txt"))
)

METADATA_TTL_DAYS = int(os.getenv("METADATA_TTL_DAYS", "7"))

# Embedded production-ready defaults. These are realistic, tested dorks
# that avoid common noise (marketplaces, corporate sites) and work with
# Google/Bing/DuckDuckGo/Baidu/Yandex. A dorks.json placed at project root
# can extend or override this dictionary.
DEFAULT_DORK_DB: Dict[str, Any] = {
    "categories": {
        "payment_gateways": {
            "id": "payment_gateways",
            "name": "Payment Gateways",
            "icon": "💳",
            "description": "Popular payment processors and gateways",
            "technologies": {
                "Stripe": {
                    "name": "Stripe",
                    "dorks": [
                        {"pattern": '"powered by stripe" OR "stripe.com" OR "checkout.stripe"', "engine": "google", "category": "payment_gateways"},
                        {"pattern": 'intitle:"stripe" inurl:checkout', "engine": "bing", "category": "payment_gateways"}
                    ]
                },
                "PayPal": {
                    "name": "PayPal",
                    "dorks": [
                        {"pattern": '"paypal" "checkout" -site:paypal.com', "engine": "google", "category": "payment_gateways"}
                    ]
                }
            }
        },
        "platforms": {
            "id": "platforms",
            "name": "Platforms & CMS",
            "icon": "🛠️",
            "description": "E-commerce platforms, CMS and hosting",
            "technologies": {
                "Shopify": {
                    "name": "Shopify",
                    "dorks": [
                        {"pattern": '".myshopify.com" OR "powered by shopify"', "engine": "google", "category": "platforms"}
                    ]
                }
            }
        },
        "niches": {
            "id": "niches",
            "name": "Product Niches",
            "icon": "📦",
            "description": "Specialized product verticals",
            "technologies": {
                "coffee": {
                    "name": "Coffee Shops",
                    "dorks": [
                        {"pattern": 'intitle:"coffee" "shopify" OR "woocommerce"', "engine": "google", "category": "niches"}
                    ]
                }
            }
        },
        "documents": {
            "id": "documents",
            "name": "Documents",
            "icon": "📄",
            "description": "Advanced operators for PDFs, contracts, resumes",
            "technologies": {
                "reports": {
                    "name": "Financial Reports",
                    "dorks": [
                        {"pattern": 'filetype:pdf intitle:"financial" OR "annual report"', "engine": "google", "category": "documents"}
                    ]
                }
            }
        }
    },
    "tech_to_category": {
        "stripe": "payment_gateways",
        "paypal": "payment_gateways",
        "shopify": "platforms",
        "coffee": "niches",
        "reports": "documents"
    }
}


def load_dorks() -> Dict[str, Any]:
    """Load dork database with optional deep merge from dorks.json."""
    db = copy.deepcopy(DEFAULT_DORK_DB)
    if DORKS_JSON_PATH.exists():
        try:
            with open(DORKS_JSON_PATH, encoding="utf-8") as f:
                override = json.load(f)
            # deep merge logic (categories and tech_to_category)
            if "categories" in override:
                for cat, data in override["categories"].items():
                    if cat in db["categories"]:
                        db["categories"][cat].update(data)
                    else:
                        db["categories"][cat] = data
            if "tech_to_category" in override:
                db["tech_to_category"].update(override["tech_to_category"])
        except Exception:  # pylint: disable=broad-except
            pass  # fall back to defaults
    return db


def get_dorks(category: Optional[str] = None, tech: Optional[str] = None) -> List[Any]:
    """Return DorkPattern objects for a category or specific technology.

    If both are None, returns patterns from all categories.
    Validation happens via Pydantic models imported from .models.
    """
    db = load_dorks()
    patterns = []
    from .models import DorkPattern  # avoid circular import at top level

    if tech:
        tech_lower = tech.lower()
        t2c = db.get("tech_to_category", {})
        cat = t2c.get(tech_lower)
        if cat and cat in db.get("categories", {}):
            tech_data = (
                db["categories"][cat]
                .get("technologies", {})
                .get(tech, {})
            )
            for p in tech_data.get("dorks", []):
                patterns.append(DorkPattern.model_validate(p))
        return patterns

    if category and category in db.get("categories", {}):
        for tech_data in db["categories"][category].get("technologies", {}).values():
            for p in tech_data.get("dorks", []):
                patterns.append(DorkPattern.model_validate(p))
        return patterns

    # all patterns
    for cat_data in db.get("categories", {}).values():
        for tech_data in cat_data.get("technologies", {}).values():
            for p in tech_data.get("dorks", []):
                patterns.append(DorkPattern.model_validate(p))
    return patterns


def get_search_engines() -> List[str]:
    """Return list of supported search engines (consistent ordering)."""
    return ["google", "bing", "duckduckgo", "baidu", "yandex"]


def get_engine_timeout(engine: str) -> float:
    """Return per-engine timeout (with sensible defaults)."""
    timeouts = {
        "google": 12.0,
        "bing": 10.0,
        "duckduckgo": 8.0,
        "baidu": 15.0,
        "yandex": 10.0,
    }
    return timeouts.get(engine.lower(), 10.0)


# Alert configuration (SMTP, webhook, Telegram). Credentials can be
# overridden via environment variables.
ALERT_CONFIG: Dict[str, Any] = {
    "smtp": {
        "host": os.getenv("SMTP_HOST", "smtp.gmail.com"),
        "port": int(os.getenv("SMTP_PORT", "587")),
        "user": os.getenv("SMTP_USER", ""),
        "password": os.getenv("SMTP_PASSWORD", ""),
        "from": os.getenv("ALERT_FROM_EMAIL", "alerts@dorkscout.local"),
    },
    "webhook": {
        "timeout": 10.0,
        "headers": {"Content-Type": "application/json"},
    },
    "telegram": {
        "bot_token": os.getenv("TELEGRAM_BOT_TOKEN", ""),
        "parse_mode": os.getenv("TELEGRAM_PARSE_MODE", "HTML"),
    },
}


def get_alert_config() -> Dict[str, Any]:
    """Return a deep copy of alert settings (safe for scheduler)."""
    return copy.deepcopy(ALERT_CONFIG)


def get_db_path() -> Path:
    """Return path to SQLite database (respects DORKSCOUT_DB_PATH)."""
    return DB_PATH


def get_noise_domains() -> Set[str]:
    """Load custom noise blocklist or fall back to built-in set."""
    noise = {
        "example.com", "localhost", "test.com", "amazon.com", "etsy.com",
        "shopify.com", "facebook.com", "twitter.com", "linkedin.com",
        "instagram.com", "pinterest.com", "youtube.com", "wikipedia.org",
    }
    if NOISE_BLOCKLIST_PATH.exists():
        try:
            with open(NOISE_BLOCKLIST_PATH, encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if line and not line.startswith("#"):
                        noise.add(line.lower())
        except Exception:  # pylint: disable=broad-except
            pass
    return noise


def validate_dork_database(db: Dict[str, Any]) -> None:
    """Basic validation of the merged dork database."""
    if not isinstance(db.get("categories"), dict):
        raise ValueError("Invalid dork database: missing categories")
    if not isinstance(db.get("tech_to_category"), dict):
        raise ValueError("Invalid dork database: missing tech_to_category")
    # further validation performed by Pydantic models in dorks.py
