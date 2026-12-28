"""Tests for dork loading, query building, validation and LLM helper."""

import json
from unittest.mock import AsyncMock, patch

import pytest

from src.dorkscout.dorks import (
    build_query,
    generate_dorks_for_tech,
    generate_fallback_dorks,
    get_category_choices,
    get_dorks,
    get_dork_summary,
    get_tech_choices_for_category,
    load_dorks,
)
from src.dorkscout.models import DorkPattern, GenerateDorksRequest


def test_load_dorks_merges_defaults():
    db = load_dorks()
    assert "payment_gateways" in db
    assert "Stripe" in db["payment_gateways"]


def test_get_dorks_by_tech():
    patterns = get_dorks(tech="Stripe")
    assert len(patterns) > 0
    assert all(p.tech == "Stripe" for p in patterns)


def test_get_dorks_by_category():
    patterns = get_dorks(category="platforms")
    assert len(patterns) > 0


def test_build_query_quotes_term():
    pattern = DorkPattern(pattern='"powered by shopify"', engine="google")
    query = build_query(pattern, "coffee shop")
    assert '"coffee shop"' in query


def test_get_category_choices():
    choices = get_category_choices()
    assert any(c["name"] == "payment_gateways" for c in choices)


def test_get_tech_choices_for_category():
    choices = get_tech_choices_for_category("payment_gateways")
    assert "Stripe" in choices


def test_get_dork_summary():
    summary = get_dork_summary()
    assert isinstance(summary, list)
    assert len(summary) > 0


def test_generate_fallback_dorks():
    patterns = generate_fallback_dorks("AcmeCMS", "platforms", 3)
    assert len(patterns) == 3
    assert all(isinstance(p, DorkPattern) for p in patterns)
    assert all(p.tech == "AcmeCMS" for p in patterns)


@pytest.mark.asyncio
async def test_generate_dorks_for_tech_ollama_success():
    fake_response = {
        "response": json.dumps(
            [
                {"pattern": '"powered by AcmeCMS"', "engine": "google"},
                {"pattern": 'inurl:acmecms/admin', "engine": "google"},
            ]
        )
    }
    with patch("httpx.AsyncClient.post", new_callable=AsyncMock) as mock_post:
        mock_post.return_value.status_code = 200
        mock_post.return_value.json.return_value = fake_response

        patterns = await generate_dorks_for_tech(
            tech_name="AcmeCMS", category="platforms", num_dorks=2
        )
        assert len(patterns) == 2
        assert patterns[0].pattern == '"powered by AcmeCMS"'
        assert patterns[0].tech == "AcmeCMS"


@pytest.mark.asyncio
async def test_generate_dorks_for_tech_fallback_on_error():
    with patch("httpx.AsyncClient.post", side_effect=Exception("Ollama down")):
        patterns = await generate_dorks_for_tech(
            tech_name="UnknownTech", num_dorks=4
        )
        assert len(patterns) == 4
        assert all(p.generated_by == "fallback" for p in patterns)  # type: ignore[attr-defined]


def test_generate_dorks_request_validation():
    req = GenerateDorksRequest(tech="NewTech", num_dorks=3)
    assert req.tech == "NewTech"
    assert req.category == "platforms"
    assert req.num_dorks == 3
