# Production API Rate Limiter

RateGuard is a single-host API rate-limiting service with a FastAPI backend, a
Redis fixed-window counter, PostgreSQL-backed API keys and subscription tiers,
and a React dashboard.

> **Readiness:** Conditionally ready for a controlled, single-host pilot. It is
> not ready for public internet-facing or high-availability workloads without
> the mitigations in [SECURITY.md](./SECURITY.md).

## Problem and goals

An API needs to reject excess traffic consistently, including when many requests
arrive at once, while keeping counter operations fast and API credentials
manageable. RateGuard keeps the hot request counter in Redis and durable key,
tier, and violation records in PostgreSQL.

## Features

- Atomic Redis Lua fixed-window checks, with per-key tiers and `429` response
  headers.
- PostgreSQL API-key creation, one-time key display, validation, expiry,
  rotation, revocation, and owner association.
- Free, Pro, and Enterprise limits stored in PostgreSQL.
- Configurable Redis fail-open/fail-closed behavior and dependency health checks.
- Prometheus-compatible metrics, JSON logs, and server-generated request IDs.
- React/TypeScript dashboard for current usage, keys, subscriptions, violations,
  and dependency health.
- Docker Compose deployment with persistent PostgreSQL/Redis volumes, file-based
  secrets, non-root application containers, and an isolated test profile.

## Technology choices

| Technology | Purpose |
| --- | --- |
| Python 3.12, FastAPI, Uvicorn | Typed HTTP API and asynchronous ASGI application |
| Redis 7 and Lua | Low-latency, atomic request counter decisions |
| PostgreSQL, SQLAlchemy 2, Alembic | Durable API-key, tier, and violation data; versioned schema |
| React 19, TypeScript, Vite | Dashboard UI, compile-time checks, and optimized static build |
| Nginx unprivileged | Serves the production frontend and proxies API requests |
| Docker Compose | Reproducible single-host deployment and isolated integration-test profile |
| Prometheus client | Bounded-label application metrics in Prometheus exposition format |
| k6 | Concurrent HTTP load tests with expected 429s separated from server errors |

## Architecture

```mermaid
flowchart LR
    Browser[Browser / dashboard] -->|HTTP locally; terminate TLS at an edge proxy in production| Nginx[Unprivileged Nginx]
    Nginx -->|/api and health paths| API[FastAPI, 2 Uvicorn workers]
    API -->|API-key and tier lookups; violation inserts| PG[(PostgreSQL)]
    API -->|Lua rate-limit decision and short-lived usage counters| Redis[(Redis with AOF)]
    Scraper[Trusted Prometheus scraper] -.->|Private-network /metrics| API
    Migrate[Role setup, Alembic migration, tier seed] --> PG
```

See [ARCHITECTURE.md](./ARCHITECTURE.md) for the request sequence and component
responsibilities.

## Request lifecycle

1. Nginx forwards the request to FastAPI on the private Compose network.
2. The middleware validates a supplied API key against PostgreSQL, including
   active/revoked/expiry status, and loads its tier. Requests without a key use
   the client IP; forwarding headers are considered only from configured trusted
   proxies.
3. Redis executes the fixed-window decision in one Lua invocation. Allowed
   requests continue; rejected requests return `429` and create a violation row.
4. PostgreSQL retains identity, tier, and violation data; Redis retains the
   short-lived counters. Successful requests do not create violation rows.

## Atomic rate limiting

Each identifier and fixed time window maps to a Redis key. Lua runs atomically
with respect to other Redis commands: it reads the counter, rejects if the
configured limit has already been reached, otherwise increments and sets the
window expiration. The application cannot interleave another request between
the read and increment.

This prevents concurrent requests from exceeding a limit within one fixed
window. Fixed windows can still allow a boundary burst spanning two adjacent
windows; this is an algorithm characteristic, not an atomicity failure.

Successful and rejected responses include `X-RateLimit-Limit`,
`X-RateLimit-Remaining`, and `X-RateLimit-Reset`; rejections also include
`Retry-After`.

## API keys, tiers, and degraded mode

Raw API keys are generated with cryptographic randomness and only their SHA-256
hashes are stored. The raw value is returned only during creation/rotation.
PostgreSQL is the source of truth for key state and tier configuration; Redis is
the source of truth for current-window counters.

`REDIS_FAIL_MODE=closed` rejects rate-limited requests with HTTP 503 when Redis
is unavailable. `open` continues the request and adds
`X-RateLimit-Degraded: true`. Fail-open improves availability but can allow
unlimited traffic during an outage; fail-closed preserves enforcement but
reduces availability. See [SECURITY.md](./SECURITY.md).

## API documentation

The route list, authentication rules, request fields, response behavior, and
known unauthenticated demo routes are in
[API_DOCUMENTATION.md](./API_DOCUMENTATION.md). Interactive FastAPI docs are at
`/docs` when the backend is reachable.

## Docker setup

Requirements: Docker Desktop with Compose, PowerShell on Windows, and a
supported host with enough resources for the declared limits.

```powershell
Copy-Item .\.env.example .\.env
.\scripts\New-LocalSecrets.ps1
docker compose -p rate-limiter-phase6 config --quiet
docker compose -p rate-limiter-phase6 up --build -d
docker compose -p rate-limiter-phase6 ps
```

Open `http://127.0.0.1:8080`. PostgreSQL and Redis are not host-published.
Compose file-backed secrets are not an encrypted vault; use an orchestrator or
managed secret store for production. Do not use `docker compose down -v` on a
deployment with data you need to keep. Keep the same Compose project name when
upgrading an existing deployment; the project name is part of the named-volume
identity.

See [DEPLOYMENT.md](./DEPLOYMENT.md) for backups, role provisioning, TLS
termination, health checks, and rollback guidance.

## Testing

The backend test profile uses the non-production `rate_limiter_test` database
and Redis database 15. The PostgreSQL test fixture refuses to run unless its
database name ends in `_test`. Create the test database once on a fresh Compose
volume (adjust role names to match `.env`):

```powershell
docker compose -p rate-limiter-phase6 exec -T postgres `
  createdb -U rate_limiter_admin --owner=rate_limiter_migrator rate_limiter_test
docker compose -p rate-limiter-phase6 --profile test run --rm backend-tests
```

The test image installs pytest separately from the production backend image.
The test service migrates and seeds only the test database. Its PostgreSQL
fixture clears API-key and violation rows in that `_test` database; never point
it at a live application database.

Frontend tests and TypeScript/production build:

```powershell
Set-Location .\frontend
npm ci
npm test
npm run build
```

The backend suite includes a 100-concurrent-request Redis test. Its expected
result at a limit of 10 is **10 allowed and 90 rejected**. Load-test methodology
and measured results are in [PERFORMANCE_REPORT.md](./PERFORMANCE_REPORT.md).

## Recorded load-test results

These are the recorded five-second local k6 runs from the Phase 6 validation,
not a production capacity guarantee. Each run started with a clean Free-tier
key/window. Only HTTP 200 and 429 were expected; unexpected-response rate was
0% in each aligned run.

| VUs | Requests | Allowed | Rejected | RPS | Average | p95 | p99 |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 10 | 1,004 | 10 | 994 | 198.97 | 49.84 ms | 55.83 ms | 66.88 ms |
| 100 | 1,754 | 10 | 1,744 | 321.79 | 294.37 ms | 503.57 ms | 572.75 ms |
| 500 | 2,176 | 10 | 2,166 | 288.41 | 1.39 s | 2.68 s | 2.69 s |
| 1,000 | 2,531 | 10 | 2,521 | 258.66 | 2.69 s | 4.83 s | 5.40 s |

The rising latency and falling throughput above 100 VUs show this local setup
does not establish high-concurrency capacity. See the report for resource samples
and limitations.

## Security and known limitations

- The Compose stack is single-host: one Redis instance, one PostgreSQL instance,
  and no automatic failover.
- TLS termination, public ingress policy, and external authentication for
  administrators are deployment responsibilities.
- `/api/stats/{identifier}`, `/stats/{identifier}`, and demo/testing endpoints
  are not protected by an API key at the handler level. Keep the service behind
  a trusted network until they are removed or protected.
- Rate-limit violations include IP address and user-agent metadata; no
  application retention/cleanup policy is implemented.
- API-key validation performs PostgreSQL lookups on requests; rejected requests
  synchronously write violation rows.
- Historical fields `APIKey.last_used` and `APIKey.requests_today` are retained
  in the schema but are not updated by the current request path.
- Prometheus metrics use bounded labels and do not include raw API keys, hashes,
  owner IDs, endpoints, or IP addresses. Keep `/metrics` on a trusted network.

More detail is in [SECURITY.md](./SECURITY.md) and
[PERFORMANCE_REPORT.md](./PERFORMANCE_REPORT.md). The current v1 assessment is
**conditionally ready for a controlled single-host pilot only**.

## Project documentation

- [ARCHITECTURE.md](./ARCHITECTURE.md) — components and request-flow diagrams
- [API_DOCUMENTATION.md](./API_DOCUMENTATION.md) — endpoints and authentication
- [SECURITY.md](./SECURITY.md) — threat boundaries and remaining risks
- [PERFORMANCE_REPORT.md](./PERFORMANCE_REPORT.md) — measurements and analysis
- [CONTRIBUTING.md](./CONTRIBUTING.md) — development and test workflow
- [RELEASE_CHECKLIST.md](./RELEASE_CHECKLIST.md) — v1.0.0 release gates
