"""Dork loading, query building and LLM generation helpers.

The core dork database is defined in config.DEFAULT_DORK_DB and can be
extended via a user-provided dorks.json that is deep-merged on load.
All heavy functions are memoized with lru_cache for performance.
"""

import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx

from .config import (
    DEFAULT_DORK_DB,
    get_dorks_json_path,
    OLLAMA_CONFIG,
)
from .models import DorkPattern


def _deep_merge(base: Dict[str, Any], update: Dict[str, Any]) -> Dict[str, Any]:
    """Recursively merge two dictionaries. `update` values override `base`."""
    for key, value in update.items():
        if (
            key in base
            and isinstance(base[key], dict)
            and isinstance(value, dict)
        ):
            base[key] = _deep_merge(base[key], value)
        else:
            base[key] = value
    return base


@lru_cache(maxsize=1)
def load_dorks() -> Dict[str, Any]:
    """Load built-in dorks and deep-merge any custom dorks.json.

    The result is cached for the lifetime of the process. Call
    `load_dorks.cache_clear()` only if you need to reload after
    changing the JSON at runtime (not recommended for normal use).
    """
    db: Dict[str, Any] = json.loads(json.dumps(DEFAULT_DORK_DB))
    json_path: Optional[Path] = get_dorks_json_path()

    if json_path and json_path.exists():
        try:
            with open(json_path, encoding="utf-8") as f:
                user_db: Dict[str, Any] = json.load(f)
            db = _deep_merge(db, user_db)
        except (OSError, json.JSONDecodeError, TypeError) as exc:
            print(f"Warning: failed to load custom dorks from {json_path}: {exc}")

    validate_dork_database(db)
    return db


@lru_cache(maxsize=64)
def get_dorks(
    category: Optional[str] = None, tech: Optional[str] = None
) -> List[DorkPattern]:
    """Return validated DorkPattern instances for a category or tech.

    One of category or tech may be supplied (not both). Returns
    an empty list if no matches. Results are cached by argument
    combination.
    """
    if category is not None and tech is not None:
        raise ValueError("Provide either 'category' or 'tech', not both.")

    db = load_dorks()
    patterns: List[DorkPattern] = []
    t2c = db.get("tech_to_category", {})

    if tech:
        t_lower = tech.lower().strip()
        if t_lower not in {k.lower(): v for k, v in t2c.items()}:
            raise ValueError(f"Technology '{tech}' not found in catalog.")
        cat = t2c.get(t_lower, t2c.get(t_lower.lower(), ""))
        tech_data = (
            db.get("categories", {})
            .get(cat, {})
            .get("techs", {})
            .get(t_lower, {})
        )
        for engine, dork_list in tech_data.get("dorks", {}).items():
            for pattern_str in dork_list:
                patterns.append(
                    DorkPattern(
                        pattern=pattern_str,
                        engine=engine,
                        tech=tech,
                        category=cat,
                    )
                )
    elif category:
        c_lower = category.lower().strip()
        cat_data = db.get("categories", {}).get(c_lower)
        if not cat_data:
            raise ValueError(f"Category '{category}' not found.")
        for t_name, t_data in cat_data.get("techs", {}).items():
            for engine, dork_list in t_data.get("dorks", {}).items():
                for pattern_str in dork_list:
                    patterns.append(
                        DorkPattern(
                            pattern=pattern_str,
                            engine=engine,
                            tech=t_name,
                            category=c_lower,
                        )
                    )
    else:
        # return everything
        for c_name, c_data in db.get("categories", {}).items():
            for t_name, t_data in c_data.get("techs", {}).items():
                for engine, dork_list in t_data.get("dorks", {}).items():
                    for pattern_str in dork_list:
                        patterns.append(
                            DorkPattern(
                                pattern=pattern_str,
                                engine=engine,
                                tech=t_name,
                                category=c_name,
                            )
                        )
    return patterns


def get_tech_to_category() -> Dict[str, str]:
    """Return mapping from lowercase tech name to its category."""
    db = load_dorks()
    return {k.lower(): v for k, v in db.get("tech_to_category", {}).items()}


def list_all_techs() -> List[str]:
    """Return sorted list of all known technologies."""
    return sorted(get_tech_to_category().keys())


def get_category_choices() -> List[Dict[str, str]]:
    """Return list of category options suitable for questionary or dropdowns."""
    db = load_dorks()
    cats = db.get("categories", {})
    return [
        {
            "value": name,
            "label": data.get("label", name.replace("_", " ").title()),
        }
        for name, data in cats.items()
    ]


def get_tech_choices_for_category(category: str) -> List[Dict[str, str]]:
    """Return tech options for a given category (for interactive wizard)."""
    db = load_dorks()
    cat_data = db.get("categories", {}).get(category.lower())
    if not cat_data:
        return []
    techs = cat_data.get("techs", {})
    return [
        {"value": t, "label": t.title()} for t in sorted(techs.keys())
    ]


def get_dork_summary() -> Dict[str, Dict[str, Any]]:
    """Return summary of dork counts per category for the list CLI."""
    db = load_dorks()
    summary: Dict[str, Dict[str, Any]] = {}
    for cname, cdata in db.get("categories", {}).items():
        techs = cdata.get("techs", {})
        dork_count = 0
        for tdata in techs.values():
            for dlist in tdata.get("dorks", {}).values():
                dork_count += len(dlist)
        summary[cname] = {
            "tech_count": len(techs),
            "dork_count": dork_count,
            "description": cdata.get("description", ""),
        }
    return summary


def validate_dork_database(db: Dict[str, Any]) -> None:
    """Validate the structure of the loaded dork database.

    Raises ValueError on any inconsistency.
    """
    if not isinstance(db, dict):
        raise ValueError("Dork database must be a dict")
    if "categories" not in db or not isinstance(db["categories"], dict):
        raise ValueError("Missing or invalid 'categories' key")
    if "tech_to_category" not in db or not isinstance(
        db["tech_to_category"], dict
    ):
        raise ValueError("Missing or invalid 'tech_to_category' key")

    valid_engines = {"google", "bing", "duckduckgo", "baidu", "yandex"}

    for cat_name, cat_data in db["categories"].items():
        if not isinstance(cat_data, dict) or "techs" not in cat_data:
            raise ValueError(f"Invalid category data for {cat_name}")
        for tech_name, tech_data in cat_data.get("techs", {}).items():
            if "dorks" not in tech_data or not isinstance(
                tech_data.get("dorks"), dict
            ):
                raise ValueError(f"Invalid dorks for tech {tech_name}")
            for engine, patterns in tech_data.get("dorks", {}).items():
                if engine not in valid_engines:
                    raise ValueError(f"Invalid engine '{engine}' for {tech_name}")
                if not isinstance(patterns, list) or not patterns:
                    raise ValueError(
                        f"Patterns for {tech_name}/{engine} must be non-empty list"
                    )
                for p in patterns:
                    if not isinstance(p, str) or not p.strip():
                        raise ValueError("All patterns must be non-empty strings")

    for tech, cat in db["tech_to_category"].items():
        if cat not in db["categories"]:
            raise ValueError(
                f"tech_to_category maps '{tech}' to unknown category '{cat}'"
            )


def build_query(dork: DorkPattern, term: str = "") -> str:
    """Combine a DorkPattern with an additional search term.

    The term is automatically quoted as a phrase unless it already
    contains quotes or advanced operators. Existing operators in the
    base pattern are preserved.
    """
    base = dork.pattern.strip()
    term = (term or "").strip()
    if not term:
        return base

    # Do not re-quote if it looks like it already has quoting or is an operator
    if term.startswith(('"', "'")) and term.endswith(('"', "'")):
        return f"{base} {term}"
    if any(op in term.lower() for op in (":", " or ", " and ", "intitle:", "inurl:", "filetype:")):
        return f"{base} {term}"

    quoted = f'"{term}"'
    return f"{base} {quoted}"


async def generate_dorks_for_tech(
    tech_name: str,
    category: Optional[str] = None,
    num_dorks: int = 4,
) -> List[DorkPattern]:
    """Generate high-quality dork patterns for a new technology using Ollama.

    Falls back to a generic pattern if Ollama is unavailable.
    Returned patterns are fully validated.
    """
    if not tech_name or not tech_name.strip():
        raise ValueError("tech_name is required")

    cat = (category or "platforms").lower()
    prompt = f"""You are an OSINT expert. Generate exactly {num_dorks} search dorks 
for the technology named '{tech_name}' (category: {cat}).

Each dork should be a Google-compatible search string that would surface 
websites using that technology. Use operators like inurl:, intitle:, 
"powered by", site: etc. when appropriate.

Return ONLY a valid JSON array of objects. Each object must have:
- "pattern": the full dork string
- "engine": one of "google", "bing", "duckduckgo", "baidu", "yandex"

Example:
[
  {{"pattern": "\\"powered by {tech_name}\\"", "engine": "google"}},
  {{"pattern": "inurl:admin {tech_name}", "engine": "google"}}
]
"""

    try:
        async with httpx.AsyncClient() as client:
            response = await client.post(
                str(OLLAMA_CONFIG.get("base_url", "http://localhost:11434")) + "/api/generate",
                json={
                    "model": OLLAMA_CONFIG.get("model", "llama3.2"),
                    "prompt": prompt,
                    "stream": False,
                    "format": "json",
                },
                timeout=45.0,
            )
            response.raise_for_status()
            data = response.json()
            raw = data.get("response", data.get("text", ""))
            json_match = re.search(r"\[.*\]", raw, re.DOTALL)
            if json_match:
                generated = json.loads(json_match.group(0))
            else:
                generated = json.loads(raw)

            if not isinstance(generated, list):
                generated = [generated]

            patterns = []
            for item in generated[:num_dorks]:
                if isinstance(item, dict) and "pattern" in item:
                    pat = DorkPattern(
                        pattern=item["pattern"],
                        engine=item.get("engine", "google"),
                        tech=tech_name,
                        category=cat,
                    )
                    patterns.append(pat)
            if not patterns:
                raise ValueError("No valid patterns generated by LLM")
            return patterns
    except Exception as exc:  # pylint: disable=broad-except
        print(f"LLM dork generation failed ({exc}), using fallback")
        fallback_pattern = f'"powered by {tech_name.lower()}" OR inurl:{tech_name.lower()}'
        return [
            DorkPattern(
                pattern=fallback_pattern,
                engine="google",
                tech=tech_name,
                category=cat,
            )
            for _ in range(min(num_dorks, 2))
        ]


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
