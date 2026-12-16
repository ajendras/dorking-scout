# Dork Scout Configuration

Dork Scout is configured primarily through environment variables (or a `.env` file). The core configuration class was migrated to **Pydantic `BaseSettings`** providing:

- Automatic validation and type coercion
- Rich type hints and IDE support
- Clear error messages on misconfiguration
- Support for nested settings via double-underscore syntax (`DORKSCOUT_OLLAMA__URL`)
- Auto-generated documentation (this section is kept in sync with the model)

## Auto-generated Configuration Reference
Generated from `DorkScoutSettings` (Pydantic `BaseSettings`). All fields support validation, type coercion and environment variables.

| Setting | Environment Variable | Type | Default | Description |
|---------|----------------------|------|---------|-------------|
| `dorks_json_path` | `DORKSCOUT_DORKS_JSON_PATH` | `Path` | `/app/dorks.json` | Path to optional dorks.json that is deep-merged with built-in defaults. New techs and patterns are added; duplicates are skipped. |
| `db_path` | `DORKSCOUT_DB_PATH` | `Path` | `/app/dorkscout.db` | Path to SQLite database (history, domains, schedules, cache) |
| `noise_blocklist_path` | `DORKSCOUT_NOISE_BLOCKLIST_PATH` | `Path` | `/app/noise_domains.txt` | Path to custom noise domain blocklist (one domain per line). Used for deduplication. |
| `metadata_ttl_days` | `DORKSCOUT_METADATA_TTL_DAYS` | `int` | `7` | TTL (days) for cached domain age / SSL metadata |
| `enable_api_key_auth` | `DORKSCOUT_ENABLE_API_KEY_AUTH` | `bool` | `False` | Enable API key protection on all /api/* endpoints |
| `api_key` | `DORKSCOUT_API_KEY` | `str` | `change-this-to-a-secure-random-key-32-chars-min` | Secret key required when API auth is enabled |
| `ollama` | `DORKSCOUT_OLLAMA` | `OllamaSettings` | `<factory>` | Configuration for local Ollama LLM helper |
| `alert` | `DORKSCOUT_ALERT` | `AlertSettings` | `<factory>` | Configuration for email, webhook and Telegram alerts |
| `big_brand_keywords` | `DORKSCOUT_BIG_BRAND_KEYWORDS` | `List` | `['amazon', 'etsy', ...]` | Keywords that penalize relevance score for large marketplaces/brands |
| `search_engines` | `DORKSCOUT_SEARCH_ENGINES` | `List` | `['google', 'bing', 'duckduckgo', 'baidu', 'yandex']` | Ordered list of search engines to query |

**Nested settings** (example): `DORKSCOUT_OLLAMA__URL`, `DORKSCOUT_ALERT__SMTP__HOST`, `DORKSCOUT_ALERT__TELEGRAM__BOT_TOKEN`.

See `Settings` class in `src/dorkscout/config.py` for full model and validators.

## Docker / Volume Layout
When using Docker (`docker compose up`) the following volumes are mounted:

- `./data` → persisted SQLite (`dorkscout.db`)
- `./config` → place `dorks.json` or `noise_domains.txt` here; they will be picked up automatically because the container sets `DORKS_JSON_PATH=/config/dorks.json` etc.

Example `.env` placed in project root (or passed to container):

```env
DORKSCOUT_DB_PATH=/data/dorkscout.db
DORKSCOUT_DORKS_JSON_PATH=/config/dorks.json
DORKSCOUT_NOISE_BLOCKLIST_PATH=/config/noise_domains.txt
DORKSCOUT_METADATA_TTL_DAYS=14
DORKSCOUT_ENABLE_API_KEY_AUTH=true
DORKSCOUT_API_KEY=super-secret-key-32-chars-minimum
DORKSCOUT_OLLAMA__MODEL=llama3.2
TELEGRAM_BOT_TOKEN=123456:ABC...   # used by scheduler (not prefixed)
SMTP_HOST=smtp.example.com
SMTP_USER=alerts@example.com
SMTP_PASSWORD=your-smtp-password
```

## Extending the Dork Database (`dorks.json`)

Create a `dorks.json` (or place it in the mounted config directory) with the following structure. It is **deep-merged** with the built-in `DEFAULT_DORK_DB`.

```json
{
  "categories": {
    "payment_gateways": {
      "name": "Payment Gateways",
      "description": "Custom payment processors",
      "techs": {
        "NewPay": {
          "dorks": [
            {"pattern": "\"newpay checkout\"", "engine": "google"},
            {"pattern": "newpay.com/pay", "engine": "bing"}
          ]
        }
      }
    }
  },
  "tech_to_category": {
    "NewPay": "payment_gateways"
  }
}
```

After adding a file, restart the server (or call `/api/dorks`). The new tech will appear in `dork-scout list`, the UI, and `get_dorks(tech="NewPay")`. All patterns are validated with `DorkPattern` and `Category` Pydantic models on load.

## Alert Configuration

The scheduler uses the `alert` section. Supported alert types:

- **email** – uses SMTP settings above. Set `alert_type: "email"`, `target: "you@example.com"`.
- **webhook** – POSTs JSON to the supplied URL. Slack/Discord/Teams formatters are built-in.
- **telegram** – requires `TELEGRAM_BOT_TOKEN` environment variable and `alert_type: "telegram"`, `target: "chat-id"`.

Example scheduled job payload (POST to `/api/schedules`):

```json
{
  "name": "New Stripe shops",
  "tech": "Stripe",
  "term": "coffee",
  "interval_hours": 6,
  "alert": {
    "alert_type": "telegram",
    "target": "123456789"
  }
}
```

## Advanced / Code-level Tweaks

- `BIG_BRAND_KEYWORDS` – edit the list in `config.py` (or override via env as JSON) to change relevance scoring penalties.
- `SEARCH_ENGINES` / per-engine timeouts and User-Agents are fully configurable via the `engine_configs` dict.
- The `Settings` instance is available as `from dorkscout.config import settings`. You can subclass it for custom deployments.

All changes are validated at import time. Invalid configuration raises clear `ValidationError` messages.

For more on contributing new signatures see [docs/contributing-tech-signatures.md](docs/contributing-tech-signatures.md).
