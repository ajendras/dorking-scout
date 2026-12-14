"""Dork loading, validation, query building and LLM generation.

Central place for all dork database interactions. Supports extension via dorks.json with deep merge and strict Pydantic validation.
"""

import copy
import json
import re
from typing import Any, Dict, List, Optional

import httpx
from pydantic import ValidationError

from .config import DEFAULT_DORK_DB, DORKS_JSON_PATH
from .models import DorkPattern


def deep_merge(dict1: Dict[str, Any], dict2: Dict[str, Any]) -> Dict[str, Any]:
    """Recursively merge two dictionaries. Used for dorks.json overrides."""
    result = copy.deepcopy(dict1)
    for key, value in dict2.items():
        if (
            key in result
            and isinstance(result[key], dict)
            and isinstance(value, dict)
        ):
            result[key] = deep_merge(result[key], value)
        else:
            result[key] = copy.deepcopy(value)
    return result


def load_dorks() -> Dict[str, Any]:
    """Load the dork database from default or merged with dorks.json."""
    if DORKS_JSON_PATH.exists():
        with open(DORKS_JSON_PATH, "r", encoding="utf-8") as f:
            user_db: Dict[str, Any] = json.load(f)
        db = deep_merge(copy.deepcopy(DEFAULT_DORK_DB), user_db)
    else:
        db = copy.deepcopy(DEFAULT_DORK_DB)
    validate_dork_database(db)
    return db


def validate_dork_database(db: Dict[str, Any]) -> None:
    """Validate categories, tech mappings and every dork pattern using Pydantic."""
    if not all(k in db for k in ("categories", "dorks", "tech_to_category")):
        raise ValueError("Dork database missing required top-level keys")

    valid_engines = {"google", "bing", "duckduckgo", "baidu", "yandex"}
    for tech, patterns in db["dorks"].items():
        if not isinstance(patterns, list):
            raise ValueError(f"Tech {tech} must map to a list of patterns")
        category = db["tech_to_category"].get(tech)
        if not category or category not in db["categories"]:
            raise ValueError(f"Tech {tech} has invalid or missing category")
        for idx, item in enumerate(patterns):
            if isinstance(item, str):
                pattern_dict: Dict[str, Any] = {
                    "pattern": item,
                    "tech": tech,
                    "category": category,
                    "engine": "google",
                }
            elif isinstance(item, dict):
                pattern_dict = copy.deepcopy(item)
                pattern_dict["tech"] = tech  # ensures tech is never missing
                pattern_dict.setdefault("category", category)
                pattern_dict.setdefault("engine", "google")
            else:
                raise ValueError(f"Invalid type for pattern in {tech} at index {idx}")
            try:
                DorkPattern.model_validate(pattern_dict)
                if pattern_dict["engine"] not in valid_engines:
                    raise ValueError(f"Invalid engine {pattern_dict['engine']} for {tech}")
            except ValidationError as exc:
                raise ValueError(
                    f"Invalid pattern for {tech} at index {idx}: {exc}"
                ) from exc


def get_dorks(
    category: Optional[str] = None, tech: Optional[str] = None
) -> List[DorkPattern]:
    """Return validated DorkPattern objects filtered by category or tech."""
    db = load_dorks()
    result: List[DorkPattern] = []
    t2c = db.get("tech_to_category", {})
    dorks_db = db.get("dorks", {})

    if tech:
        if tech not in dorks_db:
            raise ValueError(f"No dorks found for technology: {tech}")
        cat = t2c.get(tech, category)
        for item in dorks_db[tech]:
            if isinstance(item, str):
                p = DorkPattern(
                    pattern=item,
                    tech=tech,
                    category=cat or "other",
                    engine="google",
                )
            else:
                d = dict(item)
                d["tech"] = tech
                if "category" not in d:
                    d["category"] = cat or "other"
                if "engine" not in d:
                    d["engine"] = "google"
                p = DorkPattern.model_validate(d)
            result.append(p)
        return result

    if category:
        for t, c in t2c.items():
            if c == category:
                result.extend(get_dorks(tech=t))
        return result

    # all
    for t in dorks_db:
        result.extend(get_dorks(tech=t))
    return result


def build_query(dork: DorkPattern, term: str = "") -> str:
    """Construct a search query from a dork pattern and optional term.

    - Always treats the additional term as a phrase (quotes it).
    - Preserves advanced operators (filetype:, intitle:, inurl:, site:) by appending the term.
    - Consistent with examples in README for platforms, payment, niches and documents.
    """
    base = dork.pattern.strip()
    if not term or not term.strip():
        return base

    term = term.strip()
    # avoid double quoting
    if not (term.startswith('"') and term.endswith('"')):
        term = f'"{term}"'

    # for advanced operator dorks, append the term without OR
    if any(
        op in base.lower()
        for op in ("filetype:", "intitle:", "inurl:", "site:", "ext:")
    ):
        return f"{base} {term}"

    # default: OR the term phrase
    return f"{base} {term}"


async def generate_dorks_for_tech(
    tech_name: str, category: Optional[str] = None, num_dorks: int = 4
) -> List[DorkPattern]:
    """Use local Ollama to generate high-quality dorks for a new technology.

    Falls back to a generic pattern if Ollama is not available.
    """
    if not category:
        category = "platforms"
    prompt = f"""
You are an OSINT expert. Generate exactly {num_dorks} search dorks for the technology "{tech_name}".
Focus on self-hosted or unique sites, avoid big brands.
Return ONLY a valid JSON array of objects, each with "pattern" (string with possible operators) and "engine" (google or bing).
No extra text.
"""
    fallback = [
        DorkPattern(
            pattern=f'"powered by {tech_name.lower()}" OR inurl:{tech_name.lower()}',
            tech=tech_name,
            category=category,
            engine="google",
        )
    ]
    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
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
            response_text = data.get("response", "")
            json_match = re.search(r"\[.*\]", response_text, re.DOTALL)
            if json_match:
                generated = json.loads(json_match.group(0))
                patterns = []
                for g in generated[:num_dorks]:
                    if isinstance(g, dict) and "pattern" in g:
                        p = DorkPattern(
                            pattern=g["pattern"],
                            tech=tech_name,
                            category=category,
                            engine=g.get("engine", "google"),
                        )
                        patterns.append(p)
                if patterns:
                    return patterns
    except Exception:  # pylint: disable=broad-except
        pass
    return fallback


def list_all_techs() -> List[str]:
    """Return sorted list of all technologies with dorks."""
    db = load_dorks()
    return sorted(db.get("dorks", {}).keys())


def get_category_choices() -> List[Dict[str, str]]:
    """Return list of category metadata for UI dropdowns."""
    db = load_dorks()
    cats = db.get("categories", {})
    return [
        {
            "id": cid,
            "name": data.get("name", cid.title()),
            "icon": data.get("icon", "🔍"),
            "description": data.get("description", ""),
        }
        for cid, data in cats.items()
    ]


def get_tech_choices_for_category(category: str) -> List[str]:
    """Return technologies belonging to a given category."""
    db = load_dorks()
    t2c = db.get("tech_to_category", {})
    return sorted([t for t, c in t2c.items() if c == category])


def get_dork_summary() -> Dict[str, Any]:
    """Return summary of dork counts per category and tech."""
    db = load_dorks()
    summary: Dict[str, Any] = {"categories": {}, "total_techs": 0}
    cat_counts: Dict[str, int] = {}
    for tech in list_all_techs():
        cat = db["tech_to_category"].get(tech, "other")
        cat_counts[cat] = cat_counts.get(cat, 0) + 1
    summary["categories"] = cat_counts
    summary["total_techs"] = len(list_all_techs())
    return summary


__all__ = [
    "load_dorks",
    "get_dorks",
    "build_query",
    "generate_dorks_for_tech",
    "list_all_techs",
    "get_category_choices",
    "get_tech_choices_for_category",
    "get_dork_summary",
    "validate_dork_database",
]
