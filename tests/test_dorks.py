"""Tests for dork loading, query building, validation and LLM helper."""

import pytest
from unittest.mock import patch, MagicMock, AsyncMock

from src.dorkscout.dorks import (
    load_dorks,
    get_dorks,
    build_query,
    generate_dorks_for_tech,
    list_all_techs,
    validate_dork_database,
)
from src.dorkscout.models import DorkPattern, Category


def test_load_dorks():
    db = load_dorks()
    assert "categories" in db
    assert "tech_to_category" in db
    assert len(db["categories"]) > 0


def test_get_dorks_for_tech():
    patterns = get_dorks(tech="Shopify")
    assert len(patterns) > 0
    assert all(isinstance(p, DorkPattern) for p in patterns)


def test_get_dorks_for_category():
    patterns = get_dorks(category="niches")
    assert len(patterns) > 0


def test_build_query_with_term():
    pattern = DorkPattern(
        engine="google",
        pattern='"powered by shopify"',
        category="platforms",
    )
    query = build_query(pattern, "coffee shop")
    assert '"coffee shop"' in query
    assert "powered by shopify" in query


def test_build_query_advanced_operators():
    pattern = DorkPattern(
        engine="google",
        pattern="filetype:pdf intitle:report",
        category="documents",
    )
    query = build_query(pattern, "financial")
    assert "filetype:pdf" in query
    assert "intitle:report" in query
    assert '"financial"' in query


def test_list_all_techs():
    techs = list_all_techs()
    assert isinstance(techs, list)
    assert len(techs) > 10
    assert "Shopify" in techs


def test_validate_dork_database():
    db = load_dorks()
    validate_dork_database(db)


@pytest.mark.asyncio
async def test_generate_dorks_for_tech_with_llm():
    """Test LLM dork generation. Uses MagicMock for response.raise_for_status()
    (instead of AsyncMock) to prevent the RuntimeWarning about an un-awaited
    coroutine at dorks.py:128. This was the source of the warning in CI.
    """
    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.json.return_value = {
        "response": (
            '[{"pattern": "inurl:admin testcms", "engine": "google"}, '
            '{"pattern": "\\"powered by testcms\\"", "engine": "bing"}]'
        )
    }
    mock_response.raise_for_status = MagicMock()  # synchronous mock

    with patch("httpx.AsyncClient") as mock_client_cls:
        mock_client = AsyncMock()
        mock_client.post.return_value = mock_response
        mock_client_cls.return_value = mock_client
        mock_client.__aenter__.return_value = mock_client
        mock_client.__aexit__.return_value = None

        with patch("src.dorkscout.dorks.OLLAMA_CONFIG") as mock_ollama_cfg:
            mock_ollama_cfg.__getitem__.return_value = "http://localhost:11434/api/generate"
            patterns = await generate_dorks_for_tech(
                tech_name="TestCMS",
                category="platforms",
                num_dorks=2,
            )
            assert len(patterns) == 2
            assert all(isinstance(p, DorkPattern) for p in patterns)
            assert any("testcms" in p.pattern.lower() for p in patterns)


@pytest.mark.asyncio
async def test_generate_dorks_for_tech_fallback():
    """Test fallback when LLM is unavailable."""
    with patch("src.dorkscout.dorks._call_ollama", side_effect=Exception("Ollama unavailable")):
        patterns = await generate_dorks_for_tech(
            tech_name="UnknownTech",
            category="platforms",
            num_dorks=2,
        )
        assert len(patterns) >= 1
        assert isinstance(patterns[0], DorkPattern)


def test_category_model():
    cat = Category(id="test", name="Test", icon="🔧", description="Test category")
    assert cat.id == "test"
    assert cat.name == "Test"
