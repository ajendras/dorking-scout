"""Tests for dork loading, query building, validation, LLM helper and catalog helpers."""

import json
from unittest.mock import patch

import pytest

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


def test_load_dorks_caches():
    d1 = load_dorks()
    d2 = load_dorks()
    assert d1 is d2
    assert "payment_gateways" in d1


def test_get_dorks_filters_by_tech():
    patterns = get_dorks(tech="Stripe")
    assert len(patterns) > 0
    assert all(p.tech == "Stripe" for p in patterns)


def test_get_dorks_by_category():
    patterns = get_dorks(category="documents")
    assert len(patterns) > 0
    assert any("filetype:" in p.pattern for p in patterns)


@pytest.mark.parametrize(
    "dork, term, expected",
    [
        ('"powered by shopify"', "coffee", '"powered by shopify" "coffee"'),
        ('inurl:shopify', "gift cards", 'inurl:shopify "gift cards"'),
        (
            "filetype:pdf intitle:report",
            "financial",
            'filetype:pdf intitle:report "financial"',
        ),
    ],
)
def test_build_query(dork: str, term: str, expected: str):
    assert build_query(dork, term) == expected


def test_build_query_with_advanced_operators():
    result = build_query('intitle:"admin panel" filetype:pdf', "confidential")
    assert '"confidential"' in result
    assert "intitle:" in result
    assert "filetype:" in result


def test_get_category_choices():
    choices = get_category_choices()
    assert "payment_gateways" in choices
    assert "platforms" in choices
    assert "niches" in choices
    assert "documents" in choices


def test_get_tech_choices_for_category():
    choices = get_tech_choices_for_category("platforms")
    assert "Shopify" in choices
    assert "WordPress" in choices


def test_get_dork_summary():
    summary = get_dork_summary()
    assert isinstance(summary, list)
    for cat in summary:
        assert "category" in cat
        assert "technologies" in cat
        assert isinstance(cat["technologies"], list)


@patch("src.dorkscout.dorks.httpx.AsyncClient")
async def test_generate_dorks_for_tech(mock_client):
    mock_client.return_value.post.return_value.json.return_value = {
        "response": json.dumps(
            [
                {"pattern": '"powered by newcms"', "engine": "google"},
                {"pattern": "inurl:newcms", "engine": "google"},
            ]
        )
    }
    patterns = await generate_dorks_for_tech("NewCMS", "platforms", 2)
    assert len(patterns) == 2
    assert all(isinstance(p, DorkPattern) for p in patterns)


def test_validate_dork_database():
    db = {
        "payment_gateways": {"Stripe": [{"pattern": '"powered by stripe"', "engine": "google"}]},
        "tech_to_category": {"Stripe": "payment_gateways"},
    }
    assert validate_dork_database(db) is True


def test_list_all_techs():
    from src.dorkscout.dorks import list_all_techs

    techs = list_all_techs()
    assert "Stripe" in techs
    assert "Shopify" in techs
