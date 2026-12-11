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
        "niches": {
            "id": "niches",
            "name": "Product Niches",
            "icon": "🛍",
            "description": "Specialized product categories and verticals",
        },
    },
    "tech_to_category": {
        "Shopify": "platforms",
        "Stripe": "payment_gateways",
        "AcmeCMS": "platforms",
        "PayPal": "payment_gateways",
        "WooCommerce": "platforms",
        "BigCommerce": "platforms",
        "Books": "niches",
        "Shoes": "niches",
        "Reports": "documents",
    },
    "dorks": {
        "Shopify": [
            {
                "pattern": '"powered by shopify" OR ".myshopify.com"',
                "engine": "google",
                "category": "platforms",
            },
            {
                "pattern": 'filetype:pdf "shopify"',
                "engine": "google",
                "category": "platforms",
            },
        ],
        "Stripe": [
            {
                "pattern": '"powered by stripe"',
                "engine": "google",
                "category": "payment_gateways",
            },
        ],
        "AcmeCMS": [
            {
                "pattern": '"AcmeCMS" OR "powered by AcmeCMS"',
                "engine": "google",
                "category": "platforms",
            },
        ],
        "PayPal": [
            {
                "pattern": '"powered by paypal" OR "paypal checkout"',
                "engine": "google",
                "category": "payment_gateways",
            },
            {
                "pattern": 'intitle:"paypal" filetype:pdf',
                "engine": "google",
                "category": "payment_gateways",
            },
        ],
        "WooCommerce": [
            {
                "pattern": '"powered by woocommerce" OR "woocommerce"',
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
        ],
        "Books": [
            {
                "pattern": 'intitle:"bookshop" OR "online books"',
                "engine": "google",
                "category": "niches",
            },
        ],
        "Shoes": [
            {
                "pattern": '"running shoes" OR "sneaker store" -site:amazon.com',
                "engine": "google",
                "category": "niches",
            },
        ],
        "Reports": [
            {
                "pattern": 'filetype:pdf ("financial report" OR contract OR resume) -site:*.gov',
                "engine": "google",
                "category": "documents",
            },
            {
                "pattern": 'intitle:"confidential" OR intitle:"invoice" filetype:pdf',
                "engine": "google",
                "category": "documents",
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
    "telegram": {
        "bot_token": os.getenv("TELEGRAM_BOT_TOKEN", ""),
        "parse_mode": os.getenv("TELEGRAM_PARSE_MODE", "HTML"),
    },
}

BACKOFF_CONFIG: Dict[str, Any] = {
    "base_delay": float(os.getenv("BACKOFF_BASE_DELAY", "2.0")),
    "max_delay": float(os.getenv("BACKOFF_MAX_DELAY", "30.0")),
    "factor": 2,
    "jitter": True,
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


def get_big_brand_keywords() -> Set[str]:
    """Return set of big-brand keywords used to penalize noisy/marketplace
    domains in relevance scoring.
    """
    return BIG_BRAND_KEYWORDS


def get_backoff_config() -> Dict[str, Any]:
    """Return exponential backoff + jitter configuration used by
    SearchClient.rate limiting (and any HTTP enrichment calls).
    """
    return BACKOFF_CONFIG


def get_alert_config() -> Dict[str, Any]:
    """Return the alert configuration dictionary containing SMTP settings,
    webhook defaults and Telegram bot settings used by AlertScheduler for
    email, webhook (Slack/Discord) and Telegram alerts.
    """
    return ALERT_CONFIG


def get_telegram_config() -> Dict[str, Any]:
    """Return Telegram-specific configuration (bot_token and parse_mode).
    TELEGRAM_BOT_TOKEN environment variable must be set for Telegram
    notifications to be sent. Target in AlertConfig is interpreted as
    a Telegram chat_id.
    """
    return ALERT_CONFIG.get("telegram", {})


def get_security_headers() -> Dict[str, str]:
    """Return dict of security headers (CSP, HSTS, X-Content-Type-Options)
    injected by the FastAPI middleware on every response.

    Overridable via environment variables:
      - CSP_HEADER
      - HSTS_HEADER
      - X_CONTENT_TYPE_OPTIONS
    The default CSP is tuned to support the Tailwind/HTMX/Chart.js CDNs
    used by the UI while remaining reasonably strict.
    """
    return {
        "Content-Security-Policy": os.getenv(
            "CSP_HEADER",
            (
                "default-src 'self'; "
                "script-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net https://cdnjs.cloudflare.com; "
                "style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; "
                "img-src 'self' data: https:; "
                "connect-src 'self'; "
                "frame-ancestors 'none';"
            ),
        ),
        "Strict-Transport-Security": os.getenv(
            "HSTS_HEADER", "max-age=31536000; includeSubDomains"
        ),
        "X-Content-Type-Options": os.getenv(
            "X_CONTENT_TYPE_OPTIONS", "nosniff"
        ),
    }


def get_cors_config() -> Dict[str, Any]:
    """Return configuration kwargs for FastAPI's CORSMiddleware.

    By default allows all origins (convenient for self-hosting and the
    browser extension). To tighten, set CORS_ALLOW_ORIGINS to a
    comma-separated list (e.g. "https://example.com") and optionally
    CORS_ALLOW_CREDENTIALS=true (incompatible with wildcard origins).
    """
    origins_env = os.getenv("CORS_ALLOW_ORIGINS", "*")
    if origins_env == "*":
        allow_origins = ["*"]
        allow_credentials = False
    else:
        allow_origins = [o.strip() for o in origins_env.split(",") if o.strip()]
        allow_credentials = os.getenv(
            "CORS_ALLOW_CREDENTIALS", "false"
        ).lower() in ("true", "1", "yes")
    return {
        "allow_origins": allow_origins,
        "allow_credentials": allow_credentials,
        "allow_methods": ["*"],
        "allow_headers": ["*"],
    }
