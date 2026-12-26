"""Dork loading, validation, query building and LLM generation helpers.

All functions are memoized where appropriate. Validation runs at import time
so errors surface immediately (this was the source of the CI failure).
"""

import json
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx
from pydantic import ValidationError

from .config import (
    DEFAULT_DORK_DB,
    get_dorks_json_path,
    get_settings,
)
from .models import DorkPattern


@lru_cache(maxsize=1)
def load_dorks(override_path: Optional[Path] = None) -> Dict[str, Any]:
    """Load dork database with deep merge from optional custom JSON.

    Custom dorks.json is deep-merged; duplicate patterns are skipped.
    """
    path = override_path or get_dorks_json_path()
    # deep copy
    db: Dict[str, Any] = json.loads(json.dumps(DEFAULT_DORK_DB))

    if path.exists():
        try:
            with open(path, encoding="utf-8") as f:
                custom: Dict[str, Any] = json.load(f)
            for category, tech_map in custom.items():
                if category not in db:
                    db[category] = {}
                for tech, patterns in tech_map.items():
                    if tech not in db[category]:
                        db[category][tech] = []
                    existing = {p.get("pattern") for p in db[category][tech]}
                    for p in patterns:
                        if isinstance(p, dict) and p.get("pattern") not in existing:
                            db[category][tech].append(p)
        except (json.JSONDecodeError, IOError, TypeError) as exc:
            # silent in production, but visible in tests
            print(f"Warning: could not load custom dorks from {path}: {exc}")

    return db


def _get_dork_db() -> Dict[str, Any]:
    """Internal helper used by validation (avoids recursion with load_dorks)."""
    return load_dorks()


@lru_cache(maxsize=1)
def get_tech_to_category() -> Dict[str, str]:
    """Return mapping from each technology name to its category.

    This was referenced inside validate_dork_database but never defined,
    causing the NameError that broke test collection.
    """
    db = load_dorks()
    mapping: Dict[str, str] = {}
    for category, tech_map in db.items():
        for tech in tech_map.keys():
            if tech not in mapping:
                mapping[tech] = category
    return mapping


def validate_dork_database(db: Dict[str, Any]) -> None:
    """Validate structure, engines, Pydantic models and tech-to-category mapping.

    Called at module level so errors are caught on import.
    """
    if not isinstance(db, dict):
        raise ValueError("Dork database must be a dict")

    tech_to_cat = get_tech_to_category()

    for category, tech_map in db.items():
        if not isinstance(tech_map, dict):
            raise ValueError(f"Category '{category}' must map to a dict")
        for tech, patterns in tech_map.items():
            if tech not in tech_to_cat or tech_to_cat[tech] != category:
                raise ValueError(f"Technology '{tech}' has inconsistent category")
            if not isinstance(patterns, list):
                raise ValueError(f"Patterns for '{tech}' must be a list")
            for idx, item in enumerate(patterns):
                try:
                    DorkPattern(**item)
                except ValidationError as exc:
                    raise ValueError(
                        f"Invalid pattern at {category}.{tech}[{idx}]: {exc}"
                    ) from exc
                engine = item.get("engine")
                if engine not in get_settings().SEARCH_ENGINES:
                    raise ValueError(f"Unknown engine '{engine}' in pattern")


# Validation runs at import time (must be AFTER all function definitions).
# This was previously triggering a NameError because get_tech_to_category
# was defined after the call site.
validate_dork_database(_get_dork_db())


@lru_cache(maxsize=64)
def get_dorks(
    category: Optional[str] = None, tech: Optional[str] = None
) -> List[DorkPattern]:
    """Return list of validated DorkPattern objects for a category or tech.

    If neither is given, returns everything.
    """
    db = load_dorks()
    patterns: List[DorkPattern] = []

    if tech:
        cat = get_tech_to_category().get(tech)
        if cat and cat in db and tech in db[cat]:
            for p in db[cat][tech]:
                patterns.append(DorkPattern(**p))
        return patterns

    if category and category in db:
        for tech_name, pat_list in db[category].items():
            for p in pat_list:
                patterns.append(DorkPattern(**p))
        return patterns

    # all patterns
    for cat_map in db.values():
        for tech_list in cat_map.values():
            for p in tech_list:
                patterns.append(DorkPattern(**p))
    return patterns


def build_query(pattern: DorkPattern, term: str) -> str:
    """Build a search query from a dork pattern and a term.

    Quotes the term (unless already quoted) while preserving advanced operators.
    """
    base = pattern.pattern.strip()
    term = term.strip()
    if not term:
        return base

    if '"' in term or "'" in term or any(
        op in base.lower() for op in ["intitle:", "inurl:", "filetype:", "site:"]
    ):
        return f"{base} {term}"

    quoted = f'"{term}"'
    return f"{base} {quoted}"


@lru_cache(maxsize=1)
def list_all_techs() -> List[str]:
    """Return sorted list of every technology in the database."""
    return sorted(get_tech_to_category().keys())


def get_category_choices() -> List[Dict[str, Any]]:
    """Return list of categories with tech and dork counts (for UI/CLI)."""
    db = load_dorks()
    return [
        {
            "name": cat,
            "tech_count": len(techs),
            "dork_count": sum(len(pats) for pats in techs.values()),
        }
        for cat, techs in sorted(db.items())
    ]


def get_tech_choices_for_category(category: str) -> List[str]:
    """Return technologies belonging to a given category."""
    db = load_dorks()
    if category in db:
        return sorted(db[category].keys())
    return []


def get_dork_summary() -> List[Dict[str, Any]]:
    """Return flattened summary used by /api/categories and the list CLI."""
    db = load_dorks()
    summary = []
    for cat, tech_map in sorted(db.items()):
        for tech, pats in sorted(tech_map.items()):
            summary.append(
                {
                    "category": cat,
                    "tech": tech,
                    "dork_count": len(pats),
                    "example": pats[0]["pattern"] if pats else "",
                }
            )
    return summary


async def generate_dorks_for_tech(
    tech_name: str, category: str = "platforms", num_dorks: int = 3
) -> List[DorkPattern]:
    """Generate fresh dork patterns via local Ollama (falls back to generic)."""
    settings = get_settings()
    prompt = (
        f"Generate exactly {num_dorks} high-quality search dorks for the technology "
        f"'{tech_name}' (category: {category}).\n"
        'Return ONLY a JSON array of objects with "pattern" and "engine" keys. '
        'Use "google" for the engine. Make patterns specific and effective.'
    )

    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.post(
                f"{settings.OLLAMA_URL}/api/generate",
                json={
                    "model": settings.OLLAMA_MODEL,
                    "prompt": prompt,
                    "format": "json",
                    "stream": False,
                },
                headers={"Content-Type": "application/json"},
            )
            resp.raise_for_status()
            data = resp.json()
            generated = json.loads(data.get("response", "[]"))
            if isinstance(generated, list):
                result = []
                for item in generated[:num_dorks]:
                    if isinstance(item, dict) and "pattern" in item:
                        item.setdefault("engine", "google")
                        result.append(DorkPattern(**item))
                if result:
                    return result
    except Exception:  # noqa: BLE001 - fallback is intentional
        pass

    # fallback when Ollama is unavailable
    fallback = f'"powered by {tech_name.lower()}" OR inurl:{tech_name.lower()}'
    return [DorkPattern(pattern=fallback, engine="google")]
