"""Dork loading, validation, query building and LLM-assisted dork generation.

The module centralizes access to the curated (and extensible) dork database.
`load_dorks()` performs a deep merge of DEFAULT_DORK_DB with any dorks.json
found on disk and calls `validate_dork_database()` which uses Pydantic models
plus additional semantic checks. All public functions automatically load
the database so callers do not need to manage state.
"""

import copy
import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx
from pydantic import ValidationError

from .config import DEFAULT_DORK_DB, DORKS_JSON_PATH
from .models import Category, DorkPattern


def deep_merge(base: Dict[str, Any], override: Dict[str, Any]) -> Dict[str, Any]:
    """Perform a recursive merge so that dorks.json can add new techs/categories
    without discarding existing ones.
    """
    result = copy.deepcopy(base)
    for key, value in override.items():
        if (
            key in result
            and isinstance(result[key], dict)
            and isinstance(value, dict)
        ):
            result[key] = deep_merge(result[key], value)
        else:
            result[key] = copy.deepcopy(value)
    return result


def validate_dork_database(db: Dict[str, Any]) -> None:
    """Perform comprehensive validation of the dork database.

    Ensures:
      - Required top level sections exist
      - Every category validates against the Category model
      - Every pattern validates against DorkPattern, has a supported engine
      - tech_to_category mappings reference existing categories
      - No tech has an empty pattern list
    """
    if not isinstance(db, dict):
        raise ValueError("Dork database must be a dict")

    required = {"categories", "dorks", "tech_to_category"}
    if missing := required - db.keys():
        raise ValueError(f"Missing required keys: {missing}")

    # categories
    for cat_id, cat_data in db["categories"].items():
        if cat_data.get("id") != cat_id:
            raise ValueError(f"Category key/id mismatch for {cat_id}")
        Category.model_validate(cat_data)

    # dorks
    allowed_engines = {"google", "bing", "duckduckgo", "baidu", "yandex"}
    for tech, patterns in db["dorks"].items():
        if not isinstance(patterns, list) or len(patterns) == 0:
            raise ValueError(f"Tech '{tech}' must have at least one pattern")
        for raw in patterns:
            # ensure engine is present for validation
            if isinstance(raw, dict) and "engine" not in raw:
                raw = {**raw, "engine": "google"}
            pattern = DorkPattern.model_validate(raw)
            if pattern.engine not in allowed_engines:
                raise ValueError(
                    f"Unsupported engine '{pattern.engine}' for tech '{tech}'"
                )

    # mappings
    known_categories = set(db["categories"].keys())
    for tech, cat in db["tech_to_category"].items():
        if cat not in known_categories:
            raise ValueError(
                f"tech_to_category maps '{tech}' to unknown category '{cat}'"
            )
        if tech not in db["dorks"]:
            raise ValueError(f"Tech '{tech}' in mapping but has no dorks entry")


def load_dorks() -> Dict[str, Any]:
    """Return the (merged + validated) dork database.

    If a dorks.json exists next to the project root it is deep-merged onto
    the embedded DEFAULT_DORK_DB. Validation is always performed.
    """
    db = copy.deepcopy(DEFAULT_DORK_DB)
    if DORKS_JSON_PATH.is_file():
        try:
            with open(DORKS_JSON_PATH, encoding="utf-8") as f:
                user = json.load(f)
            if isinstance(user, dict):
                db = deep_merge(db, user)
        except (OSError, json.JSONDecodeError, TypeError) as exc:
            print(f"Warning: failed to load {DORKS_JSON_PATH}: {exc}. Using defaults.")
    validate_dork_database(db)
    return db


def get_dorks(
    category: Optional[str] = None, tech: Optional[str] = None
) -> List[DorkPattern]:
    """Return DorkPattern instances for the requested filter.

    Exactly one of category or tech may be supplied. When neither is given
    all patterns are returned (useful for bulk operations).
    """
    db = load_dorks()

    if tech is not None:
        tech = tech.strip()
        if tech not in db.get("dorks", {}):
            raise ValueError(f"No dorks defined for technology '{tech}'")
        return [DorkPattern.model_validate(p) for p in db["dorks"][tech]]

    if category is not None:
        category = category.strip().lower()
        if category not in db.get("categories", {}):
            raise ValueError(f"Unknown category '{category}'")
        patterns = []
        for t, c in db.get("tech_to_category", {}).items():
            if c == category and t in db.get("dorks", {}):
                patterns.extend(
                    DorkPattern.model_validate(p) for p in db["dorks"][t]
                )
        return patterns

    # return everything
    all_patterns = []
    for plist in db.get("dorks", {}).values():
        all_patterns.extend(DorkPattern.model_validate(p) for p in plist)
    return all_patterns


def list_all_techs() -> List[str]:
    """Return alphabetically sorted list of every technology with dorks."""
    db = load_dorks()
    return sorted(db.get("dorks", {}).keys())


def build_query(dork: DorkPattern, term: str = "") -> str:
    """Construct a precise search query.

    The supplied term is automatically wrapped in quotes unless it already
    contains quoting or is an advanced operator (filetype:, intitle:, inurl:,
    site: etc.). The original dork.pattern is preserved so complex OR
    expressions continue to work.
    """
    base = dork.pattern.strip()
    term = term.strip()
    if not term:
        return base

    # detect if term already looks like an advanced operator expression
    if re.search(r'["\']|^(filetype|inurl|intitle|site|ext):', term, re.IGNORECASE):
        phrase = term
    else:
        phrase = f'"{term}"'

    # avoid duplicating the term if it's already inside the base pattern
    if phrase.lower() in base.lower():
        return base

    return f"{base} {phrase}"


async def generate_dorks_for_tech(
    tech_name: str,
    category: Optional[str] = "platforms",
    num_dorks: int = 4,
) -> List[DorkPattern]:
    """Ask a local Ollama model to invent realistic dork patterns for a new
    technology. Returns a list of validated DorkPattern objects.

    On any failure (no Ollama, bad JSON, network error, etc.) a sensible
    fallback pattern is returned so callers are never blocked.
    """
    tech_name = tech_name.strip()
    if not tech_name:
        raise ValueError("tech_name cannot be empty")

    prompt = (
        f"Generate exactly {num_dorks} realistic Google dorks for the "
        f"technology named '{tech_name}'. Return only a JSON array of objects "
        f"with keys 'pattern', 'engine' (one of google/bing/duckduckgo), and "
        f"'category'. Make the patterns specific and useful for OSINT. "
        f"Example: [{{\"pattern\": \"powered by {tech_name}\", \"engine\": \"google\", "
        f"\"category\": \"{category}\"}}]"
    )

    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            response = await client.post(
                "http://localhost:11434/api/generate",
                json={
                    "model": "llama3.2",
                    "prompt": prompt,
                    "stream": False,
                },
                headers={"Content-Type": "application/json"},
            )
            response.raise_for_status()
            data = response.json()
            text = data.get("response", "{}").strip()

            # Try to extract JSON array from possibly verbose LLM output
            match = re.search(r"\[\s*\{.*\}\s*\]", text, re.DOTALL)
            if match:
                json_text = match.group(0)
            else:
                json_text = text

            raw_list = json.loads(json_text)
            if not isinstance(raw_list, list):
                raw_list = [raw_list]

            patterns = []
            for item in raw_list[:num_dorks]:
                if isinstance(item, dict):
                    item.setdefault("engine", "google")
                    item.setdefault("category", category)
                    if "query" in item and "pattern" not in item:
                        item["pattern"] = item.pop("query")
                    pat = DorkPattern.model_validate(item)
                    patterns.append(pat)
            if patterns:
                return patterns
    except (
        httpx.RequestError,
        json.JSONDecodeError,
        ValidationError,
        KeyError,
        OSError,
    ) as exc:
        print(f"Ollama unavailable or invalid response for '{tech_name}': {exc}")

    # Fallback that always works
    fallback = f'"{tech_name}" OR "powered by {tech_name}" OR inurl:{tech_name.lower()}'
    return [
        DorkPattern(
            pattern=fallback,
            engine="google",
            category=category or "platforms",
        )
        for _ in range(min(2, num_dorks))
    ]
