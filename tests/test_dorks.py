"""Tests for dork loading, query building, catalog helpers and validation."""

import pytest

from src.dorkscout.dorks import (
    build_query,
    generate_dorks_for_tech,
    get_category_choices,
    get_dorks,
    get_dork_summary,
    get_tech_choices_for_category,
    get_tech_to_category,
    list_all_techs,
    load_dorks,
    validate_dork_database,
)
from src.dorkscout.models import DorkPattern


def test_load_dorks():
    db = load_dorks()
    assert "categories" in db
    assert "tech_to_category" in db
    assert "dorks" in db
    assert "Shopify" in db["tech_to_category"]
    assert db["tech_to_category"]["Shopify"] == "platforms"


def test_get_tech_to_category():
    mapping = get_tech_to_category()
    assert isinstance(mapping, dict)
    assert mapping.get("Shopify") == "platforms"
    assert mapping.get("Stripe") == "payment_gateways"
    assert mapping.get("Books") == "niches"
    assert "Reports" in mapping


def test_get_dorks_by_tech():
    patterns = get_dorks(tech="Stripe")
    assert len(patterns) > 0
    assert all(isinstance(p, DorkPattern) for p in patterns)
    assert any("stripe" in p.pattern.lower() for p in patterns)


def test_get_dorks_by_category():
    patterns = get_dorks(category="platforms")
    assert len(patterns) >= 3
    cats = {p.category for p in patterns}
    assert all(c == "platforms" for c in cats)


def test_get_dorks_for_documents():
    patterns = get_dorks(category="documents")
    assert len(patterns) > 0
    assert any("filetype:pdf" in p.pattern for p in patterns)
    assert any("intitle:" in p.pattern for p in patterns)


def test_build_query():
    dork = DorkPattern(
        pattern='"powered by shopify"',
        engine="google",
        category="platforms",
    )
    q = build_query(dork, "coffee")
    assert '"coffee"' in q
    assert "powered by shopify" in q


def test_build_query_with_advanced_operators():
    dork = DorkPattern(
        pattern='filetype:pdf intitle:"report"',
        engine="google",
        category="documents",
    )
    q = build_query(dork, "financial")
    assert 'filetype:pdf intitle:"report"' in q
    assert '"financial"' in q
    # should not have duplicated term
    assert q.count("financial") == 1


def test_list_all_techs():
    techs = list_all_techs()
    assert isinstance(techs, list)
    assert "Shopify" in techs
    assert "Stripe" in techs
    assert "Reports" in techs


def test_get_category_choices():
    choices = get_category_choices()
    assert len(choices) >= 3
    ids = {c["id"] for c in choices}
    assert "payment_gateways" in ids
    assert "niches" in ids
    assert "documents" in ids


def test_get_tech_choices_for_category():
    techs = get_tech_choices_for_category("platforms")
    assert "Shopify" in techs
    assert "WooCommerce" in techs
    assert "BigCommerce" in techs


def test_get_dork_summary():
    summary = get_dork_summary()
    assert "platforms" in summary
    assert summary["platforms"]["tech_count"] > 0
    assert summary["platforms"]["dork_count"] > 0
    assert "niches" in summary
    assert isinstance(summary["documents"]["techs"], list)


@pytest.mark.asyncio
async def test_generate_dorks_for_tech():
    # falls back gracefully when Ollama is not present
    patterns = await generate_dorks_for_tech(
        tech_name="TestTechXYZ", category="platforms", num_dorks=2
    )
    assert len(patterns) >= 1
    assert isinstance(patterns[0], DorkPattern)
    assert "TestTechXYZ" in patterns[0].pattern


def test_validate_dork_database():
    db = load_dorks()
    validate_dork_database(db)  # should not raise

    bad_db = {
        "categories": {"test": {"id": "test"}},
        "tech_to_category": {"BadTech": "unknown"},
        "dorks": {},
    }
    with pytest.raises(ValueError, match="unknown category"):
        validate_dork_database(bad_db)
