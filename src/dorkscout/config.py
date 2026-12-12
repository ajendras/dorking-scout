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
from typing import Any, Dict, List, Set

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
        },
        "platforms": {
            "id": "platforms",
            "name": "Platforms",
            "icon": "🛠",
            "description": "CMS and e-commerce platforms",
        },
        "niches": {
            "id": "niches",
            "name": "Product Niches",
            "icon": "📦",
            "description": "Specific product verticals",
        },
        "documents": {
            "id": "documents",
            "name": "Documents",
            "icon": "📄",
            "description": "Advanced operators for PDFs and contracts",
        },
    },
    "tech_to_category": {
        "Stripe": "payment_gateways",
        "PayPal": "payment_gateways",
        "Shopify": "platforms",
        "WooCommerce": "platforms",
        "BigCommerce": "platforms",
        "Magento": "platforms",
        "PrestaShop": "platforms",
        "Books": "niches",
        "Shoes": "niches",
        "Reports": "documents",
        "GiftCards": "niches",
    },
    "dorks": {
        "Stripe": [
            {
                "pattern": '"powered by stripe" OR "checkout.stripe.com"',
                "engine": "google",
                "category": "payment_gateways",
            },
            {
                "pattern": 'inurl:stripe "checkout"',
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
        ],
        "WooCommerce": [
            {
                "pattern": 'inurl:"woocommerce" OR "powered by woocommerce"',
                "engine": "google",
                "category": "platforms",
            },
        ],
        "BigCommerce": [
            {
                "pattern": '"powered by bigcommerce" OR ".bigcommerce.com"',
                "engine": "google",
                "category": "platforms",
            },
            {
                "pattern": 'inurl:bigcommerce checkout',
                "engine": "bing",
                "category": "platforms",
            },
        ],
        "Magento": [
            {
                "pattern": '"powered by magento" OR "mage-*"',
                "engine": "google",
                "category": "platforms",
            },
        ],
        "PrestaShop": [
            {
                "pattern": '"prestashop" OR "powered by prestashop"',
                "engine": "google",
                "category": "platforms",
            },
        ],
        "Books": [
            {
                "pattern": '"books" ("powered by shopify" OR "myshopify.com" OR woocommerce)',
                "engine": "google",
                "category": "niches",
            },
        ],
        "Shoes": [
            {
                "pattern": '"shoes" ("powered by shopify" OR "myshopify.com")',
                "engine": "google",
                "category": "niches",
            },
        ],
        "Reports": [
            {
                "pattern": 'filetype:pdf intitle:"annual report" OR "financial report"',
                "engine": "google",
                "category": "documents",
            },
            {
                "pattern": 'intitle:"board report" filetype:pdf',
                "engine": "bing",
                "category": "documents",
            },
            {
                "pattern": 'inurl:reports filetype:pdf',
                "engine": "google",
                "category": "documents",
            },
        ],
        "GiftCards": [
            {
                "pattern": '"gift card" ("powered by stripe" OR shopify)',
                "engine": "google",
                "category": "niches",
            },
        ],
    },
}


def load_dorks() -> Dict[str, Any]:
    """Load dork database with deep merge from optional dorks.json."""
    db = copy.deepcopy(DEFAULT_DORK_DB)
    if DORKS_JSON_PATH.exists():
        try:
            with open(DORKS_JSON_PATH, encoding="utf-8") as f:
                override = json.load(f)
                _deep_merge(db, override)
        except Exception:
            pass
    return db


def _deep_merge(target: Dict, source: Dict) -> None:
    """Recursively merge source into target."""
    for key, value in source.items():
        if key in target and isinstance(target[key], dict) and isinstance(value, dict):
            _deep_merge(target[key], value)
        else:
            target[key] = value


def get_dorks(category: str = None, tech: str = None) -> List[Any]:
    """Return DorkPattern instances for a category or tech (uses Pydantic)."""
    from .models import DorkPattern

    db = load_dorks()
    patterns = []
    dork_list = db.get("dorks", {})
    if tech and tech in dork_list:
        for item in dork_list[tech]:
            patterns.append(DorkPattern.model_validate(item))
    elif category:
        for tech_list in dork_list.values():
            for item in tech_list:
                if item.get("category") == category:
                    patterns.append(DorkPattern.model_validate(item))
    return patterns


def list_all_techs() -> List[str]:
    """Return all known technologies."""
    db = load_dorks()
    return sorted(db.get("dorks", {}).keys())


def get_tech_to_category() -> Dict[str, str]:
    """Return mapping of tech to its primary category."""
    db = load_dorks()
    return db.get("tech_to_category", {})


def validate_dork_database() -> bool:
    """Simple validation of the loaded dork database."""
    db = load_dorks()
    if not db.get("categories") or not db.get("dorks"):
        return False
    return True


SEARCH_ENGINES = ["google", "bing", "duckduckgo", "baidu", "yandex"]

OLLAMA_CONFIG = {
    "url": os.getenv("OLLAMA_URL", "http://localhost:11434"),
    "model": os.getenv("OLLAMA_MODEL", "llama3.2"),
}

ALERT_CONFIG = {
    "smtp": {
        "host": os.getenv("SMTP_HOST", "smtp.gmail.com"),
        "port": int(os.getenv("SMTP_PORT", "587")),
        "user": os.getenv("SMTP_USER", ""),
        "password": os.getenv("SMTP_PASSWORD", ""),
    },
    "webhook": {"timeout": 10},
    "telegram": {
        "bot_token": os.getenv("TELEGRAM_BOT_TOKEN", ""),
        "parse_mode": os.getenv("TELEGRAM_PARSE_MODE", "HTML"),
    },
}

BIG_BRAND_KEYWORDS: Set[str] = {
    "amazon",
    "etsy",
    "ebay",
    "alibaba",
    "shopify",
    "walmart",
    "target",
    "bestbuy",
}

NOISE_DOMAINS: Set[str] = {
    "amazon.com",
    "ebay.com",
    "etsy.com",
    "alibaba.com",
    "walmart.com",
    "target.com",
    "bestbuy.com",
    "example.com",
    "test.com",
    "domain.com",
    "localhost",
}


def get_search_engines() -> List[str]:
    """Return list of enabled search engines."""
    return SEARCH_ENGINES


def get_noise_domains() -> Set[str]:
    """Load custom noise blocklist from file (merged with built-in NOISE_DOMAINS)."""
    built_in = NOISE_DOMAINS.copy()
    if NOISE_BLOCKLIST_PATH.exists():
        try:
            with open(NOISE_BLOCKLIST_PATH, encoding="utf-8") as f:
                custom = {
                    line.strip().lower()
                    for line in f
                    if line.strip() and not line.startswith("#")
                }
                built_in |= custom
        except Exception:
            pass
    return built_in


__all__ = [
    "load_dorks",
    "get_dorks",
    "list_all_techs",
    "get_tech_to_category",
    "validate_dork_database",
    "SEARCH_ENGINES",
    "OLLAMA_CONFIG",
    "ALERT_CONFIG",
    "DB_PATH",
    "BIG_BRAND_KEYWORDS",
    "get_search_engines",
    "get_noise_domains",
    "METADATA_TTL_DAYS",
    "NOISE_DOMAINS",
]
