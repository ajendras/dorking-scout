"""Tests for dork loading, filtering, query building and LLM helper."""

import pytest

from src.dorkscout.dorks import (
    build_query,
    generate_dorks_for_tech,
    get_category_choices,
    get_dorks,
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
    assert isinstance(db["dorks"], dict)


def test_get_tech_to_category():
    mapping = get_tech_to_category()
    assert isinstance(mapping, dict)
    assert mapping.get("Shopify") == "platforms"
    assert mapping.get("Stripe") == "payment_gateways"
    assert mapping.get("Books") == "niches"
    assert "Reports" in mapping


def test_get_dorks_by_tech():
    patterns = get_dorks(tech="Stripe")
    assert len(patterns) >= 1
    assert all(isinstance(p, DorkPattern) for p in patterns)
    assert patterns[0].engine in ("google", "bing")


def test_get_dorks_by_category():
    patterns = get_dorks(category="platforms")
    assert len(patterns) >= 3
    categories = {p.category for p in patterns}
    assert all(c in ("platforms",) for c in categories)


def test_get_dorks_for_documents():
    patterns = get_dorks(category="documents")
    assert len(patterns) >= 1
    assert any("filetype:pdf" in p.pattern for p in patterns)


def test_build_query():
    dork = DorkPattern(
        pattern='"powered by shopify" OR ".myshopify.com"',
        engine="google",
        category="platforms",
    )
    query = build_query(dork, "coffee")
    assert '"coffee"' in query
    assert "powered by shopify" in query.lower()


def test_build_query_with_advanced_operators():
    dork = DorkPattern(
        pattern='filetype:pdf intitle:"report"',
        engine="google",
        category="documents",
    )
    query = build_query(dork, "financial results")
    assert "filetype:pdf" in query
    assert 'intitle:"report"' in query
    assert '"financial results"' in query


def test_list_all_techs():
    techs = list_all_techs()
    assert isinstance(techs, list)
    assert "Shopify" in techs
    assert "Stripe" in techs
    assert "Reports" in techs


def test_get_category_choices():
    choices = get_category_choices()
    assert len(choices) == 4
    ids = {c["id"] for c in choices}
    assert "payment_gateways" in ids
    assert "documents" in ids


def test_get_tech_choices_for_category():
    techs = get_tech_choices_for_category("platforms")
    assert "Shopify" in techs
    assert "WooCommerce" in techs
    assert "BigCommerce" in techs


def test_validate_dork_database():
    db = load_dorks()
    # should not raise
    validate_dork_database(db)


@pytest.mark.asyncio
async def test_generate_dorks_for_tech():
    # Ollama may not be present in CI → fallback path is exercised
    patterns = await generate_dorks_for_tech(
        tech_name="TestCMS", category="platforms", num_dorks=2
    )
    assert len(patterns) >= 1
    assert all(isinstance(p, DorkPattern) for p in patterns)
    assert any("TestCMS" in p.pattern for p in patterns)
