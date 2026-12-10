# Performance report

## Assessment

The measurements below are short local k6 bursts against the single-host Compose
deployment. They verify the observed rate-limit decision counts for those runs;
they do not establish sustainable throughput, production capacity, or
high-availability behavior.

## Test method and measured results

- Runner: k6 image pinned by digest (`grafana/k6`).
- Stages: 10, 100, 500, and 1,000 virtual users (VUs), five seconds each.
- Each run used a new Free-tier API key with a clean fixed-window counter.
- Only HTTP 200 and 429 were expected; unexpected HTTP/transport error rate was
  0% in the aligned runs. Expected 429 responses are counted as rejections, not
  server errors.
- The aligned runs observed 10 allowed requests per run, with subsequent
  requests rejected.

| VUs | Requests | Allowed | Rejected | RPS | Average latency | p95 | p99 | Unexpected |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 10 | 1,004 | 10 | 994 | 198.97 | 49.84 ms | 55.83 ms | 66.88 ms | 0% |
| 100 | 1,754 | 10 | 1,744 | 321.79 | 294.37 ms | 503.57 ms | 572.75 ms | 0% |
| 500 | 2,176 | 10 | 2,166 | 288.41 | 1.39 s | 2.68 s | 2.69 s | 0% |
| 1,000 | 2,531 | 10 | 2,521 | 258.66 | 2.69 s | 4.83 s | 5.40 s | 0% |

At 500 VUs an earlier unaligned run observed 20 allowed requests because the
short stage crossed a fixed-window boundary. The aligned rerun observed 10.
This is the expected boundary-burst behavior of a fixed window, not evidence of
a Redis Lua race.

## Resource samples

The recorded one-second Docker stats sampling showed local sampled peaks of:

| Container | CPU | Memory |
| --- | ---: | ---: |
| Backend | 146.69% | 25.04% |
| PostgreSQL | 39.68% | 6.59% |
| Redis | 9.62% | 3.65% |

These are coarse local samples, not continuous maxima or capacity guarantees.
The backend percentage can exceed 100% because CPU usage is reported across
cores.

## Interpretation and likely costs

Throughput peaked in the 100-VU run and decreased at 500/1,000 VUs while
latencies rose substantially. The existing evidence is consistent with backend
CPU/worker saturation or synchronous request-path work, but it does not isolate
a single cause:

- Each authenticated request queries PostgreSQL for the API key and tier.
- Redis Lua is followed by a usage-counter pipeline.
- Every rejected request synchronously inserts a PostgreSQL violation.
- The backend is configured for two Uvicorn workers and has a 2-CPU Compose
  ceiling.
- The sampled Redis CPU remained comparatively low in this test, but that does
  not prove Redis is never a bottleneck.

No optimization is claimed from these measurements. The next performance
investigation should separately benchmark anonymous and authenticated traffic,
success-heavy and rejection-heavy mixes, PostgreSQL query timings, Redis command
latency, and worker counts using a repeatable longer-duration test. Any
authentication cache would need explicit revocation/expiry invalidation
semantics; any asynchronous violation pipeline would need a loss/retry policy.

## Correctness evidence

The backend Redis integration test launched 100 concurrent calls against a
limit of 10 and asserted exactly **10 allowed and 90 rejected**. The k6 runs
also recorded 10 allowed per aligned fresh-key window. These results validate
the tested request windows, not every possible schedule, failover mode, or
multi-instance topology.

## Backup/restore evidence

A prior Phase 6 restore verification reported matching source/restored
fingerprints and counts of 9 API keys, 3 tier rows, and 14,960 violation rows.
That verification preceded later test-fixture cleanup; it is historical evidence
and was not repeated as part of this documentation/code audit. Repeat an
encrypted off-host backup and isolated restore before a production release.

## Limitations

- Local, short-duration tests do not represent internet latency, production
  traffic shape, sustained load, or larger hardware.
- No 1,000-VU capacity claim is made; that run had p95 latency of 4.83 seconds
  and p99 of 5.40 seconds.
- No multi-host, failover, soak, database pool saturation, or packet-loss test
  was performed.
- The fixed-window algorithm can produce a boundary burst.
- A single Redis instance has no automatic failover; an outage follows the
  configured fail-open/fail-closed policy.
