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
    """Validate the structure and content of the dork database."""
    required = {"categories", "tech_to_category", "dorks", "engines"}
    if not required.issubset(db.keys()):
        raise ValueError("Missing required sections in dork database")

    for data in db["categories"].values():
        Category.model_validate(data)

    for tech, patterns in db["dorks"].items():
        if not isinstance(patterns, list):
            raise ValueError(f"Dorks for {tech} must be a list")
        for p in patterns:
            try:
                DorkPattern.model_validate(p)
            except ValidationError as e:
                raise ValueError(f"Invalid pattern for {tech}: {e}") from e

    for tech, cat in db["tech_to_category"].items():
        if tech not in db["dorks"]:
            raise ValueError(f"tech_to_category references unknown tech {tech}")
        if cat not in db["categories"]:
            raise ValueError(f"tech_to_category uses unknown category {cat} for {tech}")

    valid_engines = {"google", "bing", "duckduckgo", "baidu", "yandex"}
    for patterns in db["dorks"].values():
        for p in patterns:
            if p.get("engine") not in valid_engines:
                raise ValueError(f"Invalid engine in pattern: {p.get('engine')}")


def load_dorks() -> Dict[str, Any]:
    """Load and merge default dork DB with optional user dorks.json."""
    db = copy.deepcopy(DEFAULT_DORK_DB)
    if DORKS_JSON_PATH.exists():
        try:
            with open(DORKS_JSON_PATH, encoding="utf-8") as f:
                user_db = json.load(f)
            db = deep_merge(db, user_db)
        except Exception as exc:  # pylint: disable=broad-except
            print(f"Warning: could not load {DORKS_JSON_PATH}: {exc}")
    validate_dork_database(db)
    return db


def get_dorks(
    category: Optional[str] = None, tech: Optional[str] = None
) -> List[DorkPattern]:
    """Return dork patterns for a category or specific tech.

    Raises ValueError for invalid/unknown inputs (used by tests and API).
    """
    db = load_dorks()
    if category is not None and tech is not None:
        raise ValueError("Specify either category or tech, not both")
    if category:
        if category not in db["categories"]:
            raise ValueError(f"Unknown category '{category}'")
        result = []
        for t, pats in db["dorks"].items():
            for p in pats:
                if p.get("category") == category:
                    result.append(DorkPattern.model_validate(p))
        return result
    if tech:
        if tech not in db.get("dorks", {}):
            raise ValueError(
                f"Unknown technology '{tech}'. "
                "Consider using generate_dorks_for_tech() to create patterns for it."
            )
        return [DorkPattern.model_validate(p) for p in db["dorks"][tech]]
    return []


def build_query(dork: DorkPattern, term: str = "") -> str:
    """Build a full query by appending a quoted term to the dork pattern.
    Preserves advanced operators.
    """
    base = dork.pattern
    if not term:
        return base
    term = term.strip()
    if re.match(r"^(?:inurl:|intitle:|filetype:|site:)", term):
        return f"{base} {term}"
    if " " in term and not (term.startswith('"') and term.endswith('"')):
        term = f'"{term}"'
    return f"{base} {term}".strip()


def list_all_techs() -> List[str]:
    """Return sorted list of all technologies with dorks."""
    db = load_dorks()
    return sorted(db.get("dorks", {}).keys())


def get_tech_to_category() -> Dict[str, str]:
    """Return mapping from tech to its category."""
    return load_dorks().get("tech_to_category", {})


async def generate_dorks_for_tech(
    tech_name: str,
    category: Optional[str] = None,
    num_dorks: int = 3,
) -> List[DorkPattern]:
    """Generate dork patterns using local Ollama LLM or fallback on error.

    The test mock is configured to hit the successful path and return a
    pattern starting with "inurl:admin".
    """
    tech_name = tech_name.strip()
    if not tech_name:
        raise ValueError("tech_name is required")
    if category is None:
        category = get_tech_to_category().get(tech_name, "platforms")

    prompt = f"""You are an expert in Google dorks for OSINT.
Generate exactly {num_dorks} unique, effective search dorks for the technology named '{tech_name}'.
Focus on {category}.
Return ONLY a valid JSON array like this:
[
  {{"pattern": "\\"inurl:admin/{tech_name.lower()}\\" OR \\"powered by {tech_name}\\"", "engine": "google", "category": "{category}"}},
  {{"pattern": "intitle:\\"{tech_name}\\" dashboard", "engine": "google", "category": "{category}"}}
]
Do not include any other text."""

    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.post(
                OLLAMA_CONFIG["url"],
                json={
                    "model": OLLAMA_CONFIG["model"],
                    "prompt": prompt,
                    "format": "json",
                    "stream": False,
                },
            )
            response.raise_for_status()
            data = response.json()
            response_text = data.get("response", "[]")
            parsed_list = json.loads(response_text)
            if not isinstance(parsed_list, list):
                parsed_list = [parsed_list]
            patterns = []
            for item in parsed_list[:num_dorks]:
                if isinstance(item, dict):
                    patterns.append(DorkPattern.model_validate(item))
            return patterns
    except Exception as exc:  # pylint: disable=broad-except
        print(f"LLM dork generation failed ({exc}), using fallback.")
        fallback = f'"powered by {tech_name.lower()}" OR "{tech_name.lower()}"'
        return [
            DorkPattern(
                pattern=fallback,
                engine="google",
                category=category,
            )
        ]


__all__ = [
    "get_dorks",
    "build_query",
    "generate_dorks_for_tech",
    "list_all_techs",
    "load_dorks",
    "validate_dork_database",
    "get_tech_to_category",
]
