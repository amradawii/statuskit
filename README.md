# StatusKit

StatusKit is a Django uptime monitoring and public status page application for small teams. It checks websites, APIs, SSL certificates and TCP ports every minute, opens incidents after confirming failures, emails your team, and keeps customers informed at `/s/<slug>/`.

## Screenshots

### Landing Page
![StatusKit public landing page](docs/screenshots/landing.png)

### Monitors Overview
![StatusKit dashboard monitors overview](docs/screenshots/dashboard.png)

### Monitor Detail & Response Time Chart
![StatusKit monitor detail with SVG response time chart and recent checks](docs/screenshots/monitor-detail.png)

### Public Status Page
![StatusKit public status page with 90-day uptime bars and incident updates](docs/screenshots/status-page.png)

## Features

- **Four monitor types:** HTTP/HTTPS status checks, page keyword presence/absence, SSL certificate validity and expiry, and TCP port connectivity at 1, 3, 5 or 15-minute intervals.
- **Plain-English diagnostics:** Translates DNS failures, connection refusals, timeouts, redirect loops, unexpected statuses and TLS errors (expired, wrong host, untrusted) into readable causes.
- **No false alarms:** Requires two consecutive failures (with an immediate 20-second confirmation re-check) before marking a monitor down or opening an incident.
- **Team email alerts:** Sends plain-text and HTML alerts once per state change (down and recovered) plus SSL expiry warnings at 14, 7 and 1 days before expiry, deduplicated in PostgreSQL.
- **Time-based uptime & daily rollups:** Calculates uptime by time rather than check count, excludes scheduled maintenance and paused periods, retains raw checks for 30 days and keeps daily rollups forever.
- **Public status pages (`/s/<slug>/`):** Grouped public components, 90-day uptime bars backed by daily rollups, incident update timelines (`Investigating` -> `Identified` -> `Monitoring` -> `Resolved`), scheduled maintenance, double opt-in email subscriptions with signed tokens, and team branding (PNG/JPEG/WebP logo upload and WCAG AA contrast-checked accent colour).
- **Multi-tenant & hardened:** Organization-scoped queries everywhere, connect-time SSRF IP pinning via a custom `httpcore` backend, and Redis-backed rate limiting on login, signup and public subscribe endpoints.

## How Checks and Incidents Work

```mermaid
flowchart LR
    Beat["Celery Beat (every 10 s)"] --> Dispatch["Dispatcher: SELECT ... FOR UPDATE SKIP LOCKED"]
    Dispatch -->|"advance next_check_at + on_commit"| Worker["Celery Worker: run_check"]
    Worker --> Runner["Check Runner (HTTP / Keyword / SSL / TCP)"]
    Runner -->|"Pass"| Up["Record CheckResult & auto-resolve open incident"]
    Runner -->|"1st failure"| Recheck["Queue confirmation re-check in 20 s"]
    Recheck --> Worker
    Runner -->|"2nd consecutive failure"| Down["Mark monitor down & open Incident"]
    Down --> Alerts["Deduplicated team email + confirmed subscribers"]
    Up -->|"Recovered"| Alerts
    Nightly["Nightly Beat Tasks"] --> Rollup["DailyRollup (forever) & purge raw checks > 30 d"]
```

- **Database-driven scheduling:** Every monitor stores `next_check_at`. Celery Beat runs a small dispatcher every 10 seconds that locks due monitors with `SELECT ... FOR UPDATE SKIP LOCKED`, advances `next_check_at` inside the same transaction, and enqueues worker tasks via `transaction.on_commit`. Adding more Celery workers scales checks horizontally without double-checking a monitor.
- **SSRF protection:** Monitors reject private, loopback, link-local (including cloud metadata), CGNAT and reserved addresses both on save and at TCP connect time (including across HTTP redirects). Set `ALLOW_PRIVATE_TARGETS=true` only when self-hosting on an internal network.
- **Stack:** Python 3.10, Django 4.0, PostgreSQL 14, Redis 6.2, Celery 5.2, `httpx`, Django templates + `htmx` 1.7, Tailwind CSS 3.0 standalone CLI, WhiteNoise, and hand-written SVG charts.

## Run with Docker

1. Copy the example environment file (optional for local development):

   ```bash
   cp .env.example .env
   ```

2. Build and start all six services (`web`, `worker`, `beat`, `postgres`, `redis`, `mailhog`):

   ```bash
   docker compose up --build
   ```

3. Open the app:
   - Landing page & signup: `http://127.0.0.1:8000/`
   - Health check: `http://127.0.0.1:8000/health/`
   - MailHog inbox (dev emails): `http://127.0.0.1:8025/`

4. Optional — seed a demo workspace (`demo@northwind.example` / `DemoPass2022!`) with monitors, 90-day uptime history, incidents, scheduled maintenance, subscribers and a published status page at `/s/northwind/`:

   ```bash
   docker compose exec web python manage.py seed_demo
   ```

### Run Tests and Linters in Docker

```bash
docker build --target dev -t statuskit:dev .
docker compose up -d postgres redis
docker run --rm --network statuskit_default \
  -e POSTGRES_HOST=postgres \
  -e POSTGRES_DB=statuskit \
  -e POSTGRES_USER=statuskit \
  -e POSTGRES_PASSWORD=statuskit \
  -e REDIS_URL=redis://redis:6379/0 \
  statuskit:dev sh -c "flake8 && black --check . && isort --check-only . && pytest"
```

All check runner tests run against local HTTP, TLS and TCP test servers with runtime-generated certificates and frozen timestamps — tests never connect to the public internet.

## Self-Hosting Notes

- **Settings & secrets:** Set `DJANGO_SETTINGS_MODULE=statuskit.settings.prod`, `DEBUG=false`, a strong random `SECRET_KEY`, `ALLOWED_HOSTS`, `CSRF_TRUSTED_ORIGINS` (with `https://` scheme, as required by Django 4.0), and `STATUSKIT_SITE_URL` (used for links in subscriber emails).
- **Reverse proxy & TLS:** Run behind Nginx or Caddy terminating HTTPS and forwarding `X-Forwarded-Proto: https`. If you enable proxy IP forwarding for rate limiting, set `TRUST_X_FORWARDED_FOR=true`.
- **Static & media files:** WhiteNoise serves compiled static files directly from Gunicorn. Uploaded logos live in the `media_data` Docker volume (`/app/media/statuspage_logos/`) and are served through a locked-down view with strict raster `Content-Type` headers and `X-Content-Type-Options: nosniff`; on larger deployments you can also serve `/media/` directly from Nginx with `add_header X-Content-Type-Options nosniff;`.
- **Email:** Point `EMAIL_HOST`, `EMAIL_PORT`, `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD`, `EMAIL_USE_TLS=true`, and `DEFAULT_FROM_EMAIL` at your transactional SMTP provider instead of MailHog.
- **Internal targets:** Keep `ALLOW_PRIVATE_TARGETS=false` on public servers. Set it to `true` only if you intentionally monitor hosts on a private LAN or VPN.
- **Backups:** Back up the PostgreSQL database (`postgres_data`) daily and retain the `media_data` volume for uploaded status page logos.

## Limits

- **Single probe region:** Checks run from the host running the Celery workers (`STATUSKIT_REGION`, default `default`).
- **Email alerts only:** Outage, recovery, SSL expiry and subscriber updates are delivered over SMTP email.
- **Path-based public status pages:** Public pages are served under `/s/<slug>/` on the main host.
- **Teams:** Every object is scoped to an Organization with `owner` and `member` roles in the data model; signup creates an organization owner and team invitation flows are not included.
- **Retention:** Raw `CheckResult` rows are purged after 30 days; `DailyRollup` records are retained indefinitely.

## License

MIT — see [LICENSE](LICENSE).
