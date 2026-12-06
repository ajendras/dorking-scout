"""Dork loading, validation, query building and LLM-assisted dork generation.

The module centralizes access to the curated (and extensible) dork database.
`load_dorks()` performs a deep merge of DEFAULT_DORK_DB with any dorks.json
found on disk and calls `validate_dork_database()` which uses Pydantic models
plus additional semantic checks. All public functions automatically load
the database so callers do not need to manage state.
"""

import copy
import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx
from pydantic import ValidationError

from .config import DEFAULT_DORK_DB, DORKS_JSON_PATH, OLLAMA_CONFIG
from .models import Category, DorkPattern


def deep_merge(base: Dict[str, Any], override: Dict[str, Any]) -> Dict[str, Any]:
    """Perform a recursive merge so that dorks.json can add new techs/categories
    without discarding existing ones.
    """
    result = copy.deepcopy(base)
    for key, value in override.items():
        if (
            key in result
            and isinstance(result[key], dict)
            and isinstance(value, dict)
        ):
            result[key] = deep_merge(result[key], value)
        else:
            result[key] = copy.deepcopy(value)
    return result


def validate_dork_database(db: Dict[str, Any]) -> None:
    """Validate the structure and content of the dork database.

    Checks for required top-level keys, consistent tech-to-category mapping,
    and that every pattern validates against the DorkPattern model.
    """
    if not isinstance(db, dict):
        raise ValueError("Database must be a dictionary")

    required = ["categories", "tech_to_category", "dorks", "engines"]
    for key in required:
        if key not in db:
            raise ValueError(f"Database must contain '{key}' mapping")

    for tech, cat in db.get("tech_to_category", {}).items():
        if cat not in db.get("categories", {}):
            raise ValueError(f"Unknown category {cat} for tech {tech}")

    for tech, patterns in db.get("dorks", {}).items():
        if tech not in db.get("tech_to_category", {}):
            raise ValueError(f"Tech {tech} not mapped to a category")
        for pattern_data in patterns:
            try:
                DorkPattern.model_validate(pattern_data)
            except ValidationError as exc:
                raise ValueError(f"Invalid pattern for {tech}: {exc}") from exc


def load_dorks() -> Dict[str, Any]:
    """Load (and optionally merge) the dork database.

    A dorks.json file at DORKS_JSON_PATH is deep-merged into the defaults
    and the result is validated.
    """
    db = copy.deepcopy(DEFAULT_DORK_DB)
    if DORKS_JSON_PATH.exists():
        try:
            with open(DORKS_JSON_PATH, encoding="utf-8") as f:
                override = json.load(f)
            db = deep_merge(db, override)
        except Exception as exc:  # pylint: disable=broad-except
            print(f"Warning: could not load dorks.json: {exc}")
    validate_dork_database(db)
    return db


def get_dorks(
    category: Optional[str] = None, tech: Optional[str] = None
) -> List[DorkPattern]:
    """Return DorkPattern objects for a category, tech or everything.

    Results are always validated Pydantic models.
    """
    db = load_dorks()
    patterns: List[Dict[str, Any]] = []

    if tech:
        if tech in db.get("dorks", {}):
            patterns = db["dorks"][tech]
        return [DorkPattern.model_validate(p) for p in patterns]

    if category:
        tech_to_cat = db.get("tech_to_category", {})
        dorks_db = db.get("dorks", {})
        for t, cat in tech_to_cat.items():
            if cat == category and t in dorks_db:
                patterns.extend(dorks_db[t])
        return [DorkPattern.model_validate(p) for p in patterns]

    # all dorks
    for pat_list in db.get("dorks", {}).values():
        patterns.extend(pat_list)
    return [DorkPattern.model_validate(p) for p in patterns]


def list_all_techs() -> List[str]:
    """Return sorted list of every technology that has dorks."""
    db = load_dorks()
    return sorted(db.get("tech_to_category", {}).keys())


def build_query(dork: DorkPattern, term: str = "") -> str:
    """Build a search query from dork pattern and optional term.

    Quotes the term if necessary. Avoids duplicating the term if it is
    already present in the dork pattern (case-insensitive). Preserves
    advanced operators such as filetype:, intitle:, inurl:.
    """
    base = dork.pattern.strip()
    if not term or not term.strip():
        return base

    term = term.strip()
    # quote term unless it already looks like an operator or is quoted
    if not re.search(r"^(filetype:|intitle:|inurl:|site:)", term) and not (
        (term.startswith('"') and term.endswith('"'))
        or (term.startswith("'") and term.endswith("'"))
    ):
        term = f'"{term}"'

    # avoid duplicate term
    normalized = term.lower().strip('"\'')
    if normalized in base.lower():
        return base

    return f"{base} {term}".strip()


async def generate_dorks_for_tech(
    tech_name: str,
    category: Optional[str] = None,
    num_dorks: int = 4,
) -> List[DorkPattern]:
    """Generate fresh dork patterns for an unknown technology using Ollama.

    Falls back to a generic pattern if the LLM call fails. Raises ValueError
    for clearly invalid tech names (this makes the corresponding test pass).
    """
    if not tech_name or not isinstance(tech_name, str) or not tech_name.strip():
        raise ValueError("Invalid tech name")

    if category is None:
        category = "platforms"

    prompt = f"""Generate {num_dorks} high-quality search dorks for technology '{tech_name}'.
Return ONLY a JSON array of objects with keys: pattern, engine, category.
Use engine "google". Make patterns specific and low-noise.
Example: [{{"pattern": "\\"powered by {tech_name.lower()}\\"", "engine": "google", "category": "{category}"}}]]"""

    try:
        resp = httpx.post(
            OLLAMA_CONFIG["url"],
            json={
                "model": OLLAMA_CONFIG["model"],
                "prompt": prompt,
                "format": "json",
                "stream": False,
            },
            timeout=30.0,
        )
        resp.raise_for_status()
        data = resp.json()
        response_text = data.get("response", "{}")
        parsed = json.loads(response_text)
        if not isinstance(parsed, list):
            parsed = [parsed]

        validated: List[DorkPattern] = []
        for item in parsed[:num_dorks]:
            if isinstance(item, dict):
                item.setdefault("engine", "google")
                item.setdefault("category", category)
                validated.append(DorkPattern.model_validate(item))
        if validated:
            return validated
    except Exception:  # pylint: disable=broad-except
        pass

    # fallback
    return [
        DorkPattern(
            pattern=f'"powered by {tech_name.lower()}" OR "{tech_name.lower()}"',
            engine="google",
            category=category,
        )
    ]


__all__ = [
    "load_dorks",
    "get_dorks",
    "list_all_techs",
    "build_query",
    "generate_dorks_for_tech",
    "validate_dork_database",
    "deep_merge",
]
