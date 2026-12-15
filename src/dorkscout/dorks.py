"""Dork loading, query building, catalog helpers and LLM dork generation.

Central module for accessing the curated dork database, building engine-safe
queries (with automatic phrase quoting for terms), providing CLI-friendly
summary and choice lists, and generating new patterns via local Ollama.

All functions automatically load the merged database (DEFAULT_DORK_DB + optional
dorks.json with deep merge and validation).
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
    get_big_brand_keywords,
)
from .models import DorkPattern


def load_dorks() -> Dict[str, Any]:
    """Load dork database with optional override from dorks.json.

    Performs deep merge for categories and tech_to_category.
    """
    db = copy.deepcopy(DEFAULT_DORK_DB)
    if DORKS_JSON_PATH.exists():
        try:
            with open(DORKS_JSON_PATH, "r", encoding="utf-8") as f:
                custom_db = json.load(f)
            if "categories" in custom_db:
                for cat_id, cat_data in custom_db["categories"].items():
                    if cat_id in db.get("categories", {}):
                        if "techs" in cat_data:
                            db["categories"][cat_id].setdefault("techs", {}).update(
                                cat_data["techs"]
                            )
                    else:
                        db.setdefault("categories", {})[cat_id] = cat_data
            if "tech_to_category" in custom_db:
                db.setdefault("tech_to_category", {}).update(
                    custom_db["tech_to_category"]
                )
        except (json.JSONDecodeError, IOError) as exc:
            print(f"Warning: could not load custom dorks.json: {exc}")
    return db


def validate_dork_database(db: Dict[str, Any]) -> None:
    """Basic validation of the dork db structure."""
    if "categories" not in db or not isinstance(db["categories"], dict):
        raise ValueError("Invalid dork database: missing categories")
    for cat in db["categories"].values():
        if "techs" in cat:
            for tech_data in cat["techs"].values():
                if "patterns" in tech_data:
                    for pattern in tech_data["patterns"]:
                        DorkPattern.model_validate(pattern)


def get_dorks(
    category: Optional[str] = None, tech: Optional[str] = None
) -> List[DorkPattern]:
    """Return list of DorkPattern for given category or tech.

    If both are None, returns all patterns.
    """
    db = load_dorks()
    validate_dork_database(db)
    patterns: List[DorkPattern] = []
    t2c = get_tech_to_category()
    if tech:
        tech_key = tech.lower().strip()
        cat = t2c.get(tech_key)
        if not cat:
            raise ValueError(f"No category found for technology '{tech}'")
        category = cat
    if category:
        cat_data = db.get("categories", {}).get(category)
        if not cat_data:
            raise ValueError(f"Unknown category: {category}")
        for tech_data in cat_data.get("techs", {}).values():
            for p in tech_data.get("patterns", []):
                if isinstance(p, dict) and "category" not in p:
                    p = dict(p, category=category)
                patterns.append(DorkPattern.model_validate(p))
    else:
        for cat_data in db.get("categories", {}).values():
            for tech_data in cat_data.get("techs", {}).values():
                for p in tech_data.get("patterns", []):
                    patterns.append(DorkPattern.model_validate(p))
    return patterns


def build_query(dork: DorkPattern, term: str = "") -> str:
    """Build a search query from a dork pattern and optional term.

    Automatically treats the term as a phrase by wrapping in quotes
    (unless already quoted). Preserves advanced operators like filetype:,
    intitle:, inurl:.
    """
    base = dork.pattern.strip()
    term = (term or "").strip()
    if not term:
        return base
    if term.startswith(('"', "'")) or any(
        op in term for op in [":", "intitle", "inurl", "filetype", "site"]
    ):
        return f"{base} {term}"
    return f'{base} "{term}"'


async def generate_dorks_for_tech(
    tech_name: str,
    category: Optional[str] = "platforms",
    num_dorks: int = 4,
) -> List[DorkPattern]:
    """Generate high-quality dork patterns for a new technology using Ollama.

    Falls back to a generic pattern if Ollama is not available.
    """
    prompt = f"""You are an OSINT expert. Generate exactly {num_dorks} unique, high-signal Google dorks for the technology '{tech_name}'.

Focus on:
- "powered by {tech_name}"
- inurl:admin OR inurl:login OR inurl:dashboard
- site:.com intitle:"{tech_name}"
- footer signatures, technology specific strings.

Return ONLY a JSON array of objects with "pattern" and "engine" (google or bing).

Example: [{{"pattern": "\\"powered by {tech_name}\\"", "engine": "google"}}]"""
    try:
        async with httpx.AsyncClient(timeout=OLLAMA_CONFIG.get("timeout", 30)) as client:
            response = await client.post(
                OLLAMA_CONFIG["url"],
                json={
                    "model": OLLAMA_CONFIG["model"],
                    "prompt": prompt,
                    "stream": False,
                    "format": "json",
                },
            )
            response.raise_for_status()
            data = response.json()
            raw = data.get("response", str(data))
            if isinstance(raw, str):
                generated = json.loads(raw.strip())
            else:
                generated = raw
            if not isinstance(generated, list):
                generated = [generated]
            result = []
            for item in generated[:num_dorks]:
                if isinstance(item, str):
                    item = {"pattern": item, "engine": "google"}
                if "category" not in item:
                    item["category"] = category
                result.append(DorkPattern.model_validate(item))
            return result
    except Exception:
        fallback_pattern = f'"powered by {tech_name.lower()}" OR "{tech_name.lower()}"'
        return [
            DorkPattern(
                pattern=fallback_pattern,
                engine="google",
                category=category or "platforms",
            )
            for _ in range(min(num_dorks, 2))
        ]


def list_all_techs() -> List[str]:
    """Return sorted list of all technologies with dorks."""
    db = load_dorks()
    techs: set[str] = set()
    for cat in db.get("categories", {}).values():
        techs.update(cat.get("techs", {}).keys())
    return sorted(techs)


def get_category_choices() -> List[Dict[str, str]]:
    """Return list of categories for CLI/UI selection."""
    db = load_dorks()
    choices = []
    for cat in db.get("categories", {}).values():
        choices.append(
            {
                "id": cat["id"],
                "name": cat["name"],
                "icon": cat.get("icon", "🔎"),
            }
        )
    return choices


def get_tech_choices_for_category(category_id: str) -> List[str]:
    """Return list of tech names under a category."""
    db = load_dorks()
    cat = db.get("categories", {}).get(category_id)
    if not cat:
        return []
    return sorted(cat.get("techs", {}).keys())


def get_dork_summary() -> Dict[str, Dict[str, Any]]:
    """Return summary of categories with tech and dork counts."""
    db = load_dorks()
    summary: Dict[str, Dict[str, Any]] = {}
    for cat_id, cat in db.get("categories", {}).items():
        tech_count = len(cat.get("techs", {}))
        dork_count = 0
        for tech in cat.get("techs", {}).values():
            dork_count += len(tech.get("patterns", []))
        summary[cat_id] = {
            "name": cat.get("name", cat_id),
            "tech_count": tech_count,
            "dork_count": dork_count,
            "icon": cat.get("icon", ""),
        }
    return summary


def get_tech_to_category() -> Dict[str, str]:
    """Return mapping of technology (lowercased) to its category id.

    Used internally by get_dorks() and exposed for tests and extensions.
    """
    db = load_dorks()
    mapping = db.get("tech_to_category", {})
    for cat_id, cat in db.get("categories", {}).items():
        for tech_key in cat.get("techs", {}).keys():
            if tech_key not in mapping:
                mapping[tech_key] = cat_id
    return mapping


__all__ = [
    "load_dorks",
    "get_dorks",
    "build_query",
    "generate_dorks_for_tech",
    "list_all_techs",
    "get_category_choices",
    "get_tech_choices_for_category",
    "get_dork_summary",
    "get_tech_to_category",
    "validate_dork_database",
]
