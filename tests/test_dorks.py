"""Tests for dork loading, query building, validation and LLM generation.

Covers memoization, category/tech filtering, build_query parametrization,
Pydantic validation, get_dork_summary and the generate_dorks_for_tech helper.
"""

import json
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from pydantic import ValidationError

from src.dorkscout.config import DEFAULT_DORK_DB
from src.dorkscout.dorks import (
    build_query,
    generate_dorks_for_tech,
    get_category_choices,
    get_dorks,
    get_dork_summary,
    get_tech_choices_for_category,
    get_tech_to_category,
    load_dorks,
    validate_dork_database,
)
from src.dorkscout.models import DorkPattern


def test_load_dorks_is_memoized():
    """load_dorks should return the same object on repeated calls (lru_cache)."""
    d1 = load_dorks()
    d2 = load_dorks()
    assert d1 is d2
    assert "payment_gateways" in d1


def test_get_dorks_by_tech():
    """get_dorks(tech=...) returns only patterns for that technology."""
    dorks = get_dorks(tech="Stripe")
    assert len(dorks) >= 1
    assert all(d.tech == "Stripe" for d in dorks)
    assert all(isinstance(d, DorkPattern) for d in dorks)


def test_get_dorks_by_category():
    """get_dorks(category=...) returns patterns from that category."""
    dorks = get_dorks(category="payment_gateways")
    assert len(dorks) >= 2
    assert all(d.category == "payment_gateways" for d in dorks)


def test_get_dorks_tech_and_category():
    """Combining tech and category filters works and returns consistent results."""
    dorks = get_dorks(tech="PayPal", category="payment_gateways")
    assert len(dorks) >= 1
    assert all(d.tech == "PayPal" and d.category == "payment_gateways" for d in dorks)


def test_get_category_choices():
    """get_category_choices returns a list of valid category names."""
    choices = get_category_choices()
    assert isinstance(choices, list)
    assert "payment_gateways" in choices
    assert "platforms" in choices
    assert "niches" in choices


def test_get_tech_choices_for_category():
    """get_tech_choices_for_category returns technologies for a known category."""
    choices = get_tech_choices_for_category("payment_gateways")
    assert isinstance(choices, list)
    assert "Stripe" in choices or "PayPal" in choices


def test_get_tech_to_category():
    """get_tech_to_category returns a mapping from tech to its category."""
    mapping = get_tech_to_category()
    assert isinstance(mapping, dict)
    assert mapping.get("Stripe") == "payment_gateways"


def test_get_dork_summary():
    """get_dork_summary returns a structured overview of categories and tech counts."""
    summary = get_dork_summary()
    assert "payment_gateways" in summary
    assert isinstance(summary["payment_gateways"], list)
    for item in summary["payment_gateways"]:
        assert "name" in item
        assert "dork_count" in item
        assert item["dork_count"] > 0


@pytest.mark.parametrize(
    "pattern,term,expected",
    [
        ('"powered by stripe"', "coffee", '"powered by stripe" "coffee"'),
        ('"powered by stripe"', "coffee shop", '"powered by stripe" "coffee shop"'),
        ('inurl:stripe.com', "donate", 'inurl:stripe.com "donate"'),
        ('filetype:pdf "stripe"', "invoice", 'filetype:pdf "stripe" "invoice"'),
        ('"stripe checkout"', "coffee", '"stripe checkout" "coffee"'),
        (
            '"powered by shopify" OR ".myshopify.com"',
            "books",
            '"powered by shopify" OR ".myshopify.com" "books"',
        ),
        ('intitle:"shopify"', "vintage", 'intitle:"shopify" "vintage"'),
        # already-quoted term is left as-is
        ('"powered by stripe"', '"already quoted"', '"powered by stripe" "already quoted"'),
        # term already present in pattern is not duplicated
        ('"coffee shop" stripe', "coffee shop", '"coffee shop" stripe'),
    ],
)
def test_build_query(pattern: str, term: str, expected: str):
    """Parametrized test for build_query covering quoting, operators, multi-word terms
    and deduplication of existing phrases.
    """
    dork = DorkPattern(
        pattern=pattern,
        engine="google",
        tech="TestTech",
        category="payment_gateways",
    )
    result = build_query(dork, term)
    assert result == expected


@pytest.mark.parametrize(
    "bad_db,expected_error",
    [
        ({"invalid": "structure"}, ValidationError),
        ({"payment_gateways": {"MissingTech": {}}}, ValidationError),
    ],
)
def test_validate_dork_database_invalid(bad_db, expected_error):
    """validate_dork_database raises ValidationError on malformed data."""
    with pytest.raises(expected_error):
        validate_dork_database(bad_db)


def test_validate_dork_database_valid():
    """Default database passes validation."""
    validate_dork_database(DEFAULT_DORK_DB)


@patch("src.dorkscout.dorks.httpx.AsyncClient")
@pytest.mark.asyncio
async def test_generate_dorks_for_tech_ollama(mock_client):
    """generate_dorks_for_tech parses Ollama JSON response into DorkPattern list."""
    mock_response = MagicMock()
    mock_response.json.return_value = {
        "response": '[{"pattern": "inurl:newtech admin", "engine": "google"}]'
    }
    mock_client.return_value.__aenter__.return_value.post.return_value = mock_response

    patterns = await generate_dorks_for_tech(
        tech_name="NewTech", category="platforms", num_dorks=1
    )
    assert len(patterns) == 1
    assert patterns[0].pattern == "inurl:newtech admin"
    assert patterns[0].tech == "NewTech"
    assert patterns[0].category == "platforms"


@patch("src.dorkscout.dorks.httpx.AsyncClient")
@pytest.mark.asyncio
async def test_generate_dorks_for_tech_fallback(mock_client):
    """When Ollama fails, a generic fallback pattern is returned."""
    mock_client.return_value.__aenter__.return_value.post.side_effect = Exception("Ollama unavailable")

    patterns = await generate_dorks_for_tech(
        tech_name="UnknownCMS", category="platforms", num_dorks=2
    )
    assert len(patterns) >= 1
    assert any("fallback" in p.pattern.lower() for p in patterns)
