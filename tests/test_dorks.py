import json
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest

from src.dorkscout.config import DEFAULT_DORK_DB, get_ollama_config, load_dorks_json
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
    assert "payment_gateways" in DEFAULT_DORK_DB
    assert "Stripe" in DEFAULT_DORK_DB["payment_gateways"]
    assert isinstance(DEFAULT_DORK_DB["payment_gateways"]["Stripe"]["dorks"], list)


def test_get_ollama_config():
    config = get_ollama_config()
    assert isinstance(config, dict)
    assert "host" in config
    assert config["host"] == "http://localhost:11434"
    assert "model" in config
    assert config["model"] == "llama3.2"
    assert "timeout" in config
    assert isinstance(config["timeout"], int)


def test_load_dorks_json(tmp_path: Path):
    test_data = {"platforms": {"TestCMS": {"dorks": ["test"], "engine": "google"}}}
    dorks_file = tmp_path / "test_dorks.json"
    dorks_file.write_text(json.dumps(test_data))
    loaded = load_dorks_json(dorks_file)
    assert loaded == test_data


def test_load_dorks_json_missing_file_returns_empty():
    missing = Path("/nonexistent/dorks.json")
    assert load_dorks_json(missing) == {}


def test_load_dorks():
    dorks = load_dorks()
    assert isinstance(dorks, dict)
    assert len(dorks) > 0


def test_get_dorks_by_tech():
    dorks = get_dorks(tech="Stripe")
    assert len(dorks) > 0
    for dork in dorks:
        assert isinstance(dork, DorkPattern)
        assert dork.tech == "Stripe"


def test_get_dorks_by_category():
    dorks = get_dorks(category="payment_gateways")
    assert len(dorks) > 0
    for dork in dorks:
        assert isinstance(dork, DorkPattern)


def test_build_query():
    query = build_query('"powered by stripe"', "coffee shop")
    assert '"powered by stripe"' in query
    assert '"coffee shop"' in query
    query2 = build_query('filetype:pdf intitle:report', "annual")
    assert "filetype:pdf" in query2
    assert "intitle:report" in query2
    assert '"annual"' in query2


def test_get_tech_to_category():
    mapping = get_tech_to_category()
    assert isinstance(mapping, dict)
    assert mapping.get("Stripe") == "payment_gateways"
    assert mapping.get("Shopify") == "platforms"


def test_list_all_techs():
    techs = list_all_techs()
    assert isinstance(techs, list)
    assert "Stripe" in techs
    assert "Shopify" in techs


def test_get_category_choices():
    choices = get_category_choices()
    assert isinstance(choices, list)
    assert any("payment_gateways" in c for c in choices)


def test_get_tech_choices_for_category():
    choices = get_tech_choices_for_category("payment_gateways")
    assert isinstance(choices, list)
    assert "Stripe" in choices


def test_get_dork_summary():
    summary = get_dork_summary()
    assert isinstance(summary, dict)
    assert "payment_gateways" in summary
    assert isinstance(summary["payment_gateways"], dict)
    assert "tech_count" in summary["payment_gateways"]


@pytest.mark.asyncio
async def test_generate_dorks_for_tech_with_ollama():
    mock_response = AsyncMock()
    mock_response.json.return_value = {
        "response": '[{"pattern": "\\"inurl:testcms admin\\"", "engine": "google"}]'
    }
    with patch("httpx.AsyncClient.post", return_value=mock_response) as mock_post:
        patterns = await generate_dorks_for_tech(
            tech_name="TestCMS",
            category="platforms",
            num_dorks=1,
        )
        assert len(patterns) == 1
        assert isinstance(patterns[0], DorkPattern)
        assert "testcms" in patterns[0].pattern.lower()
        mock_post.assert_called_once()


@pytest.mark.asyncio
async def test_generate_dorks_for_tech_fallback_on_error():
    with patch("httpx.AsyncClient.post", side_effect=Exception("Ollama unavailable")):
        patterns = await generate_dorks_for_tech(
            tech_name="NewTech",
            category="platforms",
            num_dorks=2,
        )
        assert len(patterns) == 2
        for p in patterns:
            assert isinstance(p, DorkPattern)
            assert "NewTech" in p.pattern
            assert p.engine == "google"
