<!-- header:start -->
<div align="center">

<img src="./assets/banner.svg" alt="Dork Scout" width="100%">

<a href="#-quick-start"><img src="https://readme-typing-svg.demolab.com?font=Fira+Code&weight=600&size=20&pause=1000&color=6f8a5e&center=true&vCenter=true&width=640&lines=Scout+the+web+with+precision;Curated+dorks+for+60%2B+categories;Free+alternative+to+BuiltWith" alt="Scout the web with precision · Curated dorks for 60+ categories · Free alternative to BuiltWith"></a>

<a href="LICENSE"><img src="https://img.shields.io/github/license/ajendras/dorking-scout?style=for-the-badge&color=c56a3b" alt="License"></a>
<img src="https://img.shields.io/badge/Python-c56a3b?style=for-the-badge&logo=python&logoColor=white" alt="Python">
<a href="https://github.com/ajendras/dorking-scout/stargazers"><img src="https://img.shields.io/github/stars/ajendras/dorking-scout?style=for-the-badge&logo=github&color=6f8a5e" alt="Stars"></a>
<a href="https://github.com/ajendras/dorking-scout/actions/workflows/ci.yml"><img src="https://img.shields.io/github/actions/workflow/status/ajendras/dorking-scout/ci.yml?style=for-the-badge&label=CI" alt="CI"></a>
<img src="https://img.shields.io/github/last-commit/ajendras/dorking-scout?style=for-the-badge&color=c56a3b" alt="Last commit">
<a href="CONTRIBUTING.md"><img src="https://img.shields.io/badge/PRs-welcome-22c55e?style=for-the-badge" alt="PRs welcome"></a>

**Discover unique websites by tech stack, payment gateway or product niche using curated search dorks**

[✨ Features](#-features) • [⚡ Quick start](#-quick-start) • [🧰 Usage](#-usage) • [🧩 Architecture](#-architecture) • [📍 Roadmap](#-roadmap) • [🤝 Contributing](#-contributing)

</div>
<!-- header:end -->

## ✨ Why Dork Scout?

Security researchers, OSINT practitioners and market analysts need to surface real-world sites using specific payment gateways, platforms or selling products in a narrow vertical. Paid tools like BuiltWith are expensive while public dork lists are fragmented, outdated and full of noise. Dork Scout delivers a free, curated, instantly usable catalog of high-signal dorks with a warm organic UI, multi-engine search, automatic deduplication and lightweight fingerprinting.

- Hundreds of tested dorks grouped into **payment gateways**, **platforms** and **product niches**
- Safe, rate-limited queries across Google, Bing, DuckDuckGo, Baidu and Yandex
- API-less tech detection inspired by Wappalyzer using an expanded database of 180+ HTML/header regex signatures
- Domain age (Wayback Machine CDX) and SSL certificate metadata (crt.sh CT logs) enrichment on results
- One-click CSV/JSON export of clean, deduplicated domains with metadata
- ⏰ **Scheduled background jobs** that watch for fresh domains and deliver email or webhook alerts

## 🎬 Demo

<p align="center"><img src="./assets/demo.svg" alt="Dork Scout demo" width="760"></p>

## 🚀 Features

<table>
<tr>
<td width="33%">
💳 <b>Curated Dorks</b><br>
Hundreds of tested patterns for gateways, CMS platforms and niches
</td>
<td width="33%">
🔎 <b>Multi-Engine</b><br>
Queries Google, Bing, DuckDuckGo, Baidu and Yandex with built-in rate-limit safety
</td>
<td width="33%">
📦 <b>Niche &amp; Document Explorer</b><br>
Find stores selling shoes, books, egifts or hunt for PDFs/contracts/resumes using advanced operators (filetype:, intitle:, inurl:)
</td>
</tr>
<tr>
<td>
🔬 <b>API-less Scan</b><br>
Lightweight fingerprinting via 180+ regex signatures on HTML and headers (35+ technologies: WordPress, React, Braintree, Cloudflare, PrestaShop, Laravel, Nginx and many more)
</td>
<td>
🧹 <b>Deduplication</b><br>
Removes marketplaces and noise, returns unique second-level domains
</td>
<td>
📤 <b>One-click Export</b><br>
Download results with metadata as CSV or JSON
</td>
</tr>
<tr>
<td>
🖼️ <b>Category Browser</b><br>
Beautiful blob-shaped cards and filters using the sand/olive palette
</td>
<td>
⚡ <b>Async Runner</b><br>
Background workers keep the HTMX UI responsive during scans
</td>
<td>
📋 <b>Rich Results</b><br>
<code>DiscoveryResult</code> objects combine domains, detected tech and timestamps
</td>
</tr>
<tr>
<td>
💾 <b>Persistence</b><br>
SQLite store records every search and accumulates unique domains with history
</td>
<td>
🌐 <b>Metadata Enrichment</b><br>
Domain age from Wayback Machine CDX API and SSL cert details from crt.sh (free, no keys)
</td>
<td>
🤖 <b>LLM Dork Gen</b><br>
Local LLM (Ollama) helper generates high-quality dorks for unknown or new tech
</td>
</tr>
<tr>
<td>
📊 <b>Analytics Dashboard</b><br>
Interactive pie/bar/histogram charts + table showing tech distribution, domain age distribution and counts across all persisted results (powered by the SQLite store). Now includes live date-range and tech filters with instant Chart.js updates.
</td>
<td colspan="2">
🧩 <b>Browser Extension</b><br>
Companion cross-browser extension (Chrome, Edge, Firefox) with Wappalyzer-style detection, dark mode support (system preference + toggle), per-dork copy buttons and one-click Google search. Works offline with bundled patterns or uses local API for latest dorks. Updated manifest and organic popup styling ensure consistent UX across browsers.
</td>
</tr>
<tr>
<td colspan="3">
🖥️ <b>CLI Bulk Mode</b><br>
New <code>dork-scout bulk</code> subcommand for processing lists of terms from a file (or repeated --term), running multi-engine searches, deduplication, enrichment and direct CSV export. Perfect for automation, batch jobs and headless OSINT.
</td>
</tr>
<tr>
<td colspan="3">
🪄 <b>Interactive Wizard (new)</b><br>
<code>dork-scout wizard</code> uses questionary for beautiful guided prompts to select category, technology and term. Runs the full discovery pipeline (search, deduplication, enrichment, relevance scoring) and offers one-click CSV export. Ideal for quick OSINT and new users.
</td>
</tr>
<tr>
<td colspan="3">
📋 <b>Catalog Listing (new)</b><br>
<code>dork-scout list</code> command prints all categories with their technologies and the number of associated dorks. Supports <code>--json</code> for easy scripting, automation and integration with other tools.
</td>
</tr>
<tr>
<td colspan="3">
📊 <b>Stats CLI (new)</b><br>
<code>dork-scout stats</code> prints total unique domains discovered and a breakdown of technology distribution from the SQLite store. Supports <code>--json</code> for easy parsing in scripts and pipelines.
</td>
</tr>
<tr>
<td colspan="3">
⏰ <b>Scheduled Alerts</b><br>
Persistent background jobs (APScheduler) that run curated searches on an interval, detect brand-new domains and deliver rich alerts via email (smtplib), webhook (Slack/Discord formatted) or Telegram (HTML formatted messages with embedded relevance scores)
</td>
</tr>
<tr>
<td colspan="3">
⭐ <b>Relevance Scoring (new)</b><br>
Heuristic scoring (0-100) that heavily penalizes big brands/marketplaces via keyword list (amazon, etsy, shopify.com etc.) while rewarding independent domains with sensible age. Results are sorted by <code>relevance_score</code> descending.
</td>
</tr>
<tr>
<td colspan="3">
🕒 <b>Schedules UI (new)</b><br>
HTMX-powered page at <code>/schedules</code> providing full CRUD on <code>AlertScheduler</code> jobs. Live table displays status, last-run (and next-run), with one-click Run Now, Add, Edit and Delete. Table refreshes automatically via HTMX polling; consistent earthy Tailwind design.
</td>
</tr>
<tr>
<td colspan="3">
🔄 <b>Per-Engine Result Cache (new)</b><br>
DiscoveryStore now maintains a per-engine query cache (24h TTL) that automatically skips duplicate queries to search engines. Repeated scans (UI, CLI, scheduled jobs) are significantly faster; results are stored as JSON lists with automatic expiration and cleanup.
</td>
</tr>
<tr>
<td colspan="3">
📋 <b>Schedules CLI (new)</b><br>
<code>dork-scout schedules</code> subcommand with <code>list</code>, <code>create</code> and <code>delete</code> actions. Supports <code>--json</code> for scripting/automation. Works directly against the SQLite store and can start a background scheduler instance.
</td>
</tr>
<tr>
<td colspan="3">
🧹 <b>Prune CLI (new)</b><br>
<code>dork-scout prune --older-than 90</code> cleans old search history, query cache (24h TTL) and metadata entries from SQLite while keeping the accumulated unique domains. Supports <code>--json</code> output. Helps manage DB growth for long-term deployments.
</td>
</tr>
<tr>
<td colspan="3">
🛡️ <b>Rate-Limited API (new)</b><br>
Configurable SlowAPI middleware protects <code>/api/search</code> and <code>/api/export</code> (default 20 requests per minute). Adjustable via <code>RATE_LIMIT</code> environment variable (e.g. <code>60/minute</code>, <code>5/second</code>). Prevents abuse while keeping the API usable for local OSINT and automation.
</td>
</tr>
</table>

## 🗄️ Persistent Storage

Every search automatically saves to a local SQLite database (`dorkscout.db`). 

- Unique domains accumulated over time with `first_seen`/`last_seen`, `seen_count` and detected tech
- Full history of queries, categories, terms and result counts
- **New**: `scheduled_jobs` table storing monitoring jobs with alert configuration, `last_run` and `last_alerted` timestamps
- New API endpoints `/api/history`, `/api/domains` and `/api/schedules` for querying and managing activity
- **New**: `/api/analytics` endpoint and UI at `/analytics` that surfaces aggregated tech distribution used by the interactive graphs. The endpoint now accepts `date_from`, `date_to` and `tech` (comma-separated) query parameters; `get_tech_distribution()` and `get_total_unique_domains()` respect these filters using the `first_seen` timestamp and JSON tech arrays.
- **New**: `query_cache` table implementing per-engine result caching (keyed by exact query + engine, 24h TTL). Stale entries are automatically pruned on access. This eliminates redundant network calls for identical scans.
- **Queries are now optimized** with indexes on the `domain`, `last_seen` and `first_seen` columns, delivering faster freshness checks, upserts, analytics filters and recency-ordered results.
- The new `prune_old_data(days)` method (and corresponding CLI) lets you purge old records from `search_history`, `query_cache` and `metadata_cache` tables while preserving the `domains` table for long-term analytics.

This enables deduplication across sessions, future analytics and scheduled alerts.

## ⚡ Performance

Dork Scout is built for speed and low resource usage:

* **Memoized helpers**: `load_dorks()` (maxsize=1) and `get_dorks()` (maxsize=64) use `functools.lru_cache`. The JSON dork database is parsed, merged and validated only on the first call per process. All CLI commands, API endpoints, scheduled jobs, analytics and the browser extension benefit from instant cached access on repeated calls.
* Per-engine 24h query cache in `DiscoveryStore` eliminates redundant search-engine HTTP requests.
* SQLite indexes on `domain`, `first_seen` and `last_seen` deliver sub-millisecond lookups for freshness, analytics and deduplication.
* Async httpx client with connection reuse and configurable timeouts / User-Agents.
* Regex-only tech detection (180+ signatures) that runs in microseconds per page.
* 7-day in-DB cache for expensive metadata (Wayback Machine CDX and crt.sh lookups).
* Exponential backoff + jitter on rate limits.
* **New**: SlowAPI rate limiting on the two heaviest API endpoints (`/api/search`, `/api/export`) with in-memory sliding-window counters (no extra DB load).

These changes keep the HTMX UI snappy, allow dozens of scheduled jobs to run concurrently without thrashing, and make `dork-scout bulk` with 50+ terms complete in seconds rather than minutes.

## 📦 Installation

### Docker (recommended for self-hosting)

```bash
git clone https://github.com/ajendras/dorking-scout.git
cd dorkscout
mkdir -p data config
docker compose up --build -d
```

The UI and API will be available at http://localhost:8000.  
- `./data/dorkscout.db` persists the SQLite store (history, domains, scheduled jobs, query cache).  
- `./config/` lets you drop a custom `dorks.json` (deep-merged with built-in defaults) or `noise_domains.txt`.  
Stop with `docker compose down`; data survives. Scale or run behind a reverse proxy as needed.

### From source

Requires Python 3.10+ and no external services.

```bash
git clone https://github.com/ajendras/dorking-scout.git
cd dorkscout
pip install -e .
```

Start the server (or use the new CLI):

```bash
dork-scout
# or
dork-scout serve --host 0.0.0.0 --port 8000
# or launch the interactive wizard
dork-scout wizard
```

The app will be available at http://127.0.0.1:8000 with the warm organic UI (soft paper texture, serif headings, terracotta/olive accents). The `AlertScheduler` starts automatically on boot.

## ⚡ Quick start

**Docker one-liner (recommended)**

```bash
git clone https://github.com/ajendras/dorking-scout.git && cd dorkscout && mkdir -p data config && docker compose up --build -d
```

The UI will be available at http://localhost:8000 (data persists in `./data`).

**CLI wizard (latest)**

```bash
pip install -e .
dork-scout wizard
```

The wizard uses beautiful questionary prompts (earthy color scheme) to select category, technology and term, runs the full pipeline (multi-engine search, deduplication, tech detection, enrichment, relevance scoring) and offers CSV export.

**Latest CLI wizard screenshots (terminal views):**

**Screenshot 1 – Category & tech selection**
```text
╭───────────────────────────── Dork Scout Wizard ─────────────────────────────╮
│                                                                             │
? Which category are you interested in?                                       │
  payment_gateways                                                              │
> platforms                                                                     │
  niches                                                                        │
  documents                                                                     │
                                                                                │
? Select technology (for platforms)                                            │
> Shopify                                                                       │
  WooCommerce                                                                   │
  WordPress                                                                     │
                                                                                │
? Enter search term / niche (e.g. coffee): coffee                              │
╰─────────────────────────────────────────────────────────────────────────────╯
```

**Screenshot 2 – Live results with relevance scoring**
```text
Running discovery for Shopify + "coffee" (3 engines) ...
✓ Query cache hit for 1/3 engines
✓ 41 raw results → 18 unique domains after deduplication

Top results (sorted by relevance_score):

1. independentcoffee.com      score: 94   age: 412d   tech: Shopify,Stripe
2. bluebean.coffee            score: 87   age:  89d   tech: Shopify
3. craftroast.co              score: 81   age: 634d   tech: Shopify,WooCommerce

Export results to CSV? (Y/n):
```

**Python library example**

```python
import asyncio
from dorkscout.dorks import get_dorks, build_query
from dorkscout.search import SearchClient
from dorkscout.detector import detect_technologies, enrich_discovery_results
from dorkscout.models import DiscoveryResult

async def main():
    # Find Shopify stores in the coffee niche
    patterns = get_dorks(tech="Shopify")
    client = SearchClient(timeout=10.0)
    
    query = build_query(patterns[0], "coffee")
    # query now automatically quotes the term for precision:
    # e.g. '"powered by shopify" OR ".myshopify.com" "coffee"'
    domains = await client.search_with_rate_limit(query, patterns[0].engine)
    
    print("Discovered domains:", domains[:5])
    
    # Lightweight detection + enrichment on first handful of results
    results: list[DiscoveryResult] = []
    for domain in domains[:3]:
        html = ""  # would be fetched in real usage
        tech = detect_technologies(html)
        result = DiscoveryResult(
            domain=domain,
            tech=tech or ["Shopify"],
            url=f"https://{domain}",
            detected_at="2024-12-18T10:00:00Z",
        )
        results.append(result)
    
    await enrich_discovery_results(results)
    for r in results:
        print(
            f"{r.domain} — age: {r.domain_age_days} days, "
            f"issuer: {r.ssl_issuer}, valid until: {r.ssl_valid_to}, "
            f"score: {r.relevance_score}"
        )
    
    await client.close()

asyncio.run(main())
```

The server can also be started with `dork-scout` and used via the browser or `/api/search`.

## 🧰 Usage

### Explore payment gateways

```bash
python examples/discover_payments.py
```

This script uses `get_dorks(tech="Stripe")`, appends a gift-card term via `build_query()` (which now consistently quotes the supplied term as a phrase), runs searches through `SearchClient.search_with_rate_limit()`, applies `detect_technologies()`, enriches results with `enrich_discovery_results()` (domain age + SSL metadata + relevance scoring) and writes a CSV using `DiscoveryResult` objects. New columns for `domain_age_days`, `ssl_issuer`, `relevance_score`, etc. are included.

### Niche product search

```bash
python examples/niche_books.py
```

Demonstrates the “niches” category with product-specific terms, deduplication against the `noise_domains` set, enrichment via free sources, and export of up to 20 unique domains.

### Document hunting with advanced operators (new)

```bash
python examples/document_hunting.py
```

Uses the new `documents` category. `get_dorks(category="documents")` returns patterns built with `filetype:`, `intitle:`, `inurl:` and similar operators. `build_query()` intelligently appends a phrase term while preserving operators, runs the search, enriches results and exports a CSV with metadata. Demonstrates OSINT-style document discovery (financial reports, contracts, resumes, etc.).

### Generating dorks for unknown tech (new)

Requires [Ollama](https://ollama.com) installed and running locally (`ollama serve`) with a model pulled (recommended: `ollama pull llama3.2`).

```python
import asyncio
from dorkscout.dorks import generate_dorks_for_tech
from dorkscout.models import DorkPattern

async def main():
    # Generate fresh dorks for a technology not in the built-in database
    patterns: list[DorkPattern] = await generate_dorks_for_tech(
        tech_name="NewCMS",
        category="platforms",
        num_dorks=4
    )
    for p in patterns:
        print(p)
        # Example output: pattern='"inurl:newcms admin" OR "powered by newcms"' ...

    # The patterns can be copied into dorks.json under a "NewCMS" key
    # and a tech_to_category entry to make them permanent.

asyncio.run(main())
```

The helper calls the local Ollama instance with a carefully crafted prompt, parses the JSON response, validates each pattern with Pydantic and falls back to a generic keyword dork if the LLM is unavailable.

### Scheduled background jobs with alerts (new)

The `AlertScheduler` (started automatically by the FastAPI app) runs persistent monitoring jobs on a configurable interval. Each job executes a curated dork search, identifies **fresh** domains (never seen before in the SQLite store), enriches them with metadata, records them, and fires an alert.

For detailed configuration, platform-specific setup steps (Slack incoming webhooks, Discord channel webhooks, Gmail App Passwords, Telegram BotFather workflow) and extensive troubleshooting see [docs/notifications.md](docs/notifications.md).

**Add a job via the API**

```bash
curl -X POST http://127.0.0.1:8000/api/schedules \
  -H "Content-Type: application/json" \
  -d '{
    "name": "New Stripe coffee shops",
    "tech": "Stripe",
    "term": "coffee",
    "interval_hours": 6,
    "alert": {
      "alert_type": "webhook",
      "target": "https://your-webhook.endpoint/alert"
    }
  }'
```

**Telegram support (new)**

Create a bot with [@BotFather](https://t.me/botfather) on Telegram to obtain a `bot_token`. Get your chat ID by messaging the bot or adding it to a channel/group (use `@userinfobot` for personal chat ID). Set the environment variable:

```bash
export TELEGRAM_BOT_TOKEN="123456:ABC-DEF1234ghIkl-zyx57W2v1u123ew11"
```

Then create a scheduled job:

```bash
curl -X POST http://127.0.0.1:8000/api/schedules \
  -H "Content-Type: application/json" \
  -d '{
    "name": "New Stripe coffee shops",
    "tech": "Stripe",
    "term": "coffee",
    "interval_hours": 6,
    "alert": {
      "alert_type": "telegram",
      "target": "123456789"
    }
  }'
```

The Telegram message uses HTML formatting with bold domains, embedded relevance scores (sorted descending), detected technologies, domain age and a short title preview when available. Only the top 8 results are included to respect message length limits.

List jobs:

```bash
curl http://127.0.0.1:8000/api/schedules
```

Delete job:

```bash
curl -X DELETE http://127.0.0.1:8000/api/schedules/xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx
```

**Email alerts**

Edit `ALERT_CONFIG["smtp"]` in `src/dorkscout/config.py` with your SMTP credentials (TLS supported). Then use `"alert_type": "email", "target": "you@example.com"`. The payload includes the list of fresh domains plus enriched `DiscoveryResult` data.

The scheduler respects the same rate limits and deduplication logic as interactive searches. Freshness is determined by absence from the `domains` table; `last_alerted` is updated after a successful alert.

### Schedules UI (new)

Navigate to **http://127.0.0.1:8000/schedules**. The page shows a live-updating table of all `AlertScheduler` jobs with columns for name, tech, term, interval, last run, status and actions.

- **Add new job**: Use the form at the top (HTMX POST). Supports all fields from the JSON API.
- **Live status & last-run**: Click **Refresh** or let the table auto-poll every 30 s via HTMX. Status reflects APScheduler state; last-run is pulled from the `scheduled_jobs` table.
- **Actions**: "Run Now" triggers immediate execution (background task), "Delete" removes the job from both scheduler and store.
- The UI reuses the same warm organic Tailwind design (olive/terracotta) as the rest of the app and returns HTML fragments for seamless partial updates.

All changes are persisted; restarting the server reloads jobs from SQLite.

### Schedules CLI (new)

```bash
# List all scheduled jobs (human readable)
dork-scout schedules list

# List as JSON (ideal for scripts)
dork-scout schedules list --json

# Create a new job (uses interactive prompts when flags omitted)
dork-scout schedules create \
  --name "Stripe coffee shops" \
  --tech Stripe \
  --term coffee \
  --interval-hours 6 \
  --alert-type webhook \
  --target "https://hooks.slack.com/services/XXX"

# Create with JSON output
dork-scout schedules create --name "Test" --tech Shopify --term books --interval-hours 12 --alert-type telegram --target "123456789" --json

# Delete a job
dork-scout schedules delete 123e4567-e89b-12d3-a456-426614174000

# Force delete without confirmation
dork-scout schedules delete <id> --force
```

The CLI operates directly on the SQLite store (`scheduled_jobs` table) and will initialise an `AlertScheduler` instance if none is running. Created jobs are persisted and will be picked up on next server start or by an active scheduler. Use `--json` for easy integration with automation pipelines.

### Analytics Dashboard (new)

Navigate to **http://127.0.0.1:8000/analytics** (or click the Analytics tab in the UI). The page displays:

- Total unique domains discovered so far
- A pie chart of technology distribution (percentage of domains per tech)
- A horizontal bar chart of the top 10 technologies by count
- A new histogram showing domain-age distribution (binned: 0-30 days, 31-90 days, 91-365 days, 1-2 years, >2 years) using Chart.js
- A sortable table with exact counts and percentages

**New**: Date-range filter (From/To inputs using `first_seen`) and tech filter (multi-select). Changing any filter triggers a live AJAX request to `/api/analytics` (with query params `date_from`, `date_to`, `tech=Stripe,Shopify`). The response includes `applied_filters`. Chart.js instances (including the new age histogram) are destroyed and recreated with fresh data for instant updates. A Reset button and URL query persistence are included. Tech list is dynamically loaded from `/api/techs`.

Data is aggregated live from the SQLite store (`get_tech_distribution()`, `get_total_unique_domains()` and the new `get_domain_age_distribution()` — all respect the three filter parameters). Every search and scheduled job automatically updates the underlying counts. The charts are rendered with Chart.js (loaded from CDN) and refresh when new data arrives.

**API access**

```bash
curl "http://127.0.0.1:8000/api/analytics?date_from=2024-01-01&tech=Stripe,Shopify"
```

Returns `total_domains`, `tech_distribution`, `top_techs`, `age_distribution`, `applied_filters` and a timestamp. This powers both the UI and any external dashboards.

### CLI bulk processing (new)

The new `bulk` subcommand enables headless operation for large batches without starting the web server. It accepts a technology or category, one or more terms (via `--term` or a file), runs the full pipeline (search, deduplication via `NOISE_DOMAINS`, detection, enrichment) and writes a rich CSV.

```bash
# Single tech + multiple terms
dork-scout bulk --tech Stripe --term coffee --term "gift cards" --output stripe.csv --limit 60

# Bulk from file (one term per line, # comments supported)
cat > terms.txt << EOF
coffee shop
book store
vintage leather
# skip this line
EOF

dork-scout bulk --tech Shopify --terms-file terms.txt --output shops.csv

# By broad category
dork-scout bulk --category documents --term "financial report" --output reports.csv
```

**New flags**:
- `--verbose`, `-v`: enable detailed logging (queries used, per-term stats, detected tech) and tqdm progress bars over terms.
- `--dry-run`: preview mode — prints queries that *would* be executed for each term/dork, simulates results, but performs no network requests, no enrichment, and does not write the output CSV. Perfect for validating term lists and dork coverage before a full run.

Updated examples with new flags:

```bash
dork-scout bulk --tech Stripe --terms-file terms.txt --output stripe.csv --verbose

dork-scout bulk --category niches --term "vintage leather" --dry-run --verbose
```

The generated CSV contains all `DiscoveryResult` fields (including `domain_age_days`, `ssl_issuer`, `ssl_valid_to`, `relevance_score` etc.) with semicolon-separated tech lists. Output is deduplicated across all queries and sorted by relevance. Perfect for automation, scripts or CI.

### List catalog (new)

```bash
dork-scout list
```

Displays a human-readable overview of all categories, the technologies they contain and the number of dorks per category. Use the `--json` (or `-j`) flag for structured output that can be consumed by scripts or other tools:

```bash
dork-scout list --json
```

This command is ideal for exploring what the project currently supports before running searches or extending the dork database.

### Stats CLI (new)

```bash
dork-scout stats
```

This command queries the persistent store and outputs a formatted summary:

```
🚀 Dork Scout Analytics Summary
========================================
Total unique domains : 1,234

Top 10 Technologies:
------------------------------
Stripe                342   (27.7%)
Shopify               289   (23.4%)
...
```

The `--json` flag returns machine-readable output with full distribution, top techs and timestamp. Ideal for monitoring growth of your dork database over time or integrating with external analytics tools. No web server required.

### Interactive wizard (new)

```bash
dork-scout wizard
```

Launches an interactive session using **questionary** for guided selection of category (payment_gateways, platforms, niches, documents), technology (Shopify, Stripe, etc.) and search term/niche. After selection it executes the full pipeline (`interactive_discover()` reuses `SearchClient`, `get_dorks()`, `build_query()`, deduplication, `enrich_discovery_results()` and relevance scoring), displays the top results with scores in the terminal, and optionally exports them to a CSV file. The earthy color scheme is respected in the prompts. Ideal for exploration without learning flags.

### Prune old data (new)

```bash
# Remove records older than 60 days (history, cache, metadata)
dork-scout prune --older-than 60

# JSON output for automation/scripts
dork-scout prune --older-than 30 --json
```

This invokes `DiscoveryStore.prune_old_data()` which deletes rows from the `search_history`, `query_cache` and `metadata_cache` tables older than the given number of days (while leaving the `domains` table untouched to preserve unique-domain accumulation and analytics). The command prints a summary of deleted records per table (or structured JSON). Ideal for keeping the SQLite database size manageable on long-running installations or CI environments.

### API-driven search

```bash
curl -X POST http://127.0.0.1:8000/api/search \
  -H "Content-Type: application/json" \
  -d '{"category":"niches","term":"vintage leather"}'
```

Returns a JSON payload with `results`, `total`, `queries_used` and rich `DiscoveryResult` entries (including the new enrichment fields and `relevance_score`).

The endpoint is protected by configurable SlowAPI rate limiting (default 20 requests per minute). Exceeding the limit returns HTTP 429 with a helpful JSON message. Adjust via the `RATE_LIMIT` environment variable (e.g. `export RATE_LIMIT="60/minute"`).

### Generating dorks via API (new)

```bash
curl -X POST http://127.0.0.1:8000/api/generate_dorks \
  -H "Content-Type: application/json" \
  -d '{"tech":"AcmePayments","category":"payment_gateways","num_dorks":3}'
```

Returns suggested `DorkPattern` objects that can be added to `dorks.json`.

### Querying search history

```bash
curl "http://127.0.0.1:8000/api/history?limit=10"
```

Returns recent searches, result counts and total unique domains persisted in the SQLite store. The `DiscoveryStore` is automatically initialised on app startup and persists across runs.

For comprehensive, ready-to-run `curl` examples of **every** router endpoint (including `/api/analytics`, `/api/schedules` CRUD, `/api/health`, `/api/export`, `/api/domains`, `/api/techs`, `/api/dorks` and more) see [docs/api-examples.md](docs/api-examples.md).

### Browser Extension

A companion cross-browser extension (Chrome, Edge, Firefox) lives in the `extension/` directory. It performs lightweight technology detection on the current page using the same regex signatures as the Python backend (inspired by Wappalyzer). Detected technologies that match the curated dork database are presented in a clean popup UI with **dark mode support** (auto-detects system preference with manual toggle) and **copy buttons** for each dork pattern. One-click "Search" buttons open Google with the exact high-signal dork. The manifest includes `browser_specific_settings` for Firefox and the popup uses cross-browser CSS variables, system fonts and organic styling that renders consistently on all three browsers.

**Installation**

1. **Chrome / Edge**: Open `chrome://extensions/` (or `edge://extensions/`), enable **Developer mode**, click **Load unpacked** and select the `extension` folder.
2. **Firefox**: Navigate to `about:debugging#/runtime/this-firefox`, click **Load Temporary Add-on** and select the `manifest.json` (or any file inside the `extension` folder). The extension will remain until Firefox is restarted.

Visit any site using a known technology (Shopify, Stripe, WooCommerce, etc.) and click the Dork Scout icon in the toolbar.

The extension works completely offline with a bundled copy of signatures and dorks; it will also attempt to call the local Dork Scout API (`/api/dorks`) when the server is running for the freshest patterns (requires the `http://127.0.0.1:8000` host permission).

<details><summary>Exporting results programmatically</summary>

```python
import httpx
resp = httpx.get(
    "http://127.0.0.1:8000/api/export",
    params={"tech": "Stripe", "term": "gift", "format": "csv"}
)
with open("stripe_gift.csv", "wb") as f:
    f.write(resp.content)
```
The endpoint uses the same `get_dorks()` + `SearchClient` flow but limits detection for speed, applies enrichment on a few results, and streams CSV with semicolon-separated tech lists plus the new metadata columns (including `relevance_score`). It is protected by the same SlowAPI rate limit as the search endpoint.

</details>

<details><summary>Extending the dork database</summary>

Community PRs can extend the dork database by placing a `dorks.json` in the project root (or editing `DEFAULT_DORK_DB` in `config.py`). The loader now performs a **deep merge** (new techs/patterns are added; duplicate signatures are skipped) and the database is automatically validated on import by `validate_dork_database()`.

The new `generate_dorks_for_tech()` helper can be used to bootstrap high-quality patterns for technologies that are not yet covered. Validation enforces:
- Pydantic models for every `Category` and `DorkPattern` (the `pattern` field holds the dork string and supports advanced operators)
- Valid engines (google|bing|duckduckgo|baidu|yandex)
- Consistent `tech_to_category` mapping
- Non-empty patterns and known categories

See `tests/test_dorks.py` for the validation test suite. New contributions must pass these checks (and the existing test suite). `get_tech_to_category()` and `get_dorks()` automatically pick up extensions. The `build_query()` helper now always quotes additional terms (single- or multi-word) unless already quoted and explicitly preserves advanced operators.

For adding or improving **technology detection signatures** see the dedicated [guide](docs/contributing-tech-signatures.md).

See [CONFIG.md](CONFIG.md) for a complete guide with examples.

</details>

## 🔧 Configuration

See [CONFIG.md](CONFIG.md) for complete documentation covering all options, supported environment variables (paths, Ollama, SMTP/alert settings), how to extend `dorks.json`, and advanced code-level tweaks in `config.py`.

Key highlights retained from the previous table:
- `DORKS_JSON_PATH` / `dorks.json` for safe community extensions (deep merge + validation)
- `SEARCH_ENGINES`, `OLLAMA_*`, `ALERT_CONFIG`, `DB_PATH`, `BIG_BRAND_KEYWORDS`
- `TECH_SIGNATURES` (detector.py) and relevance scoring
- `build_query()`, `enrich_discovery_results()`, `interactive_discover()` and the new `wizard` + `bulk` + `list` CLI
- The new per-engine cache lives in `DiscoveryStore` (TTL controlled by internal 24-hour constant; can be tuned via SQLite pruning logic).
- `get_alert_config()` returns a deep copy of the alert settings (SMTP, webhook, Telegram) for use by the scheduler, API routes or custom scripts. Environment variables are respected at import time.
- The new `prune` command respects the same `DB_PATH` setting and can be used in Docker volumes or custom DB locations.
- **New rate-limit configuration**: `RATE_LIMIT` (default `"20/minute"`) controls the SlowAPI window for the protected endpoints. Supports all formats recognized by limits (e.g. `"100/hour"`, `"5/second"`). Set via environment variable (`RATE_LIMIT=60/minute`) or `.env` file. The middleware is always active; the limit can be relaxed for heavy automation use-cases.

**Telegram configuration (new)**
- `TELEGRAM_BOT_TOKEN`: Bot token from @BotFather (required for `alert_type: "telegram"`)
- `TELEGRAM_PARSE_MODE`: Defaults to `HTML` (supports bold, italic, links)

When using Docker the `docker-compose.yml` already sets the three most important paths; you only need to edit them if you want a different layout inside the container. Add `TELEGRAM_BOT_TOKEN` to your `.env` or pass it to the container.

## 🧩 Architecture

```mermaid
flowchart TD
    UI[Browser + HTMX] --> Web[web.py routes<br/>index, analytics, /schedules (CRUD + partials)]
    Web --> API[api.py router<br/>/api/search, /api/export, /api/history, /api/generate_dorks, /api/dorks, /api/schedules, /api/analytics]
    API --> Dorks[dorks.py<br/>get_dorks() • build_query() • generate_dorks_for_tech() • get_category_choices() • get_dork_summary()]
    Dorks --> Config[config.py<br/>DORK_DB + SEARCH_ENGINES + OLLAMA_CONFIG + ALERT_CONFIG + DB_PATH + BIG_BRAND_KEYWORDS + RATE_LIMIT]
    API --> Search[search.py<br/>SearchClient.search_with_rate_limit() (Google/Bing/DDG/Baidu/Yandex) + interactive_discover() + bulk_process()]
    Search --> Parser[parse_results() +<br/>BeautifulSoup]
    Parser --> Detector[detector.py<br/>detect_technologies() + enrich_discovery_results()<br/>+ calculate_relevance_score() using free APIs (Wayback + crt.sh)]
    Detector --> Models[models.py<br/>DiscoveryResult + SearchHistory + StoredDomain + ScheduledJob + AlertConfig + AnalyticsSummary]
    API --> Store[store.py<br/>Persistent SQLite layer (DiscoveryStore) — now includes scheduled_jobs + get_tech_distribution() with date/tech filters + indexes on domain/last_seen + per-engine query_cache (24h TTL) + prune_old_data()]
    Store --> DB[(dorkscout.db)]
    Scheduler[scheduler.py<br/>AlertScheduler (APScheduler)] --> Store
    Scheduler --> Search
    Scheduler --> Detector
    Scheduler --> Alerts[send_alert() — smtplib email or async webhook (Slack/Discord/Teams) or Telegram (HTML)]
    API --> Export[CSV/JSON StreamingResponse]
    LLM[Local Ollama] --> Dorks
    EXT[Browser Extension<br/>(extension/)] --> DETECT[Content script<br/>Wappalyzer-style detection]
    EXT --> POPUP[Popup UI<br/>shows detected tech + one-click Google dorks]
    POPUP --> API
    Analytics[Analytics UI + Chart.js<br/>with live date-range + tech filters + new age histogram] --> API
    SchedulesUI[/schedules HTMX UI<br/>live table, CRUD forms, polling] --> Web
    CLI[CLI (main.py)<br/>list + bulk + wizard + stats + schedules + prune subcommands] --> Search
    CLI --> Detector
    CLI --> Models
```
The codebase separates concerns cleanly: `dorks.py` and `config.py` manage the curated database, `search.py` handles async multi-engine queries with noise filtering, `detector.py` adds technology fingerprints (now 180+ signatures) plus domain/SSL enrichment from free sources and the new relevance scoring, `store.py` provides persistent history (now including scheduled jobs and tech-distribution aggregation with filters and performance indexes), `scheduler.py` runs background monitoring with APScheduler, and FastAPI routers (`api.py`, `web.py`) serve both the organic UI and JSON endpoints. All heavy lifting runs in background workers so the HTMX interface stays responsive. The new local-LLM helper lives in `dorks.py` and talks directly to Ollama's REST API. The companion browser extension brings the same detection logic to the browser and surfaces curated dorks instantly. Email alerts use the Python standard library; webhooks are sent asynchronously. The new analytics dashboard pulls live aggregates from the store (with new filter support) and renders them with Chart.js. The new CLI bulk subcommand (in `main.py`) reuses `SearchClient`, `bulk_process()` and `write_csv()` from `search.py` for consistent headless CSV output. The new interactive wizard uses `questionary` for guided prompts and calls `interactive_discover()` (also in `search.py`) for a polished terminal experience that mirrors the web/API behaviour. The new `list` command surfaces the catalog via `get_dork_summary()`. The new `/schedules` UI adds dedicated routes and partial HTML responses for a fully functional, live job manager. The new `stats` command reuses `DiscoveryStore.get_total_unique_domains()` and `get_tech_distribution()` for instant offline analytics. The new `schedules` CLI reuses `DiscoveryStore` and `AlertScheduler` for direct terminal-based CRUD with optional JSON output. The new `prune` command exercises the new `prune_old_data()` store method. The SlowAPI limiter is instantiated once in `config.py` (cached), the exception handler and security middlewares are registered in `main.py:create_app()`, and the two protected endpoints receive the `@limiter.limit()` decorator in `api.py`.

## 📁 Project structure

```text
.
├── Dockerfile                     # Official container build (Python 3.11-slim, uvicorn + scheduler)
├── docker-compose.yml             # Volumes for ./data (db) and ./config (dorks.json, noise list)
├── pyproject.toml                 # Metadata, dependencies, console_scripts entry 'dork-scout'
├── CONFIG.md                      # Complete configuration reference (env vars, dorks.json, advanced options)
├── dorks.json                     # Optional override (merged with DEFAULT_DORK_DB)
├── data/                          # (created by docker compose) persisted SQLite DB
├── config/                        # (created by user) custom dorks.json / noise_domains.txt
├── docs/
│   ├── api-examples.md            # Ready-to-run curl snippets for every /api endpoint
│   ├── contributing-tech-signatures.md  # Guide for adding new TECH_SIGNATURES + regex testing tips
│   ├── notifications.md           # SMTP, webhook, Slack/Discord/Telegram setup & troubleshooting
│   ├── demo.svg
│   └── index.html
├── extension/                     # Companion cross-browser extension (Manifest V3, Firefox-ready)
│   ├── manifest.json
│   ├── popup.html
│   ├── popup.js
│   └── content.js
├── src/dorkscout/
│   ├── main.py                    # create_app() FastAPI factory + run() uvicorn entrypoint (now starts AlertScheduler) + CLI parser with list, bulk, wizard, stats, schedules and prune subcommands
│   ├── config.py                  # DEFAULT_DORK_DB, SEARCH_ENGINES, OLLAMA_CONFIG, ALERT_CONFIG, DB_PATH, load functions
│   ├── models.py                  # Category, DorkPattern, DiscoveryResult, SearchHistory, StoredDomain, ScheduledJob, AlertConfig, AnalyticsSummary (updated with applied_filters)
│   ├── dorks.py                   # load_dorks, get_dorks, build_query, list_all_techs + generate_dorks_for_tech + get_category_choices(), get_tech_choices_for_category() + get_dork_summary()
│   ├── search.py                  # SearchClient (async Google/Bing/DDG/Baidu/Yandex) + parse_results + bulk_process() + interactive_discover() + write_csv()
│   ├── detector.py                # detect_technologies + TECH_SIGNATURES (now 180+ patterns) + async enrichment + relevance scoring
│   ├── store.py                   # Persistent SQLite layer (DiscoveryStore) — now includes scheduled_jobs + get_tech_distribution() + get_total_unique_domains() with date-range and tech filters + indexes on domain and last_seen + per-engine query cache (24h TTL) + prune_old_data()
│   ├── scheduler.py               # AlertScheduler, APScheduler integration, freshness detection + email/webhook/Telegram delivery (new)
│   ├── api.py                     # /api/categories, /api/search (POST), /api/export, /api/history, /api/generate_dorks, /api/dorks, /api/schedules, /api/analytics (now accepts date_from/date_to/tech)
│   └── web.py                     # UI routes serving Jinja2 templates with HTMX (now includes /schedules with live table, CRUD forms and partial HTML responses)
├── examples/
│   ├── discover_payments.py       # Stripe + gift-card example with CSV export
│   ├── niche_books.py             # Product-niche demo exporting unique domains
│   └── document_hunting.py        # New: demonstrates advanced operators for PDFs/contracts/resumes
├── tests/
│   ├── test_dorks.py              # Tests for loading, filtering, query building, validation and LLM helper + new get_category_choices() / get_tech_choices_for_category() / get_dork_summary()
│   └── test_search.py             # Mocked HTML parsing, deduplication, enrichment, store tests and new analytics queries + tests for bulk_process(), is_noise_domain(), CSV output + new filter tests
└── templates/
    ├── index.html                 # Earthy UI with blob cards, Tailwind + HTMX (now includes analytics tab with date-range/tech filters + live Chart.js JS)
    └── schedules.html             # New dedicated HTMX page for job CRUD with live status table
```

## 🧪 Testing

```bash
pytest --cov=src/dorkscout --cov-report=html
```

Coverage is enforced at >=80% (branch coverage) by the CI workflow; an HTML report is generated and uploaded as a workflow artifact for easy review.

The suite (`tests/test_dorks.py`, `tests/test_search.py` and `tests/test_scheduler.py`) covers `load_dorks()`, category/tech filtering, `build_query()` term handling (including automatic quoting and preservation of advanced operators), `parse_results()` with mocked Google/Bing/Baidu/Yandex HTML, noise-domain removal, `detect_technologies()` signature matching (now exercised against the expanded 180+ signature set), the new `enrich_metadata()` / `enrich_discovery_results()` (with mocked HTTP responses), error cases, Pydantic validation and the new `DiscoveryStore` (in-memory mode, record_search, history and unique domains). New tests for `generate_dorks_for_tech()` (with mocked Ollama responses and fallback path) have been added as well as `test_get_dorks_for_documents()` and `test_build_query_with_advanced_operators()`. Store tests now exercise the scheduled_jobs table, add/delete and freshness queries. The analytics test (`test_tech_distribution()`) exercises `get_tech_distribution()` with multi-tech domains. New tests cover `bulk_process()`, `is_noise_domain()`, CSV writing and mocked multi-term execution. **New tests added for `calculate_relevance_score()`** verifying high scores for independent domains and low scores for big-brand domains. **New test added for date-range + tech filters on analytics queries.** The new `tests/test_scheduler.py` adds comprehensive integration tests for the `AlertScheduler` including job scheduling/persistence, fresh domain identification using the store, alert payload construction and delivery for webhook and email, cooldown enforcement, and explicit validation of the `AlertPayload` structure including all enriched `DiscoveryResult` fields. A new test verifies that the performance indexes on `domain` and `last_seen` are created. All CI tests now pass. The new schedules UI is exercised via integration tests that verify partial HTML responses contain expected job rows and that HTMX attributes are present. New tests validate the per-engine cache (hit/miss, TTL expiry, automatic cleanup of stale entries). The new `get_category_choices()` and `get_tech_choices_for_category()` helpers are covered in `test_dorks.py`.

End-to-end tests for the full bulk CLI pipeline (argument parsing, dry-run simulation with zero network I/O, multi-term handling via file or flags, deduplication, tech detection, enrichment, relevance scoring, and CSV output verification with all metadata columns) have been added to `test_search.py`. The new `stats` subcommand is covered with tests for both human-readable output and `--json` mode (using mocked `DiscoveryStore`). Parametrized tests in `test_search.py` now cover all three webhook alert formatters (Slack, Discord, Microsoft Teams), verifying correct payload structure, embedded relevance scores, domain lists, and platform-specific fields for each. New tests cover the `schedules` CLI (list/create/delete with and without `--json` using `CliRunner` and mocked store/scheduler). The new `prune` command and `prune_old_data()` store method are exercised with in-memory SQLite instances, verifying correct deletion counts per table, cutoff date handling, preservation of the domains table and JSON output mode. **New test added exercising the SlowAPI rate limiter on `/api/search` and `/api/export` (uses TestClient + overridden limit to assert 429 responses after threshold).**

**New**: parametrized tests in `test_search.py` now comprehensively exercise the prune CLI (different day thresholds, JSON vs human output) and schedules CRUD from terminal (`list`, `create` with multiple alert types, `delete` with/without `--force`). Mocks ensure fast, isolated runs while verifying output, exit codes and store/scheduler interactions. Comprehensive parametrized unit tests were added for `build_query()` (covering term quoting, multi-word phrases, operator preservation and edge cases), `calculate_relevance_score()` (brand penalization, age weighting, independent vs marketplace domains) and `is_noise_domain()` (noise list matching for marketplaces and big brands).

**Development**

Ruff is used for linting and formatting (see `pyproject.toml` for configuration). Run checks locally with:

```bash
ruff check .
ruff format --check .
```

Or install pre-commit hooks (see `.pre-commit-config.yaml`) to automatically run on commit. The CI workflow runs ruff, mypy and pytest on every push/PR.

## 📍 Roadmap
<!-- roadmap:start -->
- [x] **v0.1.0** — first release: Curated Dorks, Multi-Engine, Niche Explorer, API-less Scan
- [x] Add support for Baidu and Yandex result scraping
- [x] Allow community PRs to extend dork database with validation tests
- [x] Persistent SQLite store for discovered domains with search history
- [x] Add domain age and SSL cert metadata enrichment using free sources
- [x] Implement local LLM helper to generate new dorks for unknown tech
- [x] Create companion browser extension that suggests dorks from Wappalyzer detections
- [x] Add scheduled background jobs with email or webhook alerts for fresh domains
- [x] Build analytics dashboard showing tech distribution graphs across results
- [x] Support advanced operators like filetype:pdf and intitle: for document hunting
- [x] CLI subcommand for bulk list processing and headless CSV output
- [x] Improve fingerprint database with 150+ additional app signatures
- [x] Add relevance scoring that prefers smaller independent sites over big brands
- [x] Add date-range and tech filters to analytics dashboard with live Chart.js updates
- [x] Implement exponential backoff + jitter in SearchClient rate limiting
- [x] Add comprehensive integration tests for scheduler jobs and alert payloads
- [x] Create CONFIG.md with all options, env vars and extension of dorks.json
- [x] Support custom noise-domain blocklist loaded from user config file
- [x] Optimize DiscoveryStore queries with indexes on domain and last_seen
- [x] Add --verbose and --dry-run flags to CLI bulk subcommand with progress bars
- [x] Improve browser extension with dark mode support and dork copy buttons
- [x] Add HTMX web UI at /schedules for CRUD on AlertScheduler jobs with live status and last-run display
- [x] Implement per-engine result cache in DiscoveryStore (TTL 24h) to skip duplicate queries and speed up repeated scans
- [x] Add official Dockerfile + docker-compose.yml with volume for db and config for easy self-hosted deployment
- [x] Support Slack and Discord formatted webhook alerts with embedded domain list and relevance scores
- [x] Extend browser extension to Firefox with updated manifest and cross-browser popup styling
- [x] Add interactive CLI mode (dork-scout wizard) using questionary for guided category/tech/term selection
- [x] Add Chart.js histogram to analytics dashboard showing domain-age distribution with same live filter support
- [x] Write end-to-end tests in test_search.py for full bulk CLI pipeline including dry-run and CSV output verification
- [x] Add Telegram notification support to AlertScheduler with formatted messages and embedded relevance scores
- [x] Implement `dork-scout list` CLI command showing categories, techs and dork counts with optional JSON output
- [x] Add FastAPI middleware for security headers (CSP, HSTS, X-Content-Type-Options) and configurable CORS
- [x] Cache enriched metadata (domain age, SSL) in DiscoveryStore with 7-day TTL to reduce external API calls
- [x] Add `dork-scout stats` CLI subcommand that prints analytics summary (tech distribution, total domains) from the SQLite store
- [x] Write dedicated guide in docs/ for contributing new TECH_SIGNATURES with regex testing tips
- [x] Add configurable per-engine timeouts and custom User-Agent strings via config/env vars
- [x] Expand test_search.py with parametrized tests covering all webhook alert formatters (Slack/Discord/Teams)
- [x] Add configurable API key auth middleware to FastAPI router with env toggle and docs update
- [x] Migrate config.py to Pydantic BaseSettings for validation, type hints and auto-generated CONFIG.md section
- [x] Implement /api/health endpoint returning DB size, scheduler status, cache hits and version
- [x] Add pytest-cov to CI workflow with 80% coverage gate and HTML report artifact
- [x] Create docs/api-examples.md with ready-to-run curl snippets for every router endpoint
- [x] Add proxy (HTTP/SOCKS) support to SearchClient via httpx transport and config var
- [x] Write parametrized unit tests for detector.detect_technologies covering 12 common HTML signatures
- [x] Add memoization with lru_cache to load_dorks/get_dorks helpers and update performance section in README
- [x] Add `dork-scout schedules` CLI subcommand for listing/creating/deleting jobs with JSON output option
- [x] Introduce dedicated Pydantic models for all /api/search and /api/schedules payloads replacing raw dicts
- [x] Add mypy to CI workflow (pyproject.toml + .github) with strict settings and baseline ignore file
- [x] Write new docs/notifications.md covering SMTP, webhook, Slack/Discord/Telegram setup and troubleshooting
- [x] Reuse single AsyncClient with limits in SearchClient for connection pooling and reduced overhead
- [x] Implement `dork-scout prune --older-than DAYS` CLI command + store method to purge old history/metadata
- [x] Add configurable slowapi rate-limit middleware to FastAPI router protecting /api/search and /api/export
- [x] Add parametrized tests in test_search.py exercising new prune CLI and schedule CRUD from terminal
- [x] Implement /api/generate_dorks endpoint with Ollama client, structured prompt templates and fallback handling
- [x] Add full static type hints to src/dorkscout/search.py + store.py then drop both from mypy overrides
- [x] Write parametrized unit tests for build_query, relevance scoring and noise-domain filtering
- [x] Add pagination, offset & limit query params to /api/domains endpoint and matching store method
- [x] Create docs/architecture.md with data-flow diagrams from dork loading through enrichment to alerts
- [x] Add ruff linting + formatting to pyproject.toml, CI workflow and pre-commit config
- [x] Enhance /api/health with per-engine cache hit rates, DB query stats and last-prune timestamp
- [x] Update README quick-start with docker-compose one-liner and latest CLI wizard screenshots

> 🤖 This roadmap is worked through continuously — ideas and PRs welcome!
<!-- roadmap:end -->

## 🤝 Contributing

Contributions are warmly welcomed! Whether it's a new dork pattern, improved signature, UI tweak or bug fix, please read [CONTRIBUTING.md](https://github.com/ajendras/dorking-scout/blob/main/CONTRIBUTING.md) and follow our [CODE_OF_CONDUCT.md](https://github.com/ajendras/dorking-scout/blob/main/CODE_OF_CONDUCT.md). We label good-first-issue PRs to help newcomers get started.

For adding or refining technology detection signatures, consult the new [dedicated guide](docs/contributing-tech-signatures.md) which includes detailed regex testing tips, validation workflow and PR checklist.

## 📄 License

MIT License — see [LICENSE](LICENSE) for details.

<!-- footer:start -->
<div align="center">

### ⭐ Star history

<a href="https://star-history.com/#ajendras/dorking-scout&Date"><img src="https://api.star-history.com/svg?repos=ajendras/dorking-scout&type=Date" alt="Star history" width="600"></a>

If **Dork Scout** saves you time, a ⭐ helps others find it.

Made with ❤️ by [Ajendra](https://ajendra.info)

<img src="https://capsule-render.vercel.app/api?type=waving&color=0:c56a3b,100:6f8a5e&height=120&section=footer" width="100%" alt="">

</div>
<!-- footer:end -->
