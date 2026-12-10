# Security considerations

## Readiness boundary

The current assessment is **conditionally ready for a controlled single-host
pilot**, not for public internet-facing or high-availability use. The application
does not include a full user identity provider, multi-factor administrator
authentication, rate-limit protection for every diagnostic surface, HA
databases, or TLS termination.

## Credentials and secrets

- API keys are generated from cryptographically secure randomness and stored as
  SHA-256 hashes. The raw key is returned only at create/rotate time.
- Admin credentials are supplied with `X-Admin-Token`. The implementation uses
  one shared static token, not per-admin accounts or an identity/audit system.
- Production settings require PostgreSQL, Redis, and admin secrets; the admin
  token must be at least 32 characters.
- Docker Compose mounts secret files rather than embedding secret values in
  image layers or container environment values. Local file-backed Compose
  secrets are **not encrypted at rest**. Restrict host filesystem access and
  prefer a managed secret store for production.
- `.env`, nested `.env` files, `secrets/`, backups, build outputs, and local
  environments are covered by `.gitignore`. This workspace is not a Git
  repository, so Git index/history scanning cannot be confirmed here.
- Never put an admin token or API key in `VITE_*` variables: Vite embeds those
  values in public browser assets. The dashboard currently keeps entered
  credentials in component memory and does not write them to browser storage.

## Network and proxy trust

- Default Compose publishes only the frontend, bound to `127.0.0.1`. PostgreSQL
  and Redis have no host port mappings; application services use a private
  network.
- The Compose deployment has no built-in TLS termination. Put a maintained
  reverse proxy or managed load balancer in front, enforce HTTPS, configure
  CORS to the real dashboard origin, and set `TRUSTED_PROXIES` only to actual
  proxy addresses.
- The middleware ignores `X-Forwarded-For` from untrusted peers. Violation IP
  metadata now uses the same trusted-proxy resolution rather than trusting a
  supplied header.
- Do not make FastAPI's `/docs`, `/openapi.json`, `/redoc`, `/metrics`, or the
  backend port directly reachable from the public network unless an explicit
  access policy is in place.

## Request and data handling

- API keys are never emitted in logs or Prometheus labels. Request paths and
  headers are also omitted from structured request logs; request IDs are
  generated server-side.
- Prometheus labels are restricted to fixed method/status/decision/tier/
  credential sets. No key, key hash, owner, IP, endpoint, or token is a label.
- Violation records retain endpoint, timestamp, tier/counts, IP address, and
  user agent. These may be personal data. There is no retention/erasure job;
  define a lawful retention period and add a controlled cleanup/archival
  process before production use.
- Successful requests do not create violation rows. Rejected requests write a
  row synchronously; heavy rejection traffic can make PostgreSQL a bottleneck.
- API-key validation queries PostgreSQL on each request. This gives prompt
  revocation/expiry enforcement but increases database dependency and request
  latency.

## Routes requiring isolation or change

The following diagnostic/statistics routes are not protected by handler-level
API-key authentication and are only rate-limited by the global middleware:

- `GET /stats/{identifier}`
- `GET /api/stats/{identifier}`
- `GET /test-redis`
- `GET /test-rate-limiter`
- `POST /api/test-rate-limit`

In particular, the statistics endpoints allow a caller to request another
identifier's usage, and `/test-redis` mutates fixed Redis keys. Keep these behind
a trusted network or remove/protect them before public deployment. The reset
route is protected by the administrator token.

## Availability and fail policy

`REDIS_FAIL_MODE=closed` is used by the Compose production profile. On Redis
failure, rate-limited requests are rejected with HTTP 503, preserving
enforcement but reducing availability. `open` continues requests while
rate-limiting is unavailable; this favors availability at the cost of allowing
unlimited traffic. Use `closed` for abuse-sensitive APIs unless the service
owner deliberately accepts fail-open exposure.

PostgreSQL is needed to validate API keys and retrieve tiers. Database failure
returns 503 for those requests. There is one Redis and one PostgreSQL instance
with no automatic failover. Redis AOF uses `appendfsync everysec`; recent counter
writes can be lost on a host crash.

## Database and deployment controls

- Separate bootstrap, migration, and runtime PostgreSQL roles are provisioned.
  The runtime role receives data operations, not schema ownership.
- Alembic migrations should be reviewed and tested on a disposable database
  before deployment. Take and verify a backup before schema changes.
- Keep backups encrypted and outside the application host; the included
  restore-verification tool is not point-in-time recovery.
- Image references in Compose are pinned by digest. Review new base-image
  digests and dependency versions deliberately.
- Compose resource limits are starting ceilings, not sizing recommendations.
  Derive production values from representative measurements.

## Audit findings retained for follow-up

- Rotation revokes the existing key and commits before creating its replacement;
  a later failure can leave the old key revoked without a replacement.
- `APIKey.last_used` and `APIKey.requests_today` are legacy schema fields that
  the current request path does not update.
- Database failures are translated to 503 in the current key/tier routes, but
  there is no global sanitized database-exception handler for future routes or
  failures outside those explicit handlers.
- Security scanning of Python dependencies and Git history could not be
  completed in this environment; the frontend `npm audit` reported zero
  vulnerabilities during release validation.

## Security release gates

Before any public release, follow [RELEASE_CHECKLIST.md](./RELEASE_CHECKLIST.md),
including Git tracked-file checks, secret rotation, HTTPS/proxy validation,
route isolation, backup restore verification, and an explicit retention policy.
