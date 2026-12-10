# API documentation

The backend serves JSON over HTTP. In the Compose setup, use the frontend
origin (`http://127.0.0.1:8080` by default); Nginx forwards API paths to FastAPI.
For local development, set `VITE_API_BASE_URL` to the backend URL.

## Authentication

- **API key:** `X-API-Key: rl_...`. Key-owner endpoints require a valid,
  active, non-expired key. The key is hashed before lookup.
- **Administrator:** `X-Admin-Token: <secret>`. Required for key creation,
  tier configuration, and rate-limit reset. This is a shared static token, not
  an administrator identity system.
- A request without an API key generally uses its client IP for rate limiting.
  Supplying an invalid key does not fall back to IP; it receives HTTP 401.
- Trusted forwarding headers are only used when the immediate peer is in
  `TRUSTED_PROXIES`.

## Health and operations

| Method and path | Auth | Behavior |
| --- | --- | --- |
| `GET /` | None | Service metadata and a short endpoint list |
| `GET /health` | None | JSON dependency status; HTTP 200 with `healthy` or `degraded` |
| `GET /ready` | None | Same status; HTTP 503 unless Redis and PostgreSQL are healthy |
| `GET /metrics` | None; keep private | Prometheus text exposition; bypasses rate limiting |
| `GET /docs`, `/openapi.json`, `/redoc` | None | FastAPI interactive/API documentation |

`/metrics` is not host-published by the default Compose stack. Only expose it to
a trusted scraper on a private network.

## API-key and subscription endpoints

### `POST /api/keys`

Administrator header required. The endpoint is rate-limited by the connecting
IP when no API key is supplied.

```json
{
  "owner_id": "customer-123",
  "label": "production",
  "tier": "free",
  "expires_at": "2030-01-02T03:04:05Z"
}
```

`label` and `expires_at` are optional; `tier` defaults to `free`. A naive
timestamp is interpreted as UTC for compatibility. `owner_id` is required and
limited to 200 characters. The response includes the raw key **once**, along
with its ID, owner, label, tier, expiry, and a warning to store it securely.
Do not log or persist the raw response value in client-side storage.

### `GET /api/keys`

Valid API key required. Returns the current owner's keys with ID, label, tier,
active state, creation time, expiry, and revocation time. Hashes and raw key
values are not returned.

### `DELETE /api/keys/{key_id}`

Valid API key required. The current key's owner may revoke a key belonging to
that owner. A valid administrator token can authorize a different owner, but a
valid API key is still required by the route.

### `POST /api/keys/{key_id}/rotate`

Valid API key for the same owner required. Revokes the old key and returns a
replacement raw key once. Rotation uses separate database commits for revocation
and creation; a failure between them can leave the old key revoked without a
replacement.

### `GET /api/tiers`

Public tier definitions: tier name, request limit, window seconds, and
description.

### `PUT /api/admin/tiers/{tier_name}`

Administrator token required. Body:

```json
{"requests_limit": 100, "window_seconds": 60}
```

Both values must be positive integers. The updated database tier is used by
subsequent API-key requests.

### `GET /api/subscription`

Valid API key required. Returns owner, tier, configured limit/window, current
Redis usage, time to reset, and whether usage is available. If Redis is
unavailable, the response can still return subscription data with
`usage_available: false`.

### `GET /api/metrics`

Valid API key required. Returns current-window allowed/rejected/total counts,
quota remaining, tier, and reset time. The JSON response includes the owner ID
and an API-key-derived identifier; do not make it public.

### `GET /api/violations?limit=50`

Valid API key required. Returns the current owner's most recent violations.
`limit` must be between 1 and 200. Records include timestamp, endpoint, tier,
request counts, IP address, and user agent.

## Rate-limited example endpoints

| Method and path | Auth | Notes |
| --- | --- | --- |
| `GET /api/data` | No handler-level API-key requirement | Uses API-key tier if provided, otherwise client-IP limit |
| `POST /api/test-rate-limit` | None required | Demo endpoint; still passes through rate-limit middleware |
| `GET /test-redis` | None | Diagnostic endpoint that writes fixed Redis test keys; do not leave publicly reachable |
| `GET /test-rate-limiter` | None | Exercises a fixed test identifier; not a production client endpoint |

For API requests, the active API-key tier sets the limit. Requests without a
valid API key use the middleware's fallback limit of 10 requests per 60 seconds
in the current application configuration.

## Statistics and reset routes

`GET /api/stats/{identifier}` and the legacy `GET /stats/{identifier}` return
current Redis usage for the supplied identifier. They do **not** require an API
key at the route handler; they are only subject to the caller's IP rate limit.
This can expose usage information and should be protected or removed before
public exposure.

`DELETE /api/reset/{identifier}` requires `X-Admin-Token`. Identifiers are
limited to 200 characters and the characters `A-Z`, `a-z`, digits, colon,
underscore, hyphen, and period. The current-window Redis key is deleted.

## Rate-limit response and errors

Allowed responses include:

- `X-RateLimit-Limit`
- `X-RateLimit-Remaining`
- `X-RateLimit-Reset` (Unix timestamp)

Rejected responses use HTTP 429, the same headers with remaining quota `0`, and
`Retry-After`. The JSON body contains `error`, `message`, `limit`, `current`,
`remaining`, `reset_at`, and `retry_after`.

Common error statuses:

| Status | Meaning |
| --- | --- |
| 400 | Invalid tier, expiration, or reset identifier |
| 401 | Invalid/expired API key or missing/invalid administrator token |
| 403 | Key ownership check failed |
| 404 | Key or tier not found |
| 422 | FastAPI request validation failed |
| 429 | Rate limit reached |
| 503 | Required database/Redis operation unavailable |

With `REDIS_FAIL_MODE=open`, a request that continues during Redis failure gets
`X-RateLimit-Degraded: true`; with `closed`, it receives 503.
