"""Tests for dork loading, validation, query building and LLM generation.

Covers category/tech filtering, build_query() (quoting + operator preservation),
database validation, and the generate_dorks_for_tech() helper (mocked Ollama
and fallback paths). Consistent with test style from test_search.py and
the validation rules in config.py.
"""

import json
from unittest.mock import patch, AsyncMock

import pytest

from dorkscout.config import get_dork_db, validate_dork_database
from dorkscout.dorks import (
    get_dorks,
    build_query,
    list_all_techs,
    generate_dorks_for_tech,
    load_dorks,
)
from dorkscout.models import DorkPattern


def test_load_dorks_valid():
    db = load_dorks()
    assert isinstance(db, dict)
    assert "categories" in db
    assert "documents" in db["categories"]
    assert "tech_to_category" in db


def test_get_dorks_tech():
    dorks = get_dorks(tech="Stripe")
    assert len(dorks) > 0
    for d in dorks:
        assert isinstance(d, DorkPattern)
        assert d.engine in ("google", "bing", "duckduckgo", "baidu", "yandex")


def test_get_dorks_category():
    dorks = get_dorks(category="documents")
    assert len(dorks) >= 2
    for d in dorks:
        assert isinstance(d, DorkPattern)


def test_list_all_techs():
    techs = list_all_techs()
    assert isinstance(techs, list)
    assert len(techs) > 10
    assert "Books" in techs
    assert "Financial Reports" in techs
    assert "Stripe" in techs


def test_build_query_quotes_term():
    pattern = DorkPattern(signature="inurl:shop", engine="google")
    q = build_query(pattern, "vintage leather jackets")
    assert '"vintage leather jackets"' in q


def test_build_query_preserves_operators():
    pattern = DorkPattern(
        signature='filetype:pdf intitle:"annual report"',
        engine="google",
    )
    q = build_query(pattern, "company name")
    assert "filetype:pdf" in q
    assert 'intitle:"annual report"' in q
    assert '"company name"' in q


def test_validate_dork_database_ok():
    validate_dork_database(get_dork_db())


def test_validate_dork_database_bad_category():
    bad = {
        "categories": {
            "bad": {
                "id": "bad",
                "name": "Bad",
                "icon": "B",
                "color": "#000",
                "description": "d",
            }
        },
        "dorks": {"Test": [{"signature": "test", "engine": "google"}]},
        "tech_to_category": {"Test": "nonexistent"},
    }
    with pytest.raises(ValueError, match="unknown category"):
        validate_dork_database(bad)


@pytest.mark.asyncio
async def test_generate_dorks_for_tech_with_llm():
    mock_json = json.dumps(
        [{"signature": '"powered by newtech"', "engine": "google"}]
    )
    with patch("dorkscout.dorks.httpx.AsyncClient") as mock_client_cls:
        mock_client = mock_client_cls.return_value.__aenter__.return_value
        mock_response = AsyncMock()
        mock_response.json.return_value = {"response": mock_json}
        mock_client.post.return_value = mock_response

        patterns = await generate_dorks_for_tech("NewTech", num_dorks=1)
        assert len(patterns) == 1
        assert "newtech" in patterns[0].signature.lower()


@pytest.mark.asyncio
async def test_generate_dorks_fallback_on_error():
    with patch(
        "dorkscout.dorks.httpx.AsyncClient",
        side_effect=Exception("no ollama"),
    ):
        patterns = await generate_dorks_for_tech(
            "FallbackTech", category="niches", num_dorks=3
        )
        assert len(patterns) == 3
        assert all(isinstance(p, DorkPattern) for p in patterns)
        assert any("FallbackTech" in p.signature for p in patterns)
