# Dork Scout Architecture

**Detailed data-flow diagrams** from curated dork loading through multi-engine search, tech detection, enrichment, persistence and scheduled alerts.

Dork Scout is a self-contained OSINT and market-intelligence tool that surfaces high-signal domains using curated Google-style dorks, lightweight fingerprinting, free metadata enrichment and background monitoring with notifications. The architecture emphasizes performance (memoization, per-engine caching, SQLite indexes), safety (rate limiting, noise-domain filtering, exponential backoff) and extensibility (custom `dorks.json`, LLM dork generation, pluggable alerts).

All core logic lives in the `src/dorkscout/` package. The web UI, CLI, browser extension, scheduler and API share the same underlying modules.

## High-Level Component Diagram

```mermaid
flowchart TD
    subgraph Input ["Input Layers"]
        UI[Browser UI + HTMX]
        CLI[CLI (Typer): wizard, bulk, list, stats, schedules, prune]
        EXT[Browser Extension]
        API[FastAPI Routers (api.py, web.py)]
    end

    subgraph Core ["Core Pipeline"]
        D[dorks.py<br/>load_dorks / get_dorks / build_query / generate_dorks_for_tech]
        S[search.py<br/>SearchClient + interactive_discover + bulk_process]
        DET[detector.py<br/>detect_technologies + enrich_discovery_results + calculate_relevance_score]
        ST[store.py<br/>DiscoveryStore (SQLite)]
        SCH[scheduler.py<br/>AlertScheduler (APScheduler)]
    end

    subgraph Data ["Data & Config"]
        CFG[config.py<br/>Pydantic Settings + DEFAULT_DORK_DB + TECH_SIGNATURES + ALERT_CONFIG]
        DB[(dorkscout.db<br/>domains, search_history, scheduled_jobs, query_cache, metadata_cache)]
        DORKS[dorks.json<br/>(optional, deep-merged)]
    end

    subgraph External ["External Services"]
        ENG[Search Engines<br/>(Google, Bing, DDG, Baidu, Yandex)]
        WB[Wayback Machine CDX]
        CRT[crt.sh CT logs]
        OLL[Ollama (local LLM)]
        NOTIF[SMTP / Webhooks / Telegram Bot API]
    end

    UI --> API
    CLI --> Core
    EXT --> DET & D
    API --> Core

    D --> CFG & DORKS
    S --> D & ENG & ST
    DET --> S & CFG & WB & CRT
    ST --> DB
    SCH --> S & DET & ST & NOTIF
    Core --> CFG
    S --> OLL
```

## Primary Data Flow: Dork Loading → Enrichment → Alerts

```mermaid
flowchart TD
    Start[User / Schedule triggers discovery] --> LoadD[Load &amp; Cache Dorks]
    LoadD --> BuildQ[build_query() → quoted term + operators]
    BuildQ --> Search[SearchClient.search_with_rate_limit()]
    Search --> Parse[parse_results() + BeautifulSoup]
    Parse --> Noise[is_noise_domain() filter]
    Noise --> Sample[Sample 3-5 domains for full scan]
    Sample --> Detect[detect_technologies() — 180+ regexes on HTML/headers]
    Detect --> Relevance[calculate_relevance_score()<br/>BIG_BRAND_KEYWORDS penalty + age bonus]
    Relevance --> Enrich[enrich_discovery_results() — async]
    Enrich --> WB[Wayback Machine CDX API<br/>(domain age)]
    Enrich --> CRT[crt.sh CT logs<br/>(SSL issuer, validity)]
    Enrich --> CacheMeta[metadata_cache (7-day TTL)]
    CacheMeta --> Results[DiscoveryResult[] sorted by relevance_score]
    Results --> Store[DiscoveryStore.record_search() + upsert_domains()]
    Store --> QueryCache[query_cache (per-engine, 24h TTL)]
    Store --> DB[(SQLite with indexes on domain, first_seen, last_seen)]

    Store --> Fresh{Fresh domains since last_alerted?}
    Fresh -->|Yes| Scheduler[AlertScheduler]
    Scheduler --> APS[APScheduler background job]
    APS --> Alert[send_alert() — Email / Webhook (Slack/Discord/Teams) / Telegram]
    Alert --> Notify[Formatted payload with top 8 results,<br/>relevance scores, tech, age]
    Notify --> Update[Update last_alerted timestamp]

    classDef cache fill:#e0f2e9,stroke:#4a7043
    class QueryCache,CacheMeta cache
```

## Detailed Sequence Diagram (Interactive / Scheduled Discovery)

```mermaid
sequenceDiagram
    participant User
    participant API as API / CLI / Scheduler
    participant D as dorks.py
    participant S as search.py
    participant Det as detector.py
    participant Store as store.py
    participant Ext as External (Engines, Wayback, crt.sh)

    User->>API: search(term, tech/category) or scheduled tick
    API->>D: get_dorks(tech=..., category=...)
    D->>D: load_dorks() [lru_cache(maxsize=1)]
    D->>CFG: deep-merge DEFAULT_DORK_DB + dorks.json
    D-->>API: List[DorkPattern] (validated)

    API->>S: interactive_discover(...) or bulk_process(...)
    S->>S: build_query() — preserves operators, always quotes term
    S->>S: SearchClient (single reused AsyncClient with limits)
    S->>Ext: HTTP GET each engine with exponential backoff + jitter
    Ext-->>S: HTML
    S->>S: parse_results() → candidate domains
    S->>S: filter_noise_domains() using noise_domains.txt + BIG_BRAND_KEYWORDS
    S->>Det: detect_technologies(html) for sampled results
    Det->>Det: TECH_SIGNATURES regex matching (180+)
    Det-->>S: tech list per domain

    S->>Det: enrich_discovery_results(results[:5])
    Det->>Ext: GET Wayback CDX &amp; crt.sh (cached 7 days)
    Ext-->>Det: age_days, ssl_issuer, ssl_valid_to
    Det->>Det: calculate_relevance_score() — penalize brands, reward independent sites
    Det-->>S: enriched DiscoveryResult (with relevance_score, timestamps)

    S->>Store: record_search(...) + upsert_domains()
    Store->>Store: per-engine query_cache hit check (24h TTL)
    Store->>DB: INSERT/UPDATE with indexes (domain, first_seen, last_seen)
    Store-->>API: final results (deduplicated, sorted by score)

    alt Scheduled Job (AlertScheduler)
        Store->>Store: get_fresh_domains(job.last_alerted)
        Store-->>SCH: new domains only
        SCH->>S: re-run lightweight discovery
        SCH->>Det: enrich top results
        SCH->>Store: update last_alerted
        SCH->>Notify: send_alert(AlertPayload) — smtplib / httpx / Telegram HTML
    end

    API-->>User: JSON / CSV / UI update / terminal output
```

## Sub-Flows

### 1. Dork Database Loading & Extension

```mermaid
flowchart LR
    DEFAULT[config.py: DEFAULT_DORK_DB] --> Merge[Deep merge]
    JSON[dorks.json (user-provided)] --> Merge
    Merge --> Validate[validate_dork_database() — Pydantic + engine/category checks]
    Validate --> Cache[lru_cache on load_dorks() &amp; get_dorks()]
    Cache --> LLM[generate_dorks_for_tech() — Ollama prompt → JSON → Pydantic]
    Cache --> Consumers[get_category_choices(), get_tech_choices_for_category(), get_dork_summary(), browser extension]
```

### 2. Query Cache & Rate Limiting

```mermaid
flowchart TD
    Query[Exact query + engine] --> Hash[MD5 cache key]
    Hash --> Check{query_cache table?}
    Check -->|Hit &amp; not expired| Return[Return cached JSON list]
    Check -->|Miss or stale| Execute[SearchClient → engines]
    Execute --> Parse[parse_results]
    Parse --> StoreCache[store.save_to_query_cache(key, results, ttl=24h)]
    StoreCache --> Prune[Automatic cleanup of expired entries on access]
    Rate[SlowAPI limiter (20/minute default on /api/search &amp; /api/export)] --> Execute
```

### 3. Analytics & Persistence Aggregation

```mermaid
flowchart LR
    Store[DiscoveryStore] --> Indexes[SQLite indexes on first_seen, last_seen, domain]
    Indexes --> Filters[get_tech_distribution(date_from, date_to, tech)]
    Filters --> Agg[JSON tech arrays + GROUP BY + date filtering]
    Agg --> Charts[Analytics UI (Chart.js pie, bar, age histogram)]
    Store --> Prune[prune_old_data(days) — keeps domains table]
```

### 4. Alert Delivery

```mermaid
flowchart TD
    Fresh[Fresh domains identified] --> Payload[AlertPayload with top 8 DiscoveryResult]
    Payload --> Formatter[formatters for Slack, Discord, Teams, Email, Telegram HTML]
    Formatter --> Channel{alert_type}
    Channel --> Email[smtplib + TLS]
    Channel --> Webhook[async httpx POST with rich embed]
    Channel --> Telegram[Telegram Bot API with parse_mode=HTML]
    Webhook --> Cooldown[Respect last_alerted to avoid spam]
```

## Key Design Decisions & Performance Features

* **Memoization**: `load_dorks()` (maxsize=1) and `get_dorks()` (maxsize=64) ensure the JSON database is parsed only once per process.
* **Per-engine query cache**: 24-hour TTL in SQLite prevents duplicate engine calls across UI, CLI, scheduler and repeated API usage.
* **Metadata cache**: 7-day TTL for Wayback and crt.sh results.
* **Indexes**: `domain`, `first_seen`, `last_seen` for sub-millisecond freshness and analytics queries.
* **Rate limiting**: Exponential backoff + jitter in `SearchClient`; SlowAPI middleware on heavy API endpoints.
* **Deduplication**: Second-level domain normalization + `noise_domains.txt` + brand keyword list.
* **Relevance scoring**: Heuristic (0-100) that penalizes marketplaces and rewards independent, aged domains.
* **Async everywhere**: `httpx.AsyncClient` (reused), APScheduler background jobs, FastAPI background tasks so HTMX UI stays responsive.
* **Extensibility**: `dorks.json` deep merge, Pydantic validation, Ollama helper for new tech, pluggable alert backends.
* **Browser Extension**: Bundled signatures + optional live `/api/dorks` call; works offline.

## Deployment View

* **Docker**: `Dockerfile` + `docker-compose.yml` with volumes for `./data` (SQLite) and `./config` (`dorks.json`, `noise_domains.txt`).
* **Standalone**: `pip install -e .` + `dork-scout serve` or any CLI subcommand.
* **Persistence**: Single SQLite file (`DB_PATH` configurable). All history, cache, schedules and accumulated unique domains survive restarts.
* **Security**: Optional API-key middleware, SlowAPI rate limits, security headers (CSP, HSTS) added in `main.py:create_app()`.

For implementation details see the docstrings and comments in:
- `src/dorkscout/config.py`
- `src/dorkscout/dorks.py`
- `src/dorkscout/search.py`
- `src/dorkscout/detector.py`
- `src/dorkscout/store.py`
- `src/dorkscout/scheduler.py`
- `src/dorkscout/models.py`
- `src/dorkscout/api.py` / `web.py`

The diagrams above are kept in sync with the codebase. Updates to flows (new cache layers, additional alert channels, filter support on analytics) should be reflected here.

Last updated: matches v0.1.0 feature set including scheduled alerts, per-engine cache, relevance scoring, analytics filters, CLI subcommands and browser extension.
