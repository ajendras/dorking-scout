"""Dork loading, query building and LLM generation.

Memoized loaders, category helpers and the generate_dorks_for_tech
function that uses a structured prompt to Ollama with fallback.
"""

from __future__ import annotations

import json
import logging
from functools import lru_cache
from typing import Any, Dict, List

import httpx

from .config import DEFAULT_DORK_DB, get_ollama_config, load_dorks_json
from .models import DorkPattern

logger = logging.getLogger(__name__)


PROMPT_TEMPLATE = """You are an expert OSINT and Google dorking specialist.
Generate exactly {num_dorks} high-quality, unique search dorks for the technology named "{tech_name}".
Category: {category}.
The dorks must be effective for discovering real-world websites using this technology.
Use advanced operators: "exact phrases", inurl:, intitle:, OR, -exclude, filetype:, site: etc.
Focus on admin panels, powered-by strings, specific subdomains, login pages, cart/checkout indicators.

Return **only** a valid JSON array of objects. No explanation, no markdown.
Each object must have:
  - "pattern": the full dork string (use double quotes for phrases)
  - "engine": one of "google", "bing", "duckduckgo"

Example output:
[
  {{"pattern": "\\"powered by {tech_name}\\" OR inurl:{tech_lower}/admin", "engine": "google"}},
  {{"pattern": "intitle:\\"{tech_name} login\\"", "engine": "google"}}
]

JSON array:"""


def _deep_merge(base: Dict[str, Any], update: Dict[str, Any]) -> Dict[str, Any]:
    """Deep merge two dicts (used for dorks.json extension)."""
    for k, v in update.items():
        if k in base and isinstance(base[k], dict) and isinstance(v, dict):
            base[k] = _deep_merge(base[k], v)
        else:
            base[k] = v
    return base


@lru_cache(maxsize=1)
def load_dorks() -> Dict[str, Any]:
    """Load and validate the full dork database (cached)."""
    user_db = load_dorks_json()
    merged = _deep_merge(copy.deepcopy(DEFAULT_DORK_DB), user_db)
    # basic validation
    if "tech_to_category" not in merged:
        merged["tech_to_category"] = {}
    return merged


@lru_cache(maxsize=64)
def get_dorks(
    tech: str | None = None,
    category: str | None = None,
    limit: int | None = None,
) -> List[DorkPattern]:
    """Return DorkPattern objects for a tech or category."""
    db = load_dorks()
    patterns: List[DorkPattern] = []

    if tech:
        for cat, techs in db.items():
            if isinstance(techs, dict) and tech in techs:
                data = techs[tech]
                for p in data.get("dorks", []):
                    patterns.append(
                        DorkPattern(
                            pattern=p,
                            engine=data.get("engine", "google"),
                            category=cat,
                            tech=tech,
                        )
                    )
                break
    elif category and category in db:
        for tech_name, data in db[category].items():
            if isinstance(data, dict) and "dorks" in data:
                for p in data["dorks"]:
                    patterns.append(
                        DorkPattern(
                            pattern=p,
                            engine=data.get("engine", "google"),
                            category=category,
                            tech=tech_name,
                        )
                    )
    else:
        # all
        for cat, techs in db.items():
            if not isinstance(techs, dict):
                continue
            for tech_name, data in techs.items():
                if isinstance(data, dict) and "dorks" in data:
                    for p in data["dorks"]:
                        patterns.append(
                            DorkPattern(
                                pattern=p,
                                engine=data.get("engine", "google"),
                                category=cat,
                                tech=tech_name,
                            )
                        )

    if limit:
        patterns = patterns[:limit]
    return patterns


def build_query(pattern: DorkPattern, term: str) -> str:
    """Build a safe query, quoting the term and preserving operators."""
    if not term:
        return pattern.pattern
    # quote term unless it already looks quoted or is an operator
    if not (term.startswith('"') and term.endswith('"')) and not any(
        op in term for op in (":", " ", "-")
    ):
        term = f'"{term}"'
    return f"{pattern.pattern} {term}".strip()


def get_tech_to_category() -> Dict[str, str]:
    """Return tech -> category mapping."""
    db = load_dorks()
    return db.get("tech_to_category", {})


def list_all_techs() -> List[str]:
    """Return every technology name."""
    db = load_dorks()
    techs = set()
    for cat_data in db.values():
        if isinstance(cat_data, dict):
            for t in cat_data.keys():
                if t not in ("dorks", "engine", "tech_to_category"):
                    techs.add(t)
    return sorted(techs)


def get_category_choices() -> List[Dict[str, Any]]:
    """Return categories with counts for UI/CLI."""
    db = load_dorks()
    choices = []
    for cat, items in db.items():
        if cat == "tech_to_category" or not isinstance(items, dict):
            continue
        tech_count = len([k for k in items if isinstance(items[k], dict)])
        dork_count = sum(
            len(v.get("dorks", [])) for v in items.values() if isinstance(v, dict)
        )
        choices.append(
            {"name": cat, "tech_count": tech_count, "dork_count": dork_count}
        )
    return choices


def get_tech_choices_for_category(category: str) -> List[str]:
    """Return techs under a category."""
    db = load_dorks()
    if category not in db:
        return []
    items = db[category]
    return sorted([k for k in items if isinstance(items[k], dict)])


def get_dork_summary() -> List[Dict[str, Any]]:
    """Summary for /api/categories."""
    return get_category_choices()


def generate_fallback_dorks(
    tech_name: str, category: str, num_dorks: int
) -> List[DorkPattern]:
    """Simple keyword-based fallback when Ollama is unavailable."""
    t = tech_name.lower().replace(" ", "").replace(".", "")
    templates = [
        f'"powered by {tech_name}" OR "{t}.com"',
        f'inurl:{t} OR intitle:"{tech_name}"',
        f'"{tech_name} login" OR "{tech_name} admin"',
        f'inurl:admin AND ({t} OR "{tech_name}")',
        f'"{tech_name}" filetype:php OR filetype:asp',
    ]
    patterns = []
    for i in range(num_dorks):
        patterns.append(
            DorkPattern(
                pattern=templates[i % len(templates)],
                engine="google",
                category=category,
                tech=tech_name,
            )
        )
    return patterns


async def generate_dorks_for_tech(
    tech_name: str,
    category: str = "platforms",
    num_dorks: int = 5,
) -> List[DorkPattern]:
    """Generate high-quality dorks using local Ollama or fallback.

    Uses a structured system prompt that requests a JSON array.
    On any error (network, JSON parse, Ollama not running) falls back
    to a deterministic set of keyword dorks.
    """
    config = get_ollama_config()
    prompt = PROMPT_TEMPLATE.format(
        tech_name=tech_name,
        category=category,
        num_dorks=num_dorks,
        tech_lower=tech_name.lower().replace(" ", ""),
    )

    try:
        async with httpx.AsyncClient(timeout=config["timeout"]) as client:
            response = await client.post(
                f"{config['base_url']}/api/generate",
                json={
                    "model": config["model"],
                    "prompt": prompt,
                    "stream": False,
                    "format": "json",
                    "temperature": 0.3,
                },
            )
            response.raise_for_status()
            data = response.json()
            raw = data.get("response", "{}")
            parsed = json.loads(raw.strip())

            if not isinstance(parsed, list):
                logger.warning("Ollama did not return list, using fallback")
                return generate_fallback_dorks(tech_name, category, num_dorks)

            patterns: List[DorkPattern] = []
            for item in parsed[:num_dorks]:
                if isinstance(item, dict) and "pattern" in item:
                    patterns.append(
                        DorkPattern(
                            pattern=item["pattern"],
                            engine=item.get("engine", "google"),
                            category=category,
                            tech=tech_name,
                        )
                    )
            if patterns:
                logger.info(
                    "Generated %d dorks for %s via Ollama", len(patterns), tech_name
                )
                return patterns

    except httpx.RequestError as exc:
        logger.warning("Ollama request failed for %s: %s", tech_name, exc)
    except json.JSONDecodeError as exc:
        logger.warning("Failed to parse Ollama JSON for %s: %s", tech_name, exc)
    except Exception as exc:  # noqa: BLE001
        logger.warning("Unexpected error generating dorks for %s: %s", tech_name, exc)

    # fallback path
    logger.info("Using fallback dorks for %s", tech_name)
    return generate_fallback_dorks(tech_name, category, num_dorks)


__all__ = [
    "load_dorks",
    "get_dorks",
    "build_query",
    "generate_dorks_for_tech",
    "get_category_choices",
    "get_tech_choices_for_category",
    "get_tech_to_category",
    "list_all_techs",
    "get_dork_summary",
]
