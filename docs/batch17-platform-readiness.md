# Batch 17 platform readiness evidence

## Security and dependency review

- Authentication uses the existing Argon2id password hashing, account verification and login throttling. Authorization continues to use role and tenant-scoped checks. SQLAlchemy/text statements inspected in the operations routes bind user-provided values; dynamic assignment columns come from validated Pydantic fields.
- Browser APIs use bearer authorization, exact configured CORS origins and security response headers. The React UI renders ordinary text through React's escaped text path. No cookie-backed mutation flow was found that needs CSRF tokens.
- Readiness responses omit downstream exception text and disclose only check status. Structured request logs use request IDs and path/status/duration; agent and delivery logs use operation identifiers and error classes rather than customer payloads. `/health` is liveness; `/ready` checks database and menu dependencies.
- The Python advisory scan originally found 100 findings in 11 locked packages. Vulnerable patch releases were applied, unused archived `langchain-community`, `duckduckgo-search` and `supabase` SDK dependencies were removed after confirming no imports in backend source/tests, and upstream `orjson` was excluded in favor of the `meteorjson[orjson]` compatibility shim. The runtime import was verified to resolve as `meteorjson`. `uv audit --locked` then reported no known vulnerabilities and no adverse project status. The shim is a temporary mitigation maintained through **2027-05-31**; replace it or remove the compatibility shim before that date and audit again.
- `npm audit --offline --json` reported 0 advisories across 71 locked frontend dependencies. The offline audit used the local advisory cache; it is not a substitute for the next network-backed CI audit.
- No new production dependencies or monitoring services were added.

## Deployment and recovery review

- Render services require secret values through unsynced environment settings. Backend production config enforces PostgreSQL, TLS mode, HTTPS menu service URL, strong JWT/menu/AI secrets and exact HTTPS frontend origins. Render health checks use `/ready`; backend readiness includes database and menu service checks.
- Backend and menu Docker images built successfully. Both use a dedicated non-root `app` user and liveness health checks. Compose orders the backend after menu health. Render still does not run migrations automatically: apply each service's explicit migration command as a controlled release step before routing traffic, then smoke-check both `/ready` endpoints and frontend. Avoid automatic migration retries on partially applied state.
- Roll back application images/config to the last known-good deployment only after checking schema compatibility. Do not run destructive downgrades against production. For a failed production migration, stop retries, preserve the original database, restore only into a separate recovery target and verify it before an explicitly approved traffic change. See [the existing backup and recovery plan](production-readiness/phase10-backup-recovery-plan.md).
- A guarded `pg_dump`/`pg_restore` roundtrip passed against a temporary database in the repository-labeled disposable PostgreSQL container; row-count checks matched and the temporary restore database/archive were removed by that helper. This is local test evidence only. No production backup, PITR configuration, production restore or RPO/RTO is verified.

## Controlled automated evidence

Commands run against the isolated PostgreSQL container or local-only frontend harness; no production services, credentials, real payment instruments or external customer messages were used.

| Check | Result |
|---|---|
| Backend full pytest suite | 812 passed after the dependency changes |
| Menu backend pytest suite | 76 passed |
| PostgreSQL migration and persistence integration group | 15 passed; migration downgrade/upgrade roundtrips included |
| Frontend checkout unit suite | 6 passed |
| Frontend lint | Completed with 5 existing `react(set-state-in-effect)` warnings |
| Frontend production build | Passed; 1,819 modules transformed |
| Docker backend image build | Passed |
| Docker menu image build | Passed |
| Disposable backup/restore verification | Passed; `DISPOSABLE_BACKUP_RESTORE_VERIFIED` |
| Disposable dependency audit (Python) | Passed; 0 known vulnerabilities, 0 adverse package statuses |
| Frontend dependency audit | Passed from offline cache; 0 known advisories |
| Full Playwright browser suite | 40 passed, 0 failed (`scripts/test-postgres.ps1 -Action RunBrowserTests -PlaywrightOutput test-results-batch17-release`) |
| Deployment smoke preflight | Passed: frontend, backend `/health` and `/ready`, menu `/health` and `/ready`, anonymous auth boundary (401) |

The tests are local measurements and do not establish production request capacity or latency targets. Existing database tests cover idempotent checkout/payment operations, inventory locking, notification outbox retries, tenant isolation, dashboard aggregation and delivery transitions; performance tests cover health/metrics requests and concurrent API requests.

## Manual testing environment

Use [manual-testing-guide.md](manual-testing-guide.md), [manual-test-results.md](manual-test-results.md), `scripts/start-manual-testing.ps1`, `scripts/stop-manual-testing.ps1`, and `scripts/reset-manual-testing.ps1`. The launcher is pinned to the repository-owned disposable database, seeds synthetic role and catalog data idempotently, disables external notification delivery, uses payment test mode, and prints local endpoints only after readiness.

Local signup verification and external integrations require owner-provided SMTP/Twilio or payment sandbox configuration. The seeded identities work without those services. Manual tests remain unexecuted until the operator records them in the results tracker.
