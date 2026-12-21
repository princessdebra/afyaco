# Afyaco backend

Python 3.12 / FastAPI / PostgreSQL (SQLAlchemy 2, Alembic). This is the API behind the member and provider portals — see the [root README](../README.md) for the product overview and the one-page quick start.

It implements the platform side of a connected-care workflow — booking, consultations, pre-authorisation and claims **orchestration** — built so a new insurer, MIP or TPA can be plugged in later without touching this code, plus the AI wellbeing and health features.

## Insurer integration: the adapter boundary

No real external insurer integration exists yet (no live insurer API client, no FAWE, no third-party telemedia provider, no pharmacy or lab partner calls). Instead the platform is built around a clean boundary so that work is one class per tenant, not a restructuring:

- `app/adapters/base.py` — the interface every tenant integration implements: member lookup, eligibility, benefits, provider panel search, pre-auth, claims, notifications.
- `app/adapters/stub.py` — a deterministic mock (`StubAdapter`) used for every tenant today. Every value it returns is tagged `source: "stub:..."`.
- `app/adapters/registry.py` — maps `Tenant.adapter_key` to an adapter instance. Onboarding an insurer means writing `app/adapters/acme.py`, registering it, and setting `adapter_key="acme"` on the tenant row.

Routers and services never see a tenant's native API shape: adapters return the canonical types in `app/schemas/canonical.py` (`MemberRecord`, `EligibilityResult`, `BenefitRecord`, `ProviderRecord`, `PreAuthResult`, `ClaimResult`) and everything downstream works against those only.

## Layout

```
app/
  core/        settings, DB session, JWT auth, tenancy and role dependencies
  models/      SQLAlchemy ORM — the platform's own operational data
  schemas/     request/response schemas; canonical.py is the adapter contract
  adapters/    the insurer integration boundary (above)
  biometrics/  identity-verification providers (mock by default; see requirements-cv.txt)
  services/    business logic — see "Services" below
  api/v1/      FastAPI routers
  data/        content shipped with the code (the wellbeing catalogue)
alembic/       migrations
scripts/       seed and data-loading scripts
data/          Kenya Food Composition Tables 2018, parsed to JSON
docs/          design and policy notes
tests/
```

**Multi-tenancy.** Operational tables carry `tenant_id`; `app/core/deps.py` resolves the caller's tenant and role from their JWT. There are eight roles: `member`, `insurer_ops`, `clinician`, `provider_participant`, `pharmacy`, `laboratory`, `claims_officer`, `tenant_admin`.

## API

Everything is under `/api/v1`; interactive docs at `/docs`.

| Router | Prefix | What it does |
|---|---|---|
| auth | `/auth` | Tenant-scoped JWT login |
| members | `/members` | Member records, live benefit lookup, dependants |
| providers | `/providers` | Provider panel search |
| appointments | `/appointments` | Booking with an eligibility snapshot and idempotency key |
| consultations | `/consultations` | Video and chat consultation records |
| preauth / claims | `/preauth`, `/claims` | Orchestration state machines over the adapter |
| recommendations | `/recommendations` | Clinical recommendations and the prescription / lab orders they produce |
| fulfilment_messages | `/fulfilment-orders` | Pharmacy and lab order chat and inquiries |
| identity | `/identity` | Face-match, liveness and geofence verification |
| chat, call | `/chat`, `/call` | Consultation chat and WebRTC signalling (WebSockets) |
| notifications | `/notifications` | In-app notifications (WebSocket push) |
| icd11, uploads, translation | `/icd11`, `/uploads`, `/translate` | Clinical coding, file uploads, optional Ollama translation |
| wellness | `/wellness` | Assistant chat (WebSocket), check-ins, goals, journeys, challenges, rewards, human-support, crisis flags |
| content_review | `/wellness/content` | The reviewer workflow that gates what members can see |
| health_ai | `/health-ai` | Meal scan, recipe ideas, fitness plans, workout sessions, the Live Form Coach agent |

## Services and background work

- **AI gateway** (`xeai_gateway.py`) — one thin client for an OpenAI-compatible endpoint. Set `XEAI_GATEWAY_API_KEY`; with it empty the AI endpoints fail cleanly and the rest of the app is unaffected.
- **Wellness assistant** — prompts, retrieval over a small FAQ corpus (embeddings stored as JSON and ranked in Python, no vector store), and tool implementations that are each hard-scoped to the authenticated member's `member_id`. `crisis_detection.py` runs a keyword pre-filter plus a model classifier on every message; flagging is written server-side whatever the model replies.
- **Engagement scheduler** (`engagement.py`) — a durable job queue (`engagement_jobs`) polled every 60 s from the API process. Jobs are idempotent via a unique `dedupe_key`, claimed with `FOR UPDATE SKIP LOCKED` (safe with several workers), retried with backoff, and self-terminating (a handler checks the member's state when it runs and simply stops rescheduling). It drives check-in and workout reminders, journey steps, challenge follow-ups, the weekly reflection prompt, unreviewed-crisis alerts and the retention sweep.
- **Wellbeing** — `wellbeing.py`, `journeys.py`, `challenges.py`, `rewards.py` (points are effort-only and idempotent), `content_review.py`.
- **Retention** (`retention.py`) — crisis-transcript purge with legal hold. Enforcement is **off** by default and the sweep only audits until `WELLNESS_RETENTION_ENFORCE` is turned on.
- **Nutrition** (`nutrition.py`) — resolves AI-identified foods against the Kenya Food Composition Tables.

Design notes, safety reasoning and the reasons behind several non-obvious choices are in [`docs/wellness-chatbot.md`](docs/wellness-chatbot.md).

## Running locally

```bash
python -m venv .venv
.venv/Scripts/activate            # Windows (source .venv/bin/activate elsewhere)
pip install -r requirements.txt
cp .env.example .env              # set JWT_SECRET; change the port in DATABASE_URL to 5440

docker compose up -d db           # Postgres, published on host port 5440
alembic upgrade head
python scripts/seed.py            # two demo tenants with users and providers
uvicorn app.main:app --reload --port 8000
```

`seed.py` prints the demo accounts it creates and their shared development password — change it for any deployment others can reach. The `app` service in `docker-compose.yml` builds the production image; locally you normally run uvicorn directly.

`requirements-cv.txt` adds the heavy dependencies for the real open-source face-verification provider; the default `BIOMETRIC_PROVIDER_KEY=mock` does not need them.

### Seed and data scripts

| Script | Loads |
|---|---|
| `seed.py` | Two demo tenants with member, clinician, hospital-staff, pharmacy, laboratory and admin users, plus providers |
| `seed_kfct.py` (+ `parse_kfct_pdf.py`) | The nutrition database |
| `seed_wellness_docs.py` | The assistant's platform-help FAQ corpus |
| `seed_wellbeing_catalogue.py`, `seed_challenges.py`, `seed_microsteps.py` | Wellbeing content, always as **unapproved drafts** — members see nothing until a reviewer approves it |
| `seed_icd11.py` | ICD-11 from a self-hosted WHO ICD-API container |
| `wellness_live_check.py` | Manual, optional live check of conversational quality (not part of CI) |

All are idempotent.

## Migrations

Migrations are hand-maintained. For a new enum value write an explicit `ALTER TYPE ... ADD VALUE`; autogenerate does not produce it.

**The test suite does not run migrations.** It builds the schema from the models, so a broken migration will pass every test and then fail for the next person doing a fresh install. After touching `alembic/versions/`, run `alembic upgrade head` against an empty database and confirm it completes. (Last checked: a clean upgrade produces all 45 tables, matching the models exactly.)

## Tests

```bash
pytest
```

> **`tests/conftest.py` drops and recreates every table** in the database `DATABASE_URL` points at. Use a throwaway database such as `afyaco_test`, never one with data you want to keep.

Rows committed by one test persist for the rest of the run, so any query in a test must filter by `tenant_id`. The tables are only dropped when a run finishes normally: if a run is killed part-way, its leftover rows (especially due jobs from other tenants) can make the scheduler tests in `test_behaviour_change.py` fail on the next run. Recreate the test database before re-running. The tests are deliberately deterministic: crisis detection, per-member data scoping, retention, the job queue, review gating. Anything that depends on a live model's wording is checked by the manual script above instead.
