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
from typing import Any, Dict, List, Optional, Set

from pydantic import ValidationError

from .models import Category, DorkPattern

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
            "color": "#c56a3b",
            "description": "Discover stores using specific payment processors.",
        },
        "platforms": {
            "id": "platforms",
            "name": "Platforms & CMS",
            "icon": "🛠",
            "color": "#6f8a5e",
            "description": "Find sites built on popular ecommerce platforms.",
        },
        "niches": {
            "id": "niches",
            "name": "Product Niches",
            "icon": "📦",
            "color": "#c56a3b",
            "description": "Explore vertical-specific online stores (books, shoes, gifts).",
        },
        "documents": {
            "id": "documents",
            "name": "Document Hunting",
            "icon": "📄",
            "color": "#c56a3b",
            "description": "Surface PDFs, spreadsheets and other files using advanced operators (filetype:, intitle:, inurl:).",
        },
    },
    "dorks": {
        "Stripe": [
            {
                "signature": '"powered by stripe" OR "checkout.stripe.com" -site:stripe.com -site:github.com -site:dashboard',
                "engine": "google",
            },
            {
                "signature": 'inurl:stripe intitle:checkout -inurl:(admin OR login OR dashboard)',
                "engine": "bing",
            },
        ],
        "PayPal": [
            {
                "signature": '"paypal checkout" OR "pay with paypal" OR "paypal express" -site:paypal.com',
                "engine": "google",
            },
            {
                "signature": '"paypal checkout" OR "pay with paypal" -site:paypal.com',
                "engine": "yandex",
            },
        ],
        "Square": [
            {
                "signature": '"powered by square" OR "square online" checkout',
                "engine": "google",
            },
        ],
        "Shopify": [
            {
                "signature": '"powered by shopify" OR ".myshopify.com" -inurl:admin',
                "engine": "google",
            },
            {
                "signature": 'inurl:.myshopify.com intitle:store',
                "engine": "duckduckgo",
            },
        ],
        "WooCommerce": [
            {
                "signature": '("woocommerce" OR "wc-") (checkout OR cart) ("powered by" OR "/wc-")',
                "engine": "google",
            },
        ],
        "Books": [
            {
                "signature": '(bookstore OR "online bookstore" OR "book shop") ("add to cart" OR checkout) -amazon -ebay',
                "engine": "google",
            },
            {
                "signature": '(bookstore OR "online bookstore" OR "book shop") ("add to cart" OR checkout) -amazon -ebay',
                "engine": "baidu",
            },
        ],
        "Shoes": [
            {
                "signature": '("running shoes" OR sneakers OR footwear) ("buy now" OR "add to cart" OR checkout) -amazon -ebay',
                "engine": "google",
            },
        ],
        "Gift Cards": [
            {
                "signature": '("egift card" OR "electronic gift card" OR giftcard) (buy OR purchase OR store) -amazon',
                "engine": "google",
            },
        ],
        "Financial Reports": [
            {
                "signature": 'filetype:pdf (financial OR "annual report" OR "balance sheet" OR "quarterly report") -template -example',
                "engine": "google",
            },
            {
                "signature": 'intitle:"financial report" OR intitle:"balance sheet" filetype:pdf',
                "engine": "bing",
            },
        ],
        "Legal Contracts": [
            {
                "signature": '(filetype:pdf OR filetype:doc OR filetype:docx) (contract OR agreement OR NDA OR "confidential") ("internal only" OR "do not distribute")',
                "engine": "google",
            },
            {
                "signature": 'intitle:contract OR intitle:agreement filetype:pdf inurl:docs',
                "engine": "duckduckgo",
            },
        ],
        "Resumes": [
            {
                "signature": '(resume OR CV OR "curriculum vitae") (filetype:pdf OR filetype:doc) ("contact me" OR email OR phone OR experience)',
                "engine": "google",
            },
            {
                "signature": 'intitle:resume filetype:pdf -inurl:(login signup)',
                "engine": "yandex",
            },
        ],
        "WordPress": [
            {
                "signature": '"powered by wordpress" OR "wp-content/themes" OR "wp-includes" -site:wordpress.com -site:wp.com',
                "engine": "google",
            },
            {
                "signature": 'inurl:wp-content intitle:wordpress OR "wp-json"',
                "engine": "bing",
            },
        ],
        "React": [
            {
                "signature": '("built with react" OR reactjs OR "react.js") (store OR shop OR site) -github -docs',
                "engine": "google",
            },
        ],
        "Braintree": [
            {
                "signature": '"powered by braintree" OR "braintree checkout" OR "braintree.js"',
                "engine": "google",
            },
        ],
        "PrestaShop": [
            {
                "signature": '"powered by prestashop" OR prestashop (checkout OR cart)',
                "engine": "google",
            },
            {
                "signature": 'inurl:prestashop intitle:store',
                "engine": "duckduckgo",
            },
        ],
        "Cloudflare": [
            {
                "signature": '("protected by cloudflare" OR "cloudflare ray") -site:cloudflare.com',
                "engine": "google",
            },
        ],
    },
    "tech_to_category": {
        "Stripe": "payment_gateways",
        "PayPal": "payment_gateways",
        "Square": "payment_gateways",
        "Shopify": "platforms",
        "WooCommerce": "platforms",
        "Books": "niches",
        "Shoes": "niches",
        "Gift Cards": "niches",
        "Financial Reports": "documents",
        "Legal Contracts": "documents",
        "Resumes": "documents",
        "WordPress": "platforms",
        "React": "platforms",
        "Braintree": "payment_gateways",
        "PrestaShop": "platforms",
        "Cloudflare": "platforms",
    },
}

SEARCH_ENGINES: List[Dict[str, str]] = [
    {
        "name": "Google",
        "base": "https://www.google.com/search",
        "query_param": "q",
        "rate_limit": 1.0,
    },
    {
        "name": "Bing",
        "base": "https://www.bing.com/search",
        "query_param": "q",
        "rate_limit": 0.8,
    },
    {
        "name": "DuckDuckGo",
        "base": "https://html.duckduckgo.com/html",
        "query_param": "q",
        "rate_limit": 2.0,
    },
    {
        "name": "Baidu",
        "base": "https://www.baidu.com/s",
        "query_param": "wd",
        "rate_limit": 2.5,
    },
    {
        "name": "Yandex",
        "base": "https://yandex.com/search",
        "query_param": "text",
        "rate_limit": 1.5,
    },
]

# Local LLM (Ollama) settings for generating dorks on unknown technologies.
# Requires `ollama serve` running locally and a model pulled
# (e.g. ollama pull llama3.2). The helper falls back gracefully if Ollama
# is not available.
OLLAMA_CONFIG: Dict[str, Any] = {
    "url": os.getenv("OLLAMA_URL", "http://localhost:11434/api/generate"),
    "model": os.getenv("OLLAMA_MODEL", "llama3.2"),
    "temperature": float(os.getenv("OLLAMA_TEMPERATURE", "0.7")),
    "timeout": float(os.getenv("OLLAMA_TIMEOUT", "45.0")),
}

# SMTP and webhook settings used by AlertScheduler for fresh-domain alerts.
# Credentials are intentionally left blank; users must edit them before
# enabling email alerts. Webhook headers are sent with every POST.
ALERT_CONFIG: Dict[str, Any] = {
    "smtp": {
        "host": os.getenv("SMTP_HOST", "smtp.example.com"),
        "port": int(os.getenv("SMTP_PORT", "587")),
        "user": os.getenv("SMTP_USER"),
        "password": os.getenv("SMTP_PASSWORD"),
        "from_email": os.getenv("SMTP_FROM_EMAIL", "alerts@dorkscout.local"),
        "use_tls": os.getenv("SMTP_USE_TLS", "true").lower() in ("true", "1", "yes", "on"),
    },
    "webhook": {
        "headers": {"User-Agent": "DorkScout-Alert/0.2"},
    },
    "cooldown_minutes": int(os.getenv("ALERT_COOLDOWN_MINUTES", "30")),
}

# Keywords that flag big brands or large marketplaces. Used by the
# relevance scoring in detector.py to assign lower scores so that
# smaller independent sites rise to the top of results.
BIG_BRAND_KEYWORDS: Set[str] = {
    "amazon",
    "ebay",
    "walmart",
    "target",
    "bestbuy",
    "aliexpress",
    "etsy",
    "shopify",
    "bigcartel",
    "squarespace",
    "wix",
    "weebly",
    "blogspot",
    "wordpress.com",
    "github.io",
    "stripe.com",
    "paypal.com",
    "squareup.com",
    "braintreepayments.com",
    "adyen",
    "razorpay",
    "marketplace",
}

BACKOFF_CONFIG: Dict[str, Any] = {
    "max_retries": 3,
    "base_backoff": 2.0,
    "max_backoff": 60.0,
    "use_jitter": True,
}

DEFAULT_NOISE_DOMAINS: Set[str] = {
    "amazon.com",
    "ebay.com",
    "walmart.com",
    "target.com",
    "bestbuy.com",
    "aliexpress.com",
    "etsy.com",
    "shopify.com",
    "bigcartel.com",
    "squarespace.com",
    "wix.com",
    "weebly.com",
    "blogspot.com",
    "wordpress.com",
    "github.io",
    "stripe.com",
    "paypal.com",
    "squareup.com",
    "braintreepayments.com",
    "adyen.com",
    "razorpay.com",
    "marketplace",
    "noisy-example.com",
}


def _deep_merge(base: Dict[str, Any], override: Dict[str, Any]) -> Dict[str, Any]:
    """Return a new dict with override deeply merged into base.

    Special handling for the 'dorks' key: lists of patterns for the same
    technology are concatenated (duplicate signatures are skipped). This
    enables community PRs to safely extend the database via dorks.json.
    """
    result = copy.deepcopy(base)
    for key, value in override.items():
        if (
            key == "dorks"
            and key in result
            and isinstance(result[key], dict)
            and isinstance(value, dict)
        ):
            for tech, patterns in value.items():
                if tech not in result[key] or not isinstance(result[key][tech], list):
                    result[key][tech] = []
                existing = result[key][tech]
                existing_sigs = {
                    item.get("signature")
                    for item in existing
                    if isinstance(item, dict) and "signature" in item
                }
                for pattern in patterns:
                    if (
                        isinstance(pattern, dict)
                        and (sig := pattern.get("signature"))
                        and sig not in existing_sigs
                    ):
                        existing.append(pattern)
                        existing_sigs.add(sig)
            continue
        if (
            key in result
            and isinstance(result[key], dict)
            and isinstance(value, dict)
        ):
            result[key] = _deep_merge(result[key], value)
            continue
        result[key] = copy.deepcopy(value) if isinstance(value, (dict, list)) else value
    return result


def _load_json_override() -> Dict[str, Any]:
    """Load optional dorks.json from project root and deep-merge with defaults.

    This enables community contributions to extend the dork database without
    overwriting existing entries. New technologies require a corresponding
    entry in tech_to_category.
    """
    if not DORKS_JSON_PATH.exists():
        return {}
    try:
        with open(DORKS_JSON_PATH, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError, TypeError) as exc:
        print(f"Warning: Failed to load dorks.json ({exc}). Using defaults only.")
        return {}


def _load_noise_blocklist() -> Set[str]:
    """Load optional custom noise domain blocklist.

    Expects a text file (noise_domains.txt by default) with one domain
    or keyword per line. Lines starting with # are treated as comments.
    Domains are normalized (lowercased, protocol/www stripped). The
    returned set is merged with DEFAULT_NOISE_DOMAINS.
    """
    if not NOISE_BLOCKLIST_PATH.exists():
        return set()
    try:
        noise: Set[str] = set()
        with open(NOISE_BLOCKLIST_PATH, encoding="utf-8") as f:
            for raw_line in f:
                line = raw_line.strip()
                if line and not line.startswith("#"):
                    domain = (
                        line.lower()
                        .replace("https://", "")
                        .replace("http://", "")
                        .replace("www.", "")
                        .rstrip("/")
                    )
                    if domain:
                        noise.add(domain)
        return noise
    except (OSError, UnicodeDecodeError) as exc:
        print(
            f"Warning: Failed to load {NOISE_BLOCKLIST_PATH} ({exc}). "
            "Using defaults only."
        )
        return set()


def validate_dork_database(db: Optional[Dict[str, Any]] = None) -> None:
    """Validate dork database for structure, types and consistency.

    Used at import time (and in tests). This powers the validation tests
    that allow community PRs to safely add new dorks, techs or categories.
    Raises clear ValueError messages on any problem.
    """
    if db is None:
        db = get_dork_db()

    if not isinstance(db, dict):
        raise ValueError("Dork DB must be a dictionary")

    categories: Dict[str, Any] = db.get("categories", {})
    if not categories or not isinstance(categories, dict):
        raise ValueError("'categories' must be a non-empty dict")

    dorks_dict: Dict[str, Any] = db.get("dorks", {})
    if not dorks_dict or not isinstance(dorks_dict, dict):
        raise ValueError("'dorks' must be a non-empty dict")

    tech_map: Dict[str, str] = db.get("tech_to_category", {})
    if not tech_map or not isinstance(tech_map, dict):
        raise ValueError("'tech_to_category' mapping must be a non-empty dict")

    # Validate categories
    for cat_id, cat_data in categories.items():
        try:
            Category.model_validate(cat_data)
        except ValidationError as exc:
            raise ValueError(f"Invalid category '{cat_id}': {exc}") from exc

    # Validate mapping references real categories
    valid_categories = set(categories.keys())
    for tech, category in tech_map.items():
        if category not in valid_categories:
            raise ValueError(
                f"tech_to_category maps '{tech}' to unknown category '{category}'. "
                f"Known: {sorted(valid_categories)}"
            )

    # Validate every dork pattern (structure, Pydantic model, engine).
    # Engine check moved before Pydantic so "Invalid engine" errors surface
    # first (satisfies test_validation_fails_on_bad_engine even for unmapped tech).
    valid_engines = {"google", "bing", "duckduckgo", "baidu", "yandex"}
    for tech, pattern_list in dorks_dict.items():
        if not isinstance(pattern_list, list) or len(pattern_list) == 0:
            raise ValueError(f"Tech '{tech}' must have at least one dork pattern (list)")
        for i, raw_pattern in enumerate(pattern_list):
            if not isinstance(raw_pattern, dict) or "signature" not in raw_pattern:
                raise ValueError(f"Pattern {i} for '{tech}' must be dict with 'signature'")
            eng = raw_pattern.get("engine", "google")
            if eng not in valid_engines:
                raise ValueError(
                    f"Invalid engine '{eng}' for '{tech}' pattern {i}. "
                    f"Valid: {sorted(valid_engines)}"
                )
            try:
                DorkPattern.model_validate(raw_pattern)
            except ValidationError as exc:
                raise ValueError(
                    f"Invalid dork pattern for '{tech}' at index {i}: {exc}"
                ) from exc

    # Validate all dork techs have a mapping entry
    for tech in dorks_dict:
        if tech not in tech_map:
            raise ValueError(f"Tech '{tech}' not present in tech_to_category mapping")


def get_dork_db() -> Dict[str, Any]:
    """Return the active (validated, deeply-merged) dork database.

    Merging and validation happen at import time so community extensions
    via dorks.json are immediately checked.
    """
    return DORK_DB


def get_search_engines() -> List[Dict[str, str]]:
    """Return configured search engines with rate-limit hints."""
    return SEARCH_ENGINES


def get_llm_config() -> Dict[str, Any]:
    """Return configuration for the local LLM (Ollama) dork generator.

    The helper in dorks.py uses these settings. Users can change the
    defaults directly in this file or extend the function in the future
    to read from environment variables.
    """
    return OLLAMA_CONFIG.copy()


def get_alert_config() -> Dict[str, Any]:
    """Return a copy of the alert configuration (SMTP, webhook, cooldown).

    Used by AlertScheduler when delivering email or webhook notifications
    for freshly discovered domains.
    """
    return copy.deepcopy(ALERT_CONFIG)


def get_db_path() -> Path:
    """Return the path to the SQLite database file.

    The file is created automatically by DiscoveryStore on first use.
    """
    return DB_PATH


def get_big_brand_keywords() -> Set[str]:
    """Return set of big-brand keywords used by relevance scoring.

    Smaller independent sites (domains that do not contain any of these
    keywords) receive significantly higher relevance scores.
    """
    return BIG_BRAND_KEYWORDS.copy()


def get_backoff_config() -> Dict[str, Any]:
    """Return backoff settings used by SearchClient for retries on rate-limit
    or transient errors. Full jitter (random between 0 and current backoff)
    is applied by default to spread retries and avoid engine blocks.
    """
    return BACKOFF_CONFIG.copy()


def get_noise_domains() -> Set[str]:
    """Return copy of the noise domain blocklist (defaults + custom from file).

    The blocklist is loaded once at import time from noise_domains.txt (or
    the NOISE_BLOCKLIST_PATH environment variable). One normalized domain/keyword
    per line; # comments are supported. Used by is_noise_domain() for
    hard filtering of marketplaces and other low-value results.
    """
    return NOISE_DOMAINS.copy()


DORK_DB: Dict[str, Any] = _deep_merge(DEFAULT_DORK_DB, _load_json_override())
validate_dork_database(DORK_DB)
NOISE_DOMAINS: Set[str] = DEFAULT_NOISE_DOMAINS.union(_load_noise_blocklist())
