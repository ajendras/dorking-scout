"""Dork database loader, query builder and LLM helper.

Loads the DEFAULT_DORK_DB from config, deep-merges any user-provided dorks.json,
validates the structure and provides convenient accessors for categories,
techs and patterns. Also implements the local Ollama LLM helper for generating
new dork patterns for unknown technologies.
"""

import asyncio
import json
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx
from pydantic import TypeAdapter

from .config import DEFAULT_DORK_DB, DORKS_JSON_PATH, get_search_engines
from .models import DorkPattern, Category


def load_dorks() -> Dict[str, Any]:
    """Load dork database with optional deep merge from dorks.json."""
    db = json.loads(json.dumps(DEFAULT_DORK_DB))  # deep copy
    if DORKS_JSON_PATH.exists():
        try:
            with open(DORKS_JSON_PATH, encoding="utf-8") as f:
                user_db = json.load(f)
            # deep merge logic for categories, dorks, tech_to_category
            if "categories" in user_db:
                db["categories"].update(user_db["categories"])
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
        except Exception as exc:  # pylint: disable=broad-except
            print(f"Warning: could not load {DORKS_JSON_PATH}: {exc}")
    validate_dork_database(db)
    return db


def validate_dork_database(db: Dict[str, Any]) -> None:
    """Validate the dork database structure using Pydantic models."""
    if "categories" not in db or not db["categories"]:
        raise ValueError("No categories defined")
    for cat in db["categories"].values():
        Category.model_validate(cat)
    for tech, patterns in db.get("dorks", {}).items():
        for p in patterns:
            DorkPattern.model_validate(p)
    # check tech_to_category consistency (allow missing for new techs)
    for tech in db.get("dorks", {}):
        if tech not in db.get("tech_to_category", {}):
            pass


def get_dorks(
    category: Optional[str] = None, tech: Optional[str] = None
) -> List[DorkPattern]:
    """Return DorkPattern list for given category or tech.

    If both omitted returns all.
    """
    db = load_dorks()
    dork_dict = db.get("dorks", {})
    tech_to_cat = db.get("tech_to_category", {})

    if tech:
        if tech not in dork_dict:
            raise ValueError(f"No dorks found for technology: {tech}")
        patterns = dork_dict[tech]
        return [TypeAdapter(DorkPattern).validate_python(p) for p in patterns]

    if category:
        cat_techs = [t for t, c in tech_to_cat.items() if c == category]
        if not cat_techs:
            raise ValueError(f"No technologies in category: {category}")
        all_patterns = []
        for t in cat_techs:
            if t in dork_dict:
                all_patterns.extend(dork_dict[t])
        return [TypeAdapter(DorkPattern).validate_python(p) for p in all_patterns]

    # all
    all_patterns = []
    for patterns in dork_dict.values():
        all_patterns.extend(patterns)
    return [TypeAdapter(DorkPattern).validate_python(p) for p in all_patterns]


def build_query(dork: DorkPattern, term: str = "") -> str:
    """Build final search query. Automatically quotes the term if provided
    and not already quoted. Preserves advanced operators.
    """
    pattern = dork.pattern.strip()
    if not term:
        return pattern
    term = term.strip()
    # if term already has quotes or is operator heavy, append directly
    if (term.startswith('"') and term.endswith('"')) or any(
        op in term for op in [":", "-", "OR", "AND"]
    ):
        return f"{pattern} {term}"
    quoted_term = f'"{term}"'
    return f"{pattern} {quoted_term}"


def list_all_techs() -> List[str]:
    """Return sorted list of all technologies with dorks."""
    db = load_dorks()
    return sorted(db.get("dorks", {}).keys())


def get_tech_to_category() -> Dict[str, str]:
    """Return mapping of technology to its category."""
    db = load_dorks()
    return db.get("tech_to_category", {})


def get_category_choices() -> List[Dict[str, str]]:
    """Return list of dicts suitable for questionary checkbox or select."""
    db = load_dorks()
    cats = db.get("categories", {})
    return [
        {"name": f"{meta.get('icon', '•')} {meta.get('name', cat_id)}", "value": cat_id}
        for cat_id, meta in cats.items()
    ]


def get_tech_choices_for_category(category: str) -> List[str]:
    """Return techs belonging to a category."""
    db = load_dorks()
    t2c = db.get("tech_to_category", {})
    return sorted([t for t, c in t2c.items() if c == category])


async def generate_dorks_for_tech(
    tech_name: str,
    category: Optional[str] = None,
    num_dorks: int = 4,
) -> List[DorkPattern]:
    """Use local Ollama to generate high quality dork patterns for a new tech."""
    if not category:
        category = "platforms"  # default
    prompt = f"""Generate {num_dorks} high-quality Google dork patterns for the technology '{tech_name}' in category '{category}'.

Return only a JSON array of objects with 'pattern', 'engine' (google), 'category'.

Make them specific and useful for finding real websites using that tech."""
    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.post(
                "http://localhost:11434/api/generate",
                json={
                    "model": "llama3.2",
                    "prompt": prompt,
                    "format": "json",
                    "stream": False,
                },
            )
            resp.raise_for_status()
            data = resp.json()
            generated = json.loads(data.get("response", "[]"))
            if not isinstance(generated, list):
                generated = [generated]
            patterns = []
            for item in generated[:num_dorks]:
                item["engine"] = item.get("engine", "google")
                item["category"] = category
                patterns.append(DorkPattern.model_validate(item))
            return patterns
    except Exception:  # fallback on any error (no Ollama, network, parse, etc.)
        fallback_pattern = f'"powered by {tech_name}" OR "inurl:{tech_name.lower()}"'
        return [
            DorkPattern(
                pattern=fallback_pattern,
                engine="google",
                category=category,
            )
            for _ in range(min(2, num_dorks))
        ]


def get_dork_summary() -> Dict[str, Any]:
    """Return structured summary of categories, tech counts and dork counts.

    Used by the `dork-scout list` CLI command.
    """
    db = load_dorks()
    categories = db.get("categories", {})
    dorks = db.get("dorks", {})
    tech_to_category = db.get("tech_to_category", {})

    cat_to_techs: Dict[str, List[str]] = {}
    for tech, cat in tech_to_category.items():
        if cat in categories:
            cat_to_techs.setdefault(cat, []).append(tech)

    summary: Dict[str, Any] = {
        "total_categories": len(categories),
        "total_technologies": len([t for t in tech_to_category if t in dorks]),
        "total_dorks": sum(len(patterns) for patterns in dorks.values()),
        "categories": [],
    }

    for cat_id in sorted(categories.keys()):
        techs = sorted(cat_to_techs.get(cat_id, []))
        dork_count = sum(len(dorks.get(tech, [])) for tech in techs)
        meta = categories[cat_id]
        summary["categories"].append(
            {
                "id": cat_id,
                "name": meta.get("name", cat_id.title()),
                "icon": meta.get("icon", ""),
                "description": meta.get("description", ""),
                "technologies": techs,
                "tech_count": len(techs),
                "dork_count": dork_count,
            }
        )
    return summary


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
