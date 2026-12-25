"""Tests for dork loading, validation, query building and LLM helper."""

import json
from pathlib import Path
from unittest.mock import patch

import pytest
from pydantic import ValidationError

from src.dorkscout.config import DEFAULT_DORK_DB, get_settings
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


def test_load_dorks_caching_and_override(tmp_path: Path):
    """load_dorks respects override_path and is cached."""
    override = tmp_path / "override.json"
    override.write_text(
        json.dumps({"platforms": {"TestCMS": [{"pattern": "testcms", "engine": "google"}]}}),
        encoding="utf-8",
    )

    db1 = load_dorks()
    assert "payment_gateways" in db1  # from default

    db2 = load_dorks(override)
    assert "TestCMS" in db2.get("platforms", {})
    assert db2 is load_dorks(override)  # cached


def test_validate_dork_database():
    """Validation passes for well-formed DB and raises on errors."""
    validate_dork_database(DEFAULT_DORK_DB)  # should not raise

    bad_db = {"bad": {"Tech": ["not-a-dict"]}}
    with pytest.raises(ValueError):
        validate_dork_database(bad_db)


def test_get_dorks_filtering():
    """get_dorks filters by tech or category."""
    stripe = get_dorks(tech="Stripe")
    assert len(stripe) > 0
    assert all(p.tech == "Stripe" for p in stripe)

    docs = get_dorks(category="documents")
    assert len(docs) > 0
    assert all(p.category == "documents" for p in docs)

    all_d = get_dorks()
    assert len(all_d) >= len(stripe) + len(docs)


def test_build_query_quoting_and_operators():
    """build_query quotes terms and preserves operators."""
    pattern = DorkPattern(pattern='filetype:pdf intitle:"report"', engine="google")
    q = build_query(pattern, "financial analysis")
    assert '"financial analysis"' in q
    assert "filetype:pdf" in q

    # already quoted term is left alone
    q2 = build_query(pattern, '"already quoted"')
    assert '"already quoted"' in q2


@pytest.mark.asyncio
async def test_generate_dorks_for_tech():
    """LLM helper returns valid DorkPattern list (fallback path tested)."""
    with patch("httpx.AsyncClient.post") as mock_post:
        mock_post.return_value.json.return_value = {
            "response": '[{"pattern": "inurl:testcms", "engine": "google"}]'
        }
        patterns = await generate_dorks_for_tech("TestCMS", "platforms", 1)
        assert len(patterns) == 1
        assert patterns[0].tech == "TestCMS"
        assert isinstance(patterns[0], DorkPattern)

    # fallback when Ollama unavailable
    with patch("httpx.AsyncClient.post", side_effect=Exception("no ollama")):
        fallback = await generate_dorks_for_tech("NewTech", num_dorks=2)
        assert len(fallback) == 2
        assert all(isinstance(p, DorkPattern) for p in fallback)


def test_cli_helper_functions():
    """Category/tech choices and summary work."""
    cats = get_category_choices()
    assert any(c["value"] == "payment_gateways" for c in cats)

    techs = get_tech_choices_for_category("platforms")
    assert any(t["value"] == "Shopify" for t in techs)

    summary = get_dork_summary()
    assert any(s["category"] == "platforms" for s in summary)
    assert all("dork_count" in s for s in summary)

    assert "Stripe" in list_all_techs()
    mapping = get_tech_to_category()
    assert mapping.get("Stripe") == "payment_gateways"


def test_tech_to_category_consistency():
    """Every tech in DB appears in the mapping."""
    db = load_dorks()
    mapping = get_tech_to_category()
    for cat, techs in db.items():
        for tech in techs:
            assert mapping[tech] == cat
