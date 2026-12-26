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