# Dork Scout API Examples

This document contains **ready-to-run** `curl` snippets for **every endpoint** defined in the FastAPI router (`src/dorkscout/api.py`).

All examples assume the server is running locally on the default port.  
**Base URL:** `http://127.0.0.1:8000`

**Notes**
- API key authentication is **disabled by default**. If you have enabled it (`ENABLE_API_KEY_AUTH=true` and `DORKSCOUT_API_KEY=...`), add `-H "X-API-Key: your-key"` (or `?api_key=your-key`) to every request.
- Install `jq` (`brew install jq` or `apt install jq`) for pretty-printed JSON output.
- Some endpoints (search, generate_dorks, analytics with filters) may take a few seconds.
- Ollama must be running locally (`ollama serve`) for the `/generate_dorks` endpoint.
- The `/schedules` endpoints interact with the persistent `AlertScheduler` and SQLite store.
- All responses are valid JSON (except binary CSV downloads).

## GET /api/categories

List all curated categories with metadata.

```bash
curl -s http://127.0.0.1:8000/api/categories | jq
```

## POST /api/search

Run a multi-engine dork search, perform lightweight detection, enrich results, persist to the store and return `DiscoveryResult` objects.

```bash
curl -s -X POST http://127.0.0.1:8000/api/search \
  -H "Content-Type: application/json" \
  -d '{
    "category": "payment_gateways",
    "term": "coffee shop"
  }' | jq
```

Using a specific technology (instead of category):

```bash
curl -s -X POST http://127.0.0.1:8000/api/search \
  -H "Content-Type: application/json" \
  -d '{
    "tech": "Stripe",
    "term": "gift cards"
  }' | jq
```

## GET /api/export

Export results as CSV or JSON (includes enrichment metadata and relevance scores).

**CSV export:**

```bash
curl -s "http://127.0.0.1:8000/api/export?tech=Shopify&term=books&format=csv" \
  -o dorkscout_export.csv
ls -lh dorkscout_export.csv
```

**JSON export:**

```bash
curl -s "http://127.0.0.1:8000/api/export?category=niches&term=vintage&format=json" | jq
```

## GET /api/history

Recent searches and total unique domains from the SQLite store.

```bash
curl -s "http://127.0.0.1:8000/api/history?limit=10" | jq
```

## GET /api/domains

List persisted unique domains (optionally filtered by technology).

```bash
curl -s "http://127.0.0.1:8000/api/domains?limit=20&tech=Stripe" | jq
```

## GET /api/techs

All technologies that have associated dorks (useful for UI dropdowns).

```bash
curl -s http://127.0.0.1:8000/api/techs | jq
```

## GET /api/dorks

Return curated dork patterns for a technology (used by the browser extension).

```bash
curl -s "http://127.0.0.1:8000/api/dorks?tech=Shopify" | jq
```

List all techs when no `tech` parameter is given:

```bash
curl -s http://127.0.0.1:8000/api/dorks | jq
```

## POST /api/generate_dorks

Generate new dork patterns using the local LLM (Ollama must be running).

```bash
curl -s -X POST http://127.0.0.1:8000/api/generate_dorks \
  -H "Content-Type: application/json" \
  -d '{
    "tech": "AcmePayments",
    "category": "payment_gateways",
    "num_dorks": 4
  }' | jq
```

## GET /api/analytics

Aggregated analytics (tech distribution, top techs, age histogram data). Supports live filters.

```bash
curl -s "http://127.0.0.1:8000/api/analytics?date_from=2024-01-01&date_to=2024-12-31&tech=Stripe,Shopify" | jq
```

Without filters:

```bash
curl -s http://127.0.0.1:8000/api/analytics | jq
```

## GET /api/schedules

List all scheduled monitoring jobs.

```bash
curl -s http://127.0.0.1:8000/api/schedules | jq
```

## POST /api/schedules

Create a new scheduled job (persisted + registered with APScheduler).

```bash
curl -s -X POST http://127.0.0.1:8000/api/schedules \
  -H "Content-Type: application/json" \
  -d '{
    "name": "New Stripe coffee shops",
    "tech": "Stripe",
    "term": "coffee",
    "interval_hours": 6,
    "alert": {
      "alert_type": "webhook",
      "target": "https://httpbin.org/post"
    }
  }' | jq
```

**Telegram example** (after setting `TELEGRAM_BOT_TOKEN`):

```bash
curl -s -X POST http://127.0.0.1:8000/api/schedules \
  -H "Content-Type: application/json" \
  -d '{
    "name": "Fresh Shopify stores",
    "tech": "Shopify",
    "term": "books",
    "interval_hours": 12,
    "alert": {
      "alert_type": "telegram",
      "target": "123456789"
    }
  }' | jq
```

## DELETE /api/schedules/{job_id}

Delete a scheduled job (remove from store and scheduler). Replace `JOB-ID-HERE` with a real UUID from `/api/schedules`.

```bash
curl -s -X DELETE http://127.0.0.1:8000/api/schedules/JOB-ID-HERE | jq
```

## GET /api/health

Operational health metrics (DB size, scheduler status, cache stats, version).

```bash
curl -s http://127.0.0.1:8000/api/health | jq
```

## Using API Key Authentication (when enabled)

```bash
curl -s -H "X-API-Key: your-secret-key" http://127.0.0.1:8000/api/health | jq
```

Or via query parameter:

```bash
curl -s "http://127.0.0.1:8000/api/health?api_key=your-secret-key" | jq
```

These snippets are kept up-to-date with the router implementation, models (`DiscoveryResult`, `ScheduledJob`, `AnalyticsSummary`, etc.) and the persistent `DiscoveryStore`. They can be copied directly into scripts, documentation or Postman collections.

---
**See also:** [README.md](../README.md#api-driven-search), [CONFIG.md](../CONFIG.md) and the live UI at `/analytics` and `/schedules`.
