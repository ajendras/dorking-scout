"""Dork database loading, query building, LLM generation and catalog helpers.

Uses the merged database from config.py (DEFAULT_DORK_DB + optional dorks.json).
All public functions are unchanged from previous versions.
"""

import json
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx
from pydantic import ValidationError

from .config import (
    DEFAULT_DORK_DB,
    DORKS_JSON_PATH,
    OLLAMA_CONFIG,
    load_dork_database,
    validate_dork_database,
)
from .models import DorkPattern

__all__ = [
    "build_query",
    "generate_dorks_for_tech",
    "get_category_choices",
    "get_dorks",
    "get_dork_summary",
    "get_tech_choices_for_category",
    "get_tech_to_category",
    "list_all_techs",
    "load_dorks",
]


def load_dorks() -> Dict[str, Any]:
    """Load and validate the merged dork database (defaults + user override)."""
    db = load_dork_database()
    validate_dork_database(db)
    return db


@lru_cache(maxsize=16)
def get_dorks(
    category: Optional[str] = None, tech: Optional[str] = None
) -> List[DorkPattern]:
    """Return DorkPattern objects for a category, tech, or everything.

    Raises ValueError for unknown category/tech.
    """
    db = load_dorks()
    patterns: List[DorkPattern] = []

    if tech:
        cat = get_tech_to_category().get(tech)
        if not cat or cat not in db.get("categories", {}):
            raise ValueError(f"Technology '{tech}' not found in dork database")
        tech_data = db["categories"][cat]["techs"].get(tech, {})
        for item in tech_data.get("dorks", []):
            try:
                patterns.append(
                    DorkPattern(
                        pattern=item["pattern"],
                        engine=item.get("engine", "google"),
                        tech=tech,
                        category=cat,
                    )
                )
            except ValidationError:
                continue
    elif category:
        if category not in db.get("categories", {}):
            raise ValueError(f"Category '{category}' not found")
        for t_name, t_data in db["categories"][category].get("techs", {}).items():
            for item in t_data.get("dorks", []):
                try:
                    patterns.append(
                        DorkPattern(
                            pattern=item["pattern"],
                            engine=item.get("engine", "google"),
                            tech=t_name,
                            category=category,
                        )
                    )
                except ValidationError:
                    continue
    else:
        for c_name, c_data in db.get("categories", {}).items():
            for t_name, t_data in c_data.get("techs", {}).items():
                for item in t_data.get("dorks", []):
                    try:
                        patterns.append(
                            DorkPattern(
                                pattern=item["pattern"],
                                engine=item.get("engine", "google"),
                                tech=t_name,
                                category=c_name,
                            )
                        )
                    except ValidationError:
                        continue
    return patterns


def build_query(dork: DorkPattern, term: str = "") -> str:
    """Build final search query.

    Automatically quotes the term (unless it already contains operators)
    and preserves advanced operators from the base pattern.
    """
    base = dork.pattern.strip()
    if not term:
        return base
    term = term.strip()
    if not (
        term.startswith(('"', "'"))
        or any(op in term for op in [":", "intitle:", "inurl:", "filetype:"])
    ):
        term = f'"{term}"'
    if any(op in base.upper() for op in [" OR ", " | "]):
        return f"({base}) {term}"
    return f"{base} {term}"


async def generate_dorks_for_tech(
    tech_name: str,
    category: Optional[str] = None,
    num_dorks: int = 4,
) -> List[DorkPattern]:
    """Generate high-quality dorks for unknown tech via local Ollama.

    Falls back to a generic pattern if Ollama is unavailable or returns
    invalid JSON. Returned patterns are always validated Pydantic models.
    """
    if category is None:
        category = get_tech_to_category().get(tech_name, "platforms")

    prompt = (
        f"You are an OSINT expert. Generate exactly {num_dorks} unique, "
        f"high-signal dorks for detecting sites using '{tech_name}'.\n"
        "Return ONLY a JSON array of objects with 'pattern' and 'engine'.\n"
        'Example: [{"pattern": "\\"powered by ' + tech_name.lower() + '\\"", "engine": "google"}]'
    )

    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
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
            raw = data.get("response", "[]").strip()
            generated = json.loads(raw)
            if not isinstance(generated, list):
                generated = [generated]

            patterns = []
            for item in generated[:num_dorks]:
                if isinstance(item, dict):
                    item.setdefault("engine", "google")
                    item["tech"] = tech_name
                    item["category"] = category
                    patterns.append(DorkPattern.model_validate(item))
            if patterns:
                return patterns
    except Exception:  # pylint: disable=broad-except
        pass

    # Generic fallback
    return [
        DorkPattern(
            pattern=f'"powered by {tech_name.lower()}" OR inurl:{tech_name.lower()}',
            engine="google",
            tech=tech_name,
            category=category,
        )
    ]


def get_tech_to_category() -> Dict[str, str]:
    """Return tech -> category mapping from the loaded database."""
    db = load_dorks()
    return db.get("tech_to_category", {})


def list_all_techs() -> List[str]:
    """Return sorted list of every technology with dorks."""
    db = load_dorks()
    techs: set[str] = set()
    for cat_data in db.get("categories", {}).values():
        techs.update(cat_data.get("techs", {}).keys())
    return sorted(techs)


def get_category_choices() -> List[Dict[str, Any]]:
    """Return category metadata (name, counts) for UI/CLI wizards."""
    db = load_dorks()
    choices = []
    for key, data in db.get("categories", {}).items():
        techs = list(data.get("techs", {}).keys())
        dork_count = sum(
            len(t.get("dorks", [])) for t in data.get("techs", {}).values()
        )
        choices.append(
            {
                "key": key,
                "name": data.get("name", key.replace("_", " ").title()),
                "tech_count": len(techs),
                "dork_count": dork_count,
                "techs": techs,
            }
        )
    return choices


def get_tech_choices_for_category(category: str) -> List[str]:
    """Return list of technologies belonging to a category."""
    db = load_dorks()
    cats = db.get("categories", {})
    if category not in cats:
        return []
    return list(cats[category].get("techs", {}).keys())


def get_dork_summary() -> Dict[str, Any]:
    """Return hierarchical summary (used by CLI ``dork-scout list``)."""
    db = load_dorks()
    summary: Dict[str, Any] = {}
    for c_name, c_data in db.get("categories", {}).items():
        techs = {}
        total_dorks = 0
        for t_name, t_data in c_data.get("techs", {}).items():
            count = len(t_data.get("dorks", []))
            techs[t_name] = count
            total_dorks += count
        summary[c_name] = {
            "name": c_data.get("name", c_name.title()),
            "tech_count": len(techs),
            "dork_count": total_dorks,
            "techs": techs,
        }
    return summary
