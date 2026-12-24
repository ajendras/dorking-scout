"""Tests for dork loading, query building, catalog helpers, validation and LLM helper.

Covers load_dorks(), get_dorks(), build_query(), get_category_choices(),
get_tech_choices_for_category(), get_dork_summary(), list_all_techs(),
get_tech_to_category(), generate_dorks_for_tech() and the restored
get_dorks_json_path() after the config migration.
"""

import json
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest

from src.dorkscout.config import DEFAULT_DORK_DB, get_dorks_json_path, settings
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
)
from src.dorkscout.models import DorkPattern


def test_get_dorks_json_path():
    """Test the restored helper returns a Path (prefers config/ for Docker)."""
    path = get_dorks_json_path()
    assert isinstance(path, Path)
    assert path.name == "dorks.json"


def test_default_dork_db_structure():
    """Verify the default DB has expected categories and mapping."""
    assert "payment_gateways" in DEFAULT_DORK_DB
    assert "platforms" in DEFAULT_DORK_DB
    assert "niches" in DEFAULT_DORK_DB
    assert "documents" in DEFAULT_DORK_DB
    assert "tech_to_category" in DEFAULT_DORK_DB
    assert DEFAULT_DORK_DB["tech_to_category"]["Stripe"] == "payment_gateways"


def test_load_dorks():
    """load_dorks should return merged dict, respect cache and fall back to defaults."""
    dorks = load_dorks()
    assert isinstance(dorks, dict)
    assert "payment_gateways" in dorks
    assert "tech_to_category" in dorks
    # no user dorks.json present in test env, so equals default
    assert dorks["tech_to_category"] == DEFAULT_DORK_DB["tech_to_category"]


def test_get_dorks_by_tech():
    """get_dorks(tech=...) returns list of validated DorkPattern objects."""
    patterns = get_dorks(tech="Stripe")
    assert len(patterns) > 0
    assert all(isinstance(p, DorkPattern) for p in patterns)
    assert all(p.tech == "Stripe" for p in patterns)


def test_get_dorks_by_category():
    """get_dorks(category=...) returns patterns for that category."""
    patterns = get_dorks(category="platforms")
    assert len(patterns) > 0
    assert all(isinstance(p, DorkPattern) for p in patterns)


def test_get_dorks_invalid_filter_returns_empty():
    """Unknown tech or category returns empty list (no crash)."""
    assert get_dorks(tech="NonExistentTech123") == []
    assert get_dorks(category="nonexistent") == []


def test_build_query():
    """build_query quotes the term and preserves advanced operators."""
    pattern = DorkPattern(
        pattern='"powered by shopify" OR inurl:admin',
        engine="google",
        tech="Shopify",
        category="platforms",
    )
    query = build_query(pattern, "coffee shop")
    assert '"coffee shop"' in query
    assert "powered by shopify" in query
    assert "inurl:admin" in query


def test_get_category_choices():
    """Returns list of valid category names."""
    choices = get_category_choices()
    assert isinstance(choices, list)
    assert "payment_gateways" in choices
    assert "platforms" in choices
    assert "niches" in choices
    assert "documents" in choices


def test_get_tech_choices_for_category():
    """Returns techs belonging to a given category."""
    choices = get_tech_choices_for_category("platforms")
    assert "Shopify" in choices
    assert "WordPress" in choices
    # unknown category returns empty
    assert get_tech_choices_for_category("unknown") == []


def test_get_tech_to_category():
    """Mapping from tech name to its primary category."""
    mapping = get_tech_to_category()
    assert isinstance(mapping, dict)
    assert mapping.get("Stripe") == "payment_gateways"
    assert mapping.get("Shopify") == "platforms"


def test_get_dork_summary():
    """Summary contains per-category tech + dork counts."""
    summary = get_dork_summary()
    assert isinstance(summary, dict)
    assert "payment_gateways" in summary
    assert isinstance(summary["payment_gateways"], dict)
    assert "Stripe" in summary["payment_gateways"]
    assert summary["payment_gateways"]["Stripe"] > 0


def test_list_all_techs():
    """Flat list of every technology known to the catalog."""
    techs = list_all_techs()
    assert isinstance(techs, list)
    assert "Stripe" in techs
    assert "Shopify" in techs
    assert "WordPress" in techs


def test_dork_pattern_validation():
    """Pydantic model validates and normalizes a DorkPattern."""
    p = DorkPattern(
        pattern='filetype:pdf intitle:"report"',
        engine="google",
        tech="TestTech",
        category="documents",
    )
    assert p.pattern == 'filetype:pdf intitle:"report"'
    assert p.engine == "google"
    assert p.tech == "TestTech"
    assert p.category == "documents"


@pytest.mark.asyncio
async def test_generate_dorks_for_tech():
    """LLM helper returns validated patterns; mocked to avoid real Ollama call."""
    mock_json = json.dumps(
        [
            {"pattern": '"inurl:newcms admin"', "engine": "google"},
            {"pattern": "powered by newcms", "engine": "bing"},
        ]
    )
    mock_response = {
        "choices": [{"message": {"content": mock_json}}]
    }

    with patch("httpx.AsyncClient.post", new_callable=AsyncMock) as mock_post:
        mock_post.return_value.json.return_value = mock_response

        patterns = await generate_dorks_for_tech(
            tech_name="NewCMS",
            category="platforms",
            num_dorks=2,
        )

        assert len(patterns) == 2
        assert all(isinstance(p, DorkPattern) for p in patterns)
        assert patterns[0].tech == "NewCMS"
        assert patterns[0].category == "platforms"
        assert any("newcms" in p.pattern.lower() for p in patterns)


@pytest.mark.asyncio
async def test_generate_dorks_for_tech_fallback():
    """Fallback to generic pattern when LLM call fails."""
    with patch("httpx.AsyncClient.post", new_callable=AsyncMock) as mock_post:
        mock_post.side_effect = Exception("Ollama unavailable")

        patterns = await generate_dorks_for_tech(
            tech_name="UnknownTech",
            category="niches",
            num_dorks=1,
        )

        assert len(patterns) == 1
        assert isinstance(patterns[0], DorkPattern)
        assert "UnknownTech" in patterns[0].pattern
