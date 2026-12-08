"""Dork database loader, validators and query helpers.

Loads the embedded DEFAULT_DORK_DB (from config), deep-merges any
user-provided dorks.json, validates structure with Pydantic models,
and exposes filtered accessors used by the CLI, API, web UI, scheduler
and tests. Also includes the LLM-based dork generator (Ollama) and
category/tech choice helpers for the interactive wizard and UI.
"""

import copy
import json
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx
from pydantic import ValidationError

from .config import (
    DEFAULT_DORK_DB,
    DORKS_JSON_PATH,
    OLLAMA_CONFIG,
)
from .models import Category, DorkPattern


def deep_merge(base: Dict[str, Any], update: Dict[str, Any]) -> Dict[str, Any]:
    """Return a new dict with update recursively merged into a deepcopy of base."""
    merged = copy.deepcopy(base)
    for key, value in update.items():
        if (
            key in merged
            and isinstance(merged[key], dict)
            and isinstance(value, dict)
        ):
            merged[key] = deep_merge(merged[key], value)
        else:
            merged[key] = copy.deepcopy(value)
    return merged


def load_dorks() -> Dict[str, Any]:
    """Load and validate the dork database.

    Uses a deep merge of the embedded DEFAULT_DORK_DB with an optional
    dorks.json placed at the project root (or DORKS_JSON_PATH). The
    result is cached per-process because the file is read only once.
    """
    db = copy.deepcopy(DEFAULT_DORK_DB)
    if DORKS_JSON_PATH.exists():
        try:
            with open(DORKS_JSON_PATH, encoding="utf-8") as f:
                override: Dict[str, Any] = json.load(f)
            db = deep_merge(db, override)
        except Exception as exc:  # pylint: disable=broad-except
            print(f"Warning: could not load {DORKS_JSON_PATH}: {exc}")
    validate_dork_database(db)
    return db


def validate_dork_database(db: Dict[str, Any]) -> None:
    """Validate categories, tech-to-category mapping, dork patterns and engines.

    Raises ValueError on any inconsistency. Used at import time and by
    tests.
    """
    required = {"categories", "tech_to_category", "dorks", "engines"}
    if not required.issubset(db.keys()):
        missing = required - set(db.keys())
        raise ValueError(f"Missing required top-level keys: {missing}")

    if not isinstance(db["engines"], list) or not db["engines"]:
        raise ValueError("engines must be a non-empty list")

    # categories
    valid_categories = set(db["categories"].keys())
    for cat_id, data in db["categories"].items():
        if data.get("id") != cat_id:
            raise ValueError(f"Category id mismatch: {cat_id}")
        Category.model_validate(data)

    # tech_to_category consistency
    for tech, cat in db["tech_to_category"].items():
        if cat not in valid_categories:
            raise ValueError(
                f"tech_to_category maps '{tech}' to unknown category '{cat}'"
            )

    # dorks
    for tech, pattern_list in db.get("dorks", {}).items():
        if not isinstance(pattern_list, list):
            raise ValueError(f"dorks[{tech}] must be a list")
        for raw in pattern_list:
            data = dict(raw)  # shallow copy to avoid mutation
            if "category" not in data and tech in db["tech_to_category"]:
                data["category"] = db["tech_to_category"][tech]
            if data.get("category") not in valid_categories:
                raise ValueError(
                    f"Dork for {tech} uses unknown category {data.get('category')}"
                )
            if "engine" not in data or data["engine"] not in db["engines"]:
                raise ValueError(f"Invalid engine in dork for {tech}")
            try:
                DorkPattern.model_validate(data)
            except ValidationError as exc:
                raise ValueError(f"Invalid DorkPattern for {tech}: {exc}") from exc


def get_tech_to_category() -> Dict[str, str]:
    """Return mapping from technology name to its primary category."""
    db = load_dorks()
    return db.get("tech_to_category", {})


def get_dorks(
    category: Optional[str] = None, tech: Optional[str] = None
) -> List[DorkPattern]:
    """Return DorkPattern objects for a category, a specific tech, or all.

    Exactly one of category or tech should be supplied in normal usage
    (the API enforces this). Patterns are returned in definition order.
    """
    db = load_dorks()
    patterns: List[DorkPattern] = []

    if tech:
        for raw in db.get("dorks", {}).get(tech, []):
            data = dict(raw)
            if "category" not in data and tech in db.get("tech_to_category", {}):
                data["category"] = db["tech_to_category"][tech]
            patterns.append(DorkPattern.model_validate(data))
        if not patterns:
            raise ValueError(f"No dorks defined for technology '{tech}'")
        return patterns

    if category:
        t2c = get_tech_to_category()
        for t, c in t2c.items():
            if c == category and t in db.get("dorks", {}):
                for raw in db["dorks"][t]:
                    data = dict(raw)
                    data.setdefault("category", category)
                    patterns.append(DorkPattern.model_validate(data))
        return patterns

    # fallback: everything
    for tech_list in db.get("dorks", {}).values():
        for raw in tech_list:
            patterns.append(DorkPattern.model_validate(raw))
    return patterns


def list_all_techs() -> List[str]:
    """Return sorted list of every technology that has at least one dork."""
    db = load_dorks()
    return sorted(db.get("dorks", {}).keys())


def build_query(dork: DorkPattern, term: str = "") -> str:
    """Construct a final search query from a DorkPattern and optional term.

    The supplied term is always treated as a phrase (quoted) unless it
    is already quoted. Advanced operators (intitle:, inurl:, filetype:)
    and existing OR clauses cause the term to be appended with a space;
    otherwise a simple concatenation is used. This matches the examples
    used throughout the README, tests and examples/.
    """
    pattern = dork.pattern.strip()
    term = term.strip()
    if not term:
        return pattern

    # preserve explicit quoting
    if (term.startswith('"') and term.endswith('"')) or (
        term.startswith("'") and term.endswith("'")
    ):
        quoted = term
    else:
        quoted = f'"{term}"'

    # preserve advanced operators / existing boolean structure
    if any(
        op in pattern.lower()
        for op in ("intitle:", "inurl:", "filetype:", " OR ", " | ")
    ):
        return f"{pattern} {quoted}"

    return f"{pattern} {quoted}"


def get_category_choices() -> List[Dict[str, str]]:
    """Return list of category metadata for CLI wizard / UI dropdowns."""
    db = load_dorks()
    cats = db.get("categories", {})
    return [
        {
            "id": data.get("id", cid),
            "name": data.get("name", cid.title()),
            "icon": data.get("icon", "🔎"),
        }
        for cid, data in cats.items()
    ]


def get_tech_choices_for_category(category: str) -> List[str]:
    """Return technologies that belong to the given category (sorted)."""
    t2c = get_tech_to_category()
    return sorted(tech for tech, cat in t2c.items() if cat == category)


async def generate_dorks_for_tech(
    tech_name: str,
    category: Optional[str] = None,
    num_dorks: int = 4,
) -> List[DorkPattern]:
    """Generate high-quality dork patterns for an unknown technology.

    Uses a local Ollama instance (configurable via OLLAMA_* env vars).
    Falls back to a generic pattern if Ollama is unavailable or returns
    invalid JSON. All returned objects are validated Pydantic models.
    """
    if not category:
        t2c = get_tech_to_category()
        category = t2c.get(tech_name, "platforms")

    prompt = (
        f"Generate exactly {num_dorks} realistic, high-signal Google dorks "
        f'for the technology "{tech_name}" (category: {category}).\n'
        "Return ONLY a JSON array of objects. Each object must have:\n"
        '  - "pattern": the dork string (may use OR, intitle:, filetype:, etc.)\n'
        '  - "engine": "google" or "bing"\n'
        '  - "category": the provided category name\n'
        "Do not include explanations or markdown."
    )

    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.post(
                OLLAMA_CONFIG["url"],
                json={
                    "model": OLLAMA_CONFIG["model"],
                    "prompt": prompt,
                    "format": "json",
                    "stream": False,
                },
            )
            resp.raise_for_status()
            data = resp.json()
            raw = data.get("response", "[]").strip()
            generated = json.loads(raw)
            if not isinstance(generated, list):
                generated = [generated]
    except Exception as exc:  # pylint: disable=broad-except
        print(f"LLM generation failed ({exc}), using fallback dork")
        generated = [
            {
                "pattern": f'"powered by {tech_name.lower()}" OR "{tech_name.lower()}"',
                "engine": "google",
                "category": category,
            }
        ]

    patterns: List[DorkPattern] = []
    for item in generated[:num_dorks]:
        if isinstance(item, dict):
            item.setdefault("category", category)
            try:
                patterns.append(DorkPattern.model_validate(item))
            except ValidationError:
                continue

    if not patterns:
        patterns.append(
            DorkPattern(
                pattern=f'"{tech_name.lower()}"',
                engine="google",
                category=category,
            )
        )
    return patterns


__all__ = [
    "load_dorks",
    "validate_dork_database",
    "get_dorks",
    "get_tech_to_category",
    "list_all_techs",
    "build_query",
    "get_category_choices",
    "get_tech_choices_for_category",
    "generate_dorks_for_tech",
]
