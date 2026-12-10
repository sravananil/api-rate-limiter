# Contributing

## Development setup

Use Python 3.12, Node.js 22, Docker Desktop with Compose, and PowerShell on
Windows. Do not use real customer data or production credentials for local
tests.

```powershell
Copy-Item .\.env.example .\.env
.\scripts\New-LocalSecrets.ps1
docker compose -p rate-limiter-phase6 up --build -d
```

The root `.env.example` contains Compose configuration and secret-file paths.
Generated secret values belong under the ignored `secrets/` directory, not in
source or `VITE_*` variables.

## Backend tests

The backend test profile uses a disposable PostgreSQL database ending in
`_test` and Redis database 15. On first setup, create the test database owned by
the migration role (substitute names if changed in `.env`):

```powershell
docker compose -p rate-limiter-phase6 exec -T postgres `
  createdb -U rate_limiter_admin --owner=rate_limiter_migrator rate_limiter_test
docker compose -p rate-limiter-phase6 --profile test run --rm backend-tests
```

The test fixture deletes API-key and violation rows in the selected database;
it refuses databases without the `_test` suffix. Never override this guard to
run against an application database. The test service applies Alembic
migrations and idempotent tier seeding before running pytest.

For a local virtual environment, install runtime and dev dependencies
separately:

```powershell
Set-Location .\backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt -r requirements-dev.txt
python -m pytest tests
```

The local test command requires PostgreSQL and Redis to be reachable and
configured with an isolated `_test` database plus Redis DB 15. Prefer the
Compose test profile above when those services are not already configured.

## Frontend checks

```powershell
Set-Location .\frontend
npm ci
npm test
npm run build
```

`npm run build` runs the TypeScript project build before Vite creates the
production bundle. Add tests for changed user-visible or API behavior; avoid
tests that only restate constants or library behavior.

## Code and migration guidelines

- Keep changes surgical and preserve existing response shapes unless the change
  requires otherwise.
- Keep Redis responsible for high-speed counting and PostgreSQL responsible for
  durable identity/tier/violation data.
- Never log raw API keys, admin tokens, passwords, or connection URLs.
- Keep Prometheus labels bounded; never label by key, owner, IP, endpoint, or
  arbitrary user input.
- Use timezone-aware UTC timestamps. Interpret legacy naive API expiry inputs
  as UTC and preserve historical naive database timestamps as UTC during
  migrations.
- Add forward-only Alembic migrations for schema changes. Test upgrades against
  a disposable database with representative data before deployment. Do not
  delete or recreate persistent volumes as a migration strategy.
- Do not add a dependency when an existing library or standard-library feature
  is sufficient. Keep test-only dependencies in `requirements-dev.txt`.
- Avoid demo-only simulated data in the dashboard; report missing backend data
  rather than inventing analytics.

## Pull request/release hygiene

- Run backend and frontend tests and the production frontend build.
- Validate the relevant Docker Compose configuration and image builds.
- Check `.gitignore`, `git status`, and the staged file list before committing.
- Do not commit `.env`, generated secret files, backups, logs, or test data.
- Describe what was run and report skipped/failed tests rather than implying
  they passed.
- Review [SECURITY.md](./SECURITY.md) and
  [RELEASE_CHECKLIST.md](./RELEASE_CHECKLIST.md) for release-specific gates.
