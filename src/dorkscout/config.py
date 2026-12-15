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
            "techs": {
                "stripe": {
                    "name": "Stripe",
                    "patterns": [
                        {
                            "pattern": '"stripe" OR "powered by stripe" OR "checkout.stripe.com"',
                            "engine": "google",
                            "category": "payment_gateways",
                        },
                        {
                            "pattern": 'inurl:stripe.com "pay"',
                            "engine": "google",
                            "category": "payment_gateways",
                        },
                    ],
                },
                "paypal": {
                    "name": "PayPal",
                    "patterns": [
                        {
                            "pattern": '"powered by paypal" OR "paypal.com/checkout"',
                            "engine": "google",
                            "category": "payment_gateways",
                        },
                    ],
                },
            },
        },
        "platforms": {
            "id": "platforms",
            "name": "Platforms",
            "icon": "🛠",
            "description": "CMS, e-commerce platforms and tech stacks",
            "techs": {
                "shopify": {
                    "name": "Shopify",
                    "patterns": [
                        {
                            "pattern": '".myshopify.com" OR "powered by shopify"',
                            "engine": "google",
                            "category": "platforms",
                        },
                    ],
                },
            },
        },
        "niches": {
            "id": "niches",
            "name": "Product Niches",
            "icon": "📦",
            "description": "Specific product categories and verticals",
            "techs": {
                "coffee": {
                    "name": "Coffee Shops",
                    "patterns": [
                        {
                            "pattern": '"coffee" intitle:"shop" -site:starbucks.com',
                            "engine": "google",
                            "category": "niches",
                        },
                    ],
                },
            },
        },
        "documents": {
            "id": "documents",
            "name": "Documents",
            "icon": "📄",
            "description": "Advanced operators for PDFs, contracts, resumes",
            "techs": {
                "reports": {
                    "name": "Financial Reports",
                    "patterns": [
                        {
                            "pattern": 'filetype:pdf intitle:"financial report"',
                            "engine": "google",
                            "category": "documents",
                        },
                    ],
                },
            },
        },
    },
    "tech_to_category": {
        "stripe": "payment_gateways",
        "paypal": "payment_gateways",
        "shopify": "platforms",
        "coffee": "niches",
        "reports": "documents",
    },
}

SEARCH_ENGINES: Dict[str, Dict[str, Any]] = {
    "google": {
        "url": "https://www.google.com/search",
        "params": {"q": "", "num": 10},
        "timeout": 10.0,
        "user_agent": "Mozilla/5.0 (compatible; DorkScoutBot/0.1; +https://github.com/ajendras/dorking-scout)",
        "parser": "google",
    },
    "bing": {
        "url": "https://www.bing.com/search",
        "params": {"q": ""},
        "timeout": 10.0,
        "user_agent": "Mozilla/5.0 (compatible; DorkScoutBot/0.1)",
        "parser": "bing",
    },
    "duckduckgo": {
        "url": "https://html.duckduckgo.com/html",
        "params": {"q": ""},
        "timeout": 10.0,
        "user_agent": "Mozilla/5.0 (compatible; DorkScoutBot/0.1)",
        "parser": "duckduckgo",
    },
    "baidu": {
        "url": "https://www.baidu.com/s",
        "params": {"wd": ""},
        "timeout": 12.0,
        "user_agent": "Mozilla/5.0 (compatible; DorkScoutBot/0.1)",
        "parser": "baidu",
    },
    "yandex": {
        "url": "https://yandex.com/search",
        "params": {"text": ""},
        "timeout": 12.0,
        "user_agent": "Mozilla/5.0 (compatible; DorkScoutBot/0.1)",
        "parser": "yandex",
    },
}

OLLAMA_CONFIG: Dict[str, Any] = {
    "url": os.getenv("OLLAMA_URL", "http://localhost:11434/api/generate"),
    "model": os.getenv("OLLAMA_MODEL", "llama3.2"),
    "timeout": 60,
}

ALERT_CONFIG: Dict[str, Any] = {
    "smtp": {
        "host": os.getenv("SMTP_HOST", "smtp.gmail.com"),
        "port": int(os.getenv("SMTP_PORT", "587")),
        "user": os.getenv("SMTP_USER", ""),
        "password": os.getenv("SMTP_PASSWORD", ""),
        "from_email": os.getenv("ALERT_FROM_EMAIL", "no-reply@dorkscout.local"),
        "use_tls": True,
    },
    "webhook": {
        "timeout": 10.0,
        "headers": {"Content-Type": "application/json", "User-Agent": "DorkScout/0.1"},
    },
    "telegram": {
        "bot_token": os.getenv("TELEGRAM_BOT_TOKEN", ""),
        "parse_mode": os.getenv("TELEGRAM_PARSE_MODE", "HTML"),
    },
}

BIG_BRAND_KEYWORDS: List[str] = [
    "amazon",
    "ebay",
    "etsy",
    "walmart",
    "target",
    "bestbuy",
    "aliexpress",
    "shopify",
    "bigcartel",
    "squarespace",
    "wordpress.com",
    "blogspot",
    "facebook",
    "instagram",
    "twitter",
    "linkedin",
    "youtube",
]

def get_search_engines() -> Dict[str, Dict[str, Any]]:
    """Return a copy of the search engines configuration."""
    return copy.deepcopy(SEARCH_ENGINES)


def get_engine_timeout(engine: str = "google") -> float:
    """Return timeout for a given engine."""
    engines = get_search_engines()
    return engines.get(engine.lower(), {}).get("timeout", 10.0)


def get_engine_config(engine: str) -> Dict[str, Any]:
    """Return configuration for a specific search engine.

    Added for backward compatibility with tests/test_search.py that
    imports this name.
    """
    engines = get_search_engines()
    key = engine.lower()
    if key in engines:
        return engines[key]
    return {
        "url": "https://www.google.com/search",
        "timeout": 10.0,
        "user_agent": "DorkScout/0.1",
        "parser": "google",
    }


def get_alert_config() -> Dict[str, Any]:
    """Return a deep copy of alert configuration (SMTP, webhook, telegram)."""
    return copy.deepcopy(ALERT_CONFIG)


def get_db_path() -> Path:
    """Return path to the SQLite database."""
    return DB_PATH


def load_noise_domains() -> Set[str]:
    """Load custom noise domains from blocklist file if present."""
    noise = set(BIG_BRAND_KEYWORDS)
    if NOISE_BLOCKLIST_PATH.exists():
        try:
            with open(NOISE_BLOCKLIST_PATH, encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if line and not line.startswith("#"):
                        noise.add(line.lower())
        except Exception:
            pass
    return noise


NOISE_DOMAINS = load_noise_domains()


def get_big_brand_keywords() -> List[str]:
    return BIG_BRAND_KEYWORDS[:]


__all__ = [
    "DEFAULT_DORK_DB",
    "SEARCH_ENGINES",
    "OLLAMA_CONFIG",
    "ALERT_CONFIG",
    "DB_PATH",
    "METADATA_TTL_DAYS",
    "BIG_BRAND_KEYWORDS",
    "NOISE_DOMAINS",
    "get_search_engines",
    "get_engine_timeout",
    "get_engine_config",
    "get_alert_config",
    "get_db_path",
    "load_noise_domains",
    "get_big_brand_keywords",
]
