"""Tests for dork loading, validation, query building and LLM helper."""

import json
from unittest.mock import patch

import pytest

from src.dorkscout.config import DEFAULT_DORK_DB, TECH_TO_CATEGORY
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


def test_load_dorks():
    db = load_dorks()
    assert "payment_gateways" in db
    assert "platforms" in db
    assert "Stripe" in db["payment_gateways"]


def test_load_dorks_includes_test_platforms():
    db = load_dorks()
    assert "AcmePlatform" in db["platforms"]
    patterns = db["platforms"]["AcmePlatform"]
    assert any(
        "acmeplatform" in p["pattern"].lower() for p in patterns
    )
    load_dorks.cache_clear()  # restore original cache for other tests


def test_get_dorks_for_tech():
    dorks = get_dorks(tech="Stripe")
    assert len(dorks) > 0
    assert all(d.tech == "Stripe" for d in dorks)


def test_get_dorks_for_category():
    dorks = get_dorks(category="documents")
    assert len(dorks) > 0


def test_build_query():
    pattern = 'inurl:shop "powered by"'
    query = build_query(pattern, "coffee shop")
    assert '"coffee shop"' in query
    assert "inurl:shop" in query
    assert "powered by" in query


def test_build_query_with_advanced_operators():
    pattern = 'filetype:pdf intitle:"report"'
    query = build_query(pattern, "financial")
    assert "filetype:pdf" in query
    assert '"financial"' in query


def test_get_dork_summary():
    summary = get_dork_summary()
    assert isinstance(summary, dict)
    assert "payment_gateways" in summary
    assert summary["payment_gateways"]["Stripe"] > 0


def test_get_category_choices():
    choices = get_category_choices()
    assert "payment_gateways" in choices
    assert "platforms" in choices


def test_get_tech_choices_for_category():
    choices = get_tech_choices_for_category("payment_gateways")
    assert "Stripe" in choices


def test_validate_dork_database():
    validate_dork_database(DEFAULT_DORK_DB, TECH_TO_CATEGORY)


@pytest.mark.asyncio
async def test_generate_dorks_for_tech():
    mock_response = {
        "response": json.dumps(
            {
                "patterns": [
                    {"pattern": '"powered by testtech"', "engine": "google"}
                ]
            }
        )
    }
    with patch("src.dorkscout.dorks.httpx.AsyncClient") as mock_client:
        mock_client.return_value.__aenter__.return_value.post.return_value.json.return_value = (
            mock_response
        )
        patterns = await generate_dorks_for_tech(
            tech_name="TestTech", category="platforms", num_dorks=1
        )
        assert len(patterns) == 1
        assert patterns[0].tech == "TestTech"
