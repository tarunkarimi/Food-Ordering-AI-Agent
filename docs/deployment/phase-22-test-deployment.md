# Phase 22 isolated test deployment runbook

This runbook covers the Supabase project `food-ordering-ai-agent-new` and three
separate Render test services. It is for a controlled test environment only.
It has not been executed against Supabase or Render.

## Current release and safety boundary

The reviewed branch is `feature/persistence-build-001`, currently at
`f664ef4902b79d406852e898f30fa838b0512ecf`. The menu readiness correction in
`menu-backend/order_storage.py` and its regression in `menu-backend/test_main.py`
are local changes and are not included in that commit. A deployment from the
remote branch will not contain them until they are reviewed and published.

Do not use the existing production `render.yaml` to create these services. It
names the live services and enables deploys after checks pass. Create the test
services manually, under unique names, and keep automatic deploys disabled.
Render can start an initial deployment when a service is created; do not create
the service until the database preflight and migrations below have succeeded.

## Supabase connection and schema ownership

The project details supplied for this setup are:

- Project: `food-ordering-ai-agent-new`
- Region: Seoul
- Session Pooler host: `aws-1-ap-northeast-2.pooler.supabase.com`
- Database: `postgres`
- Session Pooler port: `5432`

Before any migration, verify in the Supabase dashboard that the copied
connection string belongs to this exact test project and that the project is
disposable. A database name of `postgres` alone does not prove project
identity. Confirm an available backup or establish a secure export/restore path.
Never put a password or complete URL in source, shell history, logs, or this
document.

Use the dashboard-generated Direct Connection for migrations only if the
migration runner can reach its network address (Supabase Free direct endpoints
can require IPv6). Otherwise use the supplied Session Pooler connection on
port `5432`, which is IPv4 compatible. Do not use Transaction Pooler port
`6543`. Direct and session connections support the session behavior and
prepared statements used by the persistent SQLAlchemy/psycopg clients. Set
`sslmode=require`; percent-encode reserved characters in passwords before
putting them in a URL. The application normalizes `postgres://` and
`postgresql://` to `postgresql+psycopg://` and preserves URL query parameters.
Use the exact host and username from Supabase Connect; for the shared pooler,
the username includes the project reference (for example,
`<role>.<PROJECT_REF>`). See [Supabase connection guidance](https://supabase.com/docs/guides/database/connecting-to-postgres).

The two services can share this PostgreSQL database while retaining separate
schemas and Alembic histories:

- AI tables and AI migration history are in `public`; its history table is
  `public.alembic_version`, currently headed by `0014_order_operations`.
- Menu order tables are in `menu_backend`; the menu migration history table is
  `public.menu_backend_alembic_version`, currently headed by
  `0001_durable_orders`.
- The menu service's readiness check reads its own version table and verifies
  the `menu_backend.orders` and `menu_backend.order_items` structures.

## Database roles and permissions

Use four distinct login roles. Do not use Supabase `service_role` (a Data API
role) or a Supabase-reserved administrative role for either application.
Supabase's `postgres` role is an admin role, not an unrestricted PostgreSQL
superuser; use it only for approved bootstrap/administrative work, never as a
long-running application credential.

| Role | Required scope |
|---|---|
| `ai_runtime` | `CONNECT`; `USAGE` on `public`; only the table DML used by AI application code on `users`, `user_verification_codes`, `user_sessions`, `carts`, `cart_items`, `order_history`, `user_preferences`, `login_attempts`, `user_ordering_profiles`, `user_ordering_item_stats`, `user_ordering_restaurant_stats`, `user_ordering_processed_orders`, `user_ai_memories`, and `order_operations`; sequence usage for inserted identity/serial columns. No DDL and no write access to `public.alembic_version`. |
| `ai_migrator` | Short-lived migration credential. It must create/alter AI tables and indexes in `public` and own/manage `public.alembic_version` and AI-created objects. Do not leave this credential in the AI web service environment. |
| `menu_runtime` | `CONNECT`; `USAGE` on `menu_backend`; `SELECT`, `INSERT`, and `UPDATE` on `menu_backend.orders` and `menu_backend.order_items`; `USAGE`/`SELECT` on the generated `order_items` sequence; read-only access to `public.menu_backend_alembic_version` for readiness. No AI-table access and no DDL. Ensure its `search_path` includes `public` for the version-table query. |
| `menu_migrator` | Short-lived migration credential. It must create the `menu_backend` schema, own/manage menu tables and their indexes/sequence, and create/manage the menu version table in `public`. Do not leave this credential in the menu web service environment. |

The application does not use PostgREST/RLS for its own tables; user and tenant
authorization is enforced in the backend. Do not expose these database
credentials to the browser. Keep AI and menu objects owned by their respective
migration roles, and grant runtime rights to application roles. Do not grant
membership in `postgres`, `supabase_admin`, `supabase_auth_admin`, or
`service_role`.

### Why there is no executable role-setup SQL file

The object names and application access paths can be derived from the
migrations and source, but the effective privileges cannot be safely finalized
without inspecting this project's existing role memberships, `PUBLIC` grants,
schema ownership, and default privileges. Blanket default grants in `public`
could give `ai_runtime` write access to `alembic_version`, and blanket
revocations could disrupt Supabase-managed features. The menu migrator also
needs narrowly bounded rights to create a schema and a version table in
`public`. For these reasons this repository contains a manual role plan, not an
unverified `CREATE ROLE`/`GRANT` script.

Before applying grants, have the project owner inspect effective privileges
and role inheritance in the Supabase SQL Editor. These are read-only checks;
substitute the four role names after they have been created:

```sql
SELECT rolname, rolinherit, rolcanlogin, rolsuper, rolcreaterole, rolcreatedb
FROM pg_roles
WHERE rolname IN ('ai_runtime', 'ai_migrator', 'menu_runtime', 'menu_migrator');

SELECT member_role.rolname AS member, granted_role.rolname AS granted_role
FROM pg_auth_members m
JOIN pg_roles member_role ON member_role.oid = m.member
JOIN pg_roles granted_role ON granted_role.oid = m.roleid
WHERE member_role.rolname IN ('ai_runtime', 'ai_migrator', 'menu_runtime', 'menu_migrator');

SELECT r.rolname,
       has_schema_privilege(r.rolname, 'public', 'USAGE') AS public_usage,
       has_schema_privilege(r.rolname, 'public', 'CREATE') AS public_create,
       has_schema_privilege(r.rolname, 'menu_backend', 'USAGE') AS menu_usage,
       has_schema_privilege(r.rolname, 'menu_backend', 'CREATE') AS menu_create
FROM pg_roles r
WHERE r.rolname IN ('ai_runtime', 'ai_migrator', 'menu_runtime', 'menu_migrator');

SELECT owner.rolname AS default_acl_owner, n.nspname AS schema_name,
       d.defaclobjtype, d.defaclacl
FROM pg_default_acl d
JOIN pg_roles owner ON owner.oid = d.defaclrole
LEFT JOIN pg_namespace n ON n.oid = d.defaclnamespace
WHERE owner.rolname IN ('ai_runtime', 'ai_migrator', 'menu_runtime', 'menu_migrator');
```

Confirm effective table and sequence privileges with `has_table_privilege` and
`has_sequence_privilege` for each service role. Keep `ai_runtime` away from
AI's migration history and keep `menu_runtime` away from AI tables. Do not
apply global `PUBLIC` revocations without reviewing their effect on Supabase
services. Review default privileges after each migration because the default
ACL owner must match the role that creates the objects. Avoid a blanket
`public` default grant that also grants runtime writes on Alembic history.

## Migration runbook

Use a clean checkout of the reviewed release that does not contain a local
`backend/.env`. Inject the test migration URL from a secret manager directly
into the migration process. The AI Alembic environment reads `DATABASE_URL`;
the menu Alembic environment reads `MENU_MIGRATION_DATABASE_URL` (and has a
runtime-URL fallback, which this runbook deliberately avoids).

1. Confirm project reference, `postgres` database, Seoul project, empty or
   disposable state, backup/restore path, role grants, and SSL settings.
2. From `backend/`, with `DATABASE_URL` set only for this controlled process:

   ```powershell
   uv run --no-sync alembic upgrade head
   ```

3. From `menu-backend/`, with `MENU_MIGRATION_DATABASE_URL` explicitly set:

   ```powershell
   alembic upgrade head
   ```

4. Verify both histories and menu objects using read-only SQL:

   ```sql
   SELECT version_num FROM public.alembic_version;
   -- Expected: 0014_order_operations

   SELECT version_num FROM public.menu_backend_alembic_version;
   -- Expected: 0001_durable_orders

   SELECT table_name
   FROM information_schema.tables
   WHERE table_schema = 'menu_backend'
     AND table_name IN ('orders', 'order_items')
   ORDER BY table_name;
   -- Expected: order_items, orders
   ```

Do not put the migration credential in either long-running service. The AI
runtime has only `DATABASE_URL`, so its migration URL is supplied temporarily
to the command and replaced with the runtime URL in the service configuration.
The menu runtime needs `MENU_DATABASE_URL`; its migration URL is only supplied
to the controlled migration process.

## Render test services

Create these as new, manually configured Render services. Use branch
`feature/persistence-build-001`; do not apply the existing production
`render.yaml` or edit the live services. Disable automatic deploys initially.
If the Render creation flow would deploy immediately, wait until database
preflight and migrations are complete before creating the service.

| Service | Root directory | Build command | Start command | Health |
|---|---|---|---|---|
| `food-ordering-menu-backend-test` | `menu-backend` | `pip install -r requirements.txt` | `uvicorn main:app --host 0.0.0.0 --port $PORT` | `/health` |
| `food-ordering-ai-backend-test` | `backend` | `uv sync --frozen --no-dev --no-install-project` | `uv run --no-sync uvicorn src.main:app --host 0.0.0.0 --port $PORT` | `/ready` |
| `food-ordering-frontend-test` | `frontend` | `npm ci && npm run build` | Static site, publish `dist` | — |

Set these environment values in the test services only:

| Service | Variables |
|---|---|
| Menu backend | `MENU_DATABASE_URL` using `menu_runtime`; `MENU_SERVICE_API_KEY` shared privately with AI; `FRONTEND_ORIGINS` set only to the test frontend origin; Render supplies `PORT`. Do not keep `MENU_MIGRATION_DATABASE_URL` on this runtime service. |
| AI backend | `DATABASE_URL` using `ai_runtime`; `JWT_SECRET_KEY` generated for test; `MENU_BACKEND_URL` set to the test menu service URL; the same private `MENU_SERVICE_API_KEY`; `GOOGLE_API_KEY` for the test provider account; `FRONTEND_ORIGINS` set only to the test frontend origin; Render supplies `PORT`. |
| Frontend | `VITE_AI_API_URL` and `VITE_MENU_API_URL` set to the test backend URLs. These are public build-time URLs; never put secrets in `VITE_*`. |

The AI configuration requires `MENU_SERVICE_API_KEY` and `JWT_SECRET_KEY` to
be at least 32 characters. The backend defaults include a SQLAlchemy pool size
of 5 with up to 10 overflow connections; the menu pool allows 5 plus 5. Check
the Supabase plan's connection limits before choosing pool overrides. Free
Render services cannot run one-off jobs or rely on paid pre-deploy commands;
do not move migrations into a service start command.

Deployment order after the test database is migrated:

1. Configure and deploy the menu backend; verify its `/health` response.
2. Configure AI with that exact test menu URL and test frontend origin; verify
   `/health` and `/ready`.
3. Configure/build the frontend with the two test URLs. Recheck that both
   backends allow only the test frontend origin.
4. Use synthetic accounts and data only. Do not connect the test services to
   live databases, service keys, provider accounts, or frontend URLs.

The existing production `render.yaml` uses `autoDeployTrigger: checksPass` and
references the live service names. A separate test blueprint was not created
because changing or applying it risks altering the production services.
The existing web services specify Singapore; use Singapore for test web
services if available, while accounting for the Supabase database being in
Seoul. Render documents that Free web services do not support one-off jobs and
that pre-deploy commands require a paid service type ([Free plan limitations](https://render.com/docs/free), [Blueprint reference](https://render.com/docs/blueprint-spec)).

## OTP-safe authentication testing

The code sends email through `SMTP_SSL` and phone codes through Twilio. There
is no test-only delivery stub in the service configuration. Use an isolated
SMTP capture service/account that cannot deliver to external recipients, and
use synthetic inbox addresses controlled by the test team. The SMTP sandbox
must support implicit TLS because the implementation calls `SMTP_SSL`; use its
test-only `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD`, and
`SMTP_FROM` values. Supply them only to the AI test service. Do not configure
Twilio variables for this test. Keep `LOCAL_OTP_LOGGING=false`.

Restrict access to the sandbox inbox, use short retention, and read a captured
code only through the sandbox's protected test inbox. Do not place codes in
service logs, traces, CI artifacts, screenshots, or issue reports. If an
SMTP capture service is unavailable, signup/login E2E remains blocked; do not
enable OTP logging or weaken authentication to work around it.

## Checkout and cancellation recovery

The AI backend records operations in `public.order_operations`. Current
statuses are `pending`, `upstream_confirmed`, and `completed`; there is no
terminal `failed` status. A retryable error is recorded in `last_error_code`
while the operation remains pending. Do not infer success from an attempt
count or error code.

Operators may inspect stale operations with a restricted read-only role. Do
not select `request_json`, `response_json`, or `idempotency_key`, and do not
copy row contents into logs or tickets:

```sql
SELECT id, user_id, operation_type, subdomain, order_id, status,
       attempts, last_error_code, created_at, updated_at
FROM public.order_operations
WHERE status <> 'completed'
ORDER BY updated_at;
```

Treat an operation as stale only after checking that no request is currently
in progress. Restrict this query to authorized test operators and synthetic
users.

- **Checkout:** retry only as the original authenticated user, with the same
  cart payload and same `Idempotency-Key`. The frontend stores the intent in
  `sessionStorage` keyed to the session and cart fingerprint, so retry from
  the same browser session when possible. The menu service has a unique key
  constraint scoped by user, tenant, and key; a replay of the same request
  returns the existing order, while a changed request conflicts. Never mint a
  new key for an uncertain checkout.
- **Cancellation:** the authenticated `DELETE /api/cart/orders/{order_id}`
  route uses a deterministic key based on user and order. Retry that route as
  the same user. Menu cancellation itself is idempotent. Do not call checkout
  to recover a cancellation.
- **Lost browser session:** the checkout key and payload are stored in the
  outbox but there is no operator-facing recovery endpoint or command-line
  tool. Do not edit the database or expose the key/payload. For test data,
  recovery requires the same authenticated session or a future restricted
  owner-authenticated recovery action that looks up the user's incomplete
  operation server-side and replays only the stored payload and key. That
  action does not exist yet; lost-session checkout recovery is therefore
  blocked.
- **Never edit directly:** do not change/delete outbox rows, status, attempts,
  fingerprints, order IDs, payload JSON, or idempotency keys. Do not mark an
  uncertain order completed manually.

There is no background reconciler. If a customer/test operator never retries,
pending work can remain unresolved. Inspect and escalate rather than
repeatedly retrying or claiming unattended recovery.

## Pre-deployment gates

Do not create/deploy the Render services until all are true:

- Supabase dashboard confirms the exact test project reference and target.
- Backup/restore path and custom role privileges are reviewed.
- Both migration histories and required menu tables are verified.
- The local menu readiness change has been reviewed and is present in the
  remote commit selected for deployment.
- Test Render variables, URLs, shared service key, JWT secret, and CORS are
  configured without production values.
- SMTP capture is configured if authentication E2E is required.
- Operators accept the request-driven reconciliation limitation or implement
  the narrowly scoped owner-authenticated recovery action.

These gates have not been executed by this runbook author. No database,
Render service, SMTP sink, real order, or payment has been contacted.
