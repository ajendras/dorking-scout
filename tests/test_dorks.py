"""Tests for dork loading, validation, helpers and the LLM generator.

The previous NameError on get_tech_to_category during module import
is now fixed; these tests exercise the new helper and ensure validation
still passes.
"""

import json
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest

from src.dorkscout.config import DEFAULT_DORK_DB, get_settings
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


def test_load_dorks():
    db = load_dorks()
    assert isinstance(db, dict)
    assert "payment_gateways" in db
    assert "Stripe" in db["payment_gateways"]
    assert len(db["payment_gateways"]["Stripe"]) >= 1


def test_get_tech_to_category():
    """Explicit test for the helper that was causing the CI failure."""
    mapping = get_tech_to_category()
    assert isinstance(mapping, dict)
    assert mapping.get("Stripe") == "payment_gateways"
    assert mapping.get("Shopify") == "platforms"
    assert mapping.get("Coffee") == "niches"
    assert mapping.get("Reports") == "documents"

    # every tech in DEFAULT_DORK_DB must be present
    for cat, tech_map in DEFAULT_DORK_DB.items():
        for tech in tech_map:
            assert tech in mapping
            assert mapping[tech] == cat


def test_get_dorks_by_tech():
    patterns = get_dorks(tech="Stripe")
    assert len(patterns) >= 1
    assert all(isinstance(p, DorkPattern) for p in patterns)
    assert any("stripe" in p.pattern.lower() for p in patterns)


def test_get_dorks_by_category():
    patterns = get_dorks(category="platforms")
    assert len(patterns) >= 2
    assert all(isinstance(p, DorkPattern) for p in patterns)


def test_get_dorks_all():
    all_patterns = get_dorks()
    assert len(all_patterns) >= 5


def test_build_query():
    patterns = get_dorks(tech="Shopify")
    p = patterns[0]
    q1 = build_query(p, "coffee")
    assert '"coffee"' in q1
    assert p.pattern in q1

    q2 = build_query(p, '"already quoted"')
    assert "already quoted" in q2
    assert not q2.count('"') > 4  # does not double-quote


def test_validate_dork_database():
    validate_dork_database(load_dorks())  # should not raise


def test_list_all_techs():
    techs = list_all_techs()
    assert isinstance(techs, list)
    assert "Stripe" in techs
    assert "Shopify" in techs
    assert len(techs) >= 4


def test_get_category_choices():
    choices = get_category_choices()
    assert len(choices) >= 3
    for c in choices:
        assert "name" in c
        assert "tech_count" in c
        assert "dork_count" in c


def test_get_tech_choices_for_category():
    techs = get_tech_choices_for_category("payment_gateways")
    assert "Stripe" in techs
    assert "PayPal" in techs

    assert get_tech_choices_for_category("nonexistent") == []


def test_get_dork_summary():
    summary = get_dork_summary()
    assert len(summary) >= 4
    assert any(item["tech"] == "Stripe" for item in summary)


@pytest.mark.asyncio
async def test_generate_dorks_for_tech_success():
    fake_json = '[{"pattern": "inurl:testcms admin", "engine": "google"}]'
    mock_response = AsyncMock()
    mock_response.json.return_value = {"response": fake_json}

    with patch("httpx.AsyncClient.post", new_callable=AsyncMock) as mock_post:
        mock_post.return_value = mock_response
        patterns = await generate_dorks_for_tech(
            tech_name="TestCMS", category="platforms", num_dorks=1
        )
        assert len(patterns) == 1
        assert patterns[0].pattern == "inurl:testcms admin"
        assert patterns[0].engine == "google"


@pytest.mark.asyncio
async def test_generate_dorks_for_tech_fallback():
    # force exception path -> fallback pattern
    with patch("httpx.AsyncClient.post", side_effect=Exception("ollama down")):
        patterns = await generate_dorks_for_tech("UnknownTech", num_dorks=2)
        assert len(patterns) == 1
        assert "powered by unknowntech" in patterns[0].pattern.lower()
