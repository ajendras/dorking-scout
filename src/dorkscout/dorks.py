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
    """Validate the structure, Pydantic models and semantic rules of the dork DB."""
    if "categories" not in db or not isinstance(db["categories"], dict):
        raise ValueError("Missing or invalid 'categories' section")
    if "tech_to_category" not in db or not isinstance(db["tech_to_category"], dict):
        raise ValueError("Missing or invalid 'tech_to_category' section")
    if "dorks" not in db or not isinstance(db["dorks"], dict):
        raise ValueError("Missing or invalid 'dorks' section")

    # Validate categories
    for cat_id, cat_data in db["categories"].items():
        try:
            Category.model_validate(cat_data)
        except ValidationError as e:
            raise ValueError(f"Invalid category {cat_id}: {e}") from e

    # Validate dork patterns
    known_categories = set(db["categories"].keys())
    for tech, patterns in db["dorks"].items():
        if not patterns:
            raise ValueError(f"No patterns for tech {tech}")
        for i, pat in enumerate(patterns):
            try:
                DorkPattern.model_validate(pat)
            except ValidationError as e:
                raise ValueError(f"Invalid pattern {i} for {tech}: {e}") from e
            if pat.get("category") not in known_categories:
                raise ValueError(
                    f"Unknown category '{pat.get('category')}' in dork for {tech}"
                )

    # Check tech_to_category consistency
    for tech, cat in db["tech_to_category"].items():
        if cat not in known_categories:
            raise ValueError(f"tech_to_category maps {tech} to unknown category {cat}")
        if tech not in db.get("dorks", {}):
            pass

    # Check engines
    valid_engines = {"google", "bing", "duckduckgo", "baidu", "yandex"}
    for patterns in db["dorks"].values():
        for pat in patterns:
            if pat.get("engine") not in valid_engines:
                raise ValueError(f"Invalid engine in pattern: {pat.get('engine')}")


def load_dorks() -> Dict[str, Any]:
    """Load and merge the default dork database with optional user dorks.json."""
    db = copy.deepcopy(DEFAULT_DORK_DB)
    if DORKS_JSON_PATH.exists():
        try:
            with open(DORKS_JSON_PATH, encoding="utf-8") as f:
                user_db = json.load(f)
            db = deep_merge(db, user_db)
        except Exception as exc:  # pylint: disable=broad-except
            print(f"Warning: could not load {DORKS_JSON_PATH}: {exc}")
    try:
        validate_dork_database(db)
    except ValueError as exc:
        print(f"Warning: dork database validation failed: {exc}")
    return db


def get_dorks(
    category: Optional[str] = None, tech: Optional[str] = None
) -> List[DorkPattern]:
    """Return list of DorkPattern for given category or tech.

    If both omitted returns all. Raises ValueError for unknown filters.
    """
    db = load_dorks()
    dorks = db.get("dorks", {})
    tech_to_cat = db.get("tech_to_category", {})

    if tech:
        if tech not in dorks:
            raise ValueError(f"No dorks found for technology: {tech}")
        return [DorkPattern.model_validate(p) for p in dorks[tech]]

    if category:
        if category not in db.get("categories", {}):
            raise ValueError(f"Unknown category: {category}")
        matched: List[DorkPattern] = []
        for t, patterns in dorks.items():
            cat_for_tech = tech_to_cat.get(t, "")
            if cat_for_tech == category or any(
                p.get("category") == category for p in patterns
            ):
                matched.extend([DorkPattern.model_validate(p) for p in patterns])
        return matched

    # all
    all_patterns: List[DorkPattern] = []
    for patterns_list in dorks.values():
        all_patterns.extend([DorkPattern.model_validate(p) for p in patterns_list])
    return all_patterns


def build_query(dork: DorkPattern, term: str = "") -> str:
    """Build final search query. Always quotes the term if provided and not already quoted.
    Preserves any advanced operators present in the base pattern.
    """
    base = dork.pattern.strip()
    term = (term or "").strip()
    if not term:
        return base
    if re.search(r'^["\'](.*)["\']$', term) or any(
        op in base.lower() for op in ["intitle:", "inurl:", "filetype:"]
    ):
        return f"{base} {term}"
    quoted_term = f'"{term}"'
    return f"{base} {quoted_term}"


def list_all_techs() -> List[str]:
    """Return sorted list of all technologies that have dorks."""
    db = load_dorks()
    return sorted(db.get("dorks", {}).keys())


async def generate_dorks_for_tech(
    tech_name: str, category: Optional[str] = None, num_dorks: int = 4
) -> List[DorkPattern]:
    """Use local Ollama to generate high quality dork patterns for a new tech."""
    if not category:
        category = "platforms"
    prompt = f"""Generate {num_dorks} high-quality Google dork patterns for the technology '{tech_name}'.
Category: {category}.
Return only a JSON array of objects with "pattern", "engine" (use "google"), "category".
Make them specific, use OR, quotes, advanced operators where appropriate. Avoid noise.
Example: [{{"pattern": '"powered by {tech_name.lower()}"', "engine": "google", "category": "{category}"}}]]
"""
    try:
        async with httpx.AsyncClient() as client:
            resp = await client.post(
                OLLAMA_CONFIG["url"],
                json={
                    "model": OLLAMA_CONFIG["model"],
                    "prompt": prompt,
                    "format": "json",
                },
                timeout=30.0,
            )
            resp.raise_for_status()
            data = resp.json()
            response_text = data.get("response", "")
            generated = json.loads(response_text)
            if not isinstance(generated, list):
                generated = [generated]
            patterns = []
            for item in generated[:num_dorks]:
                item.setdefault("category", category)
                item.setdefault("engine", "google")
                pat = DorkPattern.model_validate(item)
                patterns.append(pat)
            return patterns
    except Exception:  # pylint: disable=broad-except
        fallback_pattern = f'"powered by {tech_name}" OR "{tech_name.lower()}"'
        return [
            DorkPattern(
                pattern=fallback_pattern,
                engine="google",
                category=category,
            )
            for _ in range(min(2, num_dorks))
        ]


def get_category_choices() -> List[str]:
    """Return sorted list of category IDs for use in CLI wizard."""
    db = load_dorks()
    return sorted(db.get("categories", {}).keys())


def get_tech_choices_for_category(category: str) -> List[str]:
    """Return techs belonging to a given category."""
    db = load_dorks()
    tech_to_cat = db.get("tech_to_category", {})
    dorks = db.get("dorks", {})
    techs = []
    for tech, cat in tech_to_cat.items():
        if cat == category and tech in dorks:
            techs.append(tech)
    for tech, patterns in dorks.items():
        for p in patterns:
            if p.get("category") == category and tech not in techs:
                techs.append(tech)
    return sorted(set(techs))


__all__ = [
    "load_dorks",
    "get_dorks",
    "build_query",
    "list_all_techs",
    "generate_dorks_for_tech",
    "get_category_choices",
    "get_tech_choices_for_category",
]
