"""Dork database loader, query builder and LLM helper.

Loads (and deep-merges) the curated dork patterns from DEFAULT_DORK_DB
and an optional dorks.json. Provides filtered access by tech or category,
query construction that automatically quotes terms, validation, and
an Ollama-based generator for new technologies.
"""

import copy
import json
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx

from pydantic import ValidationError

from .config import DEFAULT_DORK_DB, DORKS_JSON_PATH, OLLAMA_CONFIG
from .models import DorkPattern


def _deep_merge(base: Dict[str, Any], update: Dict[str, Any]) -> Dict[str, Any]:
    """Recursively merge update into base (in-place)."""
    for key, value in update.items():
        if (
            key in base
            and isinstance(base[key], dict)
            and isinstance(value, dict)
        ):
            base[key] = _deep_merge(base[key], value)
        else:
            base[key] = value
    return base


def load_dorks() -> Dict[str, Any]:
    """Return the merged dork database (defaults + optional dorks.json).

    The user file is deep-merged; validation runs on every load.
    """
    db = copy.deepcopy(DEFAULT_DORK_DB)
    if DORKS_JSON_PATH.exists():
        try:
            with open(DORKS_JSON_PATH, encoding="utf-8") as f:
                user_db: Dict[str, Any] = json.load(f)
            db = _deep_merge(db, user_db)
        except (OSError, json.JSONDecodeError, TypeError, KeyError):
            # Silently fall back to embedded defaults
            pass
    validate_dork_database(db)
    return db


def validate_dork_database(db: Dict[str, Any]) -> None:
    """Validate structure, categories, tech mapping and Pydantic models.

    Raises ValueError on serious problems; extra techs without a mapping
    are allowed (they can be added via dorks.json).
    """
    if not all(k in db for k in ("categories", "dorks", "tech_to_category")):
        raise ValueError("Dork database missing required top-level keys")

    categories = db["categories"]
    tech_to_category = db["tech_to_category"]
    dorks = db["dorks"]

    for tech, cat in tech_to_category.items():
        if cat not in categories:
            raise ValueError(f"tech_to_category maps {tech} to unknown category {cat}")

    for tech, pattern_list in dorks.items():
        for idx, raw in enumerate(pattern_list):
            data = dict(raw)
            # ensure category is present for the model
            if "category" not in data and tech in tech_to_category:
                data["category"] = tech_to_category[tech]
            try:
                DorkPattern.model_validate(data)
            except ValidationError as exc:
                raise ValueError(
                    f"Invalid pattern #{idx} for tech '{tech}': {exc}"
                ) from exc


def get_tech_to_category() -> Dict[str, str]:
    """Return technology → category mapping from the loaded database."""
    db = load_dorks()
    return db.get("tech_to_category", {})


def get_dorks(
    category: Optional[str] = None, tech: Optional[str] = None
) -> List[DorkPattern]:
    """Return DorkPattern objects filtered by category or specific tech.

    When both are supplied tech takes precedence. When a category is
    requested we return every pattern whose tech maps to that category.
    """
    db = load_dorks()
    dork_dict = db.get("dorks", {})
    tech_to_cat = get_tech_to_category()

    if tech:
        if tech not in dork_dict:
            raise ValueError(f"No dorks defined for technology '{tech}'")
        raw_patterns = dork_dict[tech]
        return [DorkPattern.model_validate(p) for p in raw_patterns]

    if category:
        patterns: List[DorkPattern] = []
        for t, raw_list in dork_dict.items():
            if tech_to_cat.get(t) == category:
                for raw in raw_list:
                    data = dict(raw)
                    data.setdefault("category", category)
                    patterns.append(DorkPattern.model_validate(data))
        return patterns

    # all patterns
    all_patterns: List[DorkPattern] = []
    for raw_list in dork_dict.values():
        for raw in raw_list:
            all_patterns.append(DorkPattern.model_validate(raw))
    return all_patterns


def build_query(dork: DorkPattern, term: str = "") -> str:
    """Build a search query from a DorkPattern and an optional term.

    The term is automatically wrapped as a phrase unless it already
    appears quoted or the pattern contains advanced operators. This
    matches the behaviour documented in the README and examples.
    """
    base = dork.pattern.strip()
    term = term.strip()
    if not term:
        return base

    # do not re-quote already-quoted terms or operator-heavy strings
    if not (
        (term.startswith('"') and term.endswith('"'))
        or (term.startswith("'") and term.endswith("'"))
        or any(
            op in term.lower()
            for op in ("intitle:", "inurl:", "filetype:", "site:")
        )
    ):
        term = f'"{term}"'

    return f"{base} {term}".strip()


async def generate_dorks_for_tech(
    tech_name: str,
    category: Optional[str] = None,
    num_dorks: int = 4,
) -> List[DorkPattern]:
    """Generate fresh dork patterns via local Ollama (llama3.2 by default).

    Falls back to a generic pattern if Ollama is unavailable or returns
    invalid JSON. The returned objects are always validated.
    """
    if not category:
        tech_to_cat = get_tech_to_category()
        category = tech_to_cat.get(tech_name, "platforms")

    prompt = (
        f'Generate exactly {num_dorks} high-quality Google dork patterns '
        f'for the technology "{tech_name}" (category: {category}).\n'
        'Return ONLY a JSON array of objects with keys "pattern", '
        '"engine" (use "google") and "category". '
        'Use OR, quotes, intitle:, inurl:, filetype: where appropriate.\n'
        'Example: [{"pattern": "\\"powered by acme\\"", "engine": "google", '
        f'"category": "{category}"}}]'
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
            response_text = data.get("response", "[]")
            generated = json.loads(response_text)

            if isinstance(generated, dict):
                generated = generated.get("dorks", [generated])

            if not isinstance(generated, list):
                generated = [generated]

            patterns = []
            for item in generated[:num_dorks]:
                item = dict(item)
                item.setdefault("engine", "google")
                item.setdefault("category", category)
                patterns.append(DorkPattern.model_validate(item))
            return patterns or _fallback_dorks(tech_name, category, num_dorks)

    except Exception:  # pylint: disable=broad-except
        return _fallback_dorks(tech_name, category, num_dorks)


def _fallback_dorks(
    tech_name: str, category: str, num_dorks: int
) -> List[DorkPattern]:
    """Simple fallback when Ollama is not available."""
    base = f'"powered by {tech_name.lower()}" OR "{tech_name.lower()}"'
    return [
        DorkPattern(pattern=base, engine="google", category=category)
        for _ in range(min(num_dorks, 3))
    ]


def list_all_techs() -> List[str]:
    """Return alphabetically sorted list of every technology with dorks."""
    db = load_dorks()
    return sorted(db.get("dorks", {}).keys())


def get_category_choices() -> List[Dict[str, Any]]:
    """Return category metadata suitable for CLI prompts / UI."""
    db = load_dorks()
    cats = db.get("categories", {})
    return [
        {
            "id": data.get("id", key),
            "name": data.get("name", key),
            "icon": data.get("icon", ""),
            "description": data.get("description", ""),
        }
        for key, data in cats.items()
    ]


def get_tech_choices_for_category(category: str) -> List[str]:
    """Return technologies that belong to the given category."""
    tech_to_cat = get_tech_to_category()
    return sorted(t for t, c in tech_to_cat.items() if c == category)


__all__ = [
    "load_dorks",
    "validate_dork_database",
    "get_tech_to_category",
    "get_dorks",
    "build_query",
    "generate_dorks_for_tech",
    "list_all_techs",
    "get_category_choices",
    "get_tech_choices_for_category",
]
