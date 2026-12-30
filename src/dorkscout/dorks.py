"""Dork loading, query building, validation and LLM generation.

All public functions are exported via __init__.py. The dork database is
validated on first load using Pydantic models. Deep-merge with user
dorks.json is supported.
"""

from __future__ import annotations

import copy
import json
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx

from .config import DEFAULT_DORK_DB, get_noise_domains, get_settings
from .models import DorkPattern


def validate_dork_database(db: Dict[str, Any]) -> None:
    """Validate structure of the full dork database.

    Ensures categories, tech specs, engines and patterns are valid.
    Uses DorkPattern model for per-pattern validation.
    Raises ValueError for any inconsistency (used by tests and load_dorks).
    """
    if not isinstance(db, dict) or not db:
        raise ValueError("Dork database must be a non-empty dict")

    valid_categories = {"payment_gateways", "platforms", "niches", "documents"}
    valid_engines = {"google", "bing", "duckduckgo", "baidu", "yandex"}

    for category, techs in db.items():
        if category not in valid_categories:
            raise ValueError(f"Unknown category '{category}'. Valid: {valid_categories}")
        if not isinstance(techs, dict):
            raise ValueError(f"Category '{category}' must map to a dict of technologies")

        for tech, spec in techs.items():
            if not isinstance(spec, dict) or "dorks" not in spec or "engine" not in spec:
                raise ValueError(f"Invalid spec for technology '{tech}' in '{category}'")
            if not isinstance(spec["dorks"], list) or not spec["dorks"]:
                raise ValueError(f"Technology '{tech}' must have a non-empty dorks list")

            engine = spec["engine"]
            if engine not in valid_engines:
                raise ValueError(f"Invalid engine '{engine}' for '{tech}' (valid: {valid_engines})")

            for pattern_str in spec["dorks"]:
                if not isinstance(pattern_str, str) or not pattern_str.strip():
                    raise ValueError(f"Empty or invalid pattern for '{tech}'")
                try:
                    DorkPattern(
                        pattern=pattern_str,
                        engine=engine,
                        tech=tech,
                        category=category,
                    )
                except Exception as exc:
                    raise ValueError(
                        f"Invalid pattern '{pattern_str}' for '{tech}': {exc}"
                    ) from exc


@lru_cache(maxsize=1)
def load_dorks() -> Dict[str, Any]:
    """Load built-in dorks, deep-merge optional dorks.json and validate."""
    db = copy.deepcopy(DEFAULT_DORK_DB)
    settings = get_settings()

    json_path = settings.dorks_json_path
    if json_path and json_path.exists():
        try:
            with open(json_path, encoding="utf-8") as f:
                user_db: Dict[str, Any] = json.load(f)
            for cat, techs in user_db.items():
                if cat in db:
                    db[cat].update(techs)
                else:
                    db[cat] = techs
        except Exception as exc:
            # Graceful fallback to defaults (logged in production)
            pass

    validate_dork_database(db)
    return db


@lru_cache(maxsize=64)
def get_dorks(
    tech: Optional[str] = None, category: Optional[str] = None
) -> List[DorkPattern]:
    """Return validated DorkPattern list for a tech or whole category."""
    db = load_dorks()
    patterns: List[DorkPattern] = []

    if tech:
        for cat_name, techs in db.items():
            if tech in techs:
                spec = techs[tech]
                for p_str in spec["dorks"]:
                    patterns.append(
                        DorkPattern(
                            pattern=p_str,
                            engine=spec.get("engine", "google"),
                            tech=tech,
                            category=cat_name,
                        )
                    )
                break
    elif category and category in db:
        for tech_name, spec in db[category].items():
            for p_str in spec["dorks"]:
                patterns.append(
                    DorkPattern(
                        pattern=p_str,
                        engine=spec.get("engine", "google"),
                        tech=tech_name,
                        category=category,
                    )
                )
    return patterns


def build_query(pattern: DorkPattern, term: str = "") -> str:
    """Build final search query. Quotes term (unless already quoted) and
    intelligently appends while preserving advanced operators.
    """
    if not term:
        return pattern.pattern

    # Quote term for precision unless it already looks quoted or is an operator
    if '"' not in term and "'" not in term and not any(
        op in term for op in (":", "OR", "AND", "intitle", "inurl", "filetype")
    ):
        quoted = f'"{term}"'
    else:
        quoted = term

    base = pattern.pattern.strip()
    if any(op in base for op in ("intitle:", "inurl:", "filetype:", "site:")):
        return f"{base} {quoted}".strip()
    return f"{base} {quoted}".strip()


async def generate_dorks_for_tech(
    tech_name: str, category: str = "platforms", num_dorks: int = 3
) -> List[DorkPattern]:
    """Generate dorks via local Ollama or return fallback patterns.

    Returns list of validated DorkPattern objects.
    """
    settings = get_settings()
    prompt = (
        f"Generate exactly {num_dorks} high-quality search dorks for technology "
        f"'{tech_name}' (category: {category}). Return ONLY a JSON array of "
        'objects with "pattern" and "engine" keys. Use advanced operators '
        "where appropriate. Example: "
        '[{"pattern": "\\"powered by ' + tech_name.lower() + '\\"", "engine": "google"}]'
    )

    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.post(
                f"{settings.ollama_base_url}/api/generate",
                json={
                    "model": settings.ollama_model,
                    "prompt": prompt,
                    "format": "json",
                    "stream": False,
                },
            )
            resp.raise_for_status()
            data = resp.json()
            raw = data.get("response", "[]")
            generated = json.loads(raw if isinstance(raw, str) else "[]")

            patterns = []
            for item in generated if isinstance(generated, list) else []:
                pat = DorkPattern(
                    pattern=item.get("pattern", ""),
                    engine=item.get("engine", "google"),
                    tech=tech_name,
                    category=category,
                )
                patterns.append(pat)
            if patterns:
                return patterns
    except Exception:
        pass  # fall through to generic fallback

    # Fallback when Ollama unavailable or response invalid
    fallback = f'"powered by {tech_name.lower()}" OR "inurl:{tech_name.lower()}"'
    return [
        DorkPattern(
            pattern=fallback,
            engine="google",
            tech=tech_name,
            category=category,
        )
    ]


def get_category_choices() -> List[Dict[str, str]]:
    """Return category list for CLI wizard / UI."""
    db = load_dorks()
    return [
        {"value": cat, "name": cat.replace("_", " ").title()} for cat in sorted(db.keys())
    ]


def get_tech_choices_for_category(category: str) -> List[Dict[str, str]]:
    """Return tech list for a given category (for wizard)."""
    db = load_dorks()
    if category not in db:
        return []
    return [{"value": t, "name": t} for t in sorted(db[category].keys())]


def get_tech_to_category() -> Dict[str, str]:
    """Return flat tech -> category mapping."""
    db = load_dorks()
    mapping: Dict[str, str] = {}
    for cat, techs in db.items():
        for tech in techs:
            mapping[tech] = cat
    return mapping


def get_dork_summary() -> List[Dict[str, Any]]:
    """Return summary used by list command and /api/categories."""
    db = load_dorks()
    summary = []
    for cat, techs in db.items():
        for tech, spec in techs.items():
            summary.append(
                {
                    "category": cat,
                    "tech": tech,
                    "dork_count": len(spec.get("dorks", [])),
                    "engine": spec.get("engine", "google"),
                }
            )
    return summary


def list_all_techs() -> List[str]:
    """Return sorted list of all known technologies."""
    return sorted(get_tech_to_category().keys())
