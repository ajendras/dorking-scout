"""Tests for dork loading, query building, LLM generation and catalog helpers.

Covers load_dorks caching, get_dorks filtering, build_query quoting/operator
preservation, generate_dorks_for_tech (success + fallback), catalog helpers
and integration with the new Pydantic Settings.
"""

import json
from pathlib import Path
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from pydantic import ValidationError

from src.dorkscout.config import (
    DEFAULT_DORK_DB,
    get_ollama_config,
    get_settings,
    validate_dork_database,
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
)
from src.dorkscout.models import DorkPattern


def test_default_dork_db_is_valid():
    """Built-in DEFAULT_DORK_DB passes validation and contains expected keys."""
    validate_dork_database(DEFAULT_DORK_DB)
    assert "payment_gateways" in DEFAULT_DORK_DB["categories"]
    assert "platforms" in DEFAULT_DORK_DB["categories"]
    assert "Stripe" in DEFAULT_DORK_DB["dorks"]
    assert DEFAULT_DORK_DB["tech_to_category"]["Shopify"] == "platforms"


def test_load_dorks_returns_deep_copy():
    """load_dorks returns a fresh copy; mutations do not affect cache."""
    db1 = load_dorks()
    assert "categories" in db1
    db1["mutated"] = True
    db2 = load_dorks()
    assert "mutated" not in db2


def test_get_dorks_by_tech():
    """get_dorks(tech=...) returns validated DorkPattern instances."""
    patterns = get_dorks(tech="Stripe")
    assert len(patterns) >= 1
    assert all(isinstance(p, DorkPattern) for p in patterns)
    assert any("stripe" in p.pattern.lower() for p in patterns)
    assert patterns[0].category == "payment_gateways"


def test_get_dorks_by_category():
    """get_dorks(category=...) aggregates across mapped technologies."""
    patterns = get_dorks(category="platforms")
    assert len(patterns) >= 3
    assert any("shopify" in p.pattern.lower() for p in patterns)
    assert any("woocommerce" in p.pattern.lower() for p in patterns)


def test_get_dorks_for_documents():
    """Documents category returns patterns with advanced operators."""
    patterns = get_dorks(category="documents")
    assert len(patterns) >= 1
    assert any("filetype:pdf" in p.pattern for p in patterns)


def test_build_query_with_advanced_operators():
    """build_query preserves operators and appends term as phrase."""
    pattern = DorkPattern(
        pattern='filetype:pdf intitle:"financial report"',
        engine="google",
        category="documents",
    )
    query = build_query(pattern, "Q4 2024")
    assert 'filetype:pdf intitle:"financial report"' in query
    assert '"Q4 2024"' in query


def test_build_query_quotes_term():
    """Single and multi-word terms are quoted; already-quoted terms are left intact."""
    pattern = DorkPattern(
        pattern='"powered by shopify"',
        engine="google",
        category="platforms",
    )
    query = build_query(pattern, "coffee shop")
    assert query == '"powered by shopify" "coffee shop"'

    query2 = build_query(pattern, '"already quoted"')
    assert '"already quoted"' in query2
    assert query2.startswith('"powered by shopify"')


@pytest.mark.asyncio
async def test_generate_dorks_for_tech_success(mocker):
    """Successful Ollama response is parsed, validated and returned as DorkPattern."""
    mock_response = AsyncMock()
    mock_response.json.return_value = {
        "response": '[{"pattern": "\\"powered by newcms\\"", "engine": "google", "category": "platforms"}]'
    }
    mock_client = AsyncMock()
    mock_client.__aenter__.return_value.post.return_value = mock_response
    mocker.patch("httpx.AsyncClient", return_value=mock_client)

    patterns = await generate_dorks_for_tech(
        tech_name="NewCMS", category="platforms", num_dorks=1
    )
    assert len(patterns) == 1
    assert isinstance(patterns[0], DorkPattern)
    assert "newcms" in patterns[0].pattern.lower()
    assert patterns[0].engine == "google"
    assert patterns[0].category == "platforms"


@pytest.mark.asyncio
async def test_generate_dorks_for_tech_fallback(mocker):
    """Any error (network, JSON, validation) falls back to generic pattern."""
    mocker.patch("httpx.AsyncClient", side_effect=httpx.RequestError("Ollama unavailable"))

    patterns = await generate_dorks_for_tech("UnknownTech", num_dorks=2)
    assert len(patterns) == 1
    assert isinstance(patterns[0], DorkPattern)
    assert "powered by UnknownTech" in patterns[0].pattern
    assert patterns[0].engine == "google"


def test_catalog_helpers():
    """All catalog helpers return expected data shapes and values."""
    choices = get_category_choices()
    assert len(choices) >= 4
    assert any(c["id"] == "payment_gateways" for c in choices)

    techs = get_tech_choices_for_category("platforms")
    assert "Shopify" in techs
    assert "Stripe" not in techs

    summary = get_dork_summary()
    assert summary["total_dorks"] > 5
    assert "platforms" in summary["categories"]
    assert summary["categories"]["platforms"]["count"] > 0
    assert "Stripe" in summary["techs"]

    assert len(list_all_techs()) >= 5
    mapping = get_tech_to_category()
    assert mapping["Shopify"] == "platforms"
    assert mapping["Stripe"] == "payment_gateways"


def test_settings_integration():
    """New Pydantic Settings flow is used by get_ollama_config()."""
    s = get_settings()
    cfg = get_ollama_config()
    assert cfg["url"] == s.ollama_url
    assert cfg["model"] == s.ollama_model
    assert isinstance(cfg, dict)
    # OLLAMA_CONFIG import removed; we rely on the getter
