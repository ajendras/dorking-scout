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
            "techs": ["Stripe", "PayPal", "Square", "Braintree"],
        },
        "platforms": {
            "id": "platforms",
            "name": "Platforms",
            "icon": "🏗️",
            "description": "CMS, e-commerce and web frameworks",
            "techs": ["Shopify", "WooCommerce", "WordPress", "React"],
        },
        "niches": {
            "id": "niches",
            "name": "Niches",
            "icon": "🔎",
            "description": "Product and market niches",
            "techs": ["coffee", "books", "shoes", "vintage leather"],
        },
        "documents": {
            "id": "documents",
            "name": "Documents",
            "icon": "📄",
            "description": "Filetype based document search",
            "techs": ["pdf", "resume", "contract", "xlsx"],
        },
    },
    "tech_to_category": {
        "Stripe": "payment_gateways",
        "PayPal": "payment_gateways",
        "Square": "payment_gateways",
        "Braintree": "payment_gateways",
        "Shopify": "platforms",
        "WooCommerce": "platforms",
        "WordPress": "platforms",
        "React": "platforms",
    },
    "dorks": {
        "Stripe": [
            {
                "pattern": '"powered by stripe" OR "checkout.stripe.com"',
                "engine": "google",
                "category": "payment_gateways",
            },
            {
                "pattern": "stripe.com intitle:checkout",
                "engine": "google",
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
                "pattern": "shopify.com intitle:cart",
                "engine": "google",
                "category": "platforms",
            },
        ],
        "coffee": [
            {
                "pattern": '("coffee shop" OR "coffee beans") filetype:html -site:amazon.com',
                "engine": "google",
                "category": "niches",
            },
        ],
    },
}

SEARCH_ENGINES = {
    "google": {
        "base_url": "https://www.google.com/search",
        "param": "q",
        "parser": "google",
    },
    "bing": {
        "base_url": "https://www.bing.com/search",
        "param": "q",
        "parser": "bing",
    },
    "duckduckgo": {
        "base_url": "https://html.duckduckgo.com/html",
        "param": "q",
        "parser": "duckduckgo",
    },
    "baidu": {
        "base_url": "https://www.baidu.com/s",
        "param": "wd",
        "parser": "baidu",
    },
    "yandex": {
        "base_url": "https://yandex.ru/search",
        "param": "text",
        "parser": "yandex",
    },
}

OLLAMA_CONFIG = {
    "base_url": "http://localhost:11434/api/generate",
    "model": os.getenv("OLLAMA_MODEL", "llama3.2"),
    "timeout": int(os.getenv("OLLAMA_TIMEOUT", "45")),
}

ALERT_CONFIG: Dict[str, Any] = {
    "smtp": {
        "server": os.getenv("SMTP_SERVER", "smtp.gmail.com"),
        "port": int(os.getenv("SMTP_PORT", "587")),
        "username": os.getenv("SMTP_USERNAME", ""),
        "password": os.getenv("SMTP_PASSWORD", ""),
        "from_email": os.getenv("ALERT_FROM_EMAIL", "alerts@dorkscout.local"),
        "use_tls": os.getenv("SMTP_USE_TLS", "true").lower() in ("true", "1", "yes"),
    },
    "webhook": {
        "timeout": 10,
        "headers": {"Content-Type": "application/json", "User-Agent": "DorkScout-Alert/0.1"},
    },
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
    "walmart",
    "target",
    "shopify",
    "facebook",
    "google",
    "microsoft",
    "apple",
    "twitter",
    "linkedin",
    "youtube",
    "instagram",
    "pinterest",
}


def get_db_path() -> Path:
    """Return path to the SQLite database (supports env override)."""
    return DB_PATH


def get_search_engines() -> Dict[str, Any]:
    """Return configured search engines and their parser settings."""
    return SEARCH_ENGINES


def get_alert_config() -> Dict[str, Any]:
    """Return a deep copy of the alert configuration.

    Used by AlertScheduler, API endpoints and tests. Prefers values
    supplied via environment variables (SMTP_*, TELEGRAM_BOT_TOKEN, etc.).
    A deepcopy prevents accidental mutation of the module-level dict.
    """
    return copy.deepcopy(ALERT_CONFIG)


def get_ollama_config() -> Dict[str, Any]:
    """Return Ollama configuration (used by LLM dork generator)."""
    return OLLAMA_CONFIG.copy()


def get_noise_domains() -> Set[str]:
    """Load custom noise domain blocklist or return built-in brands."""
    noise: Set[str] = set(BIG_BRAND_KEYWORDS)
    if NOISE_BLOCKLIST_PATH.exists():
        try:
            with open(NOISE_BLOCKLIST_PATH, encoding="utf-8") as f:
                for line in f:
                    line = line.strip().lower()
                    if line and not line.startswith("#"):
                        noise.add(line)
        except Exception:
            pass  # fall back to built-in keywords
    return noise


def load_dorks() -> Dict[str, Any]:
    """Load DEFAULT_DORK_DB and deep-merge any user-provided dorks.json."""
    db = copy.deepcopy(DEFAULT_DORK_DB)
    if DORKS_JSON_PATH.exists():
        try:
            with open(DORKS_JSON_PATH, encoding="utf-8") as f:
                user_db: Dict[str, Any] = json.load(f)
            for section, data in user_db.items():
                if section in db and isinstance(db[section], dict):
                    db[section].update(data)
                else:
                    db[section] = data
        except Exception as exc:
            print(f"Warning: failed to load {DORKS_JSON_PATH}: {exc}")
    return db


def validate_dork_database(db: Dict[str, Any]) -> None:
    """Validate structure of merged dork database (categories, tech mapping, patterns)."""
    if not isinstance(db.get("categories"), dict):
        raise ValueError("dork database missing 'categories'")
    if not isinstance(db.get("tech_to_category"), dict):
        raise ValueError("dork database missing 'tech_to_category'")
    if not isinstance(db.get("dorks"), dict):
        raise ValueError("dork database missing 'dorks'")
    for tech, patterns in db["dorks"].items():
        if not isinstance(patterns, list):
            raise ValueError(f"dorks for {tech} must be a list")
        for p in patterns:
            if not isinstance(p, dict) or "pattern" not in p or "engine" not in p:
                raise ValueError(f"invalid dork pattern for {tech}")
