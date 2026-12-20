"""Tests for dork loading, query building, validation and the LLM helper."""

import json
from unittest.mock import AsyncMock, patch

import pytest
from pydantic import ValidationError

from src.dorkscout.config import (
    DEFAULT_DORK_DB,
    OLLAMA_CONFIG,
    load_dorks,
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
)
from src.dorkscout.models import DorkPattern


def test_load_dorks_returns_defaults():
    db = load_dorks()
    assert "categories" in db
    assert "payment_gateways" in db["categories"]
    assert "documents" in db["categories"]
    assert isinstance(db["dorks"], dict)
    assert validate_dork_database(db)


def test_get_dorks_by_tech():
    patterns = get_dorks(tech="Stripe")
    assert len(patterns) > 0
    assert all(isinstance(p, DorkPattern) for p in patterns)
    assert any("stripe" in p.pattern.lower() for p in patterns)


def test_get_dorks_by_category():
    patterns = get_dorks(category="documents")
    assert len(patterns) >= 0  # may be empty in minimal DB but must not crash
    patterns = get_dorks(category="platforms")
    assert len(patterns) > 0


def test_list_all_techs():
    techs = list_all_techs()
    assert isinstance(techs, list)
    assert "Stripe" in techs
    assert "Shopify" in techs


def test_get_tech_to_category():
    mapping = get_tech_to_category()
    assert mapping["Stripe"] == "payment_gateways"
    assert mapping["Shopify"] == "platforms"


def test_get_category_choices():
    choices = get_category_choices()
    assert len(choices) == 4
    ids = {c["id"] for c in choices}
    assert ids == {"payment_gateways", "platforms", "niches", "documents"}


def test_get_tech_choices_for_category():
    techs = get_tech_choices_for_category("payment_gateways")
    assert "Stripe" in techs
    assert "PayPal" in techs


def test_get_dork_summary():
    summary = get_dork_summary()
    assert len(summary) == 4
    for entry in summary:
        assert "category" in entry
        assert "tech_count" in entry
        assert "dork_count" in entry


def test_build_query_simple_term():
    pattern = DorkPattern(
        pattern='"powered by shopify"',
        engine="google",
        category="platforms",
    )
    query = build_query(pattern, "coffee")
    assert query == '"powered by shopify" "coffee"'


def test_build_query_advanced_operators():
    pattern = DorkPattern(
        pattern="filetype:pdf intitle:invoice",
        engine="google",
        category="documents",
    )
    query = build_query(pattern, "financial report")
    # term is quoted because it contains a space
    assert query == 'filetype:pdf intitle:invoice "financial report"'


def test_build_query_already_quoted_term():
    pattern = DorkPattern(pattern="inurl:admin", engine="google", category="platforms")
    query = build_query(pattern, '"dashboard"')
    assert query == 'inurl:admin "dashboard"'


@pytest.mark.asyncio
async def test_generate_dorks_for_tech_success():
    mock_response = {
        "response": json.dumps(
            [
                {
                    "pattern": '"newcms" "admin"',
                    "engine": "google",
                    "category": "platforms",
                }
            ]
        )
    }
    with patch("httpx.AsyncClient.post", new_callable=AsyncMock) as mock_post:
        mock_post.return_value.status_code = 200
        mock_post.return_value.json.return_value = mock_response

        patterns = await generate_dorks_for_tech(
            tech_name="NewCMS", category="platforms", num_dorks=1
        )
        assert len(patterns) == 1
        assert patterns[0].pattern == '"newcms" "admin"'
        assert patterns[0].engine == "google"


@pytest.mark.asyncio
async def test_generate_dorks_for_tech_fallback():
    # simulate Ollama unavailable by using a bad URL
    with patch.dict(OLLAMA_CONFIG, {"base_url": ""}):
        patterns = await generate_dorks_for_tech(
            tech_name="UnknownTech", num_dorks=2
        )
        assert len(patterns) == 2
        assert all(isinstance(p, DorkPattern) for p in patterns)
        assert any("unknowntech" in p.pattern.lower() for p in patterns)


def test_validate_dork_database():
    assert validate_dork_database(DEFAULT_DORK_DB)
    bad_db = {"categories": {}}
    assert not validate_dork_database(bad_db)


def test_dorkpattern_validation():
    with pytest.raises(ValidationError):
        DorkPattern(pattern="", engine="invalid", category="foo")
