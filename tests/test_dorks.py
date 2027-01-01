"""Tests for dork loading, validation, query building and LLM helper."""

import json
from unittest.mock import AsyncMock, patch

import pytest

from src.dorkscout.config import DEFAULT_DORK_DB, TECH_TO_CATEGORY
from src.dorkscout.dorks import (
    build_query,
    generate_dorks_for_tech,
    get_category_choices,
    get_dork_summary,
    get_dorks,
    get_tech_choices_for_category,
    load_dorks,
    validate_dork_database,
)
from src.dorkscout.models import DorkPattern


def test_load_dorks_returns_default_db():
    dorks = load_dorks()
    assert isinstance(dorks, dict)
    assert "payment_gateways" in dorks
    assert "platforms" in dorks
    assert "niches" in dorks


def test_validate_dork_database():
    validate_dork_database(DEFAULT_DORK_DB)
    # should not raise


def test_get_dorks_by_tech():
    dorks = get_dorks(tech="Stripe")
    assert len(dorks) > 0
    assert all(isinstance(d, DorkPattern) for d in dorks)
    assert any("stripe" in d.pattern.lower() for d in dorks)


def test_get_dorks_by_category():
    dorks = get_dorks(category="payment_gateways")
    assert len(dorks) > 0


def test_get_category_choices():
    choices = get_category_choices()
    assert isinstance(choices, list)
    assert "payment_gateways" in choices
    assert "platforms" in choices
    assert "niches" in choices


def test_get_tech_choices_for_category():
    choices = get_tech_choices_for_category("platforms")
    assert isinstance(choices, list)
    assert "Shopify" in choices or "WooCommerce" in choices


def test_get_dork_summary():
    summary = get_dork_summary()
    assert isinstance(summary, dict)
    assert "payment_gateways" in summary
    assert isinstance(summary["payment_gateways"], dict)


@pytest.mark.parametrize(
    "pattern,term,expected",
    [
        ('"powered by shopify"', "coffee", '"powered by shopify" "coffee"'),
        ('inurl:shopify', "gift cards", 'inurl:shopify "gift cards"'),
        ('filetype:pdf intitle:report', "financial", 'filetype:pdf intitle:report "financial"'),
    ],
)
def test_build_query(pattern, term, expected):
    result = build_query(DorkPattern(pattern=pattern, engine="google"), term)
    assert expected in result


@pytest.mark.asyncio
async def test_generate_dorks_for_tech():
    mock_response = {
        "response": json.dumps(
            [
                {"pattern": '"powered by newcms"', "engine": "google"},
                {"pattern": 'inurl:/newcms/admin', "engine": "google"},
            ]
        )
    }
    with patch("src.dorkscout.dorks.httpx.AsyncClient") as mock_client:
        mock_post = mock_client.return_value.__aenter__.return_value.post.return_value
        mock_post.json = AsyncMock(return_value=mock_response)

        patterns = await generate_dorks_for_tech(
            tech_name="NewCMS", category="platforms", num_dorks=2
        )
        assert len(patterns) >= 1
        assert isinstance(patterns[0], DorkPattern)


def test_tech_to_category_mapping():
    mapping = TECH_TO_CATEGORY
    assert isinstance(mapping, dict)
    assert "Stripe" in mapping
    assert mapping["Stripe"] == "payment_gateways"
