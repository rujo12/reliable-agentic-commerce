# Deployment

Two profiles, no source changes required (`APP_ENV` selects behaviour):

| Profile | Event bus | Database | Use |
|---|---|---|---|
| `production` (default) | in-process async topic bus | SQLite (auto-seeded) | Public demo / any PaaS. Zero external dependencies. |
| `local` | Redpanda (Kafka API) | PostgreSQL | `docker compose up` for the full streaming stack + Redpanda Console. |

## Why an event-bus substitute for the public demo

Per the project brief (section 58), maintaining an external Redpanda cluster for a
free public demo is fragile. The application therefore ships a **pluggable event
bus**: the exact same pipeline / feature / agent handlers run against Redpanda
locally (`EVENT_BUS=kafka`) and against an in-process asyncio topic bus in the
cloud (`EVENT_BUS=inprocess`). The event-driven behaviour — named topics, async
fan-out, per-consumer delivery, idempotency, DLQ — is real in both. Nothing is
silently removed; only the transport differs, and it is one env var.

## Option A — Render (recommended, simplest)

1. Push this repo to GitHub.
2. Render → **New + → Blueprint** → select the repo. `deployment/render.yaml`
   provisions a Docker web service with `/health` as the health check.
3. Open the service URL. Synthetic data auto-seeds; the whole demo runs from the browser.

For durability across restarts, uncomment the managed Postgres block in
`render.yaml`. Render's `connectionString` is a `postgres://…` URL — set
`DATABASE_URL` to the same value but with the scheme `postgresql+asyncpg://`.

## Option B — Railway

Railway → New Project → Deploy from GitHub. It reads `railway.json`
(Dockerfile build, `/health` check). Set no variables for the SQLite demo, or add
a Railway Postgres and set `DATABASE_URL=postgresql+asyncpg://…`.

## Option C — Fly.io

```bash
fly launch --copy-config --now      # uses deployment/fly.toml
```

A 1 GB volume is mounted at `/data` so the SQLite file survives restarts.

## Local full stack (Redpanda + Postgres)

```bash
docker compose up --build
# dashboard + API : http://localhost:3000
# Redpanda Console: http://localhost:8080
# Postgres        : localhost:5432 (rac/rac)
# Prometheus      : docker compose --profile metrics up  -> http://localhost:9090
```

## Security notes (public demo)

- No secrets are shipped; `.env` is git-ignored and `.env.example` contains only
  non-secret defaults.
- Demo control endpoints perform only safe synthetic operations (start/stop,
  inject/restore drift, deploy parser, replay, rebuild, rollout). There is no
  arbitrary code execution and no database/broker credential is exposed.
- Global demo state auto-resets after `DEMO_AUTO_RESET_SECONDS` so a public
  visitor cannot leave it permanently broken; `Reset` is always available.
