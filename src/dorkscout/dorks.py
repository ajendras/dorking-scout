"""Dork database loader, query builder and LLM helper for generating new dorks.

Loads the DEFAULT_DORK_DB from config and merges with optional dorks.json.
Provides validated access via get_dorks(category= or tech=), with strict error
for unknown values or conflicting params (restored). build_query intelligently
combines the dork pattern with additional term (quoting it). The generate
function uses local Ollama to suggest patterns for new technologies.
"""

import copy
import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx

from .config import DEFAULT_DORK_DB, DORKS_JSON_PATH, OLLAMA_CONFIG
from .models import DorkPattern


def load_dorks() -> Dict[str, Any]:
    """Load dork database with deep merge from optional dorks.json override."""
    db = copy.deepcopy(DEFAULT_DORK_DB)
    if DORKS_JSON_PATH.is_file():
        try:
            with open(DORKS_JSON_PATH, "r", encoding="utf-8") as f:
                user_db: Dict[str, Any] = json.load(f)
            # deep merge for dorks
            if "dorks" in user_db:
                for tech, patterns in user_db["dorks"].items():
                    if tech in db.get("dorks", {}):
                        db["dorks"][tech].extend(patterns)
                    else:
                        db.setdefault("dorks", {})[tech] = patterns
            if "tech_to_category" in user_db:
                db.setdefault("tech_to_category", {}).update(
                    user_db["tech_to_category"]
                )
            if "categories" in user_db:
                db.setdefault("categories", {}).update(user_db["categories"])
        except (IOError, json.JSONDecodeError, TypeError) as exc:
            print(f"Warning: Failed to load custom dorks from {DORKS_JSON_PATH}: {exc}")
    validate_dork_database(db)
    return db


def validate_dork_database(db: Dict[str, Any]) -> None:
    """Basic validation of dork DB structure and references."""
    required = ["categories", "tech_to_category", "dorks", "engines"]
    for key in required:
        if key not in db:
            raise ValueError(f"Missing required key '{key}' in dork database")
    for tech, cat in db["tech_to_category"].items():
        if cat not in db["categories"]:
            raise ValueError(f"tech_to_category maps {tech} to unknown category {cat}")
    for tech, pattern_list in db["dorks"].items():
        if not isinstance(pattern_list, list):
            raise ValueError(f"Dorks for {tech} must be a list")
        for pattern in pattern_list:
            if not isinstance(pattern, dict) or "pattern" not in pattern or "engine" not in pattern:
                raise ValueError(f"Invalid pattern for {tech}")
            if pattern["engine"] not in db["engines"]:
                raise ValueError(f"Unknown engine '{pattern['engine']}' in dork for {tech}")


def get_dorks(
    category: Optional[str] = None, tech: Optional[str] = None
) -> List[DorkPattern]:
    """Get dork patterns for a given category or specific tech.

    Exactly one of category or tech should be provided.
    Raises ValueError for unknown values or both params (restored behavior).
    """
    db = load_dorks()
    if category is not None and tech is not None:
        raise ValueError("Cannot provide both category and tech; choose one.")
    if category is not None:
        if category not in db.get("categories", {}):
            raise ValueError(f"Unknown category: {category}")
        # collect patterns for the category
        result: List[DorkPattern] = []
        tech_to_cat = db.get("tech_to_category", {})
        dork_map = db.get("dorks", {})
        for t, c in tech_to_cat.items():
            if c == category and t in dork_map:
                for p in dork_map[t]:
                    result.append(DorkPattern.model_validate(p))
        # also any direct category match in dorks (for documents etc)
        for t, patterns in dork_map.items():
            for p in patterns:
                if p.get("category") == category:
                    dpattern = DorkPattern.model_validate(p)
                    if dpattern not in result:
                        result.append(dpattern)
        return result
    if tech is not None:
        dork_map = db.get("dorks", {})
        if tech not in dork_map:
            raise ValueError(f"Unknown category/technology: {tech}")
        result = []
        for p in dork_map[tech]:
            result.append(DorkPattern.model_validate(p))
        return result
    # default all
    result = []
    for t, ps in db.get("dorks", {}).items():
        for p in ps:
            result.append(DorkPattern.model_validate(p))
    return result


def build_query(dork: DorkPattern, term: str = "") -> str:
    """Combine dork pattern with optional search term.

    Automatically quotes the term for precision. Preserves advanced operators
    like filetype:, intitle:, inurl: by appending the term.
    """
    if not term or not term.strip():
        return dork.pattern
    term = term.strip()
    # quote if not already a phrase or operator
    if not (term.startswith(('"', "'")) and term.endswith(('"', "'"))) and not any(
        op in term for op in [":", "site=", "inurl=", "intitle="]
    ):
        term = f'"{term}"'
    pattern = dork.pattern.strip()
    # if pattern already contains operators, append term
    if any(
        op in pattern.lower()
        for op in ["filetype:", "intitle:", "inurl:", "site:", "ext:"]
    ):
        return f"{pattern} {term}".strip()
    # otherwise combine with OR
    return f"{pattern} {term}".strip()


async def generate_dorks_for_tech(
    tech_name: str, category: Optional[str] = None, num_dorks: int = 3
) -> List[DorkPattern]:
    """Generate dork patterns using local Ollama LLM. Falls back to generic pattern."""
    if category is None:
        category = "platforms"
    prompt = f"""You are an OSINT expert. Generate exactly {num_dorks} effective search dorks for discovering websites using '{tech_name}'.

Focus on high-signal patterns like "powered by", specific URLs, headers, or filetype operators.

Return ONLY a valid JSON array like:
[
  {{"pattern": "\\"powered by {tech_name}\\"", "engine": "google", "category": "{category}"}},
  {{"pattern": "inurl:{tech_name.lower()} admin", "engine": "google", "category": "{category}"}}
]
No extra text."""
    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.post(
                OLLAMA_CONFIG["url"],
                json={
                    "model": OLLAMA_CONFIG["model"],
                    "prompt": prompt,
                    "stream": False,
                    "temperature": 0.7,
                },
            )
            response.raise_for_status()
            data = response.json()
            text = data.get("response", "{}")
            # extract JSON array
            match = re.search(r"\[\s*\{.*\}\s*\]", text, re.DOTALL)
            if match:
                json_str = match.group(0)
                raw_list = json.loads(json_str)
                patterns = []
                for item in raw_list[:num_dorks]:
                    item.setdefault("engine", "google")
                    item.setdefault("category", category)
                    patterns.append(DorkPattern.model_validate(item))
                return patterns
    except Exception as exc:  # pylint: disable=broad-except
        print(f"Could not generate dorks with Ollama: {exc}. Using fallback.")
    # fallback
    fallback_pattern = f'"powered by {tech_name}" OR "using {tech_name}" OR inurl:{tech_name.lower()}'
    return [
        DorkPattern(
            pattern=fallback_pattern,
            engine="google",
            category=category,
        )
    ]


def list_all_techs() -> List[str]:
    """Return sorted list of all technologies with dorks."""
    db = load_dorks()
    return sorted(db.get("dorks", {}).keys())


def get_category_choices() -> List[Dict[str, Any]]:
    """Return list of category dicts for interactive wizard."""
    db = load_dorks()
    cats = db.get("categories", {})
    return [
        {
            "id": key,
            "name": info.get("name", key),
            "icon": info.get("icon", "🔎"),
            "description": info.get("description", ""),
        }
        for key, info in cats.items()
    ]


def get_tech_choices_for_category(category: str) -> List[Dict[str, str]]:
    """Return techs belonging to a category for wizard."""
    db = load_dorks()
    tech_map = db.get("tech_to_category", {})
    dorks = db.get("dorks", {})
    choices = []
    for tech, cat in tech_map.items():
        if cat == category and tech in dorks:
            choices.append({"id": tech, "name": tech})
    # for categories like documents that may not have tech_to_category
    if not choices and category in db.get("categories", {}):
        for tech in dorks:
            for p in dorks[tech]:
                if p.get("category") == category:
                    choices.append({"id": tech, "name": tech})
                    break
    return choices
