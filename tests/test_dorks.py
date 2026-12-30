"""Tests for dork loading, query building, validation and related helpers."""

import json
from unittest.mock import mock_open, patch

import pytest

from src.dorkscout.config import DEFAULT_DORK_DB, get_noise_domains, get_settings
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
)
from src.dorkscout.models import DorkPattern


def test_default_dork_db_structure():
    assert isinstance(DEFAULT_DORK_DB, dict)
    for cat in ["payment_gateways", "platforms", "niches", "documents"]:
        assert cat in DEFAULT_DORK_DB
        assert isinstance(DEFAULT_DORK_DB[cat], dict)
        for tech_patterns in DEFAULT_DORK_DB[cat].values():
            assert isinstance(tech_patterns, list)


def test_get_noise_domains():
    noise = get_noise_domains()
    assert isinstance(noise, set)
    assert len(noise) > 5
    assert any("amazon" in d for d in noise)
    assert any("shopify" in d for d in noise)


@patch("src.dorkscout.config.Path.exists")
@patch("src.dorkscout.config.open", new_callable=mock_open, read_data="example.com\n# comment\nother.com\n")
def test_get_noise_domains_from_file(mock_open_file, mock_exists):
    mock_exists.return_value = True
    noise = get_noise_domains()
    assert "example.com" in noise
    assert "other.com" in noise
    assert not any("comment" in item for item in noise)


def test_get_settings():
    settings = get_settings()
    assert settings.DB_PATH.name == "dorkscout.db"
    assert isinstance(settings.RATE_LIMIT, str)
    assert isinstance(settings.NOISE_DOMAINS_PATH, Path)


def test_load_dorks():
    dorks = load_dorks()
    assert isinstance(dorks, dict)
    assert len(dorks) > 0


def test_get_dorks_by_tech():
    stripe_dorks = get_dorks(tech="Stripe")
    assert len(stripe_dorks) > 0
    for d in stripe_dorks:
        assert d.tech == "Stripe"
        assert isinstance(d.pattern, str)


def test_get_dorks_by_category():
    platform_dorks = get_dorks(category="platforms")
    assert len(platform_dorks) > 0


def test_build_query():
    query = build_query('filetype:pdf intitle:"report"', "financial analysis")
    assert "filetype:pdf" in query
    assert '"financial analysis"' in query
    assert "intitle:" in query


def test_build_query_with_advanced_operators():
    query = build_query('inurl:admin filetype:pdf', "quarterly report")
    assert "inurl:admin" in query
    assert "filetype:pdf" in query
    assert '"quarterly report"' in query


def test_get_category_choices():
    choices = get_category_choices()
    assert isinstance(choices, list)
    assert "payment_gateways" in choices
    assert "documents" in choices


def test_get_tech_choices_for_category():
    choices = get_tech_choices_for_category("platforms")
    assert isinstance(choices, list)
    assert "Shopify" in choices or "WooCommerce" in choices


def test_get_tech_to_category():
    mapping = get_tech_to_category()
    assert isinstance(mapping, dict)
    assert mapping.get("Stripe") == "payment_gateways"


def test_list_all_techs():
    techs = list_all_techs()
    assert isinstance(techs, list)
    assert "Stripe" in techs


def test_get_dork_summary():
    summary = get_dork_summary()
    assert isinstance(summary, list)
    assert len(summary) > 0
    for entry in summary:
        assert "category" in entry
        assert "tech_count" in entry


@pytest.mark.asyncio
async def test_generate_dorks_for_tech():
    mock_response = json.dumps([{"pattern": '"inurl:testtech admin"'}])
    with patch("httpx.AsyncClient") as mock_client:
        mock_client.return_value.__aenter__.return_value.post.return_value.text = mock_response
        patterns = await generate_dorks_for_tech(
            tech_name="TestTech", category="platforms", num_dorks=1
        )
        assert len(patterns) >= 1
        assert isinstance(patterns[0], DorkPattern)


def test_get_dorks_for_documents():
    doc_dorks = get_dorks(category="documents")
    assert len(doc_dorks) > 0
    for d in doc_dorks:
        assert any(op in d.pattern for op in ["filetype:", "intitle:", "inurl:"])
