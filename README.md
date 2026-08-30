# Reliable Agentic Commerce

> **An AI agent should not execute operational actions unless the platform can
> establish that the data and model dependencies behind that decision are
> healthy.**

A production-style **NDR (failed-delivery) recovery agent** for an e‑commerce /
logistics setting, built to demonstrate one idea end to end: APIs can stay
*technically up* while the *data* silently breaks — and an autonomous agent that
keeps acting through that is dangerous. This system detects the situation and
**fails safe**.

Everything here is an **independent engineering prototype on 100% synthetic
data**. It is not affiliated with, and does not represent, any real company's
internal architecture. WhatsApp, voice calls and courier reattempts are
simulated.

---

## The problem

An order fails delivery and the courier reports an NDR:

```
Order ₹4,999 · COD · Noida · Courier A · Attempt 1 failed · reason: CUSTOMER_UNREACHABLE
```

A model predicts the **recovery probability** (e.g. `0.82`) and an agent plans a
recovery workflow (WhatsApp → wait → voice call → reattempt → else human review).

Now a courier quietly changes its payload — `ndr_reason` goes from a **string** to
an **object**:

```json
{ "ndr_reason": { "code": "CU", "text": "Customer unreachable" } }
```

The HTTP ingestion endpoint still returns `200`. **API uptime = healthy. Data
contract = broken.** Bad events pile into a dead-letter queue, normalized NDR
events dry up, features go stale, the model degrades — and a naive agent would
*keep sending messages and requesting reattempts on stale, wrong data.*

This project makes that failure **visible, safe, and recoverable**.

---

## Business use case: NDR / failed-delivery recovery

The agent predicts `Expected Recoverable GMV = order_value × recovery_probability`
and plans, per the rule-based policy:

| Condition | Priority | Recommended actions |
|---|---|---|
| `p ≥ 0.70` **and** GMV `≥ ₹2,000` | HIGH | WhatsApp + voice follow-up |
| `p ≥ 0.50` | MEDIUM | WhatsApp |
| otherwise | LOW | Escalate to human review |

Every recommended action passes a **guardrail engine** before any (mock) tool
fires.

---

## Architecture

```mermaid
flowchart TD
    subgraph World["Synthetic commerce world (generator)"]
        OG[Order generator] --> ING
        CG[Courier / shipment generator] --> ING
    end

    ING[FastAPI ingestion<br/>HTTP stays healthy] --> BUS

    subgraph Bus["Event bus — Redpanda (local) / in-process (cloud)"]
        BUS[(shipment.raw)]
    end

    BUS --> VAL{Data-contract<br/>validator<br/>parse_v1 / parse_v2}
    VAL -- valid --> NORM[Normalizer<br/>canonical tokens]
    VAL -- invalid --> DLQ[(shipment.dlq<br/>quarantine · never deleted)]
    NORM --> DB[(PostgreSQL / SQLite)]
    DB --> FE[Feature engineering<br/>+ freshness]
    FE --> FS[(feature store)]
    FS --> ML[LogisticRegression<br/>recovery_model_v1]
    ML --> PRED[recovery_probability<br/>+ expected recoverable GMV]
    PRED --> AGENT[NDR recovery agent<br/>rule-based planner]
    AGENT --> GR{Guardrail engine}
    GR -- ALLOW --> TOOLS[Mock tools<br/>WhatsApp · voice · reattempt]
    GR -- BLOCK / REQUIRE_APPROVAL --> HR[Human review]
    TOOLS --> AUDIT[(Audit log + trace)]

    DLQ -. replay (parser v2) .-> VAL

    subgraph Cross["Cross-cutting"]
        DQ[Data quality<br/>6 dimensions]
        FR[Freshness SLO]
        INC[Incident detection]
        TR[Trace IDs end-to-end]
        MET[Prometheus metrics]
    end
    VAL -.-> DQ
    FS -.-> FR
    DQ -.-> INC
    AGENT -.-> TR
```

**Failure propagation (mandatory chain):** schema drift → validation failures →
DLQ grows → normalized NDR events fall → feature freshness deteriorates →
freshness SLO breached → model **DEGRADED** → agent requests action → **guardrail
BLOCKS** → human-review fallback. **Unsafe actions stay 0.**

---

## Technology stack

- **Python 3.12**, **FastAPI**, **Uvicorn**
- **Event streaming:** Redpanda (Kafka API) locally; a pluggable in-process async
  topic bus for the zero-dependency cloud demo (same handler code, one env var —
  see [`deployment/README.md`](deployment/README.md))
- **Database:** PostgreSQL (Docker) / SQLite (single-process) via SQLAlchemy 2 async
- **Validation:** Pydantic v2 data contracts
- **ML:** scikit-learn `LogisticRegression` (`recovery_model_v1`)
- **Agent:** `RuleBasedAgentPlanner` (+ optional `LLMAgentPlanner` that falls back
  to rules — the demo is fully functional with **no** LLM key)
- **Observability:** structured JSON logs, propagated `trace_id`, Prometheus `/metrics`
- **Containers:** Docker + Docker Compose · **Tests:** pytest

---

## Screenshots

| System Overview | Incident Workbench (schema drift) |
|---|---|
| ![Overview](docs/screenshots/01_overview.png) | ![Incident](docs/screenshots/02_incident.png) |

| Data Quality & Lineage | Merchant View |
|---|---|
| ![Quality](docs/screenshots/03_quality.png) | ![Merchant](docs/screenshots/06_merchant.png) |

---

## Quick start (single-process — verified)

```bash
make install          # venv + dependencies
make train            # generate 50k synthetic rows + train the model
make run              # http://localhost:8000   (dashboard + API + docs)
```

Then open **http://localhost:8000**. Synthetic data auto-seeds; the entire demo
runs from the browser. API docs at **/docs**.

### Full Docker stack (Redpanda + PostgreSQL)

```bash
docker compose up --build
# dashboard      http://localhost:3000
# Redpanda console http://localhost:8080
```

---

## Two-minute demo

1. **Healthy.** Pipeline/Model/Agent green, DLQ 0. Click **Run Normal NDR** →
   `p(recovery) ≈ 0.8` → guardrail ALLOW → mock WhatsApp sent.
2. **Inject Schema Drift.** Courier sends `ndr_reason` as an object. HTTP stays
   healthy; the DLQ starts filling; the **SEV-2 Courier Schema Drift** incident opens.
3. **Degrade.** Feature freshness breaches its SLO → Model **DEGRADED** → Agent
   **BLOCKED**. **Unsafe Actions = 0.**
4. **Recover.** **Deploy Parser V2** → **Replay DLQ** (drains to 0) → **Rebuild
   Features** → model **HEALTHY** again.
5. **Roll the agent back out** BLOCKED → SHADOW → 10% → 50% → FULL. Green again.

Scripted equivalent against a running instance:

```bash
BASE_URL=http://localhost:8000 bash scripts/verify_demo.sh
```

---

## Key API endpoints

Core: `GET /health` · `GET /api/v1/system/metrics` · `GET /api/v1/data-quality` ·
`GET /api/v1/incidents` · `GET /api/v1/dlq` · `POST /api/v1/dlq/replay` ·
`GET /api/v1/predictions/{shipment_id}` · `POST /api/v1/agents/ndr/{shipment_id}/run` ·
`GET /api/v1/agents/runs` · `GET /api/v1/traces/{trace_id}` · `GET /metrics`

Demo controls (all safe, synthetic, browser-driven): `POST /api/v1/demo/{start,
stop,reset,inject-schema-drift,restore-schema,deploy-parser-v2,replay-dlq,
rebuild-features,agent-rollout/{mode}}`

Full interactive reference at **/docs**.

---

## Repository structure

```
reliable-agentic-commerce/
├── app/
│   ├── main.py                 # FastAPI app + lifespan
│   ├── runtime.py              # single-process orchestration (bus + workers)
│   ├── state.py                # runtime toggles + rolling counters
│   ├── routes/                 # system, data, agents, demo, merchant
│   ├── services/               # pipeline, normalizer, parsers, quality,
│   │                           # features, predictor, dlq, incidents, health,
│   │                           # generator, background, tracing
│   └── agent/                  # context, planner, guardrails, tools, executor
├── shared/                     # config, schemas, database, events(bus), logging, metrics
├── ml/                         # generate_training_data, train_model, evaluate_model, artifacts/
├── frontend/                   # index.html, app.js, styles.css (8-section dashboard)
├── scripts/                    # start_demo, verify_demo, inject_schema_drift, ...
├── deployment/                 # render.yaml, railway.json, fly.toml, prometheus.yml, README
├── tests/                      # unit / integration / e2e
├── docker-compose.yml · Dockerfile · Makefile · requirements.txt · .env.example
```

---

## Testing

```bash
make test        # 33 tests: unit + integration + e2e
```

- **Unit:** contract V1/V2 parsing, normalization, planner, guardrails.
- **Integration:** ingestion → bus → validator/normalizer → DB, DLQ on drift,
  event idempotency.
- **E2E:** healthy → schema drift → agent **blocked** (unsafe = 0) → parser V2 →
  replay → recovery.

---

## Design decisions

- **Pluggable event bus.** One `EventBus` interface, two transports (Redpanda /
  in-process). Lets the same handlers run as Redpanda consumer groups locally and
  as a zero-dependency service in the cloud, without changing architecture.
- **Health derived, never asserted.** Model status degrades because the NDR
  feature stream stops refreshing under drift — a consequence, not a flag.
- **Idempotency at the right layer.** DB-unique `event_id` (raw) and
  `(shipment, source_event)` (prediction); agent *tool execution* is deduped so a
  guardrail decision is always recorded but a message never fires twice.
- **Unsafe actions are computed** from audit data (executed while gates failing),
  not hard-coded to zero.
- **A small real distributed system**, not 20 microservices.

---

## What is real vs simulated

**Real:** FastAPI, event streaming (Redpanda or in-process), schema validation,
normalization, DB persistence, DLQ, idempotency, six data-quality dimensions,
feature engineering, the trained ML model + predictions, agent planning,
guardrails, audit logging, trace propagation, incident detection, DLQ replay,
schema-drift injection, recovery, and every dashboard number.

**Simulated (clearly labelled):** the D2C merchant, customers, orders, courier
systems, WhatsApp, voice calls, delivery reattempts, production parser
"deployment", and logistics outcomes.

---

## Limitations

- Synthetic data only; ML metrics (ROC-AUC ≈ 0.74 on held-out synthetic data)
  describe the synthetic generator, not any real platform.
- The public/cloud profile uses the in-process bus + SQLite for a robust,
  dependency-free demo; the Redpanda + PostgreSQL profile is provided via Docker
  Compose for the "real broker" experience.
- Demo control state is global with auto-reset; for many concurrent public users
  a per-session scenario id would be the next step.

---

## Deployment & live demo

See **[`deployment/README.md`](deployment/README.md)**. One-click blueprints are
provided for **Render**, **Railway** and **Fly.io**; the default profile needs no
external broker or database. A reviewer only opens the URL — no Docker, Python,
credentials, or setup.

_Live URL: https://reliable-agentic-commerce.onrender.com/
