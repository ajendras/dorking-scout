"""Dork database, loading, query building and LLM generation helper.

All heavy logic is kept here; configuration (including the restored
OLLAMA_CONFIG after the Pydantic migration) lives in config.py.
"""

import asyncio
import json
from typing import Any, Dict, List, Optional

import httpx

from .config import (
    DEFAULT_DORK_DB,
    OLLAMA_CONFIG,
    load_dorks,
    validate_dork_database,
)
from .models import DorkPattern


def get_dorks(
    category: Optional[str] = None, tech: Optional[str] = None
) -> List[DorkPattern]:
    """Return validated DorkPattern objects for a category or tech.

    If both are None, returns patterns for all technologies.
    """
    db = load_dorks()
    dork_dict = db.get("dorks", {})

    if tech:
        raw = dork_dict.get(tech, [])
        return [DorkPattern.model_validate(p) for p in raw]

    if category:
        t2c = db.get("tech_to_category", {})
        matching_techs = [t for t, c in t2c.items() if c == category]
        raw = []
        for t in matching_techs:
            raw.extend(dork_dict.get(t, []))
        return [DorkPattern.model_validate(p) for p in raw]

    # all patterns
    raw = []
    for patterns in dork_dict.values():
        raw.extend(patterns)
    return [DorkPattern.model_validate(p) for p in raw]


def build_query(dork: DorkPattern, term: str = "") -> str:
    """Build a search query, automatically quoting the term when needed.

    Advanced operators (filetype:, intitle:, inurl:, OR, etc.) are
    preserved; the term is only quoted if it is not already.
    """
    pattern = dork.pattern.strip()
    if not term:
        return pattern

    cleaned_term = term.strip()
    # do not quote if it already looks like a complex operator expression
    if '"' in cleaned_term or any(
        op in cleaned_term for op in (":", "OR", "AND", "-", "site:", "inurl:")
    ):
        return f"{pattern} {cleaned_term}"

    quoted = f'"{cleaned_term}"'
    return f"{pattern} {quoted}".strip()


async def generate_dorks_for_tech(
    tech_name: str,
    category: Optional[str] = None,
    num_dorks: int = 4,
) -> List[DorkPattern]:
    """Generate high-quality dorks for an unknown technology using Ollama.

    Falls back to a generic pattern if Ollama is unavailable.
    """
    if not OLLAMA_CONFIG.get("base_url"):
        return _generic_fallback(tech_name, category or "platforms", num_dorks)

    prompt = (
        f"Generate exactly {num_dorks} high-signal Google/Bing dorks for "
        f"the technology named '{tech_name}'. Return ONLY a valid JSON "
        f"array of objects, each with keys: pattern, engine (one of "
        f"google|bing|duckduckgo|baidu|yandex), category. Use advanced "
        f"operators where appropriate. Example output: "
        f'[{{"pattern": "\\"powered by {tech_name}\\"", '
        f'"engine": "google", "category": "{category or "platforms"}"}}]'
    )

    try:
        async with httpx.AsyncClient(
            timeout=OLLAMA_CONFIG["timeout"]
        ) as client:
            resp = await client.post(
                f"{OLLAMA_CONFIG['base_url']}/api/generate",
                json={
                    "model": OLLAMA_CONFIG["model"],
                    "prompt": prompt,
                    "format": "json",
                    "stream": False,
                },
            )
            resp.raise_for_status()
            data = resp.json()
            response_text = data.get("response", "[]").strip()
            generated = json.loads(response_text)
            if isinstance(generated, dict):
                generated = [generated]

            patterns = []
            for item in generated[:num_dorks]:
                item.setdefault("category", category or "platforms")
                patterns.append(DorkPattern.model_validate(item))
            return patterns
    except Exception:  # pylint: disable=broad-except
        return _generic_fallback(tech_name, category or "platforms", num_dorks)


def _generic_fallback(
    tech_name: str, category: str, num_dorks: int
) -> List[DorkPattern]:
    """Simple fallback when LLM is unavailable."""
    base = f'"{tech_name.lower()}"'
    return [
        DorkPattern(
            pattern=f'{base} ("powered by" OR inurl:admin OR intitle:dashboard)',
            engine="google",
            category=category,
        )
        for _ in range(num_dorks)
    ]


def list_all_techs() -> List[str]:
    """Return every technology that has at least one dork."""
    db = load_dorks()
    return sorted(db.get("dorks", {}).keys())


def get_tech_to_category() -> Dict[str, str]:
    """Return mapping from technology name to its category."""
    db = load_dorks()
    return db.get("tech_to_category", {})


def get_category_choices() -> List[Dict[str, str]]:
    """Return list of category metadata for UI/CLI prompts."""
    db = load_dorks()
    cats = db.get("categories", {})
    return [
        {
            "id": cid,
            "name": data.get("name", cid),
            "icon": data.get("icon", "🔎"),
            "description": data.get("description", ""),
        }
        for cid, data in cats.items()
    ]


def get_tech_choices_for_category(category: str) -> List[str]:
    """Return technologies belonging to a given category."""
    db = load_dorks()
    t2c = db.get("tech_to_category", {})
    return sorted(t for t, c in t2c.items() if c == category)


def get_dork_summary() -> List[Dict[str, Any]]:
    """Return summary of categories with tech and dork counts."""
    db = load_dorks()
    cats = db.get("categories", {})
    dorks_db = db.get("dorks", {})
    t2c = db.get("tech_to_category", {})
    summary = []
    for cat_id, cat_data in cats.items():
        techs = [t for t, c in t2c.items() if c == cat_id]
        total_dorks = sum(len(dorks_db.get(t, [])) for t in techs)
        summary.append(
            {
                "category": cat_id,
                "name": cat_data.get("name", cat_id),
                "tech_count": len(techs),
                "dork_count": total_dorks,
                "icon": cat_data.get("icon", "🔎"),
            }
        )
    return summary


__all__ = [
    "build_query",
    "generate_dorks_for_tech",
    "get_category_choices",
    "get_dorks",
    "get_dork_summary",
    "get_tech_choices_for_category",
    "get_tech_to_category",
    "list_all_techs",
    "load_dorks",
    "validate_dork_database",
]
