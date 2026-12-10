# Deployment, observability, load testing, and recovery

## Architecture

- FastAPI authenticates API keys and reads subscription limits from PostgreSQL.
- Redis performs atomic fixed-window checks and retains short-lived usage counters.
- The Vite build is served by unprivileged Nginx, which proxies API and health paths
  over the private Compose network.
- PostgreSQL is the source of truth for API keys, tiers, and violations. Redis AOF
  persists rate counters between normal restarts; counters still expire by window.

The Compose stack is a single-host deployment baseline. It is not a multi-region or
high-availability system.

## Secrets and least-privilege database roles

1. Copy `.env.example` to `.env`.
2. Generate local secret files:

   ```powershell
   .\scripts\New-LocalSecrets.ps1
   ```

   The generated `secrets\` directory is ignored by Git. Protect it with host
   filesystem permissions. Compose mounts the secrets as files rather than putting
   their values in container environment variables or image layers. For production,
   source these files from a managed secret store or orchestrator secrets facility;
   local Compose file-backed secrets are not an encrypted vault.
3. Keep `POSTGRES_USER` as the PostgreSQL bootstrap/superuser account. Set distinct
   values for `POSTGRES_APP_USER` and `POSTGRES_MIGRATION_USER`. The `db-roles` job
   idempotently creates/updates non-superuser roles, assigns database/schema and
   migration-object ownership to the migration role, and grants the runtime role
   only schema usage, table DML, and sequence usage.
4. Build and start:

   ```powershell
   docker compose config --quiet
   docker compose up --build -d
   docker compose ps
   ```

   PostgreSQL must become healthy before role provisioning and migrations. The API
   waits for provisioning, migrations, and Redis. Tier seeding is repeatable.
5. Open `http://127.0.0.1:8080`. PostgreSQL and Redis have no host port mappings.

For an existing PostgreSQL volume, role provisioning needs the *current* bootstrap
username and password. Preserve those credentials during the transition; the
official PostgreSQL image does not rotate a password merely because its secret file
changes. Back up first. The role job transfers ownership of existing public-schema
tables and sequences to the migration role before granting runtime DML.

## Backend integration tests

The PostgreSQL integration-test fixture clears API-key and violation rows. Run it
only against a disposable database whose name ends in `_test`; the fixture refuses
to open any other database. The test profile applies migrations and tier seeding,
and uses Redis database 15 rather than the application's database.

On a fresh Compose volume, create the test database once (replace the role and
database names if `.env` uses custom values), then run the test profile:

```powershell
docker compose exec -T postgres `
  createdb -U rate_limiter_admin --owner=rate_limiter_migrator rate_limiter_test
docker compose --profile test run --rm backend-tests
```

Do not drop/recreate the database volume to reset tests. The test fixture clears
only its API-key and violation rows. The test image installs pytest separately;
pytest is not part of the production backend image.

## Metrics, logs, and health

- `GET /metrics` is Prometheus text exposition. It is intentionally not proxied by
  Nginx and the backend has no host-published port. Put a trusted scraper on the
  private network; do not make metrics public.
- `api_requests_total` and `api_request_duration_seconds` have bounded method,
  status-class, decision, credential, and fixed-tier labels. Aggregate API-key and
  tier usage is available without a key/owner/IP label. No raw key, hashed key,
  owner, endpoint parameter, token, or IP is a Prometheus label.
- `rate_limiter_events_total` covers rate-limited, Redis failure, degraded-allow,
  and database-failure events. `service_dependency_available` reports Redis and
  PostgreSQL availability.
- Prometheus multiprocess mode collects both Uvicorn workers. Its temporary files
  live under `/tmp` and are cleared at container start; counters reset on restart.
- Backend request logs are JSON, include a server-generated `X-Request-ID`, method,
  status, bounded decision/tier, and latency. Incoming request IDs are ignored.
  Request paths, headers, API keys, and admin credentials are not included.
- `/health` reports dependency state; `/ready` returns HTTP 503 unless both
  dependencies are available. The backend container health check uses `/ready`.
  Liveness and readiness are not interchangeable: a degraded dependency makes the
  backend unready but does not erase its container or database volume.

## Load tests

The version-and-digest-pinned k6 runner is
`grafana/k6@sha256:89684628f98358ba6cc1a2e604bf2b05d49aad43611ece73a44aafcec06fcf28`.
`loadtest/rate_limit.js` treats only HTTP 200 and 429 as expected; 429 is counted
separately from transport errors, 5xx, and other unexpected responses. It reports
RPS, request latency (including average/p95/p99), allowed/rejected totals, and an
unexpected-response rate.

Create a **disposable Free-tier API key** through the admin-protected `/api/keys`
endpoint. Use a new key for each size so its fixed window starts clean. With the
default Compose project name, run a stage from PowerShell as follows; substitute
the test key only in the local shell:

```powershell
$apiKey = '<disposable load-test key>'
$loadTestPath = (Resolve-Path '.\loadtest').Path
docker run --rm --network api-rate-limiter_private `
  --env "BASE_URL=http://backend:8000" `
  --env "API_KEY=$apiKey" --env VUS=100 --env DURATION=5s `
  --mount "type=bind,source=$loadTestPath,target=/scripts,readonly" `
  grafana/k6@sha256:89684628f98358ba6cc1a2e604bf2b05d49aad43611ece73a44aafcec06fcf28 `
  run /scripts/rate_limit.js
Remove-Variable apiKey
```

Repeat with `VUS=10`, `100`, `500`, and `1000`, using a new key each time. If using a
custom Compose project name, join k6 to that project's private network instead.
Collect `docker stats --no-stream backend postgres redis` during each run for a
point-in-time resource sample; it is not a peak-resource profile. The 1000-VU run
is a short local burst, not evidence of production scalability. Capture the actual
summary and any failures; do not compare expected 429s to server-error rates.

## PostgreSQL backup and restore verification

Create a custom-format backup:

```powershell
$env:COMPOSE_PROJECT_NAME = "rate-limiter-phase6"
python .\scripts\postgres_backup.py backup
```

Run a non-destructive restore verification into a newly named temporary database:

```powershell
python .\scripts\postgres_backup.py restore-verify .\backups\<backup-file>.dump
Remove-Item Env:\COMPOSE_PROJECT_NAME
```

Use the same Compose project name as the running stack. The checked-in
`.env.example` sets `COMPOSE_PROJECT_NAME=rate-limiter-phase6`; substitute your
project name if it differs.

The verifier compares API-key row counts and fingerprints, exact tier names/limits,
and violation row counts/fingerprints between source and restored databases. It
prints no API-key hashes or violation identifiers, and drops only its own temporary
database. Use `--require-fixtures` in a test environment to require non-empty API
key and violation tables. Store backups outside the application host as well, encrypt
them at rest, restrict access, and regularly test a restore to an isolated target.
This tool verifies a same-server restore; it is not a point-in-time recovery system.

Redis uses AOF with `appendfsync everysec`; a host crash can lose roughly the most
recent second of Redis writes. Expiring rate counters are operational state, not
the source of API-key or tier data. Redis is a single instance: there is no
automatic failover or replicated durability. The configured fail-closed policy
returns 503 when rate limiting is unavailable.

## TLS, image updates, migrations, and rollback

- TLS is not terminated in this Compose stack. Keep the frontend bound to
  `127.0.0.1` and put a maintained TLS reverse proxy in front (for example, Caddy,
  Traefik, or a managed load balancer). If the proxy is a container, connect it to
  the edge network, configure the public CORS origin, and set `TRUSTED_PROXIES` to
  only the frontend proxy address and explicitly trusted upstream proxies. Do not
  trust arbitrary forwarding headers or expose the internal backend port.
- PostgreSQL, Redis, Python, Node, Nginx, and k6 references are pinned by immutable
  image digests. Update them deliberately: review upstream security advisories,
  resolve and test new digests, then rebuild and deploy.
- Resource ceilings are declared in Compose (`deploy.resources.limits`). Tune them
  from production measurements; the included values are starting bounds, not
  capacity guarantees.
- Migrations run as the database-owner migration role, separately from the runtime
  application role. Migrations do not drop existing tables. The UTC conversion
  migration can downgrade timestamps back to naive UTC; the original schema
  baseline refuses to drop tables on downgrade. Take a verified backup before
  schema changes. For an incompatible release, stop traffic, deploy a
  forward-compatible migration/application version, or restore a verified backup
  to a separate database and explicitly cut over; do not delete the data volume or
  blindly run a downgrade.
- The UTC timestamp migration converts existing timezone-naive timestamps using
  `AT TIME ZONE 'UTC'`. Historical values were written with UTC-naive Python
  timestamps; verify that assumption for any externally modified database before
  deploying the migration.
- Normal stop/redeploy preserves named volumes:

  ```powershell
  docker compose down
  docker compose up --build -d
  ```

  Never add `-v` to a normal stop. Keep the prior image digests and database backup
  available for a reviewed rollback.
