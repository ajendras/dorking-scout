"""Dork database loading, filtering, query building and LLM generation.

Fully compatible with the Pydantic Settings migration in config.py.
All functions are cached where appropriate for performance.
"""

import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx

from .config import (
    DEFAULT_DORK_DB,
    TECH_TO_CATEGORY,
    get_noise_domains,
    get_settings,
)
from .models import DorkPattern


@lru_cache(maxsize=1)
def load_dorks() -> Dict[str, Any]:
    """Load built-in dorks and deep-merge any custom dorks.json.

    The JSON file (if present) is validated on load.
    """
    # shallow copy of top level is sufficient; inner lists are not mutated
    dorks = {cat: techs.copy() for cat, techs in DEFAULT_DORK_DB.items()}

    settings = get_settings()
    json_path = settings.dorks_json_path
    if json_path and Path(json_path).exists():
        try:
            with open(json_path, encoding="utf-8") as f:
                custom: Dict[str, Any] = json.load(f)
            for category, tech_dict in custom.items():
                if category not in dorks:
                    dorks[category] = {}
                for tech, patterns in tech_dict.items():
                    dorks[category][tech] = patterns
        except (OSError, json.JSONDecodeError, TypeError):
            pass  # fall back to built-in defaults silently
    return dorks


@lru_cache(maxsize=64)
def get_dorks(
    tech: Optional[str] = None,
    category: Optional[str] = None,
    limit: int = 10,
) -> List[DorkPattern]:
    """Return typed DorkPattern objects for a tech, category or everything."""
    db = load_dorks()
    patterns: List[DorkPattern] = []

    if tech:
        cat = TECH_TO_CATEGORY.get(tech)
        if cat and cat in db and tech in db[cat]:
            for item in db[cat][tech][:limit]:
                patterns.append(
                    DorkPattern(
                        pattern=item["pattern"],
                        engine=item.get("engine", "google"),
                        tech=tech,
                        category=cat,
                    )
                )
        return patterns

    if category and category in db:
        for t, pats in db[category].items():
            for item in pats[:limit]:
                patterns.append(
                    DorkPattern(
                        pattern=item["pattern"],
                        engine=item.get("engine", "google"),
                        tech=t,
                        category=category,
                    )
                )
        return patterns

    # return a sample from every tech
    for cat, techs in db.items():
        for t, pats in techs.items():
            for item in pats[:3]:
                patterns.append(
                    DorkPattern(
                        pattern=item["pattern"],
                        engine=item.get("engine", "google"),
                        tech=t,
                        category=cat,
                    )
                )
    return patterns[:limit]


def build_query(pattern: DorkPattern, term: str) -> str:
    """Build final search query.

    Always quotes the supplied term (unless it already contains quotes or
    advanced operators) while preserving any existing dork operators.
    """
    if not term or not term.strip():
        return pattern.pattern

    stripped = term.strip()
    # already quoted or contains operator -> append verbatim
    if (
        (stripped.startswith('"') and stripped.endswith('"'))
        or (stripped.startswith("'") and stripped.endswith("'"))
        or re.search(r"\b(OR|AND|site:|inurl:|intitle:|filetype:|intext:)\b", stripped)
    ):
        return f"{pattern.pattern} {stripped}"

    quoted = f'"{stripped}"'
    return f"{pattern.pattern} {quoted}"


async def generate_dorks_for_tech(
    tech_name: str, category: str = "platforms", num_dorks: int = 3
) -> List[DorkPattern]:
    """Generate high-quality dorks with local Ollama or return fallback patterns."""
    settings = get_settings()
    prompt = (
        f"Generate exactly {num_dorks} effective Google dork patterns for the "
        f"technology named '{tech_name}' (category: {category}).\n"
        "Return ONLY a JSON array of objects with 'pattern' and 'engine' keys. "
        "Make patterns specific, avoid brand names, prefer advanced operators."
    )

    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.post(
                f"{settings.ollama_base_url}/api/generate",
                json={
                    "model": settings.ollama_model,
                    "prompt": prompt,
                    "format": "json",
                    "stream": False,
                },
                headers={"Content-Type": "application/json"},
            )
            response.raise_for_status()
            data = response.json()
            text = data.get("response", "{}")

            # extract JSON array (LLM sometimes adds explanatory text)
            match = re.search(r"\[\s*\{.*\}\s*\]", text, re.DOTALL)
            if match:
                parsed = json.loads(match.group(0))
                return [
                    DorkPattern(
                        pattern=p.get("pattern", f'"{tech_name.lower()}"'),
                        engine=p.get("engine", "google"),
                        tech=tech_name,
                        category=category,
                    )
                    for p in parsed[:num_dorks]
                ]
    except Exception:  # pylint: disable=broad-except
        pass

    # fallback when Ollama is unavailable or returns bad JSON
    return [
        DorkPattern(
            pattern=f'"powered by {tech_name.lower()}" OR inurl:{tech_name.lower()}',
            engine="google",
            tech=tech_name,
            category=category,
        ),
        DorkPattern(
            pattern=f'intitle:"{tech_name}"',
            engine="google",
            tech=tech_name,
            category=category,
        ),
    ][:num_dorks]


def get_tech_to_category() -> Dict[str, str]:
    """Return copy of tech-to-category mapping."""
    return TECH_TO_CATEGORY.copy()


def list_all_techs() -> List[str]:
    """Return sorted list of every technology in the database."""
    db = load_dorks()
    techs: Set[str] = set()
    for tech_dict in db.values():
        techs.update(tech_dict.keys())
    return sorted(techs)


def get_category_choices() -> List[Dict[str, Any]]:
    """Return structured choices for CLI wizard and UI dropdowns."""
    db = load_dorks()
    return [
        {
            "name": cat,
            "tech_count": len(techs),
            "techs": sorted(techs.keys()),
        }
        for cat, techs in sorted(db.items())
    ]


def get_tech_choices_for_category(category: str) -> List[str]:
    """Return sorted tech names inside a given category."""
    db = load_dorks()
    if category in db:
        return sorted(db[category].keys())
    return []


def get_dork_summary() -> List[Dict[str, Any]]:
    """Summary used by `dork-scout list`, API /categories and tests."""
    db = load_dorks()
    summary = []
    for cat, techs in sorted(db.items()):
        for tech, pats in sorted(techs.items()):
            summary.append(
                {
                    "category": cat,
                    "tech": tech,
                    "dork_count": len(pats),
                    "example": pats[0]["pattern"] if pats else "",
                }
            )
    return summary


def validate_dork_database() -> None:
    """Basic sanity checks (run at import time)."""
    db = load_dorks()
    for cat, techs in db.items():
        for tech, patterns in techs.items():
            if not isinstance(patterns, list):
                raise ValueError(f"Patterns for {cat}.{tech} must be a list")
            for p in patterns:
                if not isinstance(p, dict) or "pattern" not in p:
                    raise ValueError(f"Invalid pattern dict for {cat}.{tech}")
    for tech, cat in TECH_TO_CATEGORY.items():
        if cat not in db or tech not in db[cat]:
            # soft warning for extensibility
            pass


# validate on module import so tests and runtime fail fast
validate_dork_database()
