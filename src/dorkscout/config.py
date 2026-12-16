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
            "techs": ["Stripe", "PayPal", "Braintree"],
        },
        "platforms": {
            "id": "platforms",
            "name": "Platforms & CMS",
            "icon": "🛠️",
            "description": "Ecommerce platforms and content management systems",
            "techs": ["Shopify", "WooCommerce", "Magento"],
        },
        "niches": {
            "id": "niches",
            "name": "Product Niches",
            "icon": "📦",
            "description": "Specific product categories and verticals",
            "techs": ["coffee", "books"],
        },
        "documents": {
            "id": "documents",
            "name": "Document Hunting",
            "icon": "📄",
            "description": "Advanced operators for PDFs, contracts and resumes",
            "techs": ["filetype", "intitle"],
        },
    },
    "tech_to_category": {
        "Stripe": "payment_gateways",
        "PayPal": "payment_gateways",
        "Shopify": "platforms",
        "WooCommerce": "platforms",
    },
    "dorks": {
        "Stripe": [
            {"pattern": '"powered by stripe" OR "checkout.stripe.com"', "engine": "google"},
            {"pattern": 'inurl:stripe "checkout"', "engine": "bing"},
        ],
        "Shopify": [
            {"pattern": 'inurl:myshopify.com OR "powered by shopify"', "engine": "google"},
        ],
        "WooCommerce": [
            {"pattern": '"powered by woocommerce"', "engine": "google"},
        ],
    },
}

SEARCH_ENGINES = ["google", "bing", "duckduckgo", "baidu", "yandex"]

OLLAMA_CONFIG = {
    "base_url": os.getenv("OLLAMA_BASE_URL", "http://localhost:11434"),
    "model": os.getenv("OLLAMA_MODEL", "llama3.2"),
    "timeout": int(os.getenv("OLLAMA_TIMEOUT", "30")),
}

ALERT_CONFIG = {
    "smtp": {
        "host": os.getenv("SMTP_HOST", "smtp.gmail.com"),
        "port": int(os.getenv("SMTP_PORT", "587")),
        "user": os.getenv("SMTP_USER", ""),
        "password": os.getenv("SMTP_PASSWORD", ""),
    },
    "webhook": {
        "timeout": 10,
    },
    "telegram": {
        "bot_token": os.getenv("TELEGRAM_BOT_TOKEN", ""),
        "parse_mode": os.getenv("TELEGRAM_PARSE_MODE", "HTML"),
    },
}

BIG_BRAND_KEYWORDS: Set[str] = {
    "amazon", "etsy", "ebay", "walmart", "target", "shopify", "facebook", "google",
    "microsoft", "apple", "twitter", "linkedin", "alibaba"
}

NOISE_DOMAINS: Set[str] = set()


def load_noise_domains() -> Set[str]:
    global NOISE_DOMAINS
    if NOISE_BLOCKLIST_PATH.exists():
        with open(NOISE_BLOCKLIST_PATH, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#"):
                    NOISE_DOMAINS.add(line.lower())
    return NOISE_DOMAINS


def load_dorks() -> Dict[str, Any]:
    """Load and merge custom dorks.json with defaults (deep merge)."""
    db = copy.deepcopy(DEFAULT_DORK_DB)
    if DORKS_JSON_PATH.exists():
        try:
            with open(DORKS_JSON_PATH, encoding="utf-8") as f:
                custom = json.load(f)
            if "categories" in custom:
                db["categories"].update(custom["categories"])
            if "dorks" in custom:
                db.setdefault("dorks", {}).update(custom.get("dorks", {}))
            if "tech_to_category" in custom:
                db.setdefault("tech_to_category", {}).update(custom.get("tech_to_category", {}))
        except Exception as e:  # pylint: disable=broad-except
            print(f"Warning: could not load custom dorks.json: {e}")
    return db


def get_alert_config() -> Dict[str, Any]:
    """Return a deep copy of alert settings to avoid mutation."""
    return copy.deepcopy(ALERT_CONFIG)


def get_search_engines() -> List[str]:
    return SEARCH_ENGINES


def get_engine_timeout(engine: str) -> float:
    """Return per-engine timeout (configurable via env in future)."""
    return 10.0


def is_api_auth_enabled() -> bool:
    """Return whether API key authentication is enabled via env var."""
    return ENABLE_API_KEY_AUTH


def get_api_key() -> str:
    """Return the configured API key (default is placeholder)."""
    return API_KEY


# Initialise noise list and validate on import
load_noise_domains()
if not API_KEY or len(API_KEY) < 16:
    print("Warning: DORKSCOUT_API_KEY should be a strong secret when ENABLE_API_KEY_AUTH=true")
