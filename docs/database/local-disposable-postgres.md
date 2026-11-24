# Local disposable PostgreSQL for integration tests

Production Supabase is never a test target. The repository provides a separate
PostgreSQL 16 container named `food_ordering_ci` with a generated local-only
role and password, bound only to `127.0.0.1:55432`. The container has no persistent volume; destroying
it removes its database. The password is kept in a file under the current
user's temporary directory and is not printed or stored in the repository.

## Requirements

- Windows 10/11 with Docker Desktop installed and running.
- The `postgres:16` Docker image already cached locally. The helper will not
  download images automatically. If it is absent, check available disk space
  before deciding whether to run `docker pull postgres:16`.
- The backend virtual environment created using `backend/TESTING.md`.
- Menu backend Python dependencies installed from `menu-backend/requirements.txt`.

The helper does not edit either `.env` file and does not reuse application or
Supabase credentials.

## Start and verify

Run these commands from the repository root in PowerShell:

```powershell
.\scripts\test-postgres.ps1 -Action Start
.\scripts\test-postgres.ps1 -Action Verify
```

`Start` checks that Docker is running and the image is already cached, creates
a random password in the user temp directory, and waits for PostgreSQL health.
`Verify` confirms the container's Compose project label, database name, role,
and PostgreSQL identity before any migration is allowed.

## Apply migrations and run persistence checks

After verification, run:

```powershell
.\scripts\test-postgres.ps1 -Action RunDbTests
```

The helper sets test-only environment variables in its own process, applies
both Alembic histories to the verified local database, then runs selected
backend persistence/order lifecycle tests and the menu PostgreSQL
idempotency/ownership/concurrency tests. Those test modules clean up their
synthetic rows. No URL or generated password is printed. If a test fails, the
container remains available for inspection and can be destroyed explicitly.

## Stop, restart, destroy

```powershell
.\scripts\test-postgres.ps1 -Action Stop
.\scripts\test-postgres.ps1 -Action Start
.\scripts\test-postgres.ps1 -Action Destroy
```

`Stop` retains the container temporarily. `Destroy` verifies the exact
container name and dedicated Compose project label before removing the
container/network and deleting the temporary password file. There is no named
database volume. Destroying the container permanently removes its test data.

The GitHub Actions backend and menu jobs continue to use their own ephemeral
PostgreSQL services, independently of Supabase and this local container.
