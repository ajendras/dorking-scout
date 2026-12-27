"""Dork database loading, validation and query building.

Provides memoized access to the curated dork database, validation, category/tech helpers,
query builder that intelligently quotes terms while preserving operators, and LLM-based dork generation.
"""

from __future__ import annotations

import copy
import json
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx

from .config import DEFAULT_DORK_DB, get_dorks_json_path
from .models import DorkPattern


def deep_merge(base: Dict[str, Any], update: Dict[str, Any]) -> Dict[str, Any]:
    """Recursively merge two dictionaries. Update overrides base."""
    merged = copy.deepcopy(base)
    for key, value in update.items():
        if (
            key in merged
            and isinstance(merged[key], dict)
            and isinstance(value, dict)
        ):
            merged[key] = deep_merge(merged[key], value)
        else:
            merged[key] = copy.deepcopy(value)
    return merged


def validate_dork_database(db: Dict[str, Any]) -> None:
    """Validate the dork database structure.

    Supports two formats for dorks:
    - str: legacy simple dork string (recommended for DEFAULT_DORK_DB)
    - dict: {"pattern": "...", "engine": "google", ...} for advanced per-dork config.

    This fixes the previous strict dict-only check that was causing import errors
    on test collection (ValueError: Pattern must be a dict).
    """
    if not isinstance(db, dict):
        raise ValueError("Database must be a dict")

    for category, techs in db.items():
        if category == "tech_to_category":
            # special top-level mapping
            if not isinstance(techs, dict):
                raise ValueError("tech_to_category must be a dict")
            continue

        if not isinstance(techs, dict):
            raise ValueError(
                f"Category '{category}' must map to a dict of technologies"
            )

        for tech, config in techs.items():
            if not isinstance(config, dict):
                raise ValueError(
                    f"Config for tech '{tech}' in category '{category}' must be a dict"
                )

            if "dorks" not in config or not isinstance(config["dorks"], list):
                raise ValueError(f"Tech '{tech}' must have a 'dorks' list")

            for pattern in config["dorks"]:
                if isinstance(pattern, str):
                    if not pattern or not pattern.strip():
                        raise ValueError("Dork pattern string cannot be empty")
                    continue

                if isinstance(pattern, dict):
                    if (
                        "pattern" not in pattern
                        or not isinstance(pattern["pattern"], str)
                        or not pattern["pattern"].strip()
                    ):
                        raise ValueError(
                            "Pattern dict must contain a non-empty 'pattern' string"
                        )
                    engine = pattern.get("engine", config.get("engine", "google"))
                    if engine not in (
                        "google",
                        "bing",
                        "duckduckgo",
                        "baidu",
                        "yandex",
                    ):
                        raise ValueError(f"Invalid engine '{engine}'")
                    continue

                raise ValueError("Pattern must be a dict or a string")

    # Optional top level tech_to_category validation
    if "tech_to_category" in db:
        t2c = db["tech_to_category"]
        for tech, cat in t2c.items():
            if not isinstance(cat, str):
                raise ValueError(f"tech_to_category entry for {tech} must be a string")


def _get_dork_db() -> Dict[str, Any]:
    """Internal helper to load and merge dork db (not cached here, load_dorks is)."""
    db = copy.deepcopy(DEFAULT_DORK_DB)
    json_path: Optional[Path] = get_dorks_json_path()
    if json_path is not None and json_path.exists():
        try:
            with open(json_path, "r", encoding="utf-8") as f:
                user_db: Dict[str, Any] = json.load(f)
            db = deep_merge(db, user_db)
        except (OSError, json.JSONDecodeError) as exc:
            raise ValueError(f"Invalid dorks.json: {exc}") from exc
    return db


@lru_cache(maxsize=1)
def load_dorks() -> Dict[str, Any]:
    """Load, merge, validate and return the dork database. Cached at process level."""
    db = _get_dork_db()
    validate_dork_database(db)
    return db


@lru_cache(maxsize=64)
def get_dorks(
    category: Optional[str] = None, tech: Optional[str] = None
) -> List[DorkPattern]:
    """Return list of validated DorkPattern objects filtered by category or tech."""
    db = load_dorks()
    result: List[DorkPattern] = []
    for cat, tech_dict in db.items():
        if cat == "tech_to_category":
            continue
        if category is not None and cat != category:
            continue
        for t_name, cfg in tech_dict.items():
            if tech is not None and t_name.lower() != tech.lower():
                continue
            base_engine = cfg.get("engine", "google")
            for item in cfg.get("dorks", []):
                if isinstance(item, str):
                    pat_str = item
                    eng = base_engine
                else:
                    pat_str = item["pattern"]
                    eng = item.get("engine", base_engine)
                result.append(
                    DorkPattern(
                        pattern=pat_str,
                        engine=eng,
                        tech=t_name,
                        category=cat,
                    )
                )
    return result


def get_tech_to_category() -> Dict[str, str]:
    """Return mapping from tech name to its category."""
    db = load_dorks()
    mapping: Dict[str, str] = {}
    if "tech_to_category" in db:
        mapping = db["tech_to_category"]
    else:
        # build from structure
        for cat, techs in db.items():
            if cat == "tech_to_category":
                continue
            for t in techs.keys():
                mapping[t] = cat
    return mapping


def list_all_techs() -> List[str]:
    """List all available technologies."""
    return sorted(get_tech_to_category().keys())


def get_category_choices() -> List[Dict[str, Any]]:
    """Return list of categories with tech counts for UI/CLI."""
    db = load_dorks()
    choices = []
    for cat, techs in db.items():
        if cat == "tech_to_category":
            continue
        choices.append(
            {
                "name": cat,
                "tech_count": len(techs),
                "dork_count": sum(
                    len(cfg.get("dorks", [])) for cfg in techs.values()
                ),
            }
        )
    return choices


def get_tech_choices_for_category(category: str) -> List[str]:
    """Return list of techs in a given category."""
    db = load_dorks()
    if category in db:
        return sorted(db[category].keys())
    return []


def get_dork_summary() -> Dict[str, Dict[str, Any]]:
    """Return summary of categories, techs and dork counts."""
    db = load_dorks()
    summary: Dict[str, Dict[str, Any]] = {}
    for cat, techs in db.items():
        if cat == "tech_to_category":
            continue
        summary[cat] = {
            "technologies": list(techs.keys()),
            "dork_count": sum(
                len(c.get("dorks", [])) for c in techs.values()
            ),
        }
    return summary


async def generate_dorks_for_tech(
    tech_name: str,
    category: str = "platforms",
    num_dorks: int = 4,
) -> List[DorkPattern]:
    """Use local Ollama to generate high quality dorks for a new technology."""
    prompt = f"""Generate {num_dorks} high-quality Google dorks for the technology '{tech_name}'
in category '{category}'. Return valid JSON array of objects with 'pattern' and 'engine'.
Focus on unique, low-noise patterns. Example: {{"pattern": '"powered by {tech_name}"', "engine": "google"}}
Only return the JSON array."""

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
            # parse the response text as json array
            generated = json.loads(data.get("response", "[]"))
            patterns = []
            for item in generated:
                if isinstance(item, dict) and "pattern" in item:
                    patterns.append(
                        DorkPattern(
                            pattern=item["pattern"],
                            engine=item.get("engine", "google"),
                            tech=tech_name,
                            category=category,
                        )
                    )
            if patterns:
                return patterns
    except Exception:  # fallback on any error (no ollama, parse fail etc)
        pass

    # fallback generic dork
    return [
        DorkPattern(
            pattern=f'"{tech_name.lower()}" OR "powered by {tech_name.lower()}"',
            engine="google",
            tech=tech_name,
            category=category,
        )
        for _ in range(min(num_dorks, 2))
    ]


def build_query(pattern: DorkPattern, term: str) -> str:
    """Build a search query by combining the dork pattern with a term.

    Automatically quotes the term if it contains spaces and is not already quoted.
    Preserves advanced operators like filetype:, intitle:, inurl:.
    """
    if not term or not term.strip():
        return pattern.pattern

    term = term.strip()
    # check if already quoted
    if not (term.startswith('"') and term.endswith('"')) and (
        " " in term or any(c in term for c in ["'", ":", "-"])
    ):
        term = f'"{term}"'

    # if pattern already has complex operators, append with space
    if any(
        op in pattern.pattern.lower()
        for op in [" or ", " and ", "filetype:", "intitle:", "inurl:", "site:", "ext:"]
    ):
        return f"{pattern.pattern} {term}"

    return f"{pattern.pattern} {term}"


# Run validation on import so errors surface immediately (and now passes with string patterns)
validate_dork_database(_get_dork_db())
