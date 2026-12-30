# SIGNAL

**Focus on what matters. Leave the noise.**

SIGNAL is a personalized technology-intelligence platform for software engineers. It ingests real evidence from Hacker News, GitHub and remote software-development jobs, turns that evidence into reproducible technology signals, and ranks technologies against an individual career profile.

## What it demonstrates

- Multi-source ingestion with source isolation, scope checkpoints, idempotency and preserved raw payloads.
- Deterministic-first technology entity resolution with exact aliases, PostgreSQL trigram matching and a human-review queue for ambiguous candidates.
- Semantic evidence clustering with pgvector so cross-source coverage corroborates a story instead of multiplying its activity count.
- Versioned, reproducible multi-source trend scoring with persisted raw features, component scores, confidence and hype-risk.
- Separate personal relevance scoring using domains, skill adjacency, learning effort, career goals and delayed feedback affinity.
- Per-user recommendation jobs, schema-validated AI explanations, retry/backoff, dead-letter recovery and usage tracking.
- A responsive dashboard backed by real API reads, with evidence drill-down, profile editing, skills, feedback, an expandable human-reviewed technology catalogue, email verification/password recovery when SMTP is configured, and an authenticated operations console for source health, queues, dead letters, AI usage, recommendation changes and recovery.

## System flow

~~~text
HN / GitHub / Remotive
        |
        v
Source connectors -> raw source_events + discovery scopes
        |
        v
Normalization -> exact aliases -> pg_trgm -> candidate review
        |
        v
Embeddings -> evidence_clusters
        |
        v
Deterministic signal_v1 snapshots
        |
        v
Career profile + skills + affinity -> recommendation_jobs
        |
        v
Saved recommendations -> optional AI explanation -> dashboard
        |
        v
Append-only telemetry -> nightly affinity batch
~~~

Reads never start ingestion, recompute scores or call an LLM. Worker and CLI stages persist their results before the dashboard reads them.

## Stack

| Area | Technology |
|---|---|
| API | Python 3.12, FastAPI |
| Database | PostgreSQL 16 |
| ORM and migrations | SQLAlchemy async, asyncpg, Alembic |
| Fuzzy matching | PostgreSQL pg_trgm |
| Semantic similarity | PostgreSQL pgvector, 768 dimensions |
| Connectors | HTTPX async clients, source-specific contracts |
| Workers | Bounded asyncio fan-out and PostgreSQL job state |
| AI | Gemini primary, Groq fallback, schema-validated narrow tasks |
| Frontend | Static HTML, CSS and JavaScript |
| Tests | unittest and GitHub Actions with PostgreSQL/pgvector |

No Kafka, RabbitMQ, Redis, Kubernetes, separate vector database or paid infrastructure is required.

## Local setup

### 1. Configure environment

From the repository root:

~~~powershell
Copy-Item .env.example .env
cd backend
python -m venv venv
.\venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
cd ..
~~~

Set DATABASE_URL to the local Docker PostgreSQL URL. Keep existing local database values unchanged if already configured.

Generate a private JWT secret:

~~~powershell
python -c "import secrets; print(secrets.token_urlsafe(48))"
~~~

Store it in the repository-root .env as JWT_SECRET_KEY. Never commit that value or paste it into chat.

Optional keys:

- SIGNAL_GITHUB_PAT: authenticated GitHub ingestion.
- GEMINI_API_KEY: entity classification, embeddings and primary explanation generation. The default model is Gemini 3.8 Flash, which currently has a free API tier.
- GROQ_API_KEY: optional GPT-OSS 120B fallback. Groq publishes per-token prices for this model, so leave it blank to preserve SIGNAL's strict zero-cost configuration; the deterministic explanation fallback remains available.
- SIGNAL_ADMIN_TOKEN: protected candidate review and operational recovery.
- SMTP_HOST / SMTP_PORT / SMTP_USERNAME / SMTP_PASSWORD / SMTP_FROM_EMAIL: outbound mail for signup verification and password reset. Use an SMTP provider's app password where required; never commit these credentials.

The deterministic pipeline runs without AI keys. Missing keys skip AI enrichment; no placeholder classifications or embeddings are written. The original 28 technologies were a curated seed, not a catalogue limit: this branch expands that seed with 41 curated entries (69 seeded technologies total). New technology requests remain pending until a human approves them; missing AI credentials never auto-create canonical entries.

Email verification and password recovery require SMTP settings. Existing accounts are retained as verified. New registrations return a verification-code step and cannot sign in until verified. OTPs are short-lived, purpose-bound, attempt-limited and stored as keyed hashes; password resets increment the user's token version and invalidate existing sessions. If SMTP is not configured, registration and password-reset requests return a clear configuration error instead of silently pretending an email was sent.

### 2. Start PostgreSQL and apply migrations

~~~powershell
docker compose up -d db
cd backend
.\venv\Scripts\Activate.ps1
alembic upgrade head
~~~

### 3. Start the API

In a backend terminal:

~~~powershell
cd F:\SIGNAL\backend
.\venv\Scripts\Activate.ps1
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
~~~

API health: http://127.0.0.1:8000/health

Interactive API docs: http://127.0.0.1:8000/docs

The dashboard reload button only fetches persisted API data; it does not start ingestion. To refresh SIGNAL locally from the repository root, run:

```powershell
.\backend\scripts\refresh_signal.ps1
```

The script attempts due source ingestion, then runs normalization, signal scoring, affinity and recommendation stages. Use `-SkipIngestion` to reprocess saved source events only. Provider intervals still apply, so this is not a force-fetch. The source-health panel displays the last successful ingestion and next configured source check. In GitHub Actions, use **SIGNAL nightly analysis → Run workflow** and enable `include_ingestion` to request a manual refresh against the configured hosted database.

### 4. Start the dashboard

In another terminal:

~~~powershell
cd F:\SIGNAL\frontend
python -m http.server 5500 --bind 127.0.0.1
~~~

Open http://127.0.0.1:5500. The local API origin is configured in frontend/config.js. New signups need the SMTP variables above; an existing verified account can still sign in without mail delivery.

## Run the pipeline

From F:\SIGNAL\backend, with the virtual environment active:

Run analysis over already-persisted events:

~~~powershell
python scripts/run_signal_pipeline.py
~~~

Attempt due source ingestion before analysis:

~~~powershell
python scripts/run_signal_pipeline.py --ingest
~~~

The pipeline performs source-specific normalization, deterministic entity resolution, optional LLM candidate classification, optional embeddings, evidence clustering, multi-source scoring, telemetry affinity recomputation and per-user recommendation jobs. With `--ingest`, the three registered sources run concurrently under a maximum-three bound; each connector still processes its own scopes sequentially.

Useful individual workers:

~~~powershell
python scripts/run_hn_normalization.py
python scripts/run_github_normalization.py
python scripts/recompute_user_affinity.py --batch-size 1000
python scripts/run_recommendations.py
python -m app.workers.scheduler
~~~

All source ingestion respects persisted scope cursors, minimum-run intervals and provider quotas. The pipeline is safe to re-run.

## User journey

1. Register in the dashboard. Registration requires JWT_SECRET_KEY.
2. Save career goals, experience level, target domains and interests.
3. Add technologies as current skills or learning skills.
4. Run ingestion and the analysis pipeline.
5. Inspect saved LEARN NOW, WATCH, LATER and HYPE RISK recommendations.
6. Drill down into raw-source evidence, mark learning, ignore a technology or rate a recommendation.
7. Run the next affinity batch and recommendation job to see delayed relevance changes.

Signal strength and personal relevance are separate dimensions: a technology can be trending strongly while remaining a low-priority recommendation for one profile.

## API surface

| Route | Purpose |
|---|---|
| GET /health | API/database health |
| GET /sources/health | Persisted source health |
| GET /technologies/ | Curated technology catalogue |
| GET /technologies/{id}/signal | Latest saved signal snapshot |
| GET /technologies/{id}/evidence | Paginated source evidence |
| POST /auth/register and POST /auth/login | Account creation and login |
| POST /auth/verify-email and POST /auth/resend-verification | Email verification codes |
| POST /auth/password-reset/request and /auth/password-reset/confirm | Password recovery |
| GET /auth/me | Restore authenticated browser session |
| GET/PATCH /me/profile | Career profile |
| GET/POST /me/skills | Current and learning skills |
| GET /recommendations/ | Latest saved recommendations |
| POST /recommendations/refresh | Queue/requeue the authenticated user's recommendation job |
| GET /recommendations/history | Category-change history |
| GET /admin/metrics | Protected 24-hour operations aggregates |
| POST /me/telemetry and POST /me/feedback | User actions and explicit ratings |

Protected candidate-review and admin operations require X-SIGNAL-ADMIN-TOKEN. Candidate review is disabled until SIGNAL_ADMIN_TOKEN is configured.

## Scoring and reliability

- Historical Phase 1 hn_v0 snapshots remain unchanged.
- signal_v1 snapshots persist formula version, scoring configuration version, source reporting state, raw features and component scores.
- HN mentions, GitHub releases and job evidence contribute after clustering. GitHub repository snapshots are structured time-series inputs; they are not counted as independent narrative events.
- Stale or down sources do not masquerade as fresh zero-activity sources. Weights are renormalized over fresh reporting sources.
- AI may classify ambiguous mentions or explain an already-saved recommendation; it never produces the numeric score or category.
- Transient source failures use 30s / 2m / 8m retries. GitHub quota-floor stops remain immediate. Malformed individual events are quarantined without discarding valid events in the same scope.
- Daily recommendation jobs use a deterministic user/date idempotency key and independent retry state.
- Telemetry is append-only. Affinity is recomputed separately and clamped per user/domain.

## Tests and CI

Run locally:

~~~powershell
cd F:\SIGNAL
.\backend\venv\Scripts\Activate.ps1
$env:PYTHONPATH = "$PWD\backend"
python -m unittest discover -s tests -p "test_*.py" -v
~~~

The SIGNAL tests workflow applies the full Alembic migration chain against PostgreSQL 16 with pgvector, runs the Python test suite including PostgreSQL-backed semantic-evidence deduplication, same-user/day recommendation-job concurrency, snapshot-atomicity and 1,000-event concurrent-ingestion acceptance checks, compiles Python files and checks frontend JavaScript/build-script syntax.

The manual database-migration workflow uses the GitHub Actions secret SIGNAL_DATABASE_URL.

API requests are throttled with a process-local sliding window: 120 requests/minute for general API calls and 10/minute for login/register by default. Anonymous requests are keyed by IP; authenticated requests are keyed by verified user ID. `/health` and CORS preflight requests are exempt. This is appropriate for the single-instance free deployment; a multi-instance deployment would require a shared limiter.

The protected Operations page calls `GET /admin/metrics` to show 24-hour source freshness/throughput/failure rate, pending queues, dead letters, AI usage/cost/latency, resolution methods, saved signal snapshots and recommendation category changes.

## Free-tier deployment

render.yaml defines a Render Free Python API service and a Render Free static dashboard. Supabase Free PostgreSQL is the external database.

Create the Supabase project yourself, then configure the Supabase session-mode pooler connection string as DATABASE_URL in Render, using the SQLAlchemy asyncpg URL form. Configure SIGNAL_GITHUB_PAT only if GitHub ingestion is required. Gemini and Groq keys are optional.

Before the first hosted request:

1. Configure DATABASE_URL and optional provider credentials in Render.
2. Set CORS_ORIGINS to the exact HTTPS origin of the Render static site.
3. Apply Alembic migrations to the hosted database, locally using the hosted DATABASE_URL or with the manual migration workflow after adding SIGNAL_DATABASE_URL to GitHub Actions secrets.
4. Confirm /health and /sources/health.
5. Create a demo account, run one due ingestion/analysis cycle, and verify persisted recommendations.

Free hosting can sleep, cold-start or pause after inactivity. This is a portfolio/demo deployment, not an always-on SLA.

The scheduled ingestion and nightly analysis workflows are included on this branch. GitHub cron triggers execute only from the repository default branch; schedules begin after the owner reviews and merges this implementation branch into main. Manual dispatch is available after the required repository secrets are configured.

## Interview walkthrough

A five-minute demonstration:

1. Open a technology and inspect its latest versioned signal snapshot.
2. Drill down to HN/GitHub/Remotive evidence and trace each normalized record to its original source event.
3. Explain deterministic alias matching, fuzzy matching and why unresolved mentions enter a human-review queue.
4. Show a saved recommendation and distinguish signal score from personal relevance.
5. Mark a technology as learning, then explain how the next affinity batch changes subsequent recommendations.
6. Demonstrate retry/checkpoint/DLQ behavior and explain why a malformed event does not discard valid events from the same scope.

The engineering story is a traceable ingestion-to-evidence pipeline with deterministic scoring, user-specific ranking, bounded AI enrichment and explicit recovery behavior—not an LLM making unexplained recommendations.