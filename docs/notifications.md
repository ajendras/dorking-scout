# Notifications & Alerts

Dork Scout's `AlertScheduler` (powered by APScheduler) runs persistent background jobs that execute curated dork searches on a configurable interval. When **fresh** domains (never before seen in the SQLite store) are discovered, the system enriches them with metadata, stores them, and delivers a notification.

Supported alert types:
- **Email** via SMTP (with TLS)
- **Webhook** (Slack, Discord, Microsoft Teams, or generic JSON)
- **Telegram** (HTML-formatted messages with embedded relevance scores, tech lists, and domain links)

Only domains that pass deduplication, relevance scoring, and noise filtering trigger alerts. The scheduler respects rate limits, uses the same `DiscoveryStore` cache, and updates `last_alerted` after a successful delivery.

Detailed setup, examples, and troubleshooting are provided below. Also see the [Scheduled jobs section](../README.md#scheduled-background-jobs-with-alerts-new) and [CONFIG.md](../CONFIG.md).

## SMTP / Email Setup

### 1. Configure the SMTP server

The settings live in `src/dorkscout/config.py` (inside the `Settings` Pydantic model) or can be overridden via environment variables using the nested syntax (`ALERT_CONFIG__SMTP__HOST=...`).

```python
# Inside the default ALERT_CONFIG dict (or via .env / env vars)
"smtp": {
    "enabled": True,
    "host": "smtp.gmail.com",
    "port": 587,
    "username": "alerts@yourdomain.com",
    "password": "your-app-password",
    "from_email": "dorkscout-alerts@yourdomain.com",
    "use_tls": True
}
```

**Gmail / Google Workspace**
- Enable 2-Factor Authentication.
- Generate an [App Password](https://myaccount.google.com/apppasswords).
- Never use your regular account password.
- Set `from_email` to the authenticated Gmail address.

**Other providers**
- Outlook / Office 365: `host=smtp.office365.com`, `port=587`, `use_tls=true`
- SendGrid: use your SendGrid SMTP credentials and host `smtp.sendgrid.net`
- AWS SES, Mailgun, etc.: adjust host/port/auth as documented by the provider.

### 2. Create a schedule that uses email

Via the Schedules UI (`/schedules`), the CLI, or the API:

```bash
dork-scout schedules create \
  --name "New Stripe coffee shops" \
  --tech Stripe \
  --term coffee \
  --interval-hours 6 \
  --alert-type email \
  --target you@example.com
```

The `target` field becomes the recipient address. Multiple recipients are not supported in a single job (create separate jobs if needed).

### 3. Testing

- Use the **Run Now** button in the Schedules UI.
- Watch the server console for logs (`INFO: Alert sent to you@example.com`).
- Check spam/junk folders.

## Webhook Setup

Webhooks are POSTed asynchronously with a rich JSON payload containing the list of fresh `DiscoveryResult` objects (sorted by `relevance_score`).

### Slack

1. Create a Slack App at https://api.slack.com/apps.
2. Enable **Incoming Webhooks**.
3. Create a new webhook for a channel and copy the URL (`https://hooks.slack.com/services/T.../B.../...`).
4. Create the job with `alert_type: "webhook"` and the URL as `target`.

The formatter automatically uses Slack block/attachment layout with:
- Bold domain list with links
- Relevance score badges (green/orange/red)
- Technology pills
- Domain age and timestamp

### Discord

1. In your Discord server, go to **Channel settings → Integrations → Webhooks → New Webhook**.
2. Copy the webhook URL.
3. Use the same `alert_type: "webhook"`. Dork Scout detects `discord.com` in the URL and sends an embed with thumbnail, color, and fields.

### Microsoft Teams

Set the global format or rely on auto-detection:

```python
"webhook": {
    "enabled": True,
    "format": "teams"
}
```

Teams expects an Adaptive Card payload; the formatter produces a compatible message with fact sets and actionable links.

### Generic / Custom Webhook

Any endpoint that accepts `POST` + `Content-Type: application/json`. The payload shape is always:

```json
{
  "title": "Dork Scout Alert: New Stripe coffee shops",
  "message": "3 new high-relevance domains found",
  "count": 3,
  "tech": "Stripe",
  "term": "coffee",
  "results": [
    {
      "domain": "independentcoffee.example.com",
      "url": "https://independentcoffee.example.com",
      "tech": ["Stripe", "Shopify"],
      "relevance_score": 94,
      "domain_age_days": 127,
      "first_seen": "2024-12-01T10:00:00Z"
    }
  ],
  "timestamp": "2024-12-18T14:30:00Z"
}
```

You can set a custom User-Agent or headers by extending `scheduler.py`.

## Telegram Setup

1. Open [@BotFather](https://t.me/botfather) and send `/newbot`.
2. Choose a display name and username. Copy the token (format `123456:ABC-DEF...`).
3. Set the environment variable (respected by `get_alert_config()`):

```bash
export TELEGRAM_BOT_TOKEN="123456:ABC-DEF1234ghIkl-zyx57W2v1u123ew11"
```

Add it to your `.env` file or Docker `environment` section.

4. Obtain a chat ID:
   - Message your new bot directly.
   - Forward a message from the bot to [@userinfobot](https://t.me/userinfobot).
   - For channels/groups, add the bot as administrator and use the channel ID (usually negative, e.g. `-1001234567890`).

5. Create the job:

```bash
dork-scout schedules create \
  --name "New Stripe coffee shops" \
  --tech Stripe \
  --term coffee \
  --interval-hours 6 \
  --alert-type telegram \
  --target "-1001234567890"
```

Messages use `parse_mode=HTML` and include:
- Hyperlinked **bold** domain names
- Relevance score (emoji + number)
- Detected technologies
- Domain age
- Short title preview when available

Only the top 8 results are sent to respect Telegram's ~4096 character limit.

## Troubleshooting

### No alerts received

- Confirm **fresh** domains were found (`dork-scout stats` or check the `domains` table).
- Verify the job is `is_active: true` (`dork-scout schedules list --json`).
- Check `last_alerted` vs. `last_run` in the `scheduled_jobs` table.
- Run the server in foreground (`dork-scout serve`) and watch for log output.
- Use `--verbose` with the CLI or enable debug logging.

### SMTP problems

- `ConnectionRefusedError` / timeout: Wrong host, port, or firewall. Gmail: 587 (STARTTLS).
- `535 Authentication failed`: Use an App Password (Gmail) or correct credentials.
- `SSL: CERTIFICATE_VERIFY_FAILED`: Ensure system CA certificates are installed (`apt install ca-certificates` or equivalent). Do **not** disable verification in production.
- Emails land in spam: Use a proper `from_email` with SPF/DKIM, or switch to a transactional provider.

### Webhook problems

- HTTP 4xx/5xx: Test the URL manually with curl (see example below).
- Slack "invalid webhook URL": The integration may have been revoked; recreate it.
- Discord embed not appearing: Ensure the webhook has "Embed links" permission.
- Payload too large: Reduce `MAX_RESULTS_PER_ALERT` in `scheduler.py` (default 8-10).

```bash
# Quick webhook test
curl -X POST \
  -H "Content-Type: application/json" \
  -d '{"text": "Test message from Dork Scout"}' \
  https://hooks.slack.com/services/YOUR/WEBHOOK/URL
```

### Telegram problems

- `Unauthorized`: Token is invalid or revoked. Regenerate with BotFather.
- `Bad Request: chat not found`: The bot has never interacted with that chat ID. Send it a `/start` message first.
- `Message is too long`: The formatter already limits to top 8 results; reduce further or strip fields in `_format_telegram_message()`.
- HTML rendering issues: Avoid raw `<`/`>` in domain names (extremely rare).

### Docker-specific issues

Add variables to `docker-compose.yml`:

```yaml
services:
  dorkscout:
    environment:
      - TELEGRAM_BOT_TOKEN=...
      - ALERT_CONFIG__SMTP__ENABLED=true
      - ALERT_CONFIG__SMTP__HOST=smtp.gmail.com
      - ALERT_CONFIG__SMTP__USERNAME=...
      - ALERT_CONFIG__SMTP__PASSWORD=...
```

Restart with `docker compose up -d`. The `./data` volume persists jobs; logs are visible with `docker compose logs -f`.

### General / Advanced debugging

- The `DiscoveryStore` records `last_error` (if the column exists) on failure.
- Check APScheduler job status in the `/schedules` UI (live table refreshes every 30 s).
- Test a single alert programmatically:

```python
from dorkscout.scheduler import send_alert
from dorkscout.models import ScheduledJob, AlertConfig, DiscoveryResult

# construct a test job and dummy results, then call send_alert(...)
```

- Extend formatting logic in `src/dorkscout/scheduler.py` (`_format_slack_payload`, `_format_telegram_message`, etc.).
- Add new alert types by updating the `if alert_type == ...` branches and the `AlertConfig` Pydantic model.

### Logging & Monitoring

Run with `LOG_LEVEL=DEBUG` or watch the uvicorn output. The `/api/health` endpoint reports scheduler status. Combine with an external monitoring tool (UptimeRobot, Healthchecks.io) that pings the health endpoint.

For feature requests (e.g. SMS via Twilio, Mattermost support, digest mode), open a GitHub issue or submit a PR. All contributions must pass the existing test suite (`tests/test_scheduler.py` covers alert payload construction for every formatter).

---
**Last updated:** 2024-12-18
