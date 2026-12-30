# SIGNAL Engineering & Interview Log

This is a running record of engineering issues encountered while implementing SIGNAL. It distinguishes verified failures from design questions and safeguards. Entries are updated as the project progresses.

## Verified issues and fixes

### GitHub rate-limit header casing

- **Symptom:** Two GitHub API client tests failed: the simulated rate-limit 403 case did not raise the expected exception, and the quota-floor check did not recognize the remaining-quota header.
- **Root cause:** The client looked up rate-limit headers using lowercase dictionary keys. The test adapter supplied uppercase header names. Real HTTPX headers are case-insensitive, but ordinary test dictionaries are not.
- **Fix:** Normalize all response header names to lowercase before reading `x-ratelimit-remaining`.
- **Verification:** The GitHub client and connector tests passed after the fix; the full local suite subsequently reached 71 passing tests. After adding Remotive, the user confirmed 90 tests passed locally.
- **Engineering lesson:** HTTP header names are case-insensitive by specification. Adapters and test doubles should preserve that semantic rather than rely on one representation's key lookup behaviour.

### SQLAlchemy expression and INSERT representations in the runner's fake database adapter

- **Observed symptom:** The runner's first focused test run failed across several persistence scenarios. A diagnostic run later exposed the concrete scope error: `KeyError: 'source_id'` inside the fake adapter's event INSERT handling. The other failures were downstream because the first scope never completed.
- **First mismatch found:** The fake adapter compared `statement.table` to `Source.__table__` by object identity. SQLAlchemy wraps mapped UPDATE targets in an `AnnotatedTable`, so identity comparison was unreliable.
- **Correction:** Match the UPDATE target using `statement.table.name == Source.__tablename__`. This was committed as `5320e4b`.
- **Second mismatch found:** The fake UPDATE handler relied on SQLAlchemy-generated bind parameter names. Those names are implementation details, not a stable test contract.
- **Correction:** Extract the scope key and cursor from the compiled parameter values by their semantic types, rather than hard-coded generated names. This was committed as `45cd714`.
- **Confirmed INSERT root cause:** A diagnostic inspection of `statement._multi_values` showed that each row is a dictionary keyed by SQLAlchemy `Column` objects, not strings. The fake adapter attempted `values["source_id"]`, which raised the observed `KeyError`.
- **Correction:** Normalize each INSERT row to string keys using `column.key` before applying the fake in-memory uniqueness and row-count behaviour. Committed as `51bc102`.
- **Verification:** Resolved locally: the user confirmed all 10 focused runner tests passed, followed by 100 tests passing in the full suite after runner integration.
- **Engineering lesson:** SQLAlchemy expression objects and compiled statements have structured representations. A test double should inspect stable semantic metadata, not assume plain-string mapping keys, object identity, or generated bind-parameter names.

### Fake-session query recorder omitted scalar SELECT statements

- **Symptom:** After the persistence-path tests passed, the remaining focused test failed because it expected two `SELECT ... FOR UPDATE` statements but found zero in the fake store's recorded statement list.
- **Root cause:** The fake session appended statements in `execute()`, but the runner issues the source-row locking query through `session.scalar()`. That method executed the fake lookup without recording the statement, so the assertion inspected an incomplete query history.
- **Fix:** Record the statement at the start of the fake `scalar()` method. The production runner's `with_for_update()` query is unchanged.
- **Verification:** The user confirmed 10/10 focused runner tests passed and then reported 100/100 tests passing in the full suite after runner integration.
- **Engineering lesson:** When a test double records database activity, every supported execution path (`execute`, `scalar`, `scalars`, etc.) must be represented consistently; otherwise tests can report missing behaviour that actually occurred.

### GitHub activation preflight and credential configuration review

- **Observed during review:** The GitHub connector correctly refused a draft inventory in `scopes()`, but the runner called `_set_fetching()` before scope discovery. A draft inventory therefore ended as `FAILED` at step `FAILED`, rather than failing at `PREFLIGHT`.
- **Root cause:** Scope inventory validation was positioned after the runner's state transition to `FETCHING`, even though it is local configuration validation and makes no provider request.
- **Correction:** Resolve and validate connector scopes before `FETCHING`; discovery errors now finalize as `FAILED` at `PREFLIGHT`. An empty scope list also fails preflight instead of reporting a healthy empty completion.
- **Credential correction:** The GitHub connector and client now use `SIGNAL_GITHUB_PAT` for the user-managed fine-grained PAT. Provider error messages redact the configured token. The example environment file documents the variable without including a value.
- **Environment loading correction:** The existing Pydantic settings path used four parent traversals from `backend/app/core`, which resolved above the repository rather than to `SIGNAL/.env`. It now resolves the repository root, declares `SIGNAL_GITHUB_PAT` in Settings and exposes that same setting to runner preflight and the GitHub client. No actual `.env` file or database value was changed.
- **Scope configuration:** `DECISIONS.md` now explicitly names `github_scopes.json` as the only repository/topic inventory; `sources.config` remains for schedule settings.
- **Additional safeguards:** The inventory now requires both `approval_status='approved'` and `owner_review_required=false`. The GitHub client also classifies secondary-rate-limit 403 responses from their error message, even when primary quota remains above the 100-request floor. Fixture coverage was expanded for the five-repository approved inventory, empty releases, preserved ETags on 304, moved repositories, PAT loading/redaction and runner-level draft preflight.
- **Verification:** The user confirmed the full local suite passed with 121 tests after these safeguards. That status note became stale after the owner-reviewed activation. Current remote state on implementation/full-architecture (verified 2026-12-26): github_scopes.json has approval_status='approved' and owner_review_required=false; it contains five verified repository scopes and no topic scopes across the 28-technology catalogue. The connector is registered as github and maps to the existing GitHub source row. The project handoff records 219 raw GitHub events with 219 discovery-scope associations after replay; those database counts were not independently re-read during this remote review.
- **Engineering lesson:** Configuration validation should fail before entering the fetching state, and credentials should use application-specific environment names with explicit redaction at error boundaries.

## Open design / observability questions

### Remotive skipped-job count is not exposed to the runner

- **Observed behaviour:** The Remotive connector skips jobs without a usable ID and logs the count before returning its `FetchResult`.
- **Contract limitation:** The approved `FetchResult` contains only `events` and `next_cursor`; it has no skipped-record count or warning metadata.
- **Why it matters:** The Phase 2 decisions require skipped native-ID events to be counted and mentioned in `ingestion_runs.error_message`. The runner cannot report a count that the connector has already discarded.
- **Current handling:** Keep the approved connector contract unchanged. The runner counts and reports invalid `RawEvent` objects it actually receives. The upstream Remotive skipped count remains an explicit open question for Claude/owner review; no extra cursor field, quarantine table, or contract extension is being introduced without approval.
- **Interview lesson:** A component boundary can hide operational metadata even when the underlying component logs it. The right fix requires an explicit contract decision, not guessing where to smuggle metrics.

## Verified local checkpoints

| Checkpoint | Result |
|---|---:|
| GitHub client/connector and earlier Phase 2 suite | 71 tests passed |
| Remotive connector and full Phase 2 suite | 90 tests passed |
| Ingestion runner focused suite | 10 tests passed |
| Full Phase 2 suite after runner integration | 100 tests passed |
| Scheduler focused suite | 8 tests passed |
| Full suite after scheduler integration | 108 tests passed |
| Full suite after GitHub activation safeguards | 121 tests passed |

*New issues, diagnostics, fixes, and local verification results will be appended as they occur.*

### GitHub scope-based normalization (S4 implementation started 2026-12-26)

- **Problem:** GitHub raw events are discovered under repository or topic scopes (repo:owner/name, topic:name), while normalized_events stores one normalized row per raw source event.
- **Design:** Resolve each persisted scope through the owner-approved github_scopes.json; select only pending GitHub events; choose the earliest recorded discovery scope with scope_key as the stable tie-breaker; normalize repository snapshots, releases and topic-count observations; leave existing normalized rows untouched.
- **Reliability:** PostgreSQL ON CONFLICT DO NOTHING preserves idempotency, and inserts are chunked in batches of 1,000 to stay below bind-parameter limits.
- **Rejected shortcut:** Do not infer technology from arbitrary GitHub payload text or create multiple normalized rows for a raw event. The approved discovery scope is the attribution evidence.
- **Verification status:** Service, CLI script and focused tests are committed on implementation/full-architecture. GitHub Actions run 51954333531 completed successfully on commit ab166f2 with 143 tests passing, including the new S4 tests. This verifies the unit-test suite, not a live database normalization run.
- **Interview explanation:** The ingestion runner records where an event was discovered; normalization later interprets that provenance. Keeping those responsibilities separate makes reprocessing deterministic and prevents a raw GitHub event from being silently reclassified by different payload heuristics.

## Phase 4 — Deterministic multi-source signal engine

- **Design:** Keep HN v0 snapshots unchanged and add a separately versioned multi-source signal formula. The trend engine consumes normalized/corroborated evidence and structured GitHub repository observations; it persists raw features, component scores, confidence, hype-risk and formula/configuration versions.
- **Read-path boundary:** The API reads the latest saved snapshot. It does not run aggregations or recalculate a score in a dashboard request.
- **Interview explanation:** A signal is reproducible from persisted inputs and a versioned scoring configuration; the LLM is not a scoring authority.

## Phase 5 — Personal relevance and recommendation history

- **Persistence:** User accounts, career profiles, user skills, recommendation rows and category-change history are stored in PostgreSQL. Passwords are Argon2-hashed and the API uses signed, expiring bearer tokens.
- **Separation:** Signal strength is technology-wide. Relevance is user-specific and is applied only after reading the saved signal snapshot.
- **Decision:** A recommendation job publishes LEARN NOW / WATCH / LATER / HYPE RISK categories and writes history only when a category changes.

## Phase 6 — Bounded asynchronous fan-out

- **Ingestion:** Independent sources execute under a small concurrency bound; each source still processes its own scopes sequentially to preserve provider rate limits and cursor transactions.
- **Recommendations:** Independent per-user recommendation jobs run concurrently under a separate bound. One user's failure is recorded without preventing another user's job.
- **Trade-off:** Use bounded asyncio concurrency instead of introducing a broker or distributed worker fleet for a three-source, portfolio-scale system.

## Phase 7 — Checkpointing, retries, DLQ and recovery

- **Schema correction:** The original ingestion-run status constraint did not permit FAILED even though the Phase 2 runner used it. The migration now includes FAILED and a persisted next_retry_at.
- **Retries:** Transient provider/network failures use 30s, 2m and 8m backoff on the same run. GitHub quota-floor and authentication stops are not retried.
- **Malformed events:** Individual invalid payloads are written to ingestion_failures while valid events from the scope and its cursor can still commit.
- **Crash recovery:** The scheduler reaps abandoned PENDING/FETCHING/RETRYING source runs after a bounded stale window. Recommendation jobs use a user/date idempotency key and the worker scans due/stale jobs for resumption.
- **Operations:** Protected admin routes inspect ingestion runs, failures and recommendation jobs and expose recovery/resolve actions.
- **Interview explanation:** A provider failure, malformed row and worker crash have different recovery paths; the original source payload and committed scope cursor make those paths auditable.

## Phase 8 — AI enrichment

- **Boundary:** The explanation client receives persisted recommendation facts and a small set of evidence-cluster summaries. Its strict response schema contains prose fields only; it cannot return a score or category.
- **Provider behavior:** Gemini is primary and Groq is fallback. Provider attempts, model names, token counts, latency and outcomes are associated with the recommendation job and recommendation.
- **Failure isolation:** Missing keys or provider failures leave deterministic template reasoning in place and do not invalidate the saved numeric recommendation.

## Phase 9 — Feedback loop

- **Telemetry:** User actions are append-only. Explicit ratings are stored as feedback rows linked to their telemetry event and recommendation.
- **Skill state:** Marking learning sets a skill to pending; completing learning sets it to current. In the existing user-skill model, current represents an already-mastered skill and is excluded from new-learning recommendations.
- **Affinity:** A separate batch processes each telemetry event once, applies bounded per-domain deltas, applies a smaller penalty to related domains on ignore, clamps affinity to [-0.30, +0.30], and records the processed watermark.
- **Neutral actions:** Views and evidence opens are recorded but do not change affinity.
- **Timing:** Clicks never recompute recommendations live; affinity informs the next recommendation job.

## Phase 10 — Interview-facing UI and deployment

- **Frontend:** The static dashboard reads the real API and includes overview, technology explorer, signal/evidence detail, recommendation categories, profile/skills, feedback history and protected candidate review. Missing snapshots remain visibly unavailable instead of displaying fabricated sample scores.
- **Hosting:** render.yaml defines a free Python API service and static dashboard. Supabase Free PostgreSQL is the planned external database; the static build injects the deployed API origin.
- **Automation:** The branch includes six-hour source ingestion and nightly analysis workflows plus a manual migration workflow. GitHub cron schedules execute only from the default branch; do not merge this branch to main automatically.
- **Owner-provided deployment inputs:** Supabase database URL, GitHub PAT if authenticated GitHub ingestion is desired, optional Gemini/Groq keys, exact static-site CORS origin and GitHub Actions database/source secrets.
- **Verification boundary:** CI/unit tests do not prove a live Supabase connection, live provider authentication or a public hosted demo. Those must be checked after the owner configures the deployment secrets.

## Current remaining verification — updated 2026-12-26

**Code and CI status:** all ten architecture phases are implemented on `implementation/full-architecture`. GitHub Actions run #128 completed successfully with 230 tests passing. The workflow applied the complete Alembic chain to a fresh PostgreSQL 16 + pgvector service, compiled Python, checked frontend JavaScript and the static build script, then ran unit and PostgreSQL-backed acceptance tests.

The PostgreSQL acceptance tests cover:
- Two concurrent recommendation triggers for one user/date converging on exactly one completed job.
- Snapshot writes rolling back atomically after an injected mid-batch failure.
- Near-identical 768-dimensional evidence from two source providers joining one cluster while preserving both raw source events.
- A 1,000-event ingestion burst completing alongside an unrelated source run.
- The 24-hour operations-metrics SQL executing against the migrated PostgreSQL schema (the additional integration check is now being added to CI).

**Still requires owner-provided local credentials or hosted accounts:**
- Apply current migrations to the owner's existing local database and run HN, authenticated GitHub and Remotive ingestion twice each; verify provider quotas, real payloads and idempotency against that data.
- Run the complete real-user loop: account registration, profile/skills, saved recommendations, feedback, affinity batch and the next recommendation job.
- Create Supabase/Render resources, configure database URL, JWT/admin secrets, GitHub PAT if used, exact CORS origin and optional AI keys; then verify the deployed dashboard and API.
- Perform the §Z Killer Demo in a controlled environment: fail GitHub while HN/Remotive continue, inspect reduced confidence, recover the dead-letter run and verify the resulting evidence/confidence/category-history transition. Unit and acceptance tests cover its underlying pieces, but the live walkthrough has not been performed.
- GitHub scheduled cron triggers run from the default branch. The workflows are present on this implementation branch; enabling scheduled runs still requires the owner's review/merge decision. No merge to `main` has been made.

**One contract decision remains open:** Remotive counts jobs without usable native IDs, but the approved `FetchResult` contract has only `events` and `next_cursor`. The connector logs the skipped count; the runner cannot persist that upstream count into `ingestion_runs.error_message` without an approved contract extension. The contract has been left unchanged rather than silently widened.

These are live-data, account-ownership and final demonstration tasks, not unresolved migration or unit-test failures.

### Taxonomy bootstrap and stale worker recovery (2026-12-26)

- **Alias bootstrap:** `b8f31c6a9d42` seeds 49 conservative canonical names and common variants across the 28-technology catalogue. Inserts are conflict-safe and the downgrade intentionally does not delete owner-maintained taxonomy data.
- **Adjacency bootstrap:** `c5a71f9d2e40` seeds 16 manually selected technology relationships (backend frameworks/languages, AI tooling, container orchestration, frontend and infrastructure pairs) for the skill-adjacency relevance stage.
- **Ingestion crash recovery:** The scheduler now marks PENDING/FETCHING/RETRYING runs older than the 20-minute stale window FAILED, clears next_retry_at and recalculates source health. The window is longer than the maximum configured three-step backoff plus normal request time.
- **Recommendation recovery:** The bounded recommendation worker also discovers due RETRYING/PENDING jobs and stale RUNNING jobs, then resumes them through the same user/date idempotency key.
- **Learning completion semantics:** `marked_learning` sets UserSkill to pending; `completed_learning` sets it to current, the existing mastered/current state in the model. This aligns the feedback action with the recommendation engine's mastered-skill exclusion.

### Final integration hardening

- **GitHub observation time:** Repository snapshots are timestamped with SIGNAL's `source_events.fetched_at`, not the repository's provider `updated_at`. The latter can remain unchanged while star/fork observations are collected on later days, which would otherwise distort time-window deltas. The raw provider timestamp remains preserved.
- **Admin source recovery:** Failed/dead-letter HN and GitHub runs can be retried through the protected admin recovery path without waiting for the ordinary source interval. Remotive deliberately retains its six-hour last-successful-fetch guard; the recovery path does not add a Remotive force-fetch option.
- **Frontend link boundary:** External evidence URLs are accepted only when the parsed URL scheme is HTTP or HTTPS; raw provider text is HTML-escaped before display.
- **Local database image:** Docker Compose now uses the PostgreSQL 16 pgvector image required by the vector migration and semantic-clustering stages; database credentials and the user's `.env` are unchanged.


### 2026-12-26 — Alembic relationship seed parameter typing

- The PostgreSQL migration for curated technology relationships used SQLAlchemy `text()` bind parameters for floating-point strengths without explicit SQL types. asyncpg inferred the strength placeholders as text in the UNION query, so PostgreSQL rejected insertion into the `double precision` column.
- Corrected all 16 strength expressions with explicit `CAST(... AS DOUBLE PRECISION)` and added a regression assertion to the migration test. This keeps the manually curated adjacency data unchanged while making the migration's parameter type unambiguous.


### 2026-12-26 — Recommendation freshness and PostgreSQL acceptance gates

- **Stale recommendation contract:** added a `stale` field to recommendation API responses. A saved recommendation is stale when its latest `signal_v1` snapshot is missing, older than the configurable seven-day default, or no longer the latest snapshot referenced by the recommendation. The read endpoint only compares persisted IDs/timestamps; it does not run scoring or recompute recommendations.
- **Frontend:** stale recommendations now display a visible STALE marker with a tooltip explaining the freshness boundary.
- **PostgreSQL acceptance:** added a real transaction rollback test that injects a failure during the second signal-snapshot insert and verifies that no partial snapshot batch persists. Added a 1,000-event runner burst executed concurrently with an independent one-event source run; both run records and event counts must complete within the bounded timeout.
- **CI:** the PostgreSQL acceptance checks are enabled only in the pgvector-backed test workflow via `SIGNAL_RUN_POSTGRES_ACCEPTANCE=1`; they can also be enabled locally against the user's configured test database.


### 2026-12-26 — Provider model lifecycle and cost guardrail

- Updated the default Gemini model from the retired 2.5 Flash ID to `gemini-3.8-flash`. Google's model catalogue lists it as active, and the current pricing page lists free input/output on the Free tier. The embedding default remains `gemini-embedding-001`, whose current standard input tier is also listed as free.
- Updated the optional Groq fallback ID from the shut-down `llama-3.3-70b-versatile` to `openai/gpt-oss-120b`. Groq's current catalogue publishes per-token prices for GPT-OSS 120B, so its API key stays blank by default and the README explicitly warns that configuring it may incur charges. No Groq call occurs without a key.
- Lifecycle sources checked on 2026-12-26: Google AI Studio model catalogue/pricing and Groq supported-model/deprecation pages. Unit tests verify the model IDs default to the current selected values.


### 2026-12-26 — API throttling and operational metrics

- **API throttling:** added a standard-library sliding-window middleware with 120 general requests/minute and 10 login/register requests/minute by default. Anonymous calls use IP keys; authenticated calls use verified JWT subjects. Health and CORS preflight are exempt. The in-memory design is deliberately limited to the single-instance free deployment; multi-instance hosting would need shared state.
- **Operations API:** added protected `GET /admin/metrics`, calculating a 24-hour read-only aggregate for per-source events/runs/failures/retries/freshness, pending work, DLQ size, AI provider attempts/failures/tokens/estimated cost/latency, resolution methods, signal snapshots and recommendation category changes.
- **Frontend:** the Operations page now shows those aggregates alongside the existing recovery lists, using escaped values and the same admin token boundary.
- **Manual pipeline:** `run_signal_pipeline.py --ingest` now starts HN, GitHub and Remotive concurrently under a max-three semaphore, with provider errors isolated per source. The per-connector scope order is unchanged.


### 2026-12-26 — Semantic deduplication and concurrent recommendation acceptance

- Added a PostgreSQL/pgvector integration check with near-identical 768-dimensional evidence vectors originating from two different source rows. The clustering service must create one cluster, link the second normalized event to it, set corroborating `source_count=2`, and preserve both raw source events.
- Added a PostgreSQL concurrency test that starts two recommendation workers for the same user/date. The unique idempotency key and row lock must converge on exactly one completed recommendation-job row.
- Added mocked provider tests proving Gemini failures fall through to Groq and that all-provider failure returns a non-raising no-explanation result, leaving the deterministic template path available.


### 2026-12-26 — PostgreSQL operations-metrics acceptance

- Added a database-backed acceptance test that invokes the protected 24-hour operations aggregation against the freshly migrated CI PostgreSQL schema. It exercises the actual SQL for source/event/run aggregates, resolution methods, LLM usage, queue depth, dead letters, signal snapshots and recommendation-history changes, rather than relying only on a mocked endpoint test.
- This closes the last database-query verification gap in the Operations dashboard. It does not replace deployment verification against the owner's Supabase database.

### 2026-12-27 — User-facing product completion pass

- **Personalise Radar navigation:** the CTA now checks the authenticated session. Signed-in users are taken to Career Profile; signed-out users are shown account creation.
- **Technology discovery:** Explore now calls a server-side search endpoint. It ranks exact canonical-name matches, exact aliases and PostgreSQL `pg_trgm` similarity matches. The deterministic trigram matcher handles spelling variants; it is not an LLM task.
- **Untracked technology requests:** a signed-in user can submit a missing term from Explore. When configured, the existing schema-validated LLM classifier classifies the term and records usage. When the optional AI provider is missing or returns no result, SIGNAL still persists an explicitly unclassified candidate with zero confidence for human review. No request silently creates a canonical technology.
- **Taxonomy safety:** direct technology creation now requires the admin token. Candidate approval remains the canonical route for new technologies and aliases. The admin candidate response uses attribute-based serialization for SQLAlchemy rows.
- **Automatic personal refresh:** profile changes, skill create/update/delete and learning completion/intent transactionally enqueue or reset the user's daily recommendation job. A background worker executes it; a read-only job-status endpoint exposes progress. A profile edit arriving during a running job marks one follow-up run so the latest profile is not lost.
- **Registration identity (initial implementation):** new accounts require a display name. Existing accounts receive a backward-compatible display-name field populated from the email prefix.
- **Accessibility preferences:** the dashboard has persisted dark/light theme selection and a larger-text option. Common body copy, inputs, navigation and explanatory text have larger baseline sizes.
- **Data freshness:** the source-health API now reports last attempt, last successful ingestion and next scheduled check. The dashboard reload button is labelled as a saved-data reload; it does not initiate external ingestion.
- **Operational distinction:** local source ingestion plus analysis still uses `python scripts/run_signal_pipeline.py --ingest --batch-size 200`. The local scheduler only runs due source ingestion. Hosted schedules are not considered live until database secrets, hosted resources and the default-branch scheduling requirement are configured.
- **Validation:** regression tests were added for trigram search, technology request queueing, recommendation-job requeue, telemetry-triggered refresh and registration display-name validation. Final CI status is recorded in the commit/Actions history after the latest push.



### 2026-12-30 — Authentication recovery, recommendation stability and catalogue expansion

- **Recommendation rendering root cause:** several collection handlers used the single-element `$` selector and then called `.forEach()`. These now use the `$$` collection selector. In particular, filter-tab rendering no longer throws before updating the recommendations view.
- **Session restoration follow-up (2026-12-31):** `/auth/me` is the authoritative session check on page load. A 401 from one of the secondary profile/skills/recommendation/history reads no longer clears the whole browser session; each endpoint failure is surfaced without switching the recommendations page back to its sign-in gate. Responses completing after sign-out/account change are ignored.
- **Named welcome state:** the Overview greeting uses the registered display name. Sign-in and app initialization also ensure the current day's recommendation job exists and poll any pending/running work.
- **Recommendation refresh contract:** `POST /recommendations/refresh` queues or requeues the durable per-user/day job and launches its existing worker after the response. Dashboard reload remains read-only. The Actions nightly-analysis workflow can be manually dispatched with an optional due-ingestion input.
- **Email verification/reset (deferred):** an SMTP-backed OTP flow was briefly added on 2026-12-30, then removed from the active product path on 2026-12-31 to keep the portfolio demo independent of a mail provider. Registration/login now work without outbound email. Email ownership verification and automated password reset are deferred; a forward migration removes the temporary challenge table and user columns.
- **Catalogue expansion:** the initial 28 rows were a curated seed, not a cap. Added a migration with 41 additional active technology rows and deterministic aliases (including C++). HN dynamically derives scopes from all active technologies. GitHub repo/topic scopes remain separately owner-reviewed and are not implied by catalogue membership.
- **Pipeline operation:** added `backend/scripts/refresh_signal.ps1` for Windows so the local full pipeline can be invoked from the repository root, including due ingestion by default. `-SkipIngestion` reruns analysis over saved source events only.
- **Important deployment boundary:** scheduled GitHub Actions run only from the default branch. The new workflow-dispatch option can be used on a selected implementation branch, but unattended cron requires owner-approved integration to the default branch. No change was made to `main`.
- **Validation pending:** the latest pushed revisions still need GitHub Actions CI completion and a local end-to-end check for registration → immediate sign-in → profile/recommendations. No SMTP account or email-delivery test is part of this release.


### 2026-12-31 — Signup, session and profile persistence correction

- **Optional display name:** registration now accepts a missing or blank display name. The account chip and welcome heading derive a readable fallback from the email local-part rather than displaying an empty name or generic placeholder.
- **Session boundary:** secondary personal-data reads no longer invalidate authentication globally. The session is cleared only when the explicit `GET /auth/me` restoration check rejects the access token; late responses from an older token are ignored.
- **Profile save:** the profile form treats the successful `PATCH /me/profile` response as the persisted record. It no longer waits for unrelated profile/skills/recommendation/history reads before reporting success. A job-status read is best-effort after the profile is saved.
- **Stale frontend asset:** the HTML now uses a versioned app.js URL to avoid continuing to execute an older browser-cached selector implementation after updating the branch.
- **Regression coverage:** auth schema tests cover omitted/blank display names. Frontend contract tests scan all frontend JavaScript files for single-element selector collection misuse and cover the session/profile-save behaviour.
- **Validation boundary:** these commits are on `implementation/full-architecture`; GitHub Actions is pending. Browser verification of fresh signup, reload, recommendations navigation and profile save remains necessary after pulling the commit.


### 2026-12-31 — Recommendation relevance and discovery correction

- **Observed product failure:** the recommendation page showed nearly the whole catalogue, including technologies already added as current or learning skills. This was not solved by changing the labels or hiding cards alone.
- **Stale recommendation root cause:** the recommendation worker skipped current/pending skills while generating, but did not delete an older same-day recommendation row for that technology. The current-day generation transaction now removes those stale rows before writing the replacement set.
- **Read API safety:** the recommendation read query independently excludes every technology in the authenticated user's current or pending skill set. This prevents an older persisted recommendation from reappearing while a refresh is pending or has failed.
- **Profile normalization:** deterministic aliases map common phrases such as AI/ML, artificial intelligence, backend engineering, API design, platform engineering, data engineering and distributed systems to the catalogue's canonical tags. Career-goal phrase matching uses word boundaries; it does not treat the letters "ai" inside "remain" as an AI preference.
- **Skill adjacency:** the original relationship seed had only 16 manually curated edges despite the catalogue growing from 28 to 69 technologies. Added a forward migration with conservative, curated links across AI/ML, languages/frameworks, data, databases, observability and cloud. These remain explicit relationship rows; no model-generated graph was introduced.
- **Recommendation UX:** the page now opens on a five-item Best fit shortlist ranked by personal relevance first, then signal and confidence. The full category/radar views remain available. Profile domain tags are selectable from the actual active catalogue tag set, reducing free-text taxonomy mismatches.
- **Frontend runtime correction:** a final branch-source scan found that the recommendation-tab active-state update still called `forEach` on the single-element `$` selector. It now uses `$$`; the frontend contract test includes an explicit regression assertion as well as scanning all frontend JavaScript.
- **Product gap identified, not claimed as delivered:** SIGNAL still has no user-facing Remotive jobs browser and no saved-technology/watchlist view, although job records are ingested and the `saved` action is recorded as telemetry. These are meaningful next product surfaces; they should be built from persisted source records and telemetry, not sample cards.
- **Validation boundary:** source changes are committed to `implementation/full-architecture`. GitHub Actions run #184 was queued at the time of this log update. The new adjacency migration and PostgreSQL stale-recommendation acceptance test require CI/local migration execution. Browser testing with the user's local database remains outstanding.
