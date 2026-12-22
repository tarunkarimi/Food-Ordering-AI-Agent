# Production deployment and recovery

## Current deployment shape

Render is the configured target: one FastAPI AI backend, one FastAPI menu backend, and one Vite static site. The two databases are separate service dependencies. Web replicas do not run Alembic automatically. No production deployment, backup, or restore is configured or verified by this repository.

## Required Render environment

Set values through Render's secret environment settings. Never put real values in this repository.

| Service | Variable | Purpose |
| --- | --- | --- |
| AI backend | `APP_ENV=production` | Enables fail-closed production validation |
| AI backend | `DATABASE_URL` | PostgreSQL URL with `sslmode=require`, `verify-ca`, or `verify-full` |
| AI backend | `JWT_SECRET_KEY` | Random signing secret, at least 32 characters |
| AI backend | `MENU_SERVICE_API_KEY` | Shared service authentication key, at least 32 characters |
| AI backend | `GOOGLE_API_KEY` | AI provider credential |
| AI backend | `MENU_BACKEND_URL` | HTTPS menu service URL (Render supplies this reference) |
| AI backend | `FRONTEND_ORIGINS` | Exact HTTPS frontend origin (Render supplies this reference) |
| AI backend | `PORT` | Supplied by Render; local default is 8000 |
| AI backend | `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD`, `SMTP_FROM` | Optional email verification delivery; configure the complete provider set when enabling email |
| AI backend | `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, `TWILIO_FROM_NUMBER` | Optional SMS verification delivery; configure the complete provider set when enabling SMS |
| Menu backend | `APP_ENV=production` | Enables fail-closed production validation |
| Menu backend | `MENU_DATABASE_URL` | Menu-owned PostgreSQL URL with TLS `sslmode` |
| Menu backend | `MENU_SERVICE_API_KEY` | Shared service authentication key, at least 32 characters |
| Menu backend | `FRONTEND_ORIGINS` | Exact HTTPS frontend origin (Render supplies this reference) |
| Static frontend | `VITE_AI_API_URL`, `VITE_MENU_API_URL` | Public HTTPS service URLs. Vite embeds these in browser assets; never put credentials here. |

Set independent strong values for JWT and service authentication. Migration URLs are intentionally absent from web services.

## Release and migration procedure

1. Confirm CI passed, review the release diff, and confirm Render has the required secret settings.
2. Take and retain provider-managed backups for both PostgreSQL databases before schema changes. This repository does not create or confirm those backups.
3. Run each schema migration as an explicit one-off release operation from its service image/environment: backend `alembic upgrade head` with `MIGRATION_DATABASE_URL`; menu backend `alembic upgrade head` with `MENU_MIGRATION_DATABASE_URL`. The URLs must target only their respective database, and must not be injected into long-running web replicas.
4. Confirm each `alembic current` matches its `alembic heads`, then roll out the app services. Render's `autoDeployTrigger: checksPass` blocks deployment when repository CI fails, but it does not run schema migrations.
5. Configure the three `FOODAI_SMOKE_*_URL` variables for the intended non-production or explicitly authorized environment and run `python scripts/deployment_smoke.py`. This performs GET requests only and verifies health/readiness plus anonymous auth rejection.
6. Review provider logs and readiness after rollout. `/health` confirms process responsiveness; `/ready` confirms declared dependencies.

## Backup and restore

Use the managed PostgreSQL provider's encrypted, retention-controlled backups and point-in-time recovery for production. Grant restore access only to the operator role responsible for database recovery. Record the backup identifier and recovery point in the incident record; do not store credentials in the repository.

Before relying on a backup policy, restore a backup into a separate disposable database using the provider's documented restore workflow. Verify both service schemas, Alembic revisions, representative row counts, and application read-only smoke checks against the restored target. Never point a restore command at the live database. For local validation of the archive and PostgreSQL restore path, first start the verified disposable test database, then run `backend/.venv/Scripts/python.exe scripts/verify_disposable_postgres_backup.py` on Windows (or `backend/.venv/bin/python` on Linux). The helper validates the exact labeled loopback test container, creates a uniquely named temporary database, restores a custom-format archive, compares representative customer/order counts, and removes only its own temporary database/archive. A production backup has not been configured or verified as part of this milestone.

## Rollback and diagnosis

Prefer rolling the application service back to the prior image when the migration remains backward compatible. Do not automatically downgrade a production schema: inspect the migration and data impact, take a fresh backup, and perform a reviewed recovery operation. If a schema rollback is unsafe, restore to a separate database and use the provider's controlled cutover procedure.

For failures, check in this order: Render deploy/build result; `/health`; `/ready` safe check categories; database provider availability and connection limits; exact CORS origin; service API key agreement; migration current/head revisions. Public readiness deliberately omits URLs and exception text. Use private provider logs for details and never paste credentials or full connection URLs into issue reports.

## Local verification

Use `powershell.exe -NoProfile -ExecutionPolicy Bypass -File scripts/test-postgres.ps1 -Action RunSmoke` to start both services and the static frontend against the verified disposable PostgreSQL container, then execute the read-only deployment smoke checks. The runner restores inherited environment values and stops only the service processes that it starts. Use the same runner's `RunBrowserTests` action for the complete local Playwright suite. Run the backup validation helper above separately when checking the disposable restore path. Keep development, test, and production URLs separate. `backend/.env.example`, `menu-backend/.env.example`, and `frontend/.env.example` contain placeholders/public URLs only. The frontend env file can only contain public service origins.
