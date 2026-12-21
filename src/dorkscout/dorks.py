"""Dork management, loading, query building and LLM generation.

Uses lru_cache for performance. Supports extension via dorks.json with deep merge and validation.
"""

from functools import lru_cache
import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx
from pydantic import ValidationError

from .config import (
    DEFAULT_DORK_DB,
    get_dorks_json_path,
    get_ollama_config,
    get_search_engines,
    load_dorks as _load_dorks_raw,
    validate_dork_database,
)
from .models import DorkPattern


@lru_cache(maxsize=1)
def load_dorks(override_path: Optional[Path] = None) -> Dict[str, Any]:
    """Cached wrapper around config.load_dorks for performance (maxsize=1)."""
    return _load_dorks_raw(override_path)


@lru_cache(maxsize=1)
def _get_dork_db() -> Dict[str, Any]:
    """Internal cached dork database (validated)."""
    db = load_dorks()
    validate_dork_database(db)
    return db


@lru_cache(maxsize=64)
def get_dorks(
    tech: Optional[str] = None,
    category: Optional[str] = None,
    engine: Optional[str] = None,
) -> List[DorkPattern]:
    """Return list of validated DorkPattern objects for the given filter.

    - tech: returns patterns for that specific technology
    - category: returns patterns for all techs mapped to that category
    - engine: optional filter on search engine
    """
    db = _get_dork_db()
    patterns: List[DorkPattern] = []
    dorks_dict = db.get("dorks", {})
    tech_to_cat = db.get("tech_to_category", {})

    if tech and tech in dorks_dict:
        for item in dorks_dict[tech]:
            try:
                p = DorkPattern(**item)
                if engine is None or p.engine == engine:
                    patterns.append(p)
            except ValidationError:
                continue
    elif category:
        for t, cat in tech_to_cat.items():
            if cat == category and t in dorks_dict:
                for item in dorks_dict[t]:
                    try:
                        item_copy = dict(item)
                        item_copy["category"] = category
                        p = DorkPattern(**item_copy)
                        if engine is None or p.engine == engine:
                            patterns.append(p)
                    except ValidationError:
                        continue
    else:
        for tech_list in dorks_dict.values():
            for item in tech_list:
                try:
                    p = DorkPattern(**item)
                    if engine is None or p.engine == engine:
                        patterns.append(p)
                except ValidationError:
                    continue
    return patterns


def build_query(pattern: DorkPattern, term: str) -> str:
    """Build final search query by appending the term as a quoted phrase.

    Intelligently quotes the term (unless already quoted or containing operators).
    Preserves advanced operators (filetype:, intitle:, inurl:, etc.).
    """
    if not term or not term.strip():
        return pattern.pattern

    term = term.strip()

    if (
        (term.startswith('"') and term.endswith('"'))
        or (term.startswith("'") and term.endswith("'"))
        or any(op in term.lower() for op in [":", " or ", " and ", "intitle:", "inurl:", "filetype:", "site:"])
    ):
        quoted = term
    else:
        quoted = f'"{term}"'

    if quoted in pattern.pattern:
        return pattern.pattern

    return f"{pattern.pattern} {quoted}".strip()


async def generate_dorks_for_tech(
    tech_name: str,
    category: str = "platforms",
    num_dorks: int = 4,
) -> List[DorkPattern]:
    """Use local Ollama to generate high-quality dork patterns for unknown tech.

    Calls Ollama /api/generate with a crafted prompt that requests JSON.
    Parses, validates with Pydantic, and normalizes engine/category.
    Falls back to a generic keyword-based pattern on any error.
    """
    config = get_ollama_config()
    prompt = f"""Generate exactly {num_dorks} high-signal search dorks for detecting sites using "{tech_name}".

Focus on unique strings from HTML, URLs, powered-by text or subdomains.
Return ONLY a valid JSON array of objects. Each object must have:
- "pattern": full dork string (use OR, quotes, intitle:, inurl:, site:, filetype: etc.)
- "engine": one of "google", "bing", "duckduckgo", "baidu", "yandex"
- "category": "{category}"

Example:
[{{"pattern": "\\"powered by {tech_name}\\" OR inurl:{tech_name.lower()}", "engine": "google", "category": "{category}"}}]
"""

    try:
        async with httpx.AsyncClient(timeout=45.0) as client:
            response = await client.post(
                f"{config['url']}/api/generate",
                json={
                    "model": config["model"],
                    "prompt": prompt,
                    "stream": False,
                },
            )
            response.raise_for_status()
            data = response.json()
            response_text = data.get("response", "")

            json_match = re.search(r"\[\s*\{.*\}\s*\]", response_text, re.DOTALL)
            if json_match:
                raw_list = json.loads(json_match.group(0))
                patterns = []
                allowed_engines = get_search_engines()
                for item in raw_list:
                    item = dict(item)
                    item.setdefault("category", category)
                    if item.get("engine") not in allowed_engines:
                        item["engine"] = "google"
                    patterns.append(DorkPattern(**item))
                return patterns[:num_dorks]
    except (httpx.RequestError, json.JSONDecodeError, ValidationError, KeyError, TypeError, Exception):
        pass

    # Fallback
    fallback = DorkPattern(
        pattern=f'"powered by {tech_name}" OR inurl:{tech_name.lower()}',
        engine="google",
        category=category,
    )
    return [fallback]


def get_category_choices() -> List[Dict[str, str]]:
    """Return list of categories for CLI wizard, UI dropdowns etc."""
    db = _get_dork_db()
    choices = []
    for key, meta in db.get("categories", {}).items():
        choices.append(
            {
                "id": key,
                "name": meta.get("name", key.title()),
                "description": meta.get("description", ""),
                "icon": meta.get("icon", "🔎"),
            }
        )
    return choices


def get_tech_choices_for_category(category: str) -> List[str]:
    """Return sorted list of technologies belonging to a category."""
    db = _get_dork_db()
    tech_to_cat = db.get("tech_to_category", {})
    dorks = db.get("dorks", {})
    techs = [tech for tech, cat in tech_to_cat.items() if cat == category and tech in dorks]
    return sorted(techs)


def get_dork_summary() -> Dict[str, Any]:
    """Return structured summary for `dork-scout list` (categories, tech counts, totals)."""
    db = _get_dork_db()
    summary: Dict[str, Any] = {
        "categories": {},
        "techs": {},
        "total_dorks": 0,
    }
    for cat_key, meta in db.get("categories", {}).items():
        summary["categories"][cat_key] = {
            "name": meta.get("name", cat_key),
            "count": 0,
        }

    for tech, pat_list in db.get("dorks", {}).items():
        count = len(pat_list)
        summary["techs"][tech] = count
        summary["total_dorks"] += count
        cat = db.get("tech_to_category", {}).get(tech)
        if cat and cat in summary["categories"]:
            summary["categories"][cat]["count"] += count

    return summary


def list_all_techs() -> List[str]:
    """Return sorted list of all known technologies."""
    db = _get_dork_db()
    return sorted(db.get("dorks", {}).keys())


def get_tech_to_category() -> Dict[str, str]:
    """Return tech-to-category mapping."""
    db = _get_dork_db()
    return dict(db.get("tech_to_category", {}))


# Validate on import (early failure for bad dorks.json merges)
validate_dork_database(_get_dork_db())
