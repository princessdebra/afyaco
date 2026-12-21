# Afyaco — Xenova Connected Medical Operations

A telemedicine and connected-care platform for health-insurance members in Kenya. Members book and attend consultations, manage prescriptions, lab tests and claims, and get AI-assisted wellbeing and fitness support. Clinicians, pharmacies, laboratories and insurer operations staff use a separate provider portal.

> **Status: working prototype, not production-ready.** Insurer integrations are stubbed behind an adapter boundary, wellbeing content ships as *unapproved drafts* until a clinician reviews it, and the AI features are decision support — not medical advice. See [Known limitations](#known-limitations) before deploying anywhere real.

## Repository layout

| Path | What it is |
|---|---|
| [`backend/`](backend/README.md) | FastAPI + PostgreSQL API (SQLAlchemy, Alembic migrations). |
| `afyaco/` | React 18 + Vite single-page app: the member portal and the provider portal. |
| `share.ps1` | Windows helper that serves the built frontend over ngrok for phone testing. |

## What it does

**Member portal** — dashboard, find care, appointments, video and chat consultations, prescriptions, lab tests, claims, dependants, identity verification, notifications, and **My Health** (vitals plus the AI tools below).

**Provider portal** (clinicians, pharmacy, laboratory, claims officers, insurer ops, tenant admins) — appointments, consultation chat and video, claims, hospital encounters, pharmacy/lab order inquiries, and the wellbeing **content-review** and **crisis-flag** screens.

**Platform** — multi-tenant (operational tables carry `tenant_id`), JWT auth with eight roles, an audit log, ICD-11 clinical coding, file uploads, optional translation through a local Ollama model, and face-match / liveness / geofence identity verification for visits.

### AI features

All AI calls go through one OpenAI-compatible gateway (the "XeAI gateway", configured by `XEAI_GATEWAY_API_KEY`). The rest of the app works without it.

- **Wellness assistant** — a chat with three separate threads (your own questions, activity check-ins, weekly reflection). It can use tools to book or cancel appointments and look up prescriptions, results and claims, always scoped to the signed-in member in code, not just in the prompt. Crisis detection runs on every message (keyword pre-filter plus a model classifier) and always writes a durable flag and notifies staff regardless of what the model replies. Members can hand off to a person at any time.
- **Wellbeing companion** — daily check-ins, goals, microsteps, multi-day journeys, optional challenges, non-monetary effort-based points, a weekly reflection, and reminders delivered by a durable background job queue.
- **Content review** — nothing in the wellbeing catalogue is shown to members until every required review area has approved its current version. Editing an item voids its approvals.
- **AI Health Tools**
  - *Nutrition*: calorie estimate from a meal photo (the AI identifies foods and portions; calories come from the Kenya Food Composition Tables 2018 wherever there is a confident match, and are marked as estimates where there isn't), and "what can I cook" from a fridge or pantry photo.
  - *Fitness*: home and gym plans adapted to the member's health record, progress reports, and a **Live Form Coach** that counts reps and checks form in the browser from the camera feed (MediaPipe pose tracking — video never leaves the device), with a voice coach, voice input, and its own chat agent.

## Quick start

You need Python 3.12, Node 18+, and Docker (for PostgreSQL).

```bash
# 1. Backend
cd backend
python -m venv .venv
.venv/Scripts/activate            # Windows   (source .venv/bin/activate on macOS/Linux)
pip install -r requirements.txt
cp .env.example .env              # then set JWT_SECRET, and change the port in DATABASE_URL to 5440
docker compose up -d db           # Postgres, published on host port 5440 (not the default 5432)
alembic upgrade head              # builds the full schema from an empty database
python scripts/seed.py            # demo tenants, users, providers, members
uvicorn app.main:app --reload --port 8000     # API docs at http://localhost:8000/docs

# 2. Frontend (second terminal)
cd afyaco
npm install
cp .env.example .env              # set VITE_API_BASE_URL to the API above
npm run dev                       # http://localhost:5173
```

`seed.py` prints the demo accounts it creates (members, clinicians, hospital staff, pharmacy, laboratory and admins, across two demo tenants) and the shared development password they use. **Change that password before exposing any deployment to the internet.**

Optional data, each idempotent: `scripts/seed_kfct.py` (nutrition database), `seed_wellness_docs.py` (the assistant's help corpus), `seed_wellbeing_catalogue.py` / `seed_challenges.py` / `seed_microsteps.py` (wellbeing content, always loaded as unapproved drafts), `seed_icd11.py` (needs a WHO ICD-API container).

The camera, microphone and voice features need a secure context: `localhost` or HTTPS.

## Configuration

Secrets are environment-only and never committed. The essentials:

| Variable | Purpose |
|---|---|
| `DATABASE_URL` | SQLAlchemy URL for PostgreSQL |
| `JWT_SECRET` | Signing key for access tokens — set a long random value |
| `ENVIRONMENT` | `development` / `production` |
| `XEAI_GATEWAY_API_KEY` | Enables every AI feature; leave empty to run without them |
| `VITE_API_BASE_URL` | (frontend) where the API lives |

Everything else — AI model names, support SLAs, crisis-transcript retention, identity-verification thresholds, the crisis helpline list — has a default and is documented in [`backend/app/core/config.py`](backend/app/core/config.py).

## Tests

```bash
cd backend
pytest                             # ~260 tests
node ../afyaco/scripts/check-form-engine.mjs   # camera rep-counting engine, on synthetic poses
```

> **Warning:** the backend test fixtures **drop and recreate every table** in whatever database `DATABASE_URL` points at. Point it at a throwaway database (for example `afyaco_test`) — never at data you want to keep.

The test suite builds its schema from the ORM models and does **not** run the Alembic migrations, so a broken migration will not fail CI. After changing a migration, check it on an empty database: `alembic upgrade head`.

## Deploying

- **Backend** — a Docker image (`backend/Dockerfile`) with the code baked in, so changes need an image rebuild. Order matters: build the image, run `alembic upgrade head`, *then* restart. The reminder and engagement schedulers run inside the API process and are safe with several workers.
- **Frontend** — `npm run build` produces static files in `afyaco/dist`, served by nginx (`afyaco/Dockerfile`, `afyaco/nginx.conf`).

## Known limitations

- **Insurer integrations are stubs.** A deterministic mock adapter backs every tenant; there is no live insurer, FAWE, telemedia, pharmacy or lab integration yet.
- **Wellbeing content is draft until reviewed.** Microsteps, challenges and journeys are seeded unapproved and Kiswahili content is not written yet.
- **Crisis support is deliberately minimal.** Only one helpline is configured, and it must be vetted before real use. Designate crisis responders, review the alert timings, and decide on retention — crisis-transcript purging is **off** by default. See [`backend/docs/wellness-data-retention-policy.md`](backend/docs/wellness-data-retention-policy.md).
- **Form-coach thresholds are heuristics.** They were checked against synthetic poses, not clinically validated, and form feedback is an estimate, not a trainer. Movements without dedicated rules are counted but not form-checked, and the UI says so.
- **Delivery is in-app only** (notification bell and chat); there is no push or SMS channel yet.
- **Not built:** KPI dashboards, a dedicated background-worker process, per-tenant branding.

## Documentation

- [`backend/README.md`](backend/README.md) — backend architecture, endpoints, migrations, tests
- [`backend/docs/wellness-chatbot.md`](backend/docs/wellness-chatbot.md) — the assistant, companion, scheduler, Live Form Coach and their safety design
- [`backend/docs/wellness-data-retention-policy.md`](backend/docs/wellness-data-retention-policy.md) — retention and legal-hold rules
