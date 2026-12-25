"""Dork database loading, validation, query building and LLM generation.

Uses lru_cache for performance (load_dorks is called on every CLI/UI/scheduler
invocation). Supports deep-merge of user dorks.json, Pydantic validation and
optional path override for tests.
"""

import copy
import json
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx
from pydantic import TypeAdapter

from .config import DEFAULT_DORK_DB, get_dorks_json_path, get_settings
from .models import DorkPattern


def _load_dorks_raw(override_path: Optional[Path] = None) -> Dict[str, Any]:
    """Raw loader: read JSON (if present) and deep-merge with defaults."""
    path = override_path or get_dorks_json_path()
    db = copy.deepcopy(DEFAULT_DORK_DB)

    if path.exists():
        with open(path, encoding="utf-8") as f:
            user_db: Dict[str, Any] = json.load(f)
        for category, techs in user_db.items():
            if category not in db:
                db[category] = {}
            for tech, patterns in techs.items():
                if tech not in db[category]:
                    db[category][tech] = []
                # avoid duplicate patterns
                existing = {p["pattern"] for p in db[category][tech]}
                for p in patterns:
                    if p.get("pattern") not in existing:
                        db[category][tech].append(p)
    return db


@lru_cache(maxsize=1)
def load_dorks(override_path: Optional[Path] = None) -> Dict[str, Any]:
    """Cached loader (public API). Supports override for tests."""
    return _load_dorks_raw(override_path)


def _get_dork_db(override_path: Optional[Path] = None) -> Dict[str, Any]:
    """Internal helper used by top-level validation."""
    return load_dorks(override_path)


def validate_dork_database(db: Dict[str, Any]) -> None:
    """Validate structure, engines and Pydantic models."""
    if not isinstance(db, dict):
        raise ValueError("Dork database must be a dict")
    for category, tech_map in db.items():
        if not isinstance(tech_map, dict):
            raise ValueError(f"Category {category} must map to tech dict")
        for tech, patterns in tech_map.items():
            if not isinstance(patterns, list):
                raise ValueError(f"Tech {tech} must map to list of patterns")
            for pattern in patterns:
                if not isinstance(pattern, dict) or "pattern" not in pattern:
                    raise ValueError("Each pattern must be a dict with 'pattern'")
                TypeAdapter(DorkPattern).validate_python(
                    {**pattern, "tech": tech, "category": category}
                )
    # cross-check tech_to_category would be consistent
    tech_to_cat = get_tech_to_category()
    for cat, techs in db.items():
        for tech in techs:
            if tech not in tech_to_cat:
                raise ValueError(f"Tech {tech} missing from tech_to_category")


# Validate once at import time (catches bad dorks.json early)
validate_dork_database(_get_dork_db())


@lru_cache(maxsize=64)
def get_dorks(
    category: Optional[str] = None, tech: Optional[str] = None
) -> List[DorkPattern]:
    """Return list of validated DorkPattern objects (cached)."""
    db = load_dorks()
    patterns: List[DorkPattern] = []
    if tech:
        for cat, tech_map in db.items():
            if tech in tech_map:
                for p in tech_map[tech]:
                    patterns.append(
                        DorkPattern(**p, tech=tech, category=cat)
                    )
        return patterns
    if category and category in db:
        for t_name, pat_list in db[category].items():
            for p in pat_list:
                patterns.append(
                    DorkPattern(**p, tech=t_name, category=category)
                )
        return patterns
    # all patterns
    for cat, tech_map in db.items():
        for t_name, pat_list in tech_map.items():
            for p in pat_list:
                patterns.append(
                    DorkPattern(**p, tech=t_name, category=cat)
                )
    return patterns


def get_tech_to_category() -> Dict[str, str]:
    """Mapping from technology name to its primary category."""
    db = load_dorks()
    mapping: Dict[str, str] = {}
    for cat, tech_map in db.items():
        for tech in tech_map:
            mapping[tech] = cat
    return mapping


def list_all_techs() -> List[str]:
    """Return every technology name present in the database."""
    return sorted(get_tech_to_category().keys())


def build_query(pattern: DorkPattern, term: str) -> str:
    """Build final search query, quoting the term when needed while
    preserving advanced operators (filetype:, intitle:, inurl: etc.).
    """
    if not term or term.strip() == "":
        return pattern.pattern
    term = term.strip()
    # do not quote if it already looks like a quoted phrase or operator
    if (
        not (term.startswith('"') and term.endswith('"'))
        and " " in term
        and not any(op in term for op in (":", "OR", "AND", "site:", "inurl:"))
    ):
        term = f'"{term}"'
    return f"{pattern.pattern} {term}".strip()


async def generate_dorks_for_tech(
    tech_name: str,
    category: str = "platforms",
    num_dorks: int = 5,
) -> List[DorkPattern]:
    """Use local Ollama to generate fresh dork patterns (with fallback)."""
    settings = get_settings()
    prompt = (
        f"Generate exactly {num_dorks} high-quality search dorks for the "
        f"technology '{tech_name}' in the '{category}' category. "
        "Return ONLY a JSON list of objects with keys: pattern (string), "
        "engine (one of: google,bing,duckduckgo,baidu,yandex). "
        "Make them specific and low-noise."
    )
    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.post(
                f"{settings.OLLAMA_URL}/api/generate",
                json={
                    "model": settings.OLLAMA_MODEL,
                    "prompt": prompt,
                    "format": "json",
                    "stream": False,
                },
            )
            response.raise_for_status()
            data = response.json()
            # Ollama may wrap the response; extract JSON
            raw = data.get("response", data)
            if isinstance(raw, str):
                generated = json.loads(raw)
            else:
                generated = raw
            if not isinstance(generated, list):
                generated = [generated]
    except Exception:  # pylint: disable=broad-except
        # graceful fallback for environments without Ollama
        generated = [
            {"pattern": f'"{tech_name.lower()}" OR inurl:{tech_name.lower()}'}
            for _ in range(num_dorks)
        ]

    results: List[DorkPattern] = []
    for item in generated[:num_dorks]:
        if isinstance(item, dict):
            item.setdefault("engine", "google")
            results.append(
                DorkPattern(
                    pattern=item["pattern"],
                    engine=item["engine"],
                    tech=tech_name,
                    category=category,
                )
            )
    return results


def get_category_choices() -> List[Dict[str, str]]:
    """Choices suitable for questionary/CLI wizard."""
    db = load_dorks()
    return [
        {"value": cat, "name": cat.replace("_", " ").title()}
        for cat in sorted(db.keys())
    ]


def get_tech_choices_for_category(category: str) -> List[Dict[str, str]]:
    """Tech choices for a given category (for wizard)."""
    db = load_dorks()
    if category not in db:
        return []
    return [
        {"value": tech, "name": tech}
        for tech in sorted(db[category].keys())
    ]


def get_dork_summary() -> List[Dict[str, Any]]:
    """Summary used by list command and /api/categories."""
    db = load_dorks()
    summary = []
    for cat, tech_map in sorted(db.items()):
        total = sum(len(pats) for pats in tech_map.values())
        summary.append(
            {
                "category": cat,
                "technologies": sorted(tech_map.keys()),
                "dork_count": total,
            }
        )
    return summary
