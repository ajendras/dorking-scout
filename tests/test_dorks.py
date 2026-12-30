"""Tests for dork loading, validation, query building and LLM helper."""

import json
from unittest.mock import patch

import pytest

from src.dorkscout.dorks import (
    build_query,
    generate_dorks_for_tech,
    get_category_choices,
    get_dork_summary,
    get_dorks,
    get_tech_choices_for_category,
    get_tech_to_category,
    load_dorks,
    validate_dork_database,
)
from src.dorkscout.models import DorkPattern


def test_validate_dork_database_valid():
    """Valid database passes validation."""
    valid = {
        "payment_gateways": {
            "Stripe": {
                "dorks": ['"powered by stripe"'],
                "engine": "google",
            }
        }
    }
    validate_dork_database(valid)  # should not raise


def test_validate_dork_database_invalid_category():
    """Unknown category raises."""
    with pytest.raises(ValueError, match="Unknown category"):
        validate_dork_database({"unknown_cat": {}})


def test_validate_dork_database_invalid_engine():
    """Invalid engine raises."""
    bad = {"platforms": {"TestCMS": {"dorks": ["test"], "engine": "invalid"}}}
    with pytest.raises(ValueError, match="Invalid engine"):
        validate_dork_database(bad)


def test_validate_dork_database_empty_dorks():
    """Empty dorks list raises."""
    bad = {"niches": {"Coffee": {"dorks": [], "engine": "google"}}}
    with pytest.raises(ValueError, match="non-empty dorks list"):
        validate_dork_database(bad)


def test_load_dorks_caches_and_validates():
    """load_dorks returns dict, is cached and calls validation."""
    db = load_dorks()
    assert isinstance(db, dict)
    assert "payment_gateways" in db
    # cache hit on second call
    assert load_dorks() is db


def test_get_dorks_by_tech():
    """Filtering by tech returns correct patterns."""
    patterns = get_dorks(tech="Stripe")
    assert len(patterns) > 0
    assert all(isinstance(p, DorkPattern) for p in patterns)
    assert any("stripe" in p.pattern.lower() for p in patterns)


def test_get_dorks_by_category():
    """Filtering by category returns patterns from all techs in it."""
    patterns = get_dorks(category="documents")
    assert len(patterns) > 0
    assert all(p.category == "documents" for p in patterns)


def test_build_query_quotes_term():
    """Term is quoted for precision; operators are preserved."""
    pattern = DorkPattern(pattern='"powered by shopify"', engine="google", tech="Shopify")
    query = build_query(pattern, "coffee shop")
    assert '"coffee shop"' in query
    assert "powered by shopify" in query

    # advanced operator test
    pattern2 = DorkPattern(pattern="filetype:pdf intitle:report", engine="google", tech="Report")
    q2 = build_query(pattern2, "financial")
    assert "filetype:pdf" in q2
    assert '"financial"' in q2


def test_build_query_already_quoted():
    """Already-quoted term is left unchanged."""
    pattern = DorkPattern(pattern="test", engine="google", tech="Test")
    query = build_query(pattern, '"already quoted"')
    assert '"already quoted"' in query


@pytest.mark.asyncio
async def test_generate_dorks_for_tech_fallback():
    """LLM helper falls back to generic pattern when Ollama unavailable."""
    with patch("httpx.AsyncClient.post", side_effect=Exception("no ollama")):
        patterns = await generate_dorks_for_tech("NewTech", num_dorks=2)
    assert len(patterns) == 1
    assert "newtech" in patterns[0].pattern.lower()
    assert patterns[0].tech == "NewTech"


def test_get_category_choices():
    """Wizard-friendly category list."""
    choices = get_category_choices()
    assert any(c["value"] == "payment_gateways" for c in choices)


def test_get_tech_choices_for_category():
    """Returns techs for a category."""
    choices = get_tech_choices_for_category("platforms")
    assert any(c["value"] == "Shopify" for c in choices)


def test_get_dork_summary_and_tech_to_category():
    """Summary and mapping helpers work."""
    summary = get_dork_summary()
    assert len(summary) > 0
    assert any(item["tech"] == "Stripe" for item in summary)

    mapping = get_tech_to_category()
    assert "Stripe" in mapping
    assert mapping["Stripe"] == "payment_gateways"
