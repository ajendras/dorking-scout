"""Tests for dork loading, validation, query building and helpers."""

import json
from unittest.mock import MagicMock, patch

import httpx
import pytest
from pydantic import ValidationError

from src.dorkscout.dorks import (
    build_query,
    generate_dorks_for_tech,
    get_category_choices,
    get_dorks,
    get_dork_summary,
    get_tech_choices_for_category,
    list_all_techs,
    load_dorks,
    validate_dork_database,
)
from src.dorkscout.models import DorkPattern


def test_validate_dork_database():
    """Validation should succeed for the built-in database (including dict patterns)."""
    db = load_dorks()
    validate_dork_database(db)  # no exception


def test_get_dorks_by_tech():
    """Fetching by tech injects the tech name into every DorkPattern."""
    patterns = get_dorks(tech="Stripe")
    assert len(patterns) > 0
    assert all(isinstance(p, DorkPattern) for p in patterns)
    assert all(p.tech == "Stripe" for p in patterns)
    assert all(p.category == "payment_gateways" for p in patterns)


def test_get_dorks_by_category():
    patterns = get_dorks(category="payment_gateways")
    assert len(patterns) > 0
    assert all(p.category == "payment_gateways" for p in patterns)


def test_get_dorks_for_documents():
    """Documents category uses advanced operators; dict patterns are supported."""
    patterns = get_dorks(category="documents")
    assert len(patterns) > 0
    assert any(
        any(op in p.pattern for op in ("filetype:", "intitle:", "inurl:"))
        for p in patterns
    )


def test_build_query():
    """Basic term quoting."""
    dork = DorkPattern(
        pattern='"powered by shopify"',
        tech="Shopify",
        category="platforms",
        engine="google",
    )
    query = build_query(dork, "coffee")
    assert '"coffee"' in query
    assert "powered by shopify" in query.lower()


def test_build_query_with_advanced_operators():
    """Advanced operators are preserved and term is appended as phrase."""
    dork = DorkPattern(
        pattern="filetype:pdf intitle:invoice",
        tech="Generic",
        category="documents",
        engine="google",
    )
    query = build_query(dork, "financial report")
    assert "filetype:pdf" in query
    assert "intitle:invoice" in query
    assert '"financial report"' in query


def test_list_all_techs():
    techs = list_all_techs()
    assert isinstance(techs, list)
    assert "Stripe" in techs
    assert "Shopify" in techs


def test_get_category_choices():
    choices = get_category_choices()
    assert len(choices) > 2
    ids = {c["id"] for c in choices}
    assert "payment_gateways" in ids
    assert "platforms" in ids


def test_get_tech_choices_for_category():
    techs = get_tech_choices_for_category("payment_gateways")
    assert "Stripe" in techs
    assert isinstance(techs, list)


def test_get_dork_summary():
    summary = get_dork_summary()
    assert "categories" in summary
    assert summary["total_techs"] > 10
    assert isinstance(summary["categories"], dict)


@pytest.mark.asyncio
async def test_generate_dorks_for_tech():
    """Fallback path produces valid patterns."""
    patterns = await generate_dorks_for_tech("NewCMS", category="platforms", num_dorks=3)
    assert len(patterns) == 3
    assert all(isinstance(p, DorkPattern) for p in patterns)
    assert all(p.tech == "NewCMS" for p in patterns)
    assert all(p.category == "platforms" for p in patterns)


@pytest.mark.asyncio
@patch("httpx.AsyncClient.post")
async def test_generate_dorks_for_tech_mocked(mock_post):
    """Mocked Ollama response is parsed and turned into DorkPattern objects."""
    mock_response = MagicMock()
    mock_response.json.return_value = {
        "response": '[{"pattern": "inurl:newtech admin", "engine": "google"}]'
    }
    mock_post.return_value.__aenter__.return_value = mock_response

    patterns = await generate_dorks_for_tech("NewTech", num_dorks=1)
    assert len(patterns) == 1
    assert "newtech" in patterns[0].pattern.lower()
    assert patterns[0].tech == "NewTech"
    assert patterns[0].engine == "google"
