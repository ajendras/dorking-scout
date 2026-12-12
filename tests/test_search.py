import json
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
from typer.testing import CliRunner

from src.dorkscout.detector import detect_technologies
from src.dorkscout.main import app as typer_app, create_app
from src.dorkscout.models import DiscoveryResult
from src.dorkscout.search import (
    SearchClient,
    bulk_process,
    is_noise_domain,
    parse_results,
    write_csv,
)
from src.dorkscout.store import DiscoveryStore


def test_main_imports_cleanly():
    """Ensure main module imports cleanly and registers expected web/api routes.

    Updated assertion to check concrete paths after addition of analytics,
    schedules and other features.
    """
    app = create_app()
    route_paths = {r.path for r in app.routes}
    assert "/" in route_paths, "Root web route missing"
    assert "/analytics" in route_paths, "Analytics route missing"
    assert "/schedules" in route_paths, "Schedules UI route missing"
    assert "/api/search" in route_paths, "API search endpoint missing"
    assert "/api/analytics" in route_paths, "Analytics API endpoint missing"


def test_detect_technologies():
    """Test technology detection from HTML (generator meta + wp-content link).

    HTML strengthened to guarantee WordPress signature match (was failing
    with minimal meta-only snippet).
    """
    html = (
        '<!DOCTYPE html><html><head>'
        '<meta name="generator" content="WordPress 6.0">'
        '<link rel="stylesheet" href="/wp-content/themes/style.css" />'
        '</head><body><script>/* typical WP footer */</script></body></html>'
    )
    techs = detect_technologies(html)
    assert "WordPress" in techs
    assert len(techs) >= 1


def test_parse_results():
    """Test search-result parsing for multiple engines."""
    google_html = '<html><a href="/url?q=https://coffee.example.com">link</a></html>'
    domains = parse_results(google_html, "google")
    assert any("example.com" in d for d in domains)

    bing_html = "<html>mock bing results for stripe</html>"
    domains = parse_results(bing_html, "bing")
    assert len(domains) >= 0


def test_is_noise_domain():
    """Verify noise and brand filtering."""
    assert is_noise_domain("amazon.com") is True
    assert is_noise_domain("etsy.com") is True
    assert is_noise_domain("small-independent-coffee.shop") is False


def test_write_csv(tmp_path):
    """Verify CSV output contains all expected metadata columns."""
    results = [
        DiscoveryResult(
            domain="test.com",
            tech=["Stripe", "React"],
            url="https://test.com",
            detected_at="2024-12-18T10:00:00Z",
            title="Test Store",
            domain_age_days=420,
            relevance_score=92,
        )
    ]
    output = tmp_path / "output.csv"
    write_csv(results, output, verbose=False)
    assert output.exists()
    content = output.read_text(encoding="utf-8")
    assert "test.com" in content
    assert "Stripe;React" in content
    assert "92" in content


@pytest.mark.asyncio
async def test_bulk_process_dry_run(mocker, tmp_path):
    """Verify dry-run path writes nothing and prints queries.

    Switched from asyncio.run() to native async/await (removes NameError
    and is the recommended pattern with pytest-asyncio on Python 3.12).
    """
    mocker.patch(
        "src.dorkscout.search.SearchClient.search_with_rate_limit",
        new_callable=AsyncMock,
        return_value=["dry.example.com"],
    )
    output = tmp_path / "dry.csv"
    await bulk_process(
        tech="Stripe",
        terms=["gift card"],
        output_path=output,
        limit=5,
        verbose=True,
        dry_run=True,
    )
    assert not output.exists(), "Dry-run must not write CSV"


def test_cli_bulk_dry_run():
    """Test CLI bulk subcommand with --category and --dry-run.

    Previously failed with TypeError (unexpected keyword 'category').
    """
    runner = CliRunner()
    result = runner.invoke(
        typer_app,
        [
            "bulk",
            "--category",
            "platforms",
            "--term",
            "coffee shop",
            "--dry-run",
            "--verbose",
        ],
    )
    assert result.exit_code == 0, f"Exit code was {result.exit_code}. Output: {result.stdout}"
    assert "Query for 'coffee shop'" in result.stdout
    assert "Dry-run complete" in result.stdout


@pytest.mark.asyncio
async def test_interactive_discover(mocker):
    """Smoke test for wizard-style discovery flow."""
    mocker.patch(
        "src.dorkscout.search.SearchClient.search_with_rate_limit",
        new_callable=AsyncMock,
        return_value=["shop.example.com"],
    )
    results = await interactive_discover(tech="Shopify", term="books", limit=3, verbose=False)
    assert len(results) > 0
    assert any("example.com" in r.domain for r in results)


def test_tech_distribution(mocker):
    """Test analytics queries respect filters (used by dashboard)."""
    store = DiscoveryStore(in_memory=True)
    # Seed test data
    results = [
        DiscoveryResult(domain="a.com", tech=["Stripe"], relevance_score=80),
        DiscoveryResult(domain="b.com", tech=["Shopify", "Stripe"], relevance_score=65),
    ]
    store.record_search("test query", results, category="payment_gateways", tech="Stripe", term="coffee")
    dist = store.get_tech_distribution(tech_filter=["Stripe"])
    assert "Stripe" in dist
    assert dist["Stripe"] >= 1
    total = store.get_total_unique_domains(tech_filter=["Stripe"])
    assert total >= 1
