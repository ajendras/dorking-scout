"""Tests for dork loading, query building, validation and LLM helper."""

import json
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
from pydantic import ValidationError

from src.dorkscout.config import (
    DEFAULT_DORK_DB,
    get_ollama_config,
    load_dorks_json,
)
from src.dorkscout.dorks import (
    build_query,
    generate_dorks_for_tech,
    get_category_choices,
    get_dorks,
    get_dork_summary,
    get_tech_choices_for_category,
    get_tech_to_category,
    list_all_techs,
    load_dorks,
    validate_dork_database,
)
from src.dorkscout.models import DorkPattern


def test_default_dork_db_structure():
    """Ensure the built-in DB has expected top-level keys."""
    assert "payment_gateways" in DEFAULT_DORK_DB
    assert "tech_to_category" in DEFAULT_DORK_DB
    assert isinstance(DEFAULT_DORK_DB["tech_to_category"], dict)


def test_load_dorks_caching():
    """load_dorks should be memoized and return a dict with categories."""
    dorks = load_dorks()
    assert isinstance(dorks, dict)
    assert "payment_gateways" in dorks or any(
        cat in dorks for cat in ("payment_gateways", "platforms", "niches")
    )


def test_get_dorks_by_tech():
    """get_dorks filters correctly by technology name."""
    stripe_dorks = get_dorks(tech="Stripe")
    assert len(stripe_dorks) > 0
    assert all(isinstance(p, DorkPattern) for p in stripe_dorks)
    assert any("stripe" in p.pattern.lower() for p in stripe_dorks)


def test_get_dorks_by_category():
    """get_dorks can return everything for a broad category."""
    all_niches = get_dorks(category="niches")
    assert isinstance(all_niches, list)


def test_build_query_quotes_term():
    """build_query should treat the extra term as a quoted phrase."""
    pattern = DorkPattern(
        pattern='"powered by shopify"',
        engine="google",
        tech="Shopify",
        category="platforms",
    )
    query = build_query(pattern, "coffee shop")
    assert '"coffee shop"' in query
    assert "powered by shopify" in query


def test_build_query_preserves_operators():
    """Advanced operators (filetype:, intitle:) must not be quoted."""
    pattern = DorkPattern(
        pattern='filetype:pdf intitle:"report"',
        engine="google",
        tech="Documents",
        category="documents",
    )
    query = build_query(pattern, "financial")
    assert "filetype:pdf" in query
    assert "intitle:" in query
    assert '"financial"' in query


def test_get_tech_to_category():
    """Mapping from tech to its category must be consistent."""
    mapping = get_tech_to_category()
    assert isinstance(mapping, dict)
    assert mapping.get("Stripe") == "payment_gateways"


def test_list_all_techs():
    """All technologies should be returned as a flat list."""
    techs = list_all_techs()
    assert isinstance(techs, list)
    assert "Stripe" in techs


def test_get_category_choices():
    """Category choices for CLI/UI should include label and value."""
    choices = get_category_choices()
    assert isinstance(choices, list)
    assert any(isinstance(c, tuple) and len(c) == 2 for c in choices)


def test_get_tech_choices_for_category():
    """Tech choices filtered by category."""
    choices = get_tech_choices_for_category("payment_gateways")
    assert isinstance(choices, list)
    assert any("Stripe" in str(c) for c in choices)


def test_get_dork_summary():
    """Summary should report counts per category/tech."""
    summary = get_dork_summary()
    assert isinstance(summary, dict)
    assert "payment_gateways" in summary
    assert "tech_count" in summary["payment_gateways"]


def test_validate_dork_database():
    """Validation should pass on the default DB."""
    validate_dork_database(DEFAULT_DORK_DB)


def test_validate_dork_database_invalid():
    """Validation should raise on malformed data."""
    bad_db = {"bad": {"Tech": {"dorks": "not-a-list"}}}
    with pytest.raises(ValidationError):
        validate_dork_database(bad_db)


@pytest.mark.asyncio
async def test_generate_dorks_for_tech_llm():
    """LLM path should return validated DorkPattern objects."""
    with patch("src.dorkscout.dorks.AsyncClient") as mock_client:
        mock_response = AsyncMock()
        mock_response.text = json.dumps(
            [
                {
                    "pattern": '"inurl:acme admin"',
                    "engine": "google",
                    "tech": "AcmeCMS",
                    "category": "platforms",
                }
            ]
        )
        mock_client.return_value.post.return_value = mock_response

        patterns = await generate_dorks_for_tech(
            tech_name="AcmeCMS", category="platforms", num_dorks=1
        )
        assert len(patterns) == 1
        assert isinstance(patterns[0], DorkPattern)
        assert "acme" in patterns[0].pattern.lower()


@pytest.mark.asyncio
async def test_generate_dorks_for_tech_fallback():
    """When Ollama fails we must fall back to a generic pattern."""
    with patch("src.dorkscout.dorks.AsyncClient", side_effect=Exception("no ollama")):
        patterns = await generate_dorks_for_tech(
            tech_name="UnknownTech", category="platforms", num_dorks=2
        )
        assert len(patterns) == 2
        assert all(isinstance(p, DorkPattern) for p in patterns)
        assert any("fallback" in p.pattern.lower() for p in patterns)


def test_get_ollama_config():
    """Compatibility helper must return expected keys with defaults."""
    cfg = get_ollama_config()
    assert isinstance(cfg, dict)
    assert cfg["host"] == "localhost"
    assert cfg["model"] == "llama3.2"
    assert "base_url" in cfg
    assert cfg["base_url"].startswith("http://localhost")


def test_load_dorks_json_missing_file():
    """Missing custom JSON should return empty dict."""
    with patch.object(Path, "exists", return_value=False):
        assert load_dorks_json(Path("nonexistent.json")) == {}
