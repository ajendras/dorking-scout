"""Test suite for dork loading, query building, validation and LLM generation."""

import json
import pytest
from unittest.mock import patch, AsyncMock
from pydantic import ValidationError

from dorkscout.dorks import (
    load_dorks,
    get_dorks,
    build_query,
    generate_dorks_for_tech,
    validate_dork_database,
    deep_merge,
    list_all_techs,
)
from dorkscout.models import DorkPattern, Category
from dorkscout.config import DEFAULT_DORK_DB


def test_load_dorks_returns_merged_db():
    db = load_dorks()
    assert "categories" in db
    assert "dorks" in db
    assert "payment_gateways" in db.get("categories", {})


def test_get_dorks_by_tech():
    dorks = get_dorks(tech="Stripe")
    assert len(dorks) >= 1
    assert all(isinstance(d, DorkPattern) for d in dorks)


def test_get_dorks_by_category():
    dorks = get_dorks(category="niches")
    assert len(dorks) >= 1


def test_list_all_techs():
    techs = list_all_techs()
    assert "Shopify" in techs
    assert "Stripe" in techs


def test_build_query():
    dork = DorkPattern(
        pattern='"powered by shopify" OR ".myshopify.com"',
        engine="google",
        category="platforms",
    )
    query = build_query(dork, "coffee")
    assert '"coffee"' in query
    assert "powered by shopify" in query


def test_build_query_avoids_duplicate_term():
    """build_query avoids appending the term again when the dork pattern already contains it."""
    dork = DorkPattern(
        pattern='"powered by shopify" OR ".myshopify.com"',
        engine="google",
        category="platforms",
    )
    query = build_query(dork, "shopify")
    assert query == dork.pattern
    # pattern itself contains the substring twice (shopify + myshopify)
    assert query.count("shopify") == 2


def test_build_query_preserves_advanced_operators():
    dork = DorkPattern(
        pattern='intitle:"bookshop" filetype:pdf -site:amazon.com',
        engine="google",
        category="documents",
    )
    query = build_query(dork, "financial report")
    assert 'intitle:"bookshop" filetype:pdf -site:amazon.com' in query
    assert '"financial report"' in query
    assert not query.count("financial") > 1


@pytest.mark.asyncio
async def test_generate_dorks_for_tech():
    mock_response = AsyncMock()
    mock_response.status_code = 200
    mock_response.json = AsyncMock(
        return_value={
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
    )
    with patch("httpx.AsyncClient") as mock_client_cls:
        instance = AsyncMock()
        instance.__aenter__.return_value.post.return_value = mock_response
        mock_client_cls.return_value = instance
        patterns = await generate_dorks_for_tech("NewTech", "platforms", 1)
        assert len(patterns) == 1
        assert patterns[0].pattern.startswith('"inurl:admin"')


def test_validate_dork_database_valid():
    validate_dork_database(DEFAULT_DORK_DB)


def test_validate_dork_database_invalid_raises():
    with pytest.raises((ValidationError, ValueError)):
        validate_dork_database({"categories": {}, "dorks": {}})


def test_deep_merge():
    base = {"a": {"x": 1}, "b": 2}
    override = {"a": {"y": 3}, "c": 4}
    merged = deep_merge(base, override)
    assert merged["a"]["x"] == 1
    assert merged["a"]["y"] == 3
    assert merged["b"] == 2
    assert merged["c"] == 4
