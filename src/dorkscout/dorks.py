"""Dork database loader, helpers and LLM generator for Dork Scout.

Loads merged dork patterns from DEFAULT_DORK_DB and optional dorks.json.
Provides filtered access by tech or category, query builder that intelligently
handles terms and advanced operators, catalog helpers for CLI/UI and a
local-Ollama powered dork generator with fallback.
"""

import copy
import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx

from .config import (
    DEFAULT_DORK_DB,
    DORKS_JSON_PATH,
    get_search_engines,
    OLLAMA_CONFIG,
)
from .models import DorkPattern


def load_dorks() -> Dict[str, Any]:
    """Load and merge the default dork database with any user-provided dorks.json.

    Performs deep merge for new techs/categories and validates the result.
    Returns the full database dict.
    """
    db = copy.deepcopy(DEFAULT_DORK_DB)
    if DORKS_JSON_PATH.is_file():
        try:
            with open(DORKS_JSON_PATH, encoding="utf-8") as f:
                user_db: Dict[str, Any] = json.load(f)

            if "categories" in user_db and isinstance(user_db["categories"], dict):
                db.setdefault("categories", {}).update(user_db["categories"])

            if "tech_to_category" in user_db and isinstance(
                user_db["tech_to_category"], dict
            ):
                db.setdefault("tech_to_category", {}).update(
                    user_db["tech_to_category"]
                )

            if "dorks" in user_db and isinstance(user_db["dorks"], dict):
                dorks = db.setdefault("dorks", {})
                for tech, patterns in user_db["dorks"].items():
                    if isinstance(patterns, list):
                        dorks.setdefault(tech, []).extend(patterns)
        except Exception as exc:  # pylint: disable=broad-except
            print(f"Warning: could not load {DORKS_JSON_PATH}: {exc}")
    validate_dork_database(db)
    return db


def validate_dork_database(db: Dict[str, Any]) -> None:
    """Validate the dork database structure, mappings and patterns.

    Raises ValueError on any inconsistency.
    """
    if "categories" not in db or not isinstance(db["categories"], dict):
        raise ValueError("categories section is required")

    tech_to_category = db.get("tech_to_category", {})
    if not isinstance(tech_to_category, dict) or not tech_to_category:
        raise ValueError("tech_to_category mapping is required and must not be empty")

    dorks_section = db.get("dorks", {})
    if not isinstance(dorks_section, dict):
        raise ValueError("dorks section must be a dict")

    valid_engines = set(get_search_engines())

    for tech, category in tech_to_category.items():
        if category not in db["categories"]:
            raise ValueError(
                f"tech '{tech}' maps to unknown category '{category}'"
            )

    for tech, pattern_list in dorks_section.items():
        if not isinstance(pattern_list, list):
            raise ValueError(f"dorks for {tech} must be a list")
        for i, raw in enumerate(pattern_list):
            pattern_dict = dict(raw)
            if "category" not in pattern_dict and tech in tech_to_category:
                pattern_dict["category"] = tech_to_category[tech]
            try:
                DorkPattern.model_validate(pattern_dict)
            except Exception as e:  # pylint: disable=broad-except
                raise ValueError(
                    f"Invalid pattern for {tech} at index {i}: {e}"
                ) from e
            if pattern_dict.get("engine") not in valid_engines:
                raise ValueError(
                    f"Invalid engine '{pattern_dict.get('engine')}' for {tech}"
                )


def get_tech_to_category() -> Dict[str, str]:
    """Return the full technology-to-category mapping.

    Used internally by get_dorks(), get_tech_choices_for_category() and
    exposed publicly for tests and extensions.
    """
    db = load_dorks()
    return db.get("tech_to_category", {})


def get_dorks(
    category: Optional[str] = None, tech: Optional[str] = None
) -> List[DorkPattern]:
    """Get dork patterns, filtered by category or specific tech.

    If both are None returns patterns for all technologies.
    """
    db = load_dorks()
    tech_to_cat = get_tech_to_category()
    dork_db = db.get("dorks", {})

    if tech:
        if tech not in dork_db or not dork_db[tech]:
            raise ValueError(f"No dorks found for technology: {tech}")
        patterns = dork_db[tech]
        return [DorkPattern.model_validate(p) for p in patterns]

    if category:
        if category not in db.get("categories", {}):
            raise ValueError(f"Unknown category: {category}")
        matching_techs = [t for t, c in tech_to_cat.items() if c == category]
        all_patterns: List[DorkPattern] = []
        for t in matching_techs:
            if t in dork_db:
                all_patterns.extend(
                    [DorkPattern.model_validate(p) for p in dork_db[t]]
                )
        return all_patterns

    # return everything
    all_patterns = []
    for patterns in dork_db.values():
        all_patterns.extend([DorkPattern.model_validate(p) for p in patterns])
    return all_patterns


def build_query(dork: DorkPattern, term: str = "") -> str:
    """Build a search query from a dork pattern and optional term.

    Automatically quotes the term as a phrase if not already quoted.
    Preserves advanced operators like filetype:, intitle:, inurl:.
    """
    pattern = dork.pattern.strip()
    term = term.strip()
    if not term:
        return pattern

    # quote term unless already quoted
    if not (
        (term.startswith('"') and term.endswith('"'))
        or (term.startswith("'") and term.endswith("'"))
    ):
        term = f'"{term}"'

    # preserve advanced operators by appending rather than OR-ing
    if re.search(r"(filetype:|intitle:|inurl:|site:|OR|AND)", pattern, re.I):
        return f"{pattern} {term}"

    return f"{pattern} {term}"


async def generate_dorks_for_tech(
    tech_name: str,
    category: Optional[str] = None,
    num_dorks: int = 4,
) -> List[DorkPattern]:
    """Use local Ollama to generate dork patterns for a new technology.

    Falls back to a generic pattern if Ollama is unavailable.
    """
    if not category:
        category = "platforms"

    prompt = f"""Generate {num_dorks} high-quality Google dork patterns for the technology '{tech_name}'.
Category: {category}.
Return ONLY a JSON array of objects, each with "pattern", "engine" (use "google"), "category".
Make them specific, avoid noise. Use operators like "powered by", inurl, intitle, filetype where appropriate.
Example:
[
  {{"pattern": "\\"powered by {tech_name}\\"", "engine": "google", "category": "{category}"}},
  ...
]
"""

    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.post(
                OLLAMA_CONFIG["url"],
                json={
                    "model": OLLAMA_CONFIG["model"],
                    "prompt": prompt,
                    "stream": False,
                    "format": "json",
                },
            )
            resp.raise_for_status()
            data = resp.json()
            response_text = data.get("response", "[]").strip()

            # extract JSON array if model added extra text
            json_match = re.search(r"(\[.*\])", response_text, re.DOTALL)
            if json_match:
                json_str = json_match.group(1)
            else:
                json_str = response_text

            patterns_data = json.loads(json_str)
            if not isinstance(patterns_data, list):
                patterns_data = [patterns_data]

            patterns = []
            for item in patterns_data[:num_dorks]:
                if isinstance(item, dict):
                    item.setdefault("engine", "google")
                    item.setdefault("category", category)
                    pat = DorkPattern.model_validate(item)
                    patterns.append(pat)
            if patterns:
                return patterns
    except Exception as exc:  # pylint: disable=broad-except
        print(f"LLM dork generation failed: {exc}. Using fallback.")

    # fallback
    fallback = DorkPattern(
        pattern=f'"powered by {tech_name}" OR "inurl:{tech_name.lower()}"',
        engine="google",
        category=category,
    )
    return [fallback]


def list_all_techs() -> List[str]:
    """Return sorted list of all technologies with dorks."""
    db = load_dorks()
    return sorted(db.get("dorks", {}).keys())


def get_category_choices() -> List[Dict[str, Any]]:
    """Return list of categories for UI/CLI selection."""
    db = load_dorks()
    cats = db.get("categories", {})
    return [
        {
            "id": data.get("id", cid),
            "name": data.get("name", cid.title()),
            "icon": data.get("icon", "🔎"),
            "description": data.get("description", ""),
        }
        for cid, data in cats.items()
    ]


def get_tech_choices_for_category(category: str) -> List[str]:
    """Return technologies belonging to a given category."""
    mapping = get_tech_to_category()
    return sorted([t for t, c in mapping.items() if c == category])


def get_dork_summary() -> Dict[str, Any]:
    """Return summary of categories, tech counts and dork counts for the list command."""
    db = load_dorks()
    tech_to_cat = get_tech_to_category()
    dorks = db.get("dorks", {})
    summary: Dict[str, Any] = {}
    for cat_id, cat_data in db.get("categories", {}).items():
        cat_techs = [t for t, c in tech_to_cat.items() if c == cat_id]
        total_dorks = sum(len(dorks.get(t, [])) for t in cat_techs)
        summary[cat_id] = {
            "name": cat_data.get("name", cat_id),
            "tech_count": len(cat_techs),
            "dork_count": total_dorks,
            "techs": cat_techs,
        }
    return summary
