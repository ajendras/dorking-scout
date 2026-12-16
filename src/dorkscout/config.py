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

ENABLE_API_KEY_AUTH = os.getenv("ENABLE_API_KEY_AUTH", "false").lower() in ("true", "1", "yes", "on")
API_KEY = os.getenv("DORKSCOUT_API_KEY", "change-this-to-a-secure-random-key-32-chars-min")

OLLAMA_CONFIG = {
    "url": os.getenv("OLLAMA_URL", "http://localhost:11434/api"),
    "model": os.getenv("OLLAMA_MODEL", "llama3.2"),
    "timeout": int(os.getenv("OLLAMA_TIMEOUT", "30")),
}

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
            "techs": {
                "Stripe": {
                    "name": "Stripe",
                    "dorks": [
                        {
                            "pattern": '"powered by stripe" OR "checkout.stripe.com" OR inurl:stripe',
                            "engine": "google",
                            "category": "payment_gateways"
                        },
                        {
                            "pattern": '"powered by stripe" OR "stripe.com"',
                            "engine": "bing",
                            "category": "payment_gateways"
                        }
                    ]
                },
                "PayPal": {
                    "name": "PayPal",
                    "dorks": [
                        {
                            "pattern": '"paypal" (cart OR checkout OR "powered by") -site:paypal.com',
                            "engine": "google",
                            "category": "payment_gateways"
                        }
                    ]
                }
            }
        },
        "niches": {
            "id": "niches",
            "name": "Product Niches",
            "icon": "🛍️",
            "techs": {
                "Coffee": {
                    "name": "Coffee",
                    "dorks": [
                        {
                            "pattern": '("coffee shop" OR roaster OR "coffee beans") (store OR buy) -inurl:(amazon|etsy)',
                            "engine": "google",
                            "category": "niches"
                        }
                    ]
                }
            }
        },
        "platforms": {
            "id": "platforms",
            "name": "Platforms",
            "icon": "🔧",
            "techs": {
                "Shopify": {
                    "name": "Shopify",
                    "dorks": [
                        {
                            "pattern": '".myshopify.com" OR "powered by shopify"',
                            "engine": "google",
                            "category": "platforms"
                        }
                    ]
                }
            }
        },
        "documents": {
            "id": "documents",
            "name": "Documents",
            "icon": "📄",
            "techs": {
                "PDF": {
                    "name": "PDF",
                    "dorks": [
                        {
                            "pattern": 'filetype:pdf (invoice OR contract OR resume)',
                            "engine": "google",
                            "category": "documents"
                        }
                    ]
                }
            }
        }
    },
    "tech_to_category": {
        "Stripe": "payment_gateways",
        "PayPal": "payment_gateways",
        "Coffee": "niches",
        "Shopify": "platforms",
        "PDF": "documents"
    }
}

# Big brand / marketplace keywords used by relevance scoring (detector.py)
# and noise filtering. Heavily penalizes large commercial platforms so
# independent sites rank higher.
BIG_BRAND_KEYWORDS: Set[str] = {
    "amazon",
    "amzn",
    "etsy",
    "ebay",
    "aliexpress",
    "alibaba",
    "walmart",
    "target",
    "bestbuy",
    "shopify",
    "bigcartel",
    "squarespace",
    "wix",
    "weebly",
    "godaddy",
    "wordpress.com",
    "blogspot",
    "tumblr",
    "marketplace",
    "paypal.com",
    "stripe.com",
    "venmo",
    "amazon.com",
    "ebay.com",
    "etsy.com",
    "walmart.com",
}


def get_big_brand_keywords() -> Set[str]:
    """Return a copy of the big brand keywords used for relevance scoring.

    These terms are used to detect and down-score results from large
    marketplaces or well-known brands, ensuring smaller independent
    businesses and niche sites rank higher in DiscoveryResult lists.
    """
    return BIG_BRAND_KEYWORDS.copy()


def load_dorks() -> Dict[str, Any]:
    """Load dork database from optional dorks.json (deep merge with defaults).

    Validation happens in dorks.py after loading.
    """
    db = copy.deepcopy(DEFAULT_DORK_DB)
    if DORKS_JSON_PATH.exists():
        try:
            with open(DORKS_JSON_PATH, encoding="utf-8") as f:
                override = json.load(f)
            if "categories" in override:
                for cat_id, cat_data in override.get("categories", {}).items():
                    if cat_id in db.get("categories", {}):
                        db["categories"][cat_id].update(cat_data)
                    else:
                        db["categories"][cat_id] = cat_data
            if "tech_to_category" in override:
                db.setdefault("tech_to_category", {}).update(
                    override["tech_to_category"]
                )
        except Exception as exc:  # pylint: disable=broad-except
            print(f"Warning: could not load dorks.json: {exc}")
    return db


def get_search_engines() -> List[str]:
    """Return ordered list of supported search engines (used by SearchClient)."""
    return ["google", "bing", "duckduckgo", "baidu", "yandex"]


def get_engine_timeout(engine: str) -> float:
    """Return per-engine HTTP timeout (seconds)."""
    timeouts = {
        "google": 8.0,
        "bing": 7.0,
        "duckduckgo": 5.0,
        "baidu": 6.0,
        "yandex": 6.0,
    }
    return timeouts.get(engine.lower(), 5.0)


def is_api_auth_enabled() -> bool:
    """Return whether API key protection is active for /api/* routes."""
    return ENABLE_API_KEY_AUTH


def get_api_key() -> str:
    """Return the configured API key (or default placeholder)."""
    return API_KEY


def get_alert_config() -> Dict[str, Any]:
    """Return a deep copy of alert settings (SMTP, webhook, Telegram).

    Respects environment variables set at import time.
    """
    return {
        "smtp": {
            "host": os.getenv("SMTP_HOST", "smtp.example.com"),
            "port": int(os.getenv("SMTP_PORT", "587")),
            "user": os.getenv("SMTP_USER", ""),
            "password": os.getenv("SMTP_PASSWORD", ""),
            "from": os.getenv("ALERT_FROM_EMAIL", "alerts@dorkscout.local"),
            "tls": True,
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


def load_noise_domains() -> Set[str]:
    """Load additional noise domains from optional blocklist file.

    Returns a set of lowercase domains that should be filtered from
    search results (marketplaces, blogs, corporate sites etc.).
    """
    noise: Set[str] = set()
    if NOISE_BLOCKLIST_PATH.exists():
        try:
            with open(NOISE_BLOCKLIST_PATH, encoding="utf-8") as f:
                for line in f:
                    line = line.strip().lower()
                    if line and not line.startswith("#"):
                        noise.add(line)
        except Exception:  # pylint: disable=broad-except
            pass
    # built-in defaults (augmented by BIG_BRAND_KEYWORDS)
    noise.update(
        {
            "example.com",
            "test.com",
            "localhost",
            "github.com",
            "google.com",
            "bing.com",
            "duckduckgo.com",
        }
    )
    noise.update(get_big_brand_keywords())
    return noise


def get_db_path() -> Path:
    """Return path to the SQLite database (respects DORKSCOUT_DB_PATH)."""
    return DB_PATH


def get_ollama_config() -> Dict[str, Any]:
    """Return Ollama connection settings for generate_dorks_for_tech()."""
    return OLLAMA_CONFIG.copy()
