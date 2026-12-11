"""Dork management, loading, query building and LLM generation helper."""

import copy
import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx

from .config import DEFAULT_DORK_DB, DORKS_JSON_PATH, get_search_engines, OLLAMA_CONFIG
from .models import DorkPattern


def load_dorks() -> Dict[str, Any]:
    """Load dork database with optional user override from dorks.json (deep merge)."""
    db = copy.deepcopy(DEFAULT_DORK_DB)
    if DORKS_JSON_PATH.exists():
        try:
            with open(DORKS_JSON_PATH, encoding="utf-8") as f:
                user_db: Dict[str, Any] = json.load(f)
            if "categories" in user_db:
                db.setdefault("categories", {}).update(user_db["categories"])
            if "tech_to_category" in user_db:
                db.setdefault("tech_to_category", {}).update(user_db["tech_to_category"])
            if "dorks" in user_db:
                for tech, patterns in user_db["dorks"].items():
                    db.setdefault("dorks", {}).setdefault(tech, []).extend(patterns)
        except Exception as exc:
            print(f"Warning: could not load {DORKS_JSON_PATH}: {exc}")
    return db


def get_dorks(category: Optional[str] = None, tech: Optional[str] = None) -> List[DorkPattern]:
    """Return validated DorkPattern list for a tech or all techs in a category."""
    db = load_dorks()
    patterns = []
    if tech:
        if tech not in db.get("dorks", {}):
            raise ValueError(f"No dorks found for technology: {tech}")
        patterns = db["dorks"][tech]
    elif category:
        if category not in db.get("categories", {}):
            raise ValueError(f"Unknown category: {category}")
        techs = [t for t, c in db.get("tech_to_category", {}).items() if c == category]
        for t in techs:
            patterns.extend(db.get("dorks", {}).get(t, []))
        for key, pats in db.get("dorks", {}).items():
            for p in pats:
                if p.get("category") == category and p not in patterns:
                    patterns.append(p)
    else:
        for pats in db.get("dorks", {}).values():
            patterns.extend(pats)
    return [DorkPattern.model_validate(p) for p in patterns]


def build_query(dork: DorkPattern, term: str = "") -> str:
    """Build a search query by combining the dork pattern with an additional term.
    Automatically quotes the term for precision. Preserves advanced operators.
    """
    pattern = dork.pattern.strip()
    term = term.strip()
    if not term:
        return pattern
    if (term.startswith('"') and term.endswith('"')) or (term.startswith("'") and term.endswith("'")):
        quoted_term = term
    else:
        quoted_term = f'"{term}"'
    if any(op in pattern.lower() for op in ["filetype:", "intitle:", "inurl:", "site:"]):
        return f"{pattern} {quoted_term}"
    return f"{pattern} {quoted_term}"


async def generate_dorks_for_tech(
    tech_name: str, category: Optional[str] = None, num_dorks: int = 4
) -> List[DorkPattern]:
    """Use local Ollama to generate dork patterns for a new technology."""
    prompt = f"""Generate {num_dorks} high-quality Google dorks for the technology '{tech_name}'.
Category: {category or 'platforms'}.
Return only a JSON array of objects with "pattern", "engine", "category" keys.
Example: [{{"pattern": "\\"powered by {tech_name}\\"", "engine": "google", "category": "{category or 'platforms'}"}}]]
Make them specific and useful for finding unique sites."""
    try:
        async with httpx.AsyncClient() as client:
            resp = await client.post(
                OLLAMA_CONFIG["url"],
                json={"model": OLLAMA_CONFIG["model"], "prompt": prompt, "format": "json"},
                timeout=30.0,
            )
            resp.raise_for_status()
            data = resp.json()
            response_text = data.get("response", "")
            json_match = re.search(r"\[.*\]", response_text, re.DOTALL)
            if json_match:
                generated = json.loads(json_match.group(0))
                patterns = []
                for item in generated[:num_dorks]:
                    item["category"] = category or item.get("category", "platforms")
                    item["engine"] = item.get("engine", "google")
                    patterns.append(DorkPattern.model_validate(item))
                return patterns
    except Exception as exc:
        print(f"LLM generation failed: {exc}, using fallback")
    fallback_pattern = f'"powered by {tech_name}" OR "{tech_name.lower()}"'
    return [
        DorkPattern(
            pattern=fallback_pattern,
            engine="google",
            category=category or "platforms",
        )
    ]


def list_all_techs() -> List[str]:
    """Return all technologies that have dorks."""
    db = load_dorks()
    return sorted(db.get("tech_to_category", {}).keys())


def get_category_choices() -> List[Dict[str, Any]]:
    """Return categories as list of dicts with id for use in CLI wizard, UI and tests.
    This fixes the KeyError: 'id' by guaranteeing an 'id' key in each returned item.
    """
    db = load_dorks()
    cats = db.get("categories", {})
    choices = []
    for cid, data in cats.items():
        choices.append(
            {
                "id": cid,
                "name": data.get("name", cid.title()),
                "icon": data.get("icon", ""),
                "description": data.get("description", ""),
            }
        )
    return choices


def get_tech_choices_for_category(category: str) -> List[str]:
    """Return techs belonging to a category."""
    db = load_dorks()
    tech_to_cat = db.get("tech_to_category", {})
    return [t for t, c in tech_to_cat.items() if c == category]


def get_dork_summary() -> Dict[str, Any]:
    """Return summary of categories, techs and dork counts for the list command."""
    db = load_dorks()
    cats = db.get("categories", {})
    dorks = db.get("dorks", {})
    tech_to_cat = db.get("tech_to_category", {})
    summary = {}
    for cat_id, cat_data in cats.items():
        cat_techs = [t for t, c in tech_to_cat.items() if c == cat_id]
        count = sum(len(dorks.get(t, [])) for t in cat_techs)
        summary[cat_id] = {
            "name": cat_data.get("name"),
            "tech_count": len(cat_techs),
            "dork_count": count,
        }
    return summary


def validate_dork_database() -> None:
    """Validate the loaded dork database (non-fatal on import)."""
    db = load_dorks()
    if "categories" not in db or "dorks" not in db:
        raise ValueError("Invalid dork database structure")
    engines = get_search_engines()
    for tech, patterns in db.get("dorks", {}).items():
        for p in patterns:
            if not p.get("pattern") or p.get("engine") not in engines:
                raise ValueError(f"Invalid pattern for {tech}: {p}")


try:
    validate_dork_database()
except Exception as e:
    print(f"Warning: dork validation failed: {e}")
