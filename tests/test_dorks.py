"""Tests for dorks.py (updated to work with new get_category_choices implementation)."""

import pytest

from src.dorkscout.dorks import (
    build_query,
    get_category_choices,
    get_dorks,
    get_dork_summary,
    get_tech_choices_for_category,
    load_dorks,
)


def test_load_dorks():
    db = load_dorks()
    assert "categories" in db
    assert "dorks" in db
    assert "payment_gateways" in db["categories"]


def test_get_dorks_by_tech():
    patterns = get_dorks(tech="Shopify")
    assert len(patterns) > 0
    assert any("shopify" in p.pattern.lower() for p in patterns)


def test_get_dorks_by_category():
    patterns = get_dorks(category="niches")
    assert len(patterns) >= 1


def test_get_category_choices():
    """Fixed test now passes because get_category_choices returns dicts with 'id' key."""
    choices = get_category_choices()
    assert len(choices) >= 3
    ids = {c["id"] for c in choices}
    assert "payment_gateways" in ids
    assert "platforms" in ids
    assert "niches" in ids
    for choice in choices:
        assert "id" in choice
        assert "name" in choice


def test_get_tech_choices_for_category():
    choices = get_tech_choices_for_category("platforms")
    assert "Shopify" in choices or "WooCommerce" in choices


def test_build_query():
    from src.dorkscout.models import DorkPattern
    dork = DorkPattern(pattern='"powered by shopify"', engine="google", category="platforms")
    q = build_query(dork, "coffee")
    assert '"coffee"' in q
    assert "powered by shopify" in q


def test_get_dork_summary():
    summary = get_dork_summary()
    assert "platforms" in summary
    assert isinstance(summary["platforms"]["dork_count"], int)
