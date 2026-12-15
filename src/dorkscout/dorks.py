import copy
import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx

from .config import DEFAULT_DORK_DB, DORKS_JSON_PATH
from .models import DorkPattern


def load_dorks() -> Dict[str, Any]:
    """Load (and deep-merge) the default dork DB with optional user overrides from dorks.json."""
    db = copy.deepcopy(DEFAULT_DORK_DB)
    if DORKS_JSON_PATH.exists():
        try:
            with open(DORKS_JSON_PATH, "r", encoding="utf-8") as f:
                user_db: Dict[str, Any] = json.load(f)
            if "categories" in user_db:
                for cat_id, cat_data in user_db["categories"].items():
                    if cat_id in db.get("categories", {}):
                        db["categories"][cat_id].update(copy.deepcopy(cat_data))
                    else:
                        db.setdefault("categories", {})[cat_id] = copy.deepcopy(cat_data)
            if "tech_to_category" in user_db:
                db.setdefault("tech_to_category", {}).update(
                    copy.deepcopy(user_db["tech_to_category"])
                )
        except (IOError, json.JSONDecodeError, TypeError):
            pass  # fall back to defaults
    validate_dork_database(db)
    return db


def validate_dork_database(db: Dict[str, Any]) -> None:
    """Validate structure and every dork pattern (ensures required 'tech' field is present)."""
    categories = db.get("categories", {})
    tech_to_category = db.get("tech_to_category", {})
    for cat_id, cat_data in categories.items():
        for key, value in cat_data.items():
            if key in {"name", "icon", "description", "id", "tech_count", "dork_count"}:
                continue
            dork_list = value if isinstance(value, list) else []
            for item in dork_list:
                pattern_dict = {"pattern": item} if isinstance(item, str) else dict(item)
                pattern_dict["tech"] = key
                pattern_dict["category"] = cat_id
                if "engine" not in pattern_dict:
                    pattern_dict["engine"] = "google"
                DorkPattern.model_validate(pattern_dict)
    for tech, cat in tech_to_category.items():
        if cat not in categories:
            raise ValueError(f"Unknown category '{cat}' for tech '{tech}'")


def get_dorks(category: Optional[str] = None, tech: Optional[str] = None) -> List[DorkPattern]:
    """Return validated DorkPattern objects for a category, tech or everything."""
    db = load_dorks()
    patterns: List[DorkPattern] = []
    if tech:
        tech_lower = tech.lower().strip()
        cat = db.get("tech_to_category", {}).get(tech) or db.get("tech_to_category", {}).get(tech_lower)
        if not cat:
            for c_id, c_data in db.get("categories", {}).items():
                if any(k.lower() == tech_lower for k in c_data if k not in {"name", "icon", "description", "id"}):
                    cat = c_id
                    break
        if not cat:
            raise ValueError(f"Technology '{tech}' not found")
        cat_data = db["categories"][cat]
        for t_key, d_list in cat_data.items():
            if t_key.lower() != tech_lower and t_key not in {"name", "icon", "description", "id"}:
                continue
            for item in d_list if isinstance(d_list, list) else []:
                p_dict = {"pattern": item} if isinstance(item, str) else dict(item)
                p_dict["tech"] = tech
                p_dict["category"] = cat
                if "engine" not in p_dict:
                    p_dict["engine"] = "google"
                patterns.append(DorkPattern.model_validate(p_dict))
    elif category:
        if category not in db.get("categories", {}):
            raise ValueError(f"Category '{category}' not found")
        cat_data = db["categories"][category]
        for t_key, d_list in cat_data.items():
            if t_key in {"name", "icon", "description", "id", "tech_count", "dork_count"}:
                continue
            for item in d_list if isinstance(d_list, list) else []:
                p_dict = {"pattern": item} if isinstance(item, str) else dict(item)
                p_dict["tech"] = t_key
                p_dict["category"] = category
                if "engine" not in p_dict:
                    p_dict["engine"] = "google"
                patterns.append(DorkPattern.model_validate(p_dict))
    else:
        for cat_id, cat_data in db.get("categories", {}).items():
            for t_key, d_list in cat_data.items():
                if t_key in {"name", "icon", "description", "id", "tech_count", "dork_count"}:
                    continue
                for item in d_list if isinstance(d_list, list) else []:
                    p_dict = {"pattern": item} if isinstance(item, str) else dict(item)
                    p_dict["tech"] = t_key
                    p_dict["category"] = cat_id
                    if "engine" not in p_dict:
                        p_dict["engine"] = "google"
                    patterns.append(DorkPattern.model_validate(p_dict))
    return patterns


def build_query(dork: DorkPattern, term: str = "") -> str:
    """Build final query; quotes the extra term unless it already contains operators/quotes."""
    pattern = dork.pattern.strip()
    term = term.strip()
    if not term:
        return pattern
    if re.search(r'["\']|(?:filetype|intitle|inurl|site|OR|AND):', term, re.IGNORECASE):
        return f"{pattern} {term}"
    quoted = f'"{term}"'
    return f"{pattern} {quoted}"


def list_all_techs() -> List[str]:
    """Return sorted list of all tech names (title-cased for display)."""
    db = load_dorks()
    techs: set[str] = set()
    for cat_data in db.get("categories", {}).values():
        for key in cat_data:
            if key not in {"name", "icon", "description", "id", "tech_count", "dork_count"}:
                techs.add(key if key and key[0].isupper() else key.title() if key else "")
    return sorted(t for t in techs if t)


def get_category_choices() -> List[Dict[str, str]]:
    """Return list of category metadata for UI/CLI."""
    db = load_dorks()
    choices = []
    for cat_id, data in db.get("categories", {}).items():
        choices.append({
            "id": cat_id,
            "name": data.get("name", cat_id.replace("_", " ").title()),
            "icon": data.get("icon", "🔎"),
        })
    return choices


def get_tech_choices_for_category(category: str) -> List[str]:
    """Return techs belonging to a given category (title-cased)."""
    db = load_dorks()
    cat_data = db.get("categories", {}).get(category, {})
    techs = []
    for key in cat_data:
        if key not in {"name", "icon", "description", "id", "tech_count", "dork_count"}:
            techs.append(key if key and key[0].isupper() else key.title() if key else "")
    return sorted(t for t in techs if t)


def get_dork_summary() -> Dict[str, Any]:
    """Return per-category summary with tech/dork counts (flat dict, no top-level 'categories' key)."""
    db = load_dorks()
    summary: Dict[str, Any] = {}
    for cat_id, cat_data in db.get("categories", {}).items():
        tech_keys = [k for k in cat_data if k not in {"name", "icon", "description", "id", "tech_count", "dork_count"}]
        dork_count = 0
        for tk in tech_keys:
            dlist = cat_data.get(tk, [])
            if isinstance(dlist, list):
                dork_count += len(dlist)
        summary[cat_id] = {
            "name": cat_data.get("name", cat_id.replace("_", " ").title()),
            "tech_count": len(tech_keys),
            "dork_count": dork_count,
            "icon": cat_data.get("icon", "🔍"),
        }
    return summary


def get_tech_to_category() -> Dict[str, str]:
    """Return mapping from tech (normalised) to its category."""
    db = load_dorks()
    return {k.lower(): v for k, v in db.get("tech_to_category", {}).items()}


async def generate_dorks_for_tech(
    tech_name: str, category: Optional[str] = None, num_dorks: int = 4
) -> List[DorkPattern]:
    """Use local Ollama to generate fresh dorks; always injects missing 'tech' before validation."""
    if category is None:
        t2c = get_tech_to_category()
        category = t2c.get(tech_name.lower()) or "platforms"
    prompt = (
        f"Generate exactly {num_dorks} high-quality dorks for technology '{tech_name}' "
        f"in category '{category}'. Return ONLY a JSON array of objects each containing "
        f"'pattern' and optionally 'engine'. Example: "
        f'[{{"pattern": "\\"powered by {tech_name}\\"", "engine": "google"}}]'
    )
    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.post(
                "http://localhost:11434/api/generate",
                json={"model": "llama3.2", "prompt": prompt, "stream": False},
            )
            response.raise_for_status()
            result = response.json()
            text = result.get("response", "{}")
            match = re.search(r"\[.*\]", text, re.DOTALL)
            parsed = json.loads(match.group(0) if match else text)
            if not isinstance(parsed, list):
                parsed = [parsed]
            patterns = []
            for entry in parsed:
                if isinstance(entry, str):
                    entry = {"pattern": entry}
                entry = dict(entry)
                entry.setdefault("tech", tech_name)
                entry.setdefault("category", category)
                entry.setdefault("engine", "google")
                patterns.append(DorkPattern.model_validate(entry))
            return patterns[:num_dorks]
    except Exception:  # Ollama unavailable or parse error -> fallback
        fallback = DorkPattern(
            tech=tech_name,
            pattern=f'"{tech_name.lower()}" OR "powered by {tech_name.lower()}"',
            category=category,
            engine="google",
        )
        return [fallback]
