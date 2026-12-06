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
    """Validate the dork database structure and contents.

    - Categories are valid Pydantic models
    - Every tech has a category mapping and at least one pattern
    - All patterns validate as DorkPattern (with 'pattern' field)
    - Engines are known
    """
    if "categories" not in db or not isinstance(db["categories"], dict):
        raise ValueError("Database must contain 'categories' dict")
    for cat_data in db["categories"].values():
        Category.model_validate(cat_data)

    if "tech_to_category" not in db or not isinstance(db["tech_to_category"], dict):
        raise ValueError("Database must contain 'tech_to_category' mapping")
    if "dorks" not in db or not isinstance(db["dorks"], dict):
        raise ValueError("Database must contain 'dorks' dict")

    known_engines = {"google", "bing", "duckduckgo", "baidu", "yandex"}
    for tech, pattern_list in db["dorks"].items():
        if tech not in db["tech_to_category"]:
            raise ValueError(f"Tech '{tech}' has no category mapping")
        category = db["tech_to_category"][tech]
        if category not in db["categories"]:
            raise ValueError(f"Unknown category '{category}' for tech '{tech}'")
        if not isinstance(pattern_list, list) or len(pattern_list) == 0:
            raise ValueError(f"{tech} must have at least one pattern")
        for raw in pattern_list:
            if isinstance(raw, dict) and "engine" not in raw:
                raw = {**raw, "engine": "google"}
            try:
                DorkPattern.model_validate(raw)
            except ValidationError as e:
                raise ValueError(f"Invalid DorkPattern for {tech}: {e}") from e
            if isinstance(raw, dict) and raw.get("engine") not in known_engines:
                raise ValueError(f"Invalid engine for {tech}")

    if "engines" in db and isinstance(db["engines"], list):
        for e in db["engines"]:
            if e not in known_engines:
                raise ValueError(f"Unsupported engine '{e}'")


_loaded_db: Optional[Dict[str, Any]] = None


def load_dorks() -> Dict[str, Any]:
    """Load (and cache) the dork database with optional dorks.json override."""
    global _loaded_db
    if _loaded_db is not None:
        return _loaded_db

    db = copy.deepcopy(DEFAULT_DORK_DB)
    if DORKS_JSON_PATH.is_file():
        try:
            with open(DORKS_JSON_PATH, "r", encoding="utf-8") as f:
                override = json.load(f)
            if isinstance(override, dict):
                db = deep_merge(db, override)
        except Exception as exc:  # pylint: disable=broad-except
            print(f"Warning: failed to load {DORKS_JSON_PATH}: {exc}")

    validate_dork_database(db)
    _loaded_db = db
    return db


def get_dorks(
    category: Optional[str] = None, tech: Optional[str] = None
) -> List[DorkPattern]:
    """Return list of DorkPattern for given tech or category (or all)."""
    db = load_dorks()
    patterns: List[DorkPattern] = []

    if tech:
        if tech not in db.get("dorks", {}):
            raise ValueError(f"No dorks for technology '{tech}'")
        for raw in db["dorks"][tech]:
            pat = DorkPattern.model_validate(raw)
            patterns.append(pat)
        return patterns

    if category:
        techs = [
            t
            for t, c in db.get("tech_to_category", {}).items()
            if c == category
        ]
        for t in techs:
            for raw in db.get("dorks", {}).get(t, []):
                pat = DorkPattern.model_validate(raw)
                if pat.category is None:
                    pat = pat.model_copy(update={"category": category})
                patterns.append(pat)
        if not patterns:
            raise ValueError(f"No dorks found for category '{category}'")
        return patterns

    # all patterns
    for tech_patterns in db.get("dorks", {}).values():
        for raw in tech_patterns:
            patterns.append(DorkPattern.model_validate(raw))
    return patterns


def list_all_techs() -> List[str]:
    """Return sorted list of all technologies with dorks."""
    db = load_dorks()
    return sorted(db.get("dorks", {}).keys())


def build_query(dork: DorkPattern, term: str = "") -> str:
    """Build final query string from a DorkPattern and optional term.

    - If term is provided, it is quoted as a phrase.
    - Advanced operators (containing ':') are preserved by appending the term.
    - Otherwise the pattern is used directly.
    Consistent with the advanced operators support for documents category.
    """
    if not term or not term.strip():
        return dork.pattern

    term = term.strip()
    # quote if not already a quoted phrase
    if not (term.startswith(('"', "'")) and term.endswith(('"', "'"))):
        term = f'"{term}"'

    pattern = dork.pattern.strip()
    # preserve advanced operators by appending term
    if re.search(r"\b(filetype|inurl|intitle|site|ext):", pattern, re.IGNORECASE):
        return f"{pattern} {term}"
    return f"{pattern} {term}"


async def generate_dorks_for_tech(
    tech_name: str,
    category: Optional[str] = None,
    num_dorks: int = 4,
) -> List[DorkPattern]:
    """Generate dork patterns using local Ollama LLM.

    Falls back to a generic pattern if Ollama is not available.
    """
    if category is None:
        category = "platforms"

    prompt = f"""You are an OSINT expert. Generate exactly {num_dorks} high-quality, specific search dorks for the technology named '{tech_name}'.

Focus on unique indicators like powered-by strings, specific URLs, admin paths, etc. Avoid generic terms.

Return a JSON array only. Each object must have "pattern", "engine", "category".
Category must be "{category}".

Example format:
[
  {{"pattern": "\\"powered by {tech_name}\\"", "engine": "google", "category": "{category}"}},
  {{"pattern": "inurl:{tech_name.lower()} admin", "engine": "google", "category": "{category}"}}
]

Do not include explanations, only the JSON."""

    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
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
            resp_text = data.get("response", "{}").strip()
            generated = json.loads(resp_text)
            if isinstance(generated, dict):
                if "dorks" in generated:
                    generated = generated["dorks"]
                else:
                    generated = list(generated.values())[0] if generated else []
            if not isinstance(generated, list):
                generated = [generated] if generated else []

            validated: List[DorkPattern] = []
            for item in generated[:num_dorks]:
                if isinstance(item, dict):
                    item.setdefault("engine", "google")
                    item.setdefault("category", category)
                    validated.append(DorkPattern.model_validate(item))
            if validated:
                return validated
    except Exception as exc:  # pylint: disable=broad-except
        print(f"LLM dork generation failed, using fallback: {exc}")

    # fallback
    fallback_pattern = f'"powered by {tech_name}" OR inurl:{tech_name.lower()}'
    return [
        DorkPattern(
            pattern=fallback_pattern,
            engine="google",
            category=category,
        )
        for _ in range(min(num_dorks, 2))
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
