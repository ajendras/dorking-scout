"""Dork database loading, validation, query building and LLM generation.

All dork patterns are validated on import using an enriched DorkPattern
model (category and tech are injected from the nested dict structure).
Custom dorks.json (if present) is deep-merged with deduplication.
"""

import copy
import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx
from pydantic import ValidationError

from .config import DEFAULT_DORK_DB, get_dorks_json_path, get_settings
from .models import DorkPattern


@lru_cache(maxsize=1)
def _get_dork_db() -> Dict[str, Any]:
    """Return merged dork database from defaults and optional dorks.json."""
    db = copy.deepcopy(DEFAULT_DORK_DB)
    json_path = get_dorks_json_path()
    if json_path.exists():
        try:
            with open(json_path, "r", encoding="utf-8") as f:
                custom: Dict[str, Any] = json.load(f)
            for category, techs in custom.items():
                if category not in db:
                    db[category] = {}
                for tech, patterns in techs.items():
                    if tech not in db[category]:
                        db[category][tech] = []
                    existing_patterns = {
                        p.get("pattern") for p in db[category][tech] if isinstance(p, dict)
                    }
                    for pat in patterns:
                        if isinstance(pat, dict) and pat.get("pattern") not in existing_patterns:
                            db[category][tech].append(pat)
        except Exception:
            pass  # custom file broken -> use defaults
    return db


def validate_dork_database(db: Dict[str, Any]) -> None:
    """Validate every pattern can be loaded into DorkPattern model.

    Injects category and tech from the nested keys so that the
    Pydantic model receives all required fields.
    """
    for category, techs in db.items():
        for tech, items in techs.items():
            for i, item in enumerate(items):
                try:
                    if not isinstance(item, dict):
                        raise ValueError("Pattern must be a dict")
                    enriched_item = {
                        "category": category,
                        "tech": tech,
                        **item,
                    }
                    DorkPattern(**enriched_item)
                except ValidationError as exc:
                    raise ValueError(
                        f"Invalid pattern at {category}.{tech}[{i}]: {exc}"
                    ) from exc


def get_tech_to_category() -> Dict[str, str]:
    """Return mapping from tech name to its category."""
    db = _get_dork_db()
    mapping: Dict[str, str] = {}
    for cat, tech_dict in db.items():
        for tech_name in tech_dict:
            mapping[tech_name] = cat
    return mapping


@lru_cache(maxsize=1)
def load_dorks(override_path: Optional[Path] = None) -> Dict[str, Any]:
    """Load dork database (with optional override for tests). Cached."""
    if override_path is not None and override_path.exists():
        with open(override_path, encoding="utf-8") as f:
            return json.load(f)
    return _get_dork_db()


def get_dorks(
    category: Optional[str] = None, tech: Optional[str] = None
) -> List[DorkPattern]:
    """Get validated DorkPattern instances, filtered by category or tech."""
    db = load_dorks()
    result: List[DorkPattern] = []
    if tech is not None:
        t2c = get_tech_to_category()
        cat = t2c.get(tech)
        if cat and cat in db and tech in db[cat]:
            for item in db[cat][tech]:
                enriched = {**item, "category": cat, "tech": tech}
                result.append(DorkPattern(**enriched))
    elif category is not None and category in db:
        for t_name, patterns in db[category].items():
            for item in patterns:
                enriched = {**item, "category": category, "tech": t_name}
                result.append(DorkPattern(**enriched))
    else:
        for cat_name, tech_dict in db.items():
            for t_name, patterns in tech_dict.items():
                for item in patterns:
                    enriched = {**item, "category": cat_name, "tech": t_name}
                    result.append(DorkPattern(**enriched))
    return result


def build_query(dork: DorkPattern, term: str = "") -> str:
    """Build a search query from dork pattern and optional term.

    Automatically quotes the term as a phrase unless already quoted.
    Preserves advanced operators present in the original pattern.
    """
    if not term or not term.strip():
        return dork.pattern

    term = term.strip()
    if not (term.startswith('"') and term.endswith('"')) and not (
        term.startswith("'") and term.endswith("'")
    ):
        term = f'"{term}"'

    if dork.pattern.strip():
        return f"{dork.pattern} {term}"
    return term


async def generate_dorks_for_tech(
    tech_name: str,
    category: str = "platforms",
    num_dorks: int = 3,
) -> List[DorkPattern]:
    """Use local Ollama to generate high-quality dork patterns for a tech.

    Falls back to a generic pattern if Ollama is unavailable or returns
    invalid JSON.
    """
    settings = get_settings()
    prompt = (
        f"Generate exactly {num_dorks} search dork patterns for the technology "
        f"'{tech_name}'. Return ONLY a JSON array of objects each containing "
        f'"pattern" and "engine" keys. Use high-signal operators such as '
        f'intitle:, inurl:, "powered by", filetype: etc. Example output: '
        f'[{{"pattern": "\\"powered by {tech_name.lower()}\\"", "engine": "google"}}]'
    )
    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.post(
                f"{settings.OLLAMA_URL}/api/generate",
                json={
                    "model": settings.OLLAMA_MODEL,
                    "prompt": prompt,
                    "format": "json",
                    "stream": False,
                },
            )
            resp.raise_for_status()
            data = resp.json()
            response_text = data.get("response", "{}")
            json_match = re.search(r"\[.*?\]", response_text, re.DOTALL)
            if json_match:
                generated = json.loads(json_match.group(0))
            else:
                generated = json.loads(response_text)
            if not isinstance(generated, list):
                generated = [generated]
            patterns = []
            for g in generated[:num_dorks]:
                if isinstance(g, dict):
                    enriched = {
                        "category": category,
                        "tech": tech_name,
                        **g,
                    }
                    patterns.append(DorkPattern(**enriched))
            if patterns:
                return patterns
    except Exception:
        pass

    # fallback
    fallback = f'"powered by {tech_name.lower()}" OR inurl:{tech_name.lower()}'
    return [
        DorkPattern(
            pattern=fallback,
            engine="google",
            category=category,
            tech=tech_name,
        )
        for _ in range(min(2, num_dorks))
    ]


def get_category_choices() -> List[str]:
    """Return sorted list of available categories."""
    db = load_dorks()
    return sorted(db.keys())


def get_tech_choices_for_category(category: str) -> List[str]:
    """Return technologies under a given category."""
    db = load_dorks()
    if category in db:
        return sorted(db[category].keys())
    return []


def get_dork_summary() -> List[Dict[str, Any]]:
    """Return summary of categories, technologies and dork counts."""
    db = load_dorks()
    summary = []
    for cat in sorted(db.keys()):
        for tech in sorted(db[cat].keys()):
            summary.append(
                {
                    "category": cat,
                    "technology": tech,
                    "dorks": len(db[cat][tech]),
                }
            )
    return summary


def list_all_techs() -> List[str]:
    """Return all unique technology names across categories."""
    t2c = get_tech_to_category()
    return sorted(t2c.keys())


# Validate on import (fail-fast for malformed patterns).
# This is what the CI was hitting.
validate_dork_database(_get_dork_db())
