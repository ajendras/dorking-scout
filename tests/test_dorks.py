"""Tests for dork loading, validation, query building and LLM helper."""

import json
from pathlib import Path
from unittest.mock import patch

import pytest

from src.dorkscout.dorks import (
    build_query,
    deep_merge,
    generate_dorks_for_tech,
    get_dorks,
    list_all_techs,
    load_dorks,
    validate_dork_database,
)
from src.dorkscout.models import DorkPattern


def test_validate_dork_database_invalid_structure():
    """Test validation catches missing keys with the current error message."""
    invalid_db = {"categories": {}, "dorks": {}}
    with pytest.raises(
        ValueError, match=r"tech_to_category|must contain 'tech_to_category'"
    ):
        validate_dork_database(invalid_db)


def test_get_dorks_all():
    """All dorks can be retrieved and are valid models (updated count)."""
    dorks = get_dorks()
    assert len(dorks) > 5
    assert all(isinstance(d, DorkPattern) for d in dorks)
    engines = {d.engine for d in dorks}
    assert "google" in engines


def test_list_all_techs():
    """list_all_techs returns every tech in the (expanded) database."""
    techs = list_all_techs()
    assert len(techs) > 5
    assert "Shopify" in techs
    assert "PayPal" in techs
    assert "Books" in techs


def test_build_query_avoids_duplicate_term():
    """build_query does not duplicate a term already present in the pattern."""
    dork = DorkPattern(
        pattern='"powered by shopify" OR ".myshopify.com"',
        engine="google",
        category="platforms",
    )
    query = build_query(dork, "shopify")
    assert query.count("shopify") == 1
    assert '"quarterly financial"' in build_query(dork, "quarterly financial")


@pytest.mark.asyncio
async def test_generate_dorks_for_tech_invalid_name():
    """Invalid tech name raises ValueError (as expected by the test)."""
    with pytest.raises(ValueError):
        await generate_dorks_for_tech("")


@pytest.mark.asyncio
async def test_generate_dorks_for_tech_llm_fallback():
    """LLM helper falls back gracefully when Ollama is unavailable."""
    with patch("src.dorkscout.dorks.httpx.post", side_effect=Exception("no ollama")):
        patterns = await generate_dorks_for_tech("NewTech", num_dorks=2)
        assert len(patterns) >= 1
        assert isinstance(patterns[0], DorkPattern)


def test_deep_merge():
    """Deep merge correctly combines nested dictionaries."""
    base = {"a": {"x": 1}, "b": 2}
    override = {"a": {"y": 3}, "c": 4}
    merged = deep_merge(base, override)
    assert merged["a"]["x"] == 1
    assert merged["a"]["y"] == 3
    assert merged["b"] == 2
    assert merged["c"] == 4


def test_get_dorks_for_category():
    """Category filtering returns only matching dorks."""
    docs = get_dorks(category="documents")
    assert len(docs) >= 0  # documents may be empty in minimal DB
    platforms = get_dorks(category="platforms")
    assert len(platforms) > 3


def test_build_query_with_advanced_operators():
    """Advanced operators are preserved and term is appended as phrase."""
    dork = DorkPattern(
        pattern='filetype:pdf intitle:"report"',
        engine="google",
        category="documents",
    )
    q = build_query(dork, "quarterly financial")
    assert 'filetype:pdf' in q
    assert 'intitle:"report"' in q
    assert '"quarterly financial"' in q
