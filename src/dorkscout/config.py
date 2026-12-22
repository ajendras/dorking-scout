"""Dork Scout configuration using Pydantic settings.

Central place for all defaults, environment variable mappings, dork database,
and helper functions like get_user_agent(), get_alert_config(), load_dorks().
"""

import json
import random
from copy import deepcopy
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Default user agents - rotated to reduce chance of being blocked
DEFAULT_USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:132.0) Gecko/20100101 Firefox/132.0",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10.15; rv:132.0) Gecko/20100101 Firefox/132.0",
]

class DorkScoutSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_ignore_empty=True,
        extra="ignore",
        populate_by_name=True,
    )

    db_path: Path = Field(default=Path("./dorkscout.db"), alias="DB_PATH")
    dorks_json_path: Path = Field(default=Path("dorks.json"), alias="DORKS_JSON_PATH")
    noise_domains_path: Optional[Path] = Field(default=None, alias="NOISE_DOMAINS_PATH")
    search_engines: List[str] = Field(
        default_factory=lambda: ["google", "bing", "duckduckgo", "baidu", "yandex"]
    )
    ollama_base_url: str = Field(
        default="http://localhost:11434", alias="OLLAMA_BASE_URL"
    )
    ollama_model: str = Field(default="llama3.2", alias="OLLAMA_MODEL")
    timeout: float = Field(default=15.0, alias="SEARCH_TIMEOUT")
    user_agents: List[str] = Field(
        default_factory=lambda: DEFAULT_USER_AGENTS, alias="USER_AGENTS"
    )
    proxy: Optional[str] = Field(default=None, alias="PROXY_URL")
    big_brand_keywords: List[str] = Field(
        default_factory=lambda: [
            "amazon", "etsy", "ebay", "alibaba", "shopify", "walmart",
            "target", "bestbuy", "paypal", "stripe.com", "facebook.com"
        ]
    )
    enable_api_key_auth: bool = Field(default=False, alias="ENABLE_API_KEY_AUTH")
    dorkscout_api_key: Optional[str] = Field(default=None, alias="DORKSCOUT_API_KEY")
    telegram_bot_token: Optional[str] = Field(default=None, alias="TELEGRAM_BOT_TOKEN")

    @model_validator(mode="after")
    def validate_paths(self) -> "DorkScoutSettings":
        if isinstance(self.db_path, str):
            self.db_path = Path(self.db_path)
        if isinstance(self.dorks_json_path, str):
            self.dorks_json_path = Path(self.dorks_json_path)
        return self


settings = DorkScoutSettings()


def get_user_agent() -> str:
    """Return a random User-Agent from the configured list.

    Used by SearchClient to set headers for each request. Can be overridden
    via USER_AGENTS environment variable (comma-separated list).
    """
    agents = settings.user_agents or DEFAULT_USER_AGENTS
    return random.choice(agents)


def get_alert_config() -> Dict[str, Any]:
    """Return deep copy of alert configuration (SMTP, webhook, telegram)."""
    config = {
        "smtp": {
            "enabled": False,
            "host": "smtp.example.com",
            "port": 587,
            "user": "",
            "password": "",
            "from": "dorkscout@example.com",
            "to": [],
        },
        "webhook": {
            "enabled": False,
            "url": "",
            "headers": {},
            "format": "slack",
        },
        "telegram": {
            "enabled": bool(settings.telegram_bot_token),
            "bot_token": settings.telegram_bot_token,
            "parse_mode": "HTML",
        },
    }
    return deepcopy(config)


# The built-in dork database (curated high-signal patterns)
DEFAULT_DORK_DB: Dict[str, Any] = {
    "payment_gateways": {
        "Stripe": [
            {"pattern": '"powered by stripe" OR "checkout.stripe.com" OR "stripe.com"', "engine": "google"},
            {"pattern": 'inurl:stripe intitle:"checkout"', "engine": "bing"},
        ],
        "PayPal": [
            {"pattern": '"powered by paypal" OR "paypal.com/checkout"', "engine": "google"},
        ],
    },
    "platforms": {
        "Shopify": [
            {"pattern": '"powered by shopify" OR ".myshopify.com"', "engine": "google"},
        ],
        "WordPress": [
            {"pattern": '"wordpress.com" OR "wp-content"', "engine": "google"},
        ],
    },
    "niches": {
        "coffee": [
            {"pattern": '"coffee" intitle:"shop" -site:amazon.com', "engine": "google"},
        ],
    },
    "documents": {
        "reports": [
            {"pattern": 'filetype:pdf intitle:"financial report" OR "annual report"', "engine": "google"},
        ],
    },
    "tech_to_category": {
        "Stripe": "payment_gateways",
        "PayPal": "payment_gateways",
        "Shopify": "platforms",
        "WordPress": "platforms",
    },
}


def validate_dork_database(dorks_db: Dict[str, Any]) -> None:
    """Validate that the dork database has required structure."""
    required = ["payment_gateways", "platforms", "niches", "tech_to_category"]
    for key in required:
        if key not in dorks_db:
            raise ValueError(f"Missing required key in dork database: {key}")
    for tech, cat in dorks_db.get("tech_to_category", {}).items():
        if cat not in dorks_db:
            raise ValueError(f"Invalid category {cat} for tech {tech}")


@lru_cache(maxsize=1)
def load_dorks() -> Dict[str, Any]:
    """Load dorks from DEFAULT_DORK_DB and deep-merge any custom dorks.json."""
    dorks = deepcopy(DEFAULT_DORK_DB)
    path = settings.dorks_json_path
    if path.exists():
        try:
            with open(path, encoding="utf-8") as f:
                custom_dorks: Dict = json.load(f)
            for category, tech_dict in custom_dorks.items():
                if category not in dorks:
                    dorks[category] = {}
                if isinstance(tech_dict, dict):
                    for tech, pattern_list in tech_dict.items():
                        if tech not in dorks[category]:
                            dorks[category][tech] = []
                        if isinstance(pattern_list, list):
                            dorks[category][tech].extend(pattern_list)
            if "tech_to_category" in custom_dorks:
                dorks["tech_to_category"].update(custom_dorks["tech_to_category"])
        except Exception as e:  # pragma: no cover
            print(f"Warning: Could not load custom dorks from {path}: {e}")
    validate_dork_database(dorks)
    return dorks


@lru_cache(maxsize=64)
def get_dorks(tech: Optional[str] = None, category: Optional[str] = None) -> List[Dict[str, Any]]:
    """Get dork patterns for a specific tech or all in a category."""
    db = load_dorks()
    result = []
    if tech and tech in db.get("tech_to_category", {}):
        cat = db["tech_to_category"][tech]
        if cat in db and tech in db[cat]:
            for p in db[cat][tech]:
                result.append({"tech": tech, "category": cat, **p})
    elif category and category in db:
        for t, patterns in db[category].items():
            for p in patterns:
                result.append({"tech": t, "category": category, **p})
    return result


def get_tech_to_category() -> Dict[str, str]:
    """Return mapping from technology to its category."""
    return load_dorks().get("tech_to_category", {})


def get_category_choices() -> List[Dict[str, Any]]:
    """Return list of categories for use in CLI/UI."""
    db = load_dorks()
    return [
        {"id": cat, "name": cat.replace("_", " ").title(), "count": len(techs)}
        for cat, techs in db.items()
        if isinstance(techs, dict) and cat != "tech_to_category"
    ]


def list_all_techs() -> List[str]:
    """List all supported technologies."""
    mapping = get_tech_to_category()
    return sorted(mapping.keys())


def get_dork_summary() -> Dict[str, Any]:
    """Return summary of dorks per category for list command."""
    db = load_dorks()
    summary = {}
    for cat, items in db.items():
        if isinstance(items, dict) and cat != "tech_to_category":
            count = sum(len(v) for v in items.values() if isinstance(v, list))
            summary[cat] = {"tech_count": len(items), "dork_count": count}
    return summary


def get_tech_choices_for_category(category: str) -> List[str]:
    """Get technologies in a given category."""
    db = load_dorks()
    if category in db and isinstance(db[category], dict):
        return list(db[category].keys())
    return []


# generate_dorks_for_tech is implemented in dorks.py (async Ollama call)
