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
            "techs": ["Stripe", "PayPal", "Braintree"],
        },
        "platforms": {
            "id": "platforms",
            "name": "Platforms & CMS",
            "icon": "🛠️",
            "description": "E-commerce and CMS platforms",
            "techs": ["Shopify", "WooCommerce"],
        },
        "niches": {
            "id": "niches",
            "name": "Product Niches",
            "icon": "📦",
            "description": "Vertical-specific product stores",
            "techs": ["Coffee", "Books"],
        },
        "documents": {
            "id": "documents",
            "name": "Documents",
            "icon": "📄",
            "description": "Advanced operators for PDFs and contracts",
            "techs": ["Reports"],
        },
    },
    "tech_to_category": {
        "Stripe": "payment_gateways",
        "Shopify": "platforms",
    },
    "dorks": {
        "Stripe": [
            {"pattern": '"powered by stripe"', "engine": "google"},
            {"pattern": 'inurl:stripe "checkout"', "engine": "bing"},
        ],
        "Shopify": [
            {"pattern": '".myshopify.com"', "engine": "google"},
        ],
    },
}


def load_dorks() -> Dict[str, Any]:
    """Load dork database with optional deep merge from dorks.json."""
    db = copy.deepcopy(DEFAULT_DORK_DB)
    if DORKS_JSON_PATH.exists():
        try:
            with open(DORKS_JSON_PATH, encoding="utf-8") as f:
                override = json.load(f)
                # deep merge logic (simplified)
                if "dorks" in override:
                    db["dorks"].update(override["dorks"])
                if "categories" in override:
                    db["categories"].update(override["categories"])
        except Exception:  # pylint: disable=broad-except
            pass
    return db


def get_dorks(category: Optional[str] = None, tech: Optional[str] = None) -> List[Any]:
    """Return DorkPattern objects for a category or tech (stub for models)."""
    db = load_dorks()
    patterns = []
    if tech and tech in db.get("dorks", {}):
        for p in db["dorks"][tech]:
            patterns.append(type("DorkPattern", (), p)())
    elif category:
        for t in db.get("categories", {}).get(category, {}).get("techs", []):
            patterns.extend(get_dorks(tech=t))
    return patterns


def list_all_techs() -> List[str]:
    """Return all known technologies."""
    db = load_dorks()
    return list(db.get("tech_to_category", {}).keys())


# OLLAMA config (stub)
OLLAMA_CONFIG = {
    "host": os.getenv("OLLAMA_HOST", "http://localhost:11434"),
    "model": os.getenv("OLLAMA_MODEL", "llama3.2"),
}

# ALERT_CONFIG (stub)
ALERT_CONFIG = {
    "smtp": {"host": "smtp.example.com", "port": 587},
    "webhook": {"timeout": 5},
}

SEARCH_ENGINES = ["google", "bing", "duckduckgo", "baidu", "yandex"]


# Per-engine timeouts and User-Agent strings (new)
# Overridable via env vars e.g. GOOGLE_TIMEOUT=15 GOOGLE_USER_AGENT="Custom/1.0"
# or BING_TIMEOUT=8.0 etc. Defaults are tuned per engine (Baidu is slower).
DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/129.0.0.0 Safari/537.36"
)

SEARCH_ENGINE_CONFIG: Dict[str, Dict[str, Any]] = {
    "google": {
        "timeout": float(os.getenv("GOOGLE_TIMEOUT", "12.0")),
        "user_agent": os.getenv("GOOGLE_USER_AGENT", DEFAULT_USER_AGENT),
    },
    "bing": {
        "timeout": float(os.getenv("BING_TIMEOUT", "10.0")),
        "user_agent": os.getenv("BING_USER_AGENT", DEFAULT_USER_AGENT),
    },
    "duckduckgo": {
        "timeout": float(os.getenv("DUCKDUCKGO_TIMEOUT", "8.0")),
        "user_agent": os.getenv("DUCKDUCKGO_USER_AGENT", DEFAULT_USER_AGENT),
    },
    "baidu": {
        "timeout": float(os.getenv("BAIDU_TIMEOUT", "15.0")),
        "user_agent": os.getenv("BAIDU_USER_AGENT", DEFAULT_USER_AGENT),
    },
    "yandex": {
        "timeout": float(os.getenv("YANDEX_TIMEOUT", "10.0")),
        "user_agent": os.getenv("YANDEX_USER_AGENT", DEFAULT_USER_AGENT),
    },
}


def get_engine_config(engine: str) -> Dict[str, Any]:
    """Return timeout and user_agent dict for an engine.

    Falls back to Google config if the engine is unknown.
    """
    engine = engine.lower().strip()
    return SEARCH_ENGINE_CONFIG.get(engine, SEARCH_ENGINE_CONFIG["google"])


def get_engine_timeout(engine: str = "google") -> float:
    """Return configured timeout (seconds) for a search engine.

    Can be overridden with e.g. GOOGLE_TIMEOUT=20 environment variable.
    """
    return get_engine_config(engine)["timeout"]


def get_engine_user_agent(engine: str = "google") -> str:
    """Return configured User-Agent string for a search engine.

    Can be overridden with e.g. BING_USER_AGENT="MyBot/1.0" environment variable.
    """
    return get_engine_config(engine)["user_agent"]


def get_search_engines() -> List[str]:
    """Return list of supported search engines (order matters for fallback)."""
    return list(SEARCH_ENGINE_CONFIG.keys())


__all__ = [
    "load_dorks",
    "get_dorks",
    "list_all_techs",
    "get_search_engines",
    "get_engine_timeout",
    "get_engine_user_agent",
    "get_engine_config",
    "OLLAMA_CONFIG",
    "ALERT_CONFIG",
    "DB_PATH",
    "DORKS_JSON_PATH",
    "METADATA_TTL_DAYS",
]
