# SIGNAL architecture and product-readiness audit — 30 December 2026

**Branch reviewed:** `implementation/full-architecture`  
**Authority:** `signal-architecture.md`. No changes to `main`.

This is an evidence-based handoff for independent Claude and Gemini Pro reviews. It is not a claim that either external model has reviewed the repository or that live deployment is complete.

## Verified implementation updates in this pass

| Area | Evidence / result | State |
|---|---|---|
| Browser collection selectors | `frontend/app.js`: collection operations use `$$`; regression test scans for `$(...).forEach/map` | Fixed and regression-tested |
| Authenticated session restoration | `GET /auth/me` plus independent `Promise.allSettled` reads for profile, skills, recommendations, history and job state | Implemented; browser E2E pending |
| Display-name greeting | Overview uses escaped `state.user.display_name` | Implemented |
| Per-user recommendation refresh | `POST /recommendations/refresh` persists/requeues the daily job and launches the existing worker | Implemented; browser E2E pending |
| Login/reload job recovery | Missing/stale/failed daily jobs are queued; active job states are polled | Implemented; browser E2E pending |
| Email verification/password reset | Not part of the current portfolio demo; registration/login work without outbound mail. Ownership verification and automated reset are deferred. | Intentionally deferred |
| Catalogue expansion | Original 28 + 41 additional active technologies = 69 seeded rows; C++ and aliases included | Migration added; DB application pending |
| HN scope coverage | `hn_algolia.scopes()` selects all active technology slugs/canonical names from the database | Dynamic coverage after migration |
| Local pipeline refresh | `backend/scripts/refresh_signal.ps1` runs the full pipeline from repo root; `-SkipIngestion` reprocesses saved events only | Implemented; local run pending |
| Hosted analysis dispatch | Nightly analysis has manual dispatch and optional due-ingestion input | Implemented; secrets and hosted DB pending |

The dashboard reload remains read-only by design. It must not run source ingestion or expensive analysis during a page reload.

## Architecture discrepancies / review decisions

### 1. §F — automatic candidate approval is not implemented

The architecture text describes automatic approval at confidence > 0.9 when an embedding check confirms the proposal is not a near-duplicate. Current `candidate_classification.py` writes LLM classifications as `pending`; `candidate_review.py` requires an admin action before canonical taxonomy changes. Technology-description embeddings are generated separately, but the candidate approval gate does not use candidate embedding comparison.

**Safety boundary:** previous product constraints require human review before canonical taxonomy mutation. The current implementation preserves that safer boundary. Claude and Gemini must explicitly review whether §F's auto-approval sentence should be amended or whether a tightly bounded automatic path is required. Do not implement automatic taxonomy mutation merely to make the code superficially match the paragraph.

### 2. §L — explicit user technology requests call the LLM synchronously

The source-event candidate classifier runs as a pipeline stage, but `POST /technology-candidates/request` calls `create_user_technology_candidate()`, which awaits LLM classification in the request handler. This increases request latency and conflicts with §L's rule that LLM work stays off the request path.

A proper correction needs durable candidate-classification work state or an existing durable queue abstraction. A bare fire-and-forget task is not crash recovery. Reviewers should assess the smallest architecture-consistent approach; do not add a broker or another service.

### 3. Phase 10 deployment / schedules are not live

The repository has Render/Supabase definitions and GitHub Actions workflows, but hosted resource provisioning, database migration, secret configuration, public-URL validation and load testing have not been verified. GitHub scheduled workflows execute from the default branch only. Manual workflow dispatch on the implementation branch is useful for testing; unattended cron requires owner-approved default-branch integration. `main` has intentionally not been changed.

### 4. Source coverage differs by connector

HN creates a query scope for every active technology. GitHub's repo/topic inventory remains separately owner-reviewed: current inventory has five approved repository scopes and zero topic scopes. A technology appearing in the catalogue does not imply verified GitHub evidence coverage. Add repo/topic scopes only with source evidence and owner approval.

### 5. External-provider setup and runtime verification remain outstanding

- SMTP delivery is intentionally not configured or required by the current auth flow. Email ownership verification and password-reset delivery are deferred.
- LLM classification/embeddings require an AI provider. Without provider keys, requests are saved as explicitly unclassified candidates for human review; no fake classification or canonical entry is created.
- Hosted workflows need `SIGNAL_DATABASE_URL` and, for GitHub ingestion, `SIGNAL_GITHUB_PAT`; AI keys are optional.
- CI for the new commits was queued at the time this report was prepared; a successful run for the final head has not been confirmed.
- No complete browser walkthrough, live signup/login, local migration or deployed E2E has been performed in this review.

## Independent review checklist

For every Phase 0–10 row in §AB, verify:

1. Exact architecture requirement and phase.
2. File path and function / migration / workflow implementing it.
3. Test proving the behavior (unit, PostgreSQL acceptance, browser/manual E2E, or deployment test).
4. Status: complete, partial, missing or intentionally deferred.
5. Severity, user-journey impact and smallest correction.
6. Whether a proposal changes an architecture decision or creates paid/free-tier risk.

Reject generic refactors, extra infrastructure, speculative microservices, brokers, caches, Kubernetes, vector databases or unnecessary abstractions. Keep PostgreSQL as persistence/job coordination and keep deterministic scoring independent of LLM availability.

## Prompt for Claude and Gemini Pro

> Review the entire SIGNAL repository on `implementation/full-architecture` against `signal-architecture.md`, especially every Phase 0–10 requirement in §AB. Do not trust README completion claims; inspect implementation, migrations, tests and workflows. Return a phase-by-phase matrix with exact requirement, code evidence (file + function), test evidence, status (complete/partial/missing/deferred), severity and smallest correction. Explicitly assess §F candidate auto-approval vs human-only review and §L synchronous user-request LLM classification. Do not recommend new infrastructure or paid services. Do not modify code; this is an independent review only. Identify failures in login/session restoration, recommendation refresh, account registration/login, catalogue search/approval, dynamic HN scopes and scheduled pipeline operation. State what cannot be verified without secrets or live deployment. Cite concrete repository paths and line numbers wherever possible.
