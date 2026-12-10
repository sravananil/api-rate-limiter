# Architecture

## System overview

```mermaid
flowchart TB
    Client[API client or browser] -->|same-origin HTTP| Web[Nginx frontend]
    Edge[Optional TLS reverse proxy] --> Web
    Web -->|/api, /health, /ready| App[FastAPI middleware and routes]
    App -->|API-key and tier queries; violation writes| DB[(PostgreSQL)]
    App -->|atomic Lua decision; usage counters| Cache[(Redis)]
    Prom[Trusted Prometheus scraper] -.->|/metrics on private network| App
    Provision[db-roles job] --> DB
    Migration[Alembic migration and idempotent tier seed] --> DB
    App --> Logs[Structured JSON stdout logs]
```

The Compose stack binds the frontend to loopback by default. PostgreSQL and
Redis are only on the private network and have no published host ports. TLS is
not terminated by this repository's Compose configuration; terminate it at a
maintained edge proxy or managed load balancer before public deployment.

## Component responsibilities

| Component | State/role |
| --- | --- |
| FastAPI / Uvicorn | HTTP routes, API-key authentication, tier lookup, rate-limit middleware, health and metrics endpoints |
| Redis | Atomic fixed-window counters, their expirations, and short-lived per-key usage totals |
| PostgreSQL | Hashed API keys, ownership, active/expiry/revocation state, tiers, and violations |
| Alembic | Versioned schema upgrades; migrations run as the migration role |
| `db-roles` job | Idempotently provisions separate bootstrap, migration, and runtime roles |
| Vite/React | Dashboard client; reads backend data through the Nginx same-origin API proxy |
| Nginx | Serves static production assets and forwards API/health requests over the private network |
| Prometheus client | Emits bounded-label process/application metrics; no scraper is bundled |

The backend starts two Uvicorn workers. Prometheus multiprocess files are stored
in container temporary storage and cleared when the backend starts, so
application counters reset on restart.

## Request flow

```mermaid
sequenceDiagram
    participant C as Client
    participant N as Nginx
    participant A as FastAPI middleware
    participant P as PostgreSQL
    participant R as Redis
    C->>N: HTTP request + optional X-API-Key
    N->>A: Forward request over private network
    alt API key supplied
        A->>P: Hash key lookup; active, expiry, owner, tier
        P-->>A: Key record and current tier limits
        alt Invalid, revoked, or expired
            A-->>C: 401
        else Database unavailable
            A-->>C: 503
        end
    else No API key
        A->>A: Use client IP; trust X-Forwarded-For only from configured proxy
    end
    A->>R: Execute atomic fixed-window Lua check
    alt Redis unavailable and fail-closed
        A-->>C: 503
    else Redis unavailable and fail-open
        A->>N: Continue request with degraded marker
        N-->>C: Endpoint response + X-RateLimit-Degraded
    else Limit reached
        A->>P: Insert violation record
        A->>R: Increment aggregate usage counter
        A-->>C: 429 + rate-limit headers
    else Allowed
        A->>N: Continue to endpoint
        N-->>C: Endpoint response + rate-limit headers
        A->>R: Increment aggregate usage counter
    end
```

Health, readiness, metrics, and API documentation paths bypass rate-limit
middleware. Observability middleware assigns a new request ID, measures latency,
records bounded metrics, and emits structured completion logs.

## Rate-limit algorithm

For an identifier and window length `W`, the service computes the fixed window
start from the current Unix timestamp and uses a Redis key scoped to that
identifier and start time. A Lua script performs these operations as one atomic
Redis execution:

1. Read the counter.
2. Return a rejection if it is already at or above the limit.
3. Otherwise increment it and set the TTL to the time remaining in the window.
4. Return the decision and current count to the middleware.

The middleware returns the remaining quota, reset time, and retry delay. This
avoids the prior separate-read/increment race. Fixed-window boundary bursts
remain possible when traffic spans adjacent windows. A single Redis instance is
the availability and durability boundary; the current deployment has no Redis
replica or automatic failover.

## Persistent and ephemeral data

- API-key plaintext is returned once and never persisted. PostgreSQL stores its
  SHA-256 digest and ownership/tier/lifecycle metadata.
- Tier rows are seeded idempotently; custom limits are database-backed.
- Violation rows are written on rejected requests, not on every success.
- Redis stores the active window count and aggregate usage hash with expiration.
- Redis uses AOF with `appendfsync everysec`; a host crash may lose roughly the
  most recent second of writes. Counter loss or fail-open operation changes
  enforcement state, not the PostgreSQL key/tier source of truth.
- PostgreSQL data is on a named volume. `docker compose down` preserves it;
  `down -v` destroys it and is not an ordinary rollback step.

## Data access and load

Each API-key request performs a PostgreSQL key lookup and a tier lookup before
the Redis decision. Successful requests then update a Redis aggregate usage
counter. Rejected requests additionally insert a PostgreSQL violation
synchronously. This keeps success-path persistence light, but key/tier lookup
and synchronous rejection logging are plausible load costs. The short local
k6 runs do not isolate either cost; see
[PERFORMANCE_REPORT.md](./PERFORMANCE_REPORT.md).

## Deployment and failure boundaries

Compose starts PostgreSQL and Redis, provisions roles, runs Alembic plus tier
seeding, then starts the backend and frontend. PostgreSQL and Redis health
dependencies gate startup. `/health` reports dependency state; `/ready` returns
503 while either dependency is unavailable. Redis fail mode controls request
handling during outages. PostgreSQL failure prevents API-key authentication and
the associated request returns 503.

This remains a single-host reference deployment. Production HA, point-in-time
database recovery, distributed tracing, an external identity provider, and
centralized secret management are not included.
