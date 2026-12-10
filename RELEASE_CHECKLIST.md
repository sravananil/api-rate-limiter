# v1.0.0 release checklist

## Source and configuration

- [ ] Confirm the release source tree is in the intended Git repository.
- [ ] Review `git status`, the complete staged diff, and `git ls-files`.
- [ ] Confirm `.env`, all nested env files except examples, `secrets/`, and
  backups are ignored and not tracked.
- [ ] Scan tracked source/history for credentials; rotate any exposed credential.
- [ ] Check dependency advisories and deliberately update/pin images and packages.
- [ ] Review all public routes, especially the statistics and demo endpoints
  listed in [SECURITY.md](./SECURITY.md).
- [ ] Set HTTPS/TLS termination, exact CORS origins, and explicit trusted proxy
  addresses for the target environment.

## Tests and builds

- [ ] Run all backend tests against an isolated `_test` PostgreSQL database and
  Redis DB 15; record skips and warnings.
- [ ] Verify the 100-request concurrency test reports exactly 10 allowed and 90
  rejected at limit 10.
- [ ] Run frontend tests, TypeScript checks, and the production Vite build.
- [ ] Run `docker compose config --quiet` and build every production image plus
  the test image.
- [ ] Run a representative load test; record tool/version, traffic shape,
  unexpected errors, throughput, p95/p99 latency, and resource samples.
- [ ] Exercise Redis/PostgreSQL failure and recovery in a non-production
  environment.

## Data and deployment

- [ ] Create an encrypted backup outside the application host.
- [ ] Restore it into an isolated database and verify API keys, tiers, and
  violations before a schema upgrade.
- [ ] Run the Alembic migration against a representative copy of existing data.
- [ ] Confirm role separation, secret file permissions, health/readiness
  behavior, resource ceilings, and container image digests.
- [ ] Document the maintenance window, deployment sequence, rollback owner, and
  restore/cutover procedure.
- [ ] Confirm no ordinary stop or rollback command includes `docker compose
  down -v`.

## Publish

- [ ] Update release notes and confirm all documentation matches the shipped
  endpoints/configuration.
- [ ] Confirm the assessment remains **Conditionally Ready**, not Production
  Ready, unless all public exposure and HA gaps have been addressed and tested.
- [ ] Tag `v1.0.0` only after all blocking checklist items have evidence.

## Current workspace status

This checkout has no `.git` directory. Git tracked-file, staged-diff, history,
and tag checks therefore remain unverified and must be completed in the intended
repository before publishing.
