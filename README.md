# SIGNAL

**Focus on what matters. Leave the noise.**

SIGNAL is being built according to the locked architecture in `signal-architecture.md`.

## Phase 1 — First Real Signal

- The curated technology catalogue is read from PostgreSQL.
- Hacker News is the only implemented evidence source in this phase.
- HN ingestion is triggered manually from the backend script.
- The `hn_v0` score maps normalized HN events in a seven-day window to a deterministic score stored in `signal_snapshots`.
- Domain relevance uses only `technology.domain_tags`, manually entered `target_domains`, and `interests`.
- The HTML dashboard reads saved backend state; opening or refreshing the page does not run ingestion or calculate a signal.

This phase does not implement multi-source adoption scoring, recommendation categories, skill adjacency, learning-effort weighting, persistent career profiles, scheduled ingestion, or AI enrichment. Those remain in their later architecture phases.

The Phase 1 profile fields (`target_domains` and `interests`) are held in browser local storage and submitted to the domain-relevance API for calculation. They are not persisted in PostgreSQL. Persistent career profiles belong to Phase 5.

## Run locally (Windows PowerShell)

Start PostgreSQL from the repository root:

```powershell
cd F:\SIGNAL
docker compose up -d db
```

Start the API in a second terminal:

```powershell
cd F:\SIGNAL\backend
.\venv\Scripts\Activate.ps1
alembic upgrade head
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

Save the supplied Phase 1 dashboard HTML as `frontend/index.html` in the repository. Then serve the dashboard in a third terminal:

```powershell
cd F:\SIGNAL\frontend
python -m http.server 5500 --bind 127.0.0.1
```

Open `http://127.0.0.1:5500` in the browser.

## Run HN ingestion manually

From the backend directory, with the virtual environment active:

```powershell
python scripts/run_hn_pipeline.py --technology "FastAPI"
```

Replace `FastAPI` with an exact `canonical_name` from the seeded catalogue to run another technology. The script stores raw HN source events, normalizes them, counts the seven-day window, and persists the `hn_v0` snapshot. Refresh the dashboard afterward to read the newly saved state.

## Phase 1 API surface used by the dashboard

- `GET /health` — confirms database connectivity.
- `GET /technologies/` — reads the technology catalogue.
- `GET /technologies/{technology_id}/signal` — reads the latest persisted snapshot; it does not calculate one.
- `GET /technologies/{technology_id}/evidence` — reads normalized evidence and its original source identity.
- `POST /technologies/domain-relevance` — calculates domain-only relevance from supplied profile inputs; it does not save the profile or change signal scores.

The API enables CORS only for the two local dashboard origins used above (`127.0.0.1:5500` and `localhost:5500`).

## Account setup

Before registering a user, generate a unique JWT signing secret and store it only in the repository-root `.env` file:

```powershell
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

Set the printed value as `JWT_SECRET_KEY` in `.env`. Do not commit it or paste it into source files. Restart the API after updating `.env`.

Register with `POST /auth/register`, then send the returned bearer token as `Authorization: Bearer <access_token>` to the `/me/*` and `/recommendations/*` endpoints. Tokens expire after the configured `JWT_ACCESS_TOKEN_EXPIRE_MINUTES`.

## Run the analysis pipeline

After sources have been ingested, run the idempotent analysis stages from the backend directory:

```powershell
cd F:\SIGNAL\backend
.\venv\Scripts\Activate.ps1
python scripts/run_signal_pipeline.py
```

The pipeline normalizes persisted HN, GitHub and Remotive events, performs exact-alias / pg_trgm resolution, queues ambiguous mentions for optional LLM classification, generates missing embeddings when GEMINI_API_KEY is set, clusters corroborating evidence, and writes deterministic signal_v1 snapshots.

To also attempt due source ingestion before analysis:

```powershell
python scripts/run_signal_pipeline.py --ingest
```

AI provider keys are optional. Without them, LLM classification and embedding generation are skipped; no placeholder vectors or classifications are written. The first-run LLM model defaults are Gemini gemini-3.8-flash and Groq openai/gpt-oss-120b. Configure provider accounts for their free tier only.

Technology-candidate review is disabled until SIGNAL_ADMIN_TOKEN is configured. Send it in the X-SIGNAL-ADMIN-TOKEN header to the protected /technology-candidates/ endpoints. The LLM only proposes classifications; human review is required before a taxonomy change.

The multi-source trend engine reads corroborated evidence_clusters plus structured GitHub repository snapshot deltas. Its snapshots use signal_v1; the original Phase 1 hn_v0 snapshots and scoring path remain unchanged.

## Run tests

```powershell
cd F:\SIGNAL
.\backend\venv\Scripts\Activate.ps1
$env:PYTHONPATH = "$PWD\backend"
python -m unittest discover -s tests -p "test_*.py" -v
```

The checked-in schedules are source ingestion every six hours and the persisted analysis/recommendation pipeline nightly. Both respect source checkpoints, minimum-run intervals and per-user job idempotency.
