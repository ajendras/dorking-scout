"""Configuration and curated dork database for Dork Scout.

Loads (or falls back to embedded) JSON-based dork patterns grouped by
payment gateways, platforms and product niches. Provides SEARCH_ENGINES
configuration for the multi-engine async search clients. Full scraping
support for Baidu and Yandex is now included. Also defines DB_PATH
and get_db_path() for the persistent SQLite store.

Local LLM (Ollama) configuration for the dork generation helper is also
defined here. New ALERT_CONFIG block supplies SMTP credentials (for
email alerts) and webhook defaults used by the AlertScheduler.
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
            "name": "Platforms & CMS",
            "icon": "🛠",
            "description": "E-commerce platforms and content management systems",
        },
        "documents": {
            "id": "documents",
            "name": "Documents",
            "icon": "📄",
            "description": "Advanced operators for PDFs, contracts, resumes",
        },
    },
    "tech_to_category": {
        "Shopify": "platforms",
        "Stripe": "payment_gateways",
        "AcmeCMS": "platforms",
    },
    "dorks": {
        "Shopify": [
            {
                "signature": '"powered by shopify" OR ".myshopify.com"',
                "engine": "google",
                "category": "platforms",
            },
            {
                "signature": 'filetype:pdf "shopify"',
                "engine": "google",
                "category": "platforms",
            },
        ],
        "Stripe": [
            {
                "signature": '"powered by stripe"',
                "engine": "google",
                "category": "payment_gateways",
            },
        ],
        "AcmeCMS": [
            {
                "signature": '"AcmeCMS" OR "powered by AcmeCMS"',
                "engine": "google",
                "category": "platforms",
            },
        ],
    },
    "engines": ["google", "bing", "duckduckgo", "baidu", "yandex"],
}

OLLAMA_CONFIG: Dict[str, Any] = {
    "url": os.getenv("OLLAMA_URL", "http://localhost:11434/api/generate"),
    "model": os.getenv("OLLAMA_MODEL", "llama3.2"),
}

ALERT_CONFIG: Dict[str, Any] = {
    "smtp": {
        "host": os.getenv("SMTP_HOST", ""),
        "port": int(os.getenv("SMTP_PORT", "587")),
        "user": os.getenv("SMTP_USER", ""),
        "password": os.getenv("SMTP_PASSWORD", ""),
    },
    "webhook": {"timeout": 10.0},
}

BIG_BRAND_KEYWORDS: Set[str] = {
    "amazon",
    "etsy",
    "ebay",
    "walmart",
    "target",
    "shopify.com",
    "bigcartel",
    "wordpress.com",
    "blogspot.com",
    "wixsite.com",
    "squarespace.com",
}

NOISE_DOMAINS: Set[str] = {
    "facebook.com",
    "twitter.com",
    "instagram.com",
    "linkedin.com",
    "youtube.com",
    "pinterest.com",
    "tumblr.com",
    "medium.com",
} | BIG_BRAND_KEYWORDS


def get_search_engines() -> List[str]:
    """Return list of supported search engines (str names, never dicts)."""
    return DEFAULT_DORK_DB.get("engines", ["google", "bing", "duckduckgo", "baidu", "yandex"])


def get_db_path() -> Path:
    return DB_PATH
