"""Tests for dork loading, query building, validation and LLM generation."""

import json
import pytest
from unittest.mock import AsyncMock, MagicMock, patch

from dorkscout.dorks import (
    build_query,
    generate_dorks_for_tech,
    get_dorks,
    list_all_techs,
    load_dorks,
    validate_dork_database,
)
from dorkscout.models import DorkPattern
from dorkscout.config import get_search_engines


def test_load_dorks():
    db = load_dorks()
    assert isinstance(db, dict)
    assert "categories" in db
    assert "tech_to_category" in db
    assert "dorks" in db


def test_get_dorks_tech():
    patterns = get_dorks(tech="Stripe")
    assert len(patterns) >= 1
    assert all(isinstance(p, DorkPattern) for p in patterns)
    assert patterns[0].engine in get_search_engines()


def test_get_dorks_category():
    patterns = get_dorks(category="niches")
    assert len(patterns) >= 1


def test_get_dorks_invalid():
    with pytest.raises(ValueError):
        get_dorks(tech="NonExistentTech123")


def test_build_query():
    dork = DorkPattern(
        pattern='"powered by shopify"',
        engine="google",
        category="platforms",
    )
    query = build_query(dork, "coffee shop")
    assert '"powered by shopify"' in query
    assert '"coffee shop"' in query


def test_build_query_advanced_operators():
    dork = DorkPattern(
        pattern='intitle:"admin" filetype:pdf',
        engine="google",
        category="documents",
    )
    query = build_query(dork, "financial report")
    assert 'intitle:"admin" filetype:pdf' in query
    assert '"financial report"' in query


@pytest.mark.asyncio
async def test_generate_dorks_for_tech():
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
        instance = AsyncMock()
        instance.__aenter__.return_value.post.return_value = mock_response
        mock_client_cls.return_value = instance
        patterns = await generate_dorks_for_tech("NewTech", "platforms", 1)
        assert len(patterns) == 1
        assert patterns[0].pattern.startswith('"inurl:admin"')
        assert patterns[0].category == "platforms"


@pytest.mark.asyncio
async def test_generate_dorks_for_tech_fallback():
    with patch("httpx.AsyncClient") as mock_client_cls:
        mock_client_cls.side_effect = Exception("Ollama unavailable")
        patterns = await generate_dorks_for_tech("NewTech", num_dorks=1)
        assert len(patterns) == 1
        assert "newtech" in patterns[0].pattern.lower()


def test_list_all_techs():
    techs = list_all_techs()
    assert isinstance(techs, list)
    assert "Shopify" in techs
    assert "Stripe" in techs


def test_validate_dork_database():
    db = load_dorks()
    validate_dork_database(db)  # should not raise
