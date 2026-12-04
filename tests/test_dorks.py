"""Tests for dork database loading, validation, query construction and LLM helper."""

import pytest
from pydantic import ValidationError

from src.dorkscout.dorks import (
    build_query,
    generate_dorks_for_tech,
    get_dorks,
    list_all_techs,
    load_dorks,
    validate_dork_database,
)
from src.dorkscout.models import DorkPattern


def test_load_dorks_and_validation():
    """Loading automatically validates and returns a usable database."""
    db = load_dorks()
    assert isinstance(db, dict)
    assert "categories" in db
    assert "dorks" in db
    assert "tech_to_category" in db
    # validation should pass silently
    validate_dork_database(db)


def test_validate_dork_database_invalid_structure():
    """Explicit validation errors are raised for malformed DBs."""
    with pytest.raises(ValueError, match="Missing required keys"):
        validate_dork_database({"categories": {}})

    bad_cat = {
        "categories": {"bad": {"id": "wrong"}},
        "dorks": {},
        "tech_to_category": {},
    }
    with pytest.raises((ValueError, ValidationError)):
        validate_dork_database(bad_cat)


def test_get_dorks_by_tech():
    patterns = get_dorks(tech="Stripe")
    assert len(patterns) >= 1
    assert all(isinstance(p, DorkPattern) for p in patterns)
    assert any("stripe" in p.pattern.lower() for p in patterns)


def test_get_dorks_by_category():
    patterns = get_dorks(category="payment_gateways")
    assert len(patterns) >= 1
    for p in patterns:
        assert isinstance(p, DorkPattern)


def test_get_dorks_all():
    all_p = get_dorks()
    assert len(all_p) > 5


def test_list_all_techs():
    techs = list_all_techs()
    assert isinstance(techs, list)
    assert len(techs) > 5
    assert any(t in techs for t in ("Stripe", "Shopify"))


def test_build_query_basic():
    dork = DorkPattern(
        pattern='"powered by shopify"', engine="google", category="platforms"
    )
    q = build_query(dork, "coffee")
    assert '"coffee"' in q
    assert '"powered by shopify"' in q


def test_build_query_with_advanced_operators():
    dork = DorkPattern(
        pattern="filetype:pdf inurl:admin", engine="google", category="documents"
    )
    q = build_query(dork, "financial report")
    assert "filetype:pdf" in q
    assert '"financial report"' in q


def test_build_query_avoids_duplicate_term():
    dork = DorkPattern(pattern='"shopify"', engine="google", category="platforms")
    q = build_query(dork, "shopify")
    assert q.count("shopify") == 1


@pytest.mark.asyncio
async def test_generate_dorks_for_tech_fallback():
    """LLM path falls back gracefully when Ollama is unavailable (as in CI)."""
    patterns = await generate_dorks_for_tech(
        tech_name="AcmeCMS", category="platforms", num_dorks=3
    )
    assert len(patterns) >= 1
    assert all(isinstance(p, DorkPattern) for p in patterns)
    assert any("AcmeCMS" in p.pattern for p in patterns)


@pytest.mark.asyncio
async def test_generate_dorks_for_tech_invalid_name():
    with pytest.raises(ValueError, match="cannot be empty"):
        await generate_dorks_for_tech("")
