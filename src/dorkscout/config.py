"""Configuration and curated dork database for Dork Scout.

Now powered by Pydantic BaseSettings for robust validation, type hints,
environment variable support (DORKSCOUT_* prefix), and .env files.
Nested models for Ollama, alerts, and per-engine settings.
The CONFIG.md section is auto-generated from model field metadata.
All previous constants and helper functions are preserved for
full backward compatibility.
"""

import copy
import json
import os
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx
from pydantic import BaseModel, Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from .models import Category, DorkPattern

ROOT_DIR = Path(__file__).resolve().parent.parent.parent


class OllamaSettings(BaseModel):
    """Ollama configuration for LLM-based dork generation."""

    url: str = Field(
        default="http://localhost:11434/api",
        description="Base URL for the Ollama REST API",
    )
    model: str = Field(
        default="llama3.2",
        description="Model name to use for generating dorks (must be pulled locally)",
    )
    timeout: int = Field(
        default=30,
        ge=5,
        le=120,
        description="Request timeout in seconds for Ollama calls",
    )


class SmtpSettings(BaseModel):
    """SMTP settings for email alerts."""

    host: str = Field(default="smtp.gmail.com", description="SMTP server hostname")
    port: int = Field(default=587, ge=1, le=65535, description="SMTP server port")
    user: Optional[str] = Field(default=None, description="SMTP authentication username")
    password: Optional[str] = Field(
        default=None, description="SMTP authentication password"
    )
    from_email: str = Field(
        default="alerts@dorkscout.local",
        description="Sender email address used in alert messages",
    )


class TelegramSettings(BaseModel):
    """Telegram settings for bot-based alerts."""

    bot_token: str = Field(
        default="",
        description="Telegram bot token obtained from @BotFather",
    )
    parse_mode: str = Field(
        default="HTML",
        description="Parse mode for Telegram messages (HTML or Markdown)",
    )


class AlertSettings(BaseModel):
    """Alert delivery configuration."""

    smtp: SmtpSettings = Field(default_factory=SmtpSettings)
    webhook: Dict[str, Any] = Field(
        default_factory=dict, description="Default webhook payload templates"
    )
    telegram: TelegramSettings = Field(default_factory=TelegramSettings)


class EngineConfig(BaseModel):
    """Per-search-engine configuration."""

    timeout: float = Field(
        default=10.0, ge=1.0, le=30.0, description="HTTP timeout for this engine"
    )
    user_agent: str = Field(
        default=(
            "Mozilla/5.0 (compatible; DorkScoutBot/0.1; "
            "+https://github.com/ajendras/dorking-scout)"
        ),
        description="Custom User-Agent string for this engine",
    )


class Settings(BaseSettings):
    """Main Dork Scout settings with Pydantic validation.

    All options can be overridden via environment variables using the
    DORKSCOUT_ prefix (e.g. DORKSCOUT_DB_PATH=/data/dorkscout.db) or
    a .env file. Nested settings use double-underscore (OLLAMA__URL).
    """

    model_config = SettingsConfigDict(
        env_prefix="DORKSCOUT_",
        env_file=".env",
        env_ignore_empty=True,
        extra="ignore",
    )

    dorks_json_path: Path = Field(
        default=ROOT_DIR / "dorks.json",
        description=(
            "Path to optional dorks.json that is deep-merged with built-in defaults. "
            "New techs and patterns are added; duplicates are skipped."
        ),
    )
    db_path: Path = Field(
        default=ROOT_DIR / "dorkscout.db",
        description="Path to SQLite database (history, domains, schedules, cache)",
    )
    noise_blocklist_path: Path = Field(
        default=ROOT_DIR / "noise_domains.txt",
        description=(
            "Path to custom noise domain blocklist (one domain per line). "
            "Used for deduplication."
        ),
    )
    metadata_ttl_days: int = Field(
        default=7,
        ge=1,
        le=30,
        description="TTL (days) for cached domain age / SSL metadata",
    )
    enable_api_key_auth: bool = Field(
        default=False,
        description="Enable API key protection on all /api/* endpoints",
    )
    api_key: str = Field(
        default="change-this-to-a-secure-random-key-32-chars-min",
        min_length=16,
        description="Secret key required when API auth is enabled",
    )
    ollama: OllamaSettings = Field(
        default_factory=OllamaSettings,
        description="Configuration for local Ollama LLM helper",
    )
    alert: AlertSettings = Field(
        default_factory=AlertSettings,
        description="Configuration for email, webhook and Telegram alerts",
    )
    big_brand_keywords: List[str] = Field(
        default_factory=lambda: [
            "amazon",
            "etsy",
            "ebay",
            "alibaba",
            "shopify",
            "walmart",
            "target",
            "bestbuy",
            "paypal",
            "stripe.com",
            "squareup.com",
            "facebook.com",
            "instagram.com",
        ],
        description=(
            "Keywords that penalize relevance score for large marketplaces/brands"
        ),
    )
    search_engines: List[str] = Field(
        default=["google", "bing", "duckduckgo", "baidu", "yandex"],
        description="Ordered list of search engines to query",
    )
    engine_configs: Dict[str, EngineConfig] = Field(
        default_factory=dict,
        description="Per-engine timeout and User-Agent settings",
    )

    @model_validator(mode="after")
    def populate_engine_configs(self) -> "Settings":
        """Ensure every declared engine has a config object."""
        if not self.engine_configs:
            self.engine_configs = {
                engine: EngineConfig() for engine in self.search_engines
            }
        return self

    def get_engine_timeout(self, engine: str) -> float:
        """Return timeout for a given engine (falls back to default)."""
        cfg = self.engine_configs.get(engine) or EngineConfig()
        return cfg.timeout

    def get_engine_user_agent(self, engine: str) -> str:
        """Return User-Agent for a given engine (falls back to default)."""
        cfg = self.engine_configs.get(engine) or EngineConfig()
        return cfg.user_agent


# Global singleton (created once, validates on import)
settings = Settings()

# Backward-compatible constants (preserves existing style and public API)
DORKS_JSON_PATH = settings.dorks_json_path
DB_PATH = settings.db_path
NOISE_BLOCKLIST_PATH = settings.noise_blocklist_path
METADATA_TTL_DAYS = settings.metadata_ttl_days
ENABLE_API_KEY_AUTH = settings.enable_api_key_auth
API_KEY = settings.api_key
OLLAMA_CONFIG = {
    "url": settings.ollama.url,
    "model": settings.ollama.model,
    "timeout": settings.ollama.timeout,
}
ALERT_CONFIG = {
    "smtp": {
        "host": settings.alert.smtp.host,
        "port": settings.alert.smtp.port,
        "user": settings.alert.smtp.user,
        "password": settings.alert.smtp.password,
        "from": settings.alert.smtp.from_email,
    },
    "webhook": settings.alert.webhook,
    "telegram": {
        "bot_token": settings.alert.telegram.bot_token,
        "parse_mode": settings.alert.telegram.parse_mode,
    },
}
BIG_BRAND_KEYWORDS = settings.big_brand_keywords


# Embedded production-ready defaults. These are realistic, tested dorks
# that avoid common noise (marketplaces, corporate sites) and work with
# all supported engines. Community contributions must pass validation.
DEFAULT_DORK_DB: Dict[str, Any] = {
    "categories": {
        "payment_gateways": {
            "name": "Payment Gateways",
            "description": "Discover sites using specific payment processors",
            "techs": {
                "Stripe": {
                    "dorks": [
                        {"pattern": '"powered by stripe"', "engine": "google"},
                        {"pattern": "checkout.stripe.com", "engine": "google"},
                        {"pattern": "stripe.com/checkout", "engine": "bing"},
                    ]
                },
                "PayPal": {
                    "dorks": [
                        {"pattern": '"powered by paypal"', "engine": "google"},
                        {"pattern": "paypal.com/checkout", "engine": "google"},
                    ]
                },
                "Braintree": {
                    "dorks": [
                        {"pattern": "braintree", "engine": "google"},
                    ]
                },
            },
        },
        "platforms": {
            "name": "Platforms & CMS",
            "description": "Common web platforms and content management systems",
            "techs": {
                "Shopify": {
                    "dorks": [
                        {"pattern": ".myshopify.com", "engine": "google"},
                        {"pattern": '"powered by shopify"', "engine": "google"},
                    ]
                },
                "WordPress": {
                    "dorks": [
                        {"pattern": "/wp-content/", "engine": "google"},
                        {"pattern": "wordpress", "engine": "bing"},
                    ]
                },
                "WooCommerce": {
                    "dorks": [
                        {"pattern": "woocommerce", "engine": "google"},
                    ]
                },
                "Laravel": {
                    "dorks": [
                        {"pattern": "laravel", "engine": "google"},
                    ]
                },
            },
        },
        "niches": {
            "name": "Product Niches",
            "description": "Narrow vertical product and service searches",
            "techs": {
                "Coffee": {
                    "dorks": [
                        {
                            "pattern": 'coffee shop -inurl:(amazon|etsy|shopify)',
                            "engine": "google",
                        },
                    ]
                },
            },
        },
        "documents": {
            "name": "Documents",
            "description": "OSINT-style document hunting with advanced operators",
            "techs": {
                "Reports": {
                    "dorks": [
                        {
                            "pattern": 'filetype:pdf intitle:"financial report" OR intitle:"annual report"',
                            "engine": "google",
                        },
                        {"pattern": 'intitle:"resume" filetype:pdf', "engine": "bing"},
                    ]
                },
            },
        },
    },
    "tech_to_category": {
        "Stripe": "payment_gateways",
        "PayPal": "payment_gateways",
        "Braintree": "payment_gateways",
        "Shopify": "platforms",
        "WordPress": "platforms",
        "WooCommerce": "platforms",
        "Laravel": "platforms",
        "Coffee": "niches",
        "Reports": "documents",
    },
}


def get_config_docs() -> str:
    """Auto-generate markdown documentation from the Pydantic Settings model.

    Used to keep the CONFIG.md section in sync with code.
    """
    lines = [
        "## Auto-generated Configuration Reference\n",
        "Generated from `DorkScoutSettings` (Pydantic `BaseSettings`). ",
        "All fields support validation, type coercion and environment variables.\n\n",
        "| Setting | Environment Variable | Type | Default | Description |\n",
        "|---------|----------------------|------|---------|-------------|\n",
    ]

    for name, field in Settings.model_fields.items():
        if name in ("engine_configs",):  # nested and derived
            continue
        env_var = f"DORKSCOUT_{name.upper()}"
        ann = field.annotation
        type_name = getattr(ann, "__name__", str(ann)).replace("typing.", "")
        default = field.default
        if callable(getattr(field, "default_factory", None)):
            default = "<factory>"
        elif default is ...:
            default = "required"
        desc = (field.description or "").replace("\n", " ")
        lines.append(
            f"| `{name}` | `{env_var}` | `{type_name}` | `{default}` | {desc} |\n"
        )

    lines.append(
        "\n**Nested settings** (example): `DORKSCOUT_OLLAMA__URL`, "
        "`DORKSCOUT_ALERT__SMTP__HOST`, `DORKSCOUT_ALERT__TELEGRAM__BOT_TOKEN`.\n"
    )
    lines.append(
        "\nSee `Settings` class in `src/dorkscout/config.py` for full model "
        "and validators.\n"
    )
    return "".join(lines)


def is_api_auth_enabled() -> bool:
    """Return whether API key authentication is required."""
    return ENABLE_API_KEY_AUTH


def get_api_key() -> str:
    """Return the configured API key."""
    return API_KEY


def get_search_engines() -> List[str]:
    """Return the list of enabled search engines."""
    return settings.search_engines


def get_engine_timeout(engine: str) -> float:
    """Return per-engine HTTP timeout (from settings)."""
    return settings.get_engine_timeout(engine)


def get_engine_user_agent(engine: str) -> str:
    """Return per-engine User-Agent (from settings)."""
    return settings.get_engine_user_agent(engine)


def get_alert_config() -> Dict[str, Any]:
    """Return a deep copy of alert configuration for safe use by scheduler/API."""
    return copy.deepcopy(ALERT_CONFIG)


def validate_dork_database(db: Dict[str, Any]) -> None:
    """Validate structure using Pydantic models from models.py."""
    for cat_name, cat_data in db.get("categories", {}).items():
        # Minimal validation – full shape is enforced by Category model
        Category.model_validate(
            {
                "name": cat_name,
                "description": cat_data.get("description", ""),
                **cat_data,
            }
        )
    tech_to_cat = db.get("tech_to_category", {})
    for tech, cat in tech_to_cat.items():
        if cat not in db.get("categories", {}):
            raise ValueError(f"tech_to_category maps {tech} to unknown category {cat}")


def load_dorks() -> Dict[str, Any]:
    """Load (and deep-merge) dork database from optional JSON file.

    Returns a validated copy of DEFAULT_DORK_DB merged with any custom
    definitions from DORKS_JSON_PATH.
    """
    db = copy.deepcopy(DEFAULT_DORK_DB)
    if DORKS_JSON_PATH.exists():
        try:
            with open(DORKS_JSON_PATH, encoding="utf-8") as f:
                custom = json.load(f)
            # Deep merge categories and techs
            for cat_name, cat_data in custom.get("categories", {}).items():
                if cat_name not in db["categories"]:
                    db["categories"][cat_name] = cat_data
                    continue
                for tech_name, tech_data in cat_data.get("techs", {}).items():
                    if tech_name not in db["categories"][cat_name].get("techs", {}):
                        db["categories"][cat_name].setdefault("techs", {})[
                            tech_name
                        ] = tech_data
                        continue
                    existing = db["categories"][cat_name]["techs"][tech_name].setdefault(
                        "dorks", []
                    )
                    for new_dork in tech_data.get("dorks", []):
                        if new_dork not in existing:
                            existing.append(new_dork)
            # Merge tech-to-category mappings
            for tech, cat in custom.get("tech_to_category", {}).items():
                db.setdefault("tech_to_category", {})[tech] = cat
        except Exception as exc:  # pylint: disable=broad-except
            print(f"Warning: failed to load custom dorks from {DORKS_JSON_PATH}: {exc}")

    validate_dork_database(db)
    return db


def get_dorks(
    category: Optional[str] = None, tech: Optional[str] = None
) -> List[DorkPattern]:
    """Return DorkPattern objects for a category or specific technology.

    Exactly one of category or tech should be supplied.
    """
    if category and tech:
        raise ValueError("Provide either category or tech, not both")
    db = load_dorks()
    patterns: List[DorkPattern] = []
    if tech:
        cat = db.get("tech_to_category", {}).get(tech)
        if not cat or cat not in db.get("categories", {}):
            raise ValueError(f"Unknown technology: {tech}")
        tech_data = (
            db["categories"][cat].get("techs", {}).get(tech, {}).get("dorks", [])
        )
        for d in tech_data:
            patterns.append(
                DorkPattern(
                    pattern=d["pattern"],
                    engine=d["engine"],
                    tech=tech,
                    category=cat,
                )
            )
    elif category:
        cat_data = db.get("categories", {}).get(category, {})
        for t_name, t_data in cat_data.get("techs", {}).items():
            for d in t_data.get("dorks", []):
                patterns.append(
                    DorkPattern(
                        pattern=d["pattern"],
                        engine=d["engine"],
                        tech=t_name,
                        category=category,
                    )
                )
    else:
        # all dorks (used by some CLI paths)
        for cat_name, cat_data in db.get("categories", {}).items():
            for t_name, t_data in cat_data.get("techs", {}).items():
                for d in t_data.get("dorks", []):
                    patterns.append(
                        DorkPattern(
                            pattern=d["pattern"],
                            engine=d["engine"],
                            tech=t_name,
                            category=cat_name,
                        )
                    )
    return patterns


def build_query(dork: DorkPattern, term: str = "") -> str:
    """Build a precise search query.

    Automatically quotes the additional term (unless it already contains
    quotes or advanced operators) while preserving any existing operators
    in the dork pattern.
    """
    pattern = dork.pattern.strip()
    if not term:
        return pattern
    term = term.strip()
    # Quote term unless it already looks quoted or uses operators
    if not (term.startswith('"') and term.endswith('"')) and not any(
        op in term for op in (":", "intitle:", "inurl:", "filetype:", " ")
    ):
        term = f'"{term}"'
    # If pattern already contains boolean operators keep simple concatenation
    if any(op in pattern.upper() for op in (" OR ", " AND ", "|")):
        return f"{pattern} {term}"
    return f"{pattern} {term}"


async def generate_dorks_for_tech(
    tech_name: str,
    category: Optional[str] = None,
    num_dorks: int = 4,
) -> List[DorkPattern]:
    """Generate high-quality dork patterns for unknown tech using local Ollama.

    Falls back to a generic pattern if Ollama is unavailable.
    Returned objects are fully validated Pydantic models.
    """
    prompt = (
        f"Generate exactly {num_dorks} realistic, high-signal Google/Bing dork "
        f"patterns for technology '{tech_name}'. Focus on unique independent "
        f"sites. Return ONLY a JSON array of objects with keys 'pattern' and "
        f"'engine' (valid engines: google|bing|duckduckgo|baidu|yandex). "
        f"Example: [{{\"pattern\": \"inurl:admin {tech_name.lower()}\", "
        f"\"engine\": \"google\"}}]"
    )
    try:
        async with httpx.AsyncClient() as client:
            response = await client.post(
                f"{settings.ollama.url}/generate",
                json={
                    "model": settings.ollama.model,
                    "prompt": prompt,
                    "stream": False,
                },
                timeout=settings.ollama.timeout,
            )
            response.raise_for_status()
            data = response.json()
            text = data.get("response", "")
            # Extract JSON array from LLM output (LLMs sometimes add prose)
            match = re.search(r"\[.*\]", text, re.DOTALL)
            if match:
                generated = json.loads(match.group())
                patterns = []
                for item in generated[:num_dorks]:
                    item.setdefault("engine", "google")
                    item["tech"] = tech_name
                    item["category"] = category or "platforms"
                    patterns.append(DorkPattern.model_validate(item))
                return patterns
    except Exception as exc:  # pylint: disable=broad-except
        print(f"Ollama unavailable, using fallback dork for {tech_name}: {exc}")

    # Fallback generic pattern
    fallback = f'"powered by {tech_name.lower()}" OR "inurl:{tech_name.lower()}"'
    return [
        DorkPattern(
            pattern=fallback,
            engine="google",
            tech=tech_name,
            category=category or "platforms",
        )
    ]


def list_all_techs() -> List[str]:
    """Return every technology present in the (merged) dork database."""
    db = load_dorks()
    return sorted(db.get("tech_to_category", {}).keys())


def get_category_choices() -> List[Dict[str, str]]:
    """Return list of category options suitable for CLI/UI dropdowns."""
    db = load_dorks()
    return [
        {"value": name, "label": data.get("name", name.title())}
        for name, data in db.get("categories", {}).items()
    ]


def get_tech_choices_for_category(category: str) -> List[Dict[str, str]]:
    """Return technologies belonging to a specific category."""
    db = load_dorks()
    cat = db.get("categories", {}).get(category, {})
    return [{"value": t, "label": t} for t in cat.get("techs", {}).keys()]


def get_dork_summary() -> Dict[str, Dict[str, Any]]:
    """Return summary of categories, tech counts and total dorks per category."""
    db = load_dorks()
    summary: Dict[str, Dict[str, Any]] = {}
    for cat_name, cat in db.get("categories", {}).items():
        dork_count = 0
        techs = cat.get("techs", {})
        for tech_data in techs.values():
            dork_count += len(tech_data.get("dorks", []))
        summary[cat_name] = {
            "name": cat.get("name", cat_name.title()),
            "tech_count": len(techs),
            "dork_count": dork_count,
        }
    return summary


__all__ = [
    "settings",
    "Settings",
    "get_config_docs",
    "DEFAULT_DORK_DB",
    "load_dorks",
    "get_dorks",
    "build_query",
    "generate_dorks_for_tech",
    "list_all_techs",
    "get_category_choices",
    "get_tech_choices_for_category",
    "get_dork_summary",
    "get_search_engines",
    "get_engine_timeout",
    "get_engine_user_agent",
    "is_api_auth_enabled",
    "get_api_key",
    "get_alert_config",
    "DORKS_JSON_PATH",
    "DB_PATH",
    "NOISE_BLOCKLIST_PATH",
    "METADATA_TTL_DAYS",
    "ENABLE_API_KEY_AUTH",
    "API_KEY",
    "OLLAMA_CONFIG",
    "ALERT_CONFIG",
    "BIG_BRAND_KEYWORDS",
    "validate_dork_database",
]
