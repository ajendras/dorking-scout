import asyncio
import json
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from pydantic_core import ValidationError

from src.dorkscout.dorks import (
    build_query,
    generate_dorks_for_tech,
    get_category_choices,
    get_dork_summary,
    get_dorks,
    get_tech_choices_for_category,
    get_tech_to_category,
    load_dorks,
)
from src.dorkscout.models import DorkPattern


def test_load_dorks():
    db = load_dorks()
    assert isinstance(db, dict)
    assert "categories" in db
    assert len(db["categories"]) > 0


def test_get_dorks_by_tech():
    dorks = get_dorks(tech="Stripe")
    assert len(dorks) > 0
    assert all(d.tech == "Stripe" for d in dorks)


def test_get_dorks_by_category():
    dorks = get_dorks(category="payment_gateways")
    assert len(dorks) > 0


def test_build_query():
    dork = DorkPattern(
        tech="Shopify",
        pattern='"powered by shopify"',
        category="platforms",
        engine="google",
    )
    query = build_query(dork, "coffee")
    assert '"powered by shopify"' in query
    assert '"coffee"' in query or "coffee" in query


def test_build_query_advanced_operators():
    dork = DorkPattern(
        tech="Reports",
        pattern='filetype:pdf intitle:"annual report"',
        category="documents",
        engine="google",
    )
    query = build_query(dork, "2024")
    assert "filetype:pdf" in query
    assert 'intitle:"annual report"' in query
    assert '"2024"' in query or "2024" in query


@pytest.mark.asyncio
async def test_generate_dorks_for_tech_mocked(mocker):
    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.text = json.dumps(
        {
            "dorks": [
                {"pattern": '"inurl:newcms admin"', "engine": "google"},
                {"pattern": '"powered by newcms"', "engine": "google"},
            ]
        }
    )
    mock_response.raise_for_status.return_value = None

    mock_post = AsyncMock(return_value=mock_response)
    mocker.patch("httpx.AsyncClient.post", new_callable=lambda: mock_post)

    patterns = await generate_dorks_for_tech(
        tech_name="NewCMS", category="platforms", num_dorks=2
    )
    assert len(patterns) >= 1
    assert isinstance(patterns[0], DorkPattern)


def test_get_category_choices():
    choices = get_category_choices()
    assert len(choices) > 0
    assert any("payment" in c.lower() for c in choices)


def test_get_tech_choices_for_category():
    choices = get_tech_choices_for_category("payment_gateways")
    assert len(choices) > 0


def test_get_dork_summary():
    summary = get_dork_summary()
    assert isinstance(summary, dict)
    assert len(summary) > 0


def test_dorkpattern_validation():
    with pytest.raises(ValidationError):
        DorkPattern.model_validate({"pattern": "test", "engine": "google"})
