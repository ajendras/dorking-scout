"""Tests for dork loading, validation, query building and LLM generation."""

import json
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.dorkscout.dorks import (
    build_query,
    generate_dorks_for_tech,
    get_dorks,
    get_tech_to_category,
    load_dorks,
    validate_dork_database,
)
from src.dorkscout.models import Category, DorkPattern


def test_load_dorks():
    db = load_dorks()
    assert "categories" in db
    assert "dorks" in db
    assert "tech_to_category" in db
    assert isinstance(db["engines"], list)


def test_get_dorks_for_tech():
    patterns = get_dorks(tech="Stripe")
    assert len(patterns) >= 1
    assert patterns[0].engine in {"google", "bing"}
    assert isinstance(patterns[0], DorkPattern)


def test_get_dorks_for_category():
    patterns = get_dorks(category="platforms")
    assert len(patterns) >= 1
    assert all(p.category == "platforms" for p in patterns)


def test_get_dorks_invalid():
    """Expect ValueError for unknown category/tech (restored in get_dorks)."""
    with pytest.raises(ValueError, match="Unknown category"):
        get_dorks(category="nonexistent")
    with pytest.raises(ValueError, match="Unknown technology"):
        get_dorks(tech="NonExistentTech123")


def test_get_dorks_both_params():
    with pytest.raises(ValueError):
        get_dorks(category="platforms", tech="Stripe")


def test_build_query():
    dork = DorkPattern(
        pattern='"powered by shopify"', engine="google", category="platforms"
    )
    query = build_query(dork, "coffee shop")
    assert query == '"powered by shopify" "coffee shop"'

    dork2 = DorkPattern(
        pattern='filetype:pdf "shopify"', engine="google", category="platforms"
    )
    query2 = build_query(dork2, "invoice")
    assert "filetype:pdf" in query2
    assert "invoice" in query2


def test_list_all_techs():
    techs = get_tech_to_category()
    assert "Stripe" in techs
    assert "Shopify" in techs


def test_validate_dork_database():
    valid_db = load_dorks()
    validate_dork_database(valid_db)

    bad_db = {"categories": {}}
    with pytest.raises(ValueError):
        validate_dork_database(bad_db)


@pytest.mark.asyncio
async def test_generate_dorks_for_tech():
    """Test LLM path with a correctly awaitable mock.

    The previous mock did not make .post awaitable, causing an exception,
    fallback to the generic pattern and a failing assertion. The new
    nested AsyncMock ensures the happy path is exercised.
    """
    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.json.return_value = {
        "response": json.dumps(
            [
                {
                    "pattern": '"inurl:admin" OR "powered by newtech"',
                    "engine": "google",
                    "category": "platforms",
                }
            ]
        )
    }

    with patch("httpx.AsyncClient") as mock_client_cls:
        mock_instance = AsyncMock()
        mock_client = AsyncMock()
        mock_client.post.return_value = mock_response
        mock_instance.__aenter__.return_value = mock_client
        mock_instance.__aexit__.return_value = None
        mock_client_cls.return_value = mock_instance

        patterns = await generate_dorks_for_tech("NewTech", "platforms", 1)
        assert len(patterns) == 1
        assert patterns[0].pattern.startswith('"inurl:admin"')
        assert patterns[0].category == "platforms"
        assert patterns[0].engine == "google"


@pytest.mark.asyncio
async def test_generate_dorks_for_tech_fallback():
    """Force fallback path (e.g. Ollama unavailable)."""
    with patch("httpx.AsyncClient", side_effect=Exception("Ollama down")):
        patterns = await generate_dorks_for_tech("UnknownCMS", "platforms", 2)
        assert len(patterns) == 1
        assert "powered by unknowncms" in patterns[0].pattern.lower()
