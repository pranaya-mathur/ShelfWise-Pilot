# Concurrency Verification — AUD-002 (job leases) and AUD-007 (idempotency) on real PostgreSQL

**Date:** 2026-12-01  
**Test file:** `backend/tests/test_pg_concurrency_leases.py` (marker `postgres`)  
**Result: PASS — 9 / 9 tests, 6 consecutive full runs green (no flakes).**

## Environment

| Item | Value |
|---|---|
| Server | PostgreSQL 16.13 (Homebrew, aarch64-apple-darwin) — disposable cluster created with `initdb` in a `mktemp -d` directory, `127.0.0.1:54329`, trust auth |
| Driver | `postgresql+asyncpg` (async engine, pool 20 + 10 overflow) and `psycopg2` (schema creation / admin) |
| ORM | SQLAlchemy 2.0.57 async, real application code paths (`process_url_import_batch`, `claim_import_lease`, `commit_fenced`, `idempotency.begin`) and real FastAPI routes through `httpx.ASGITransport` |
| Isolation | Each module run creates `shelfwise_test_<random>` on the server, builds the schema with `Base.metadata.create_all`, and drops it at teardown (`DROP DATABASE … WITH (FORCE)`). The database named in `DATABASE_URL` is never written to. |
| Docker | `docker compose up -d postgres` was **not** possible in this sandbox (`permission denied` on `~/.docker/run/docker.sock`); the Homebrew PostgreSQL 16 binaries were used instead (same major version as `postgres:16-alpine` in `docker-compose.yml`). |

How to run (skipped automatically unless `DATABASE_URL` is PostgreSQL):

```bash
# against docker compose (host port 5433) or any server
export DATABASE_URL=postgresql://postgres:postgres@127.0.0.1:5433/postgres
cd backend && .venv/bin/python -m pytest tests/test_pg_concurrency_leases.py -q -m postgres -s
# optional: PG_EVIDENCE_FILE=/tmp/ev.jsonl appends one JSON line of evidence per test
```

## Scenarios and evidence

| # | Scenario | Test | Result | Key evidence |
|---|---|---|---|---|
| 0 | Connections are genuinely separate server sessions | `test_connection_is_real_postgres_with_distinct_backends` | PASS | dialect `postgresql+asyncpg`; 4 simultaneous sessions → 4 distinct `pg_backend_pid()` values |
| 1a | Two concurrent processing requests (service level) | `test_two_concurrent_workers_process_job_exactly_once` | PASS | workers on backends 70873 / 70874; 3 items → **3 fetches total** (no duplicates); final `COMPLETED`, `lease_generation == 1`, 3 products / 3 versions; loser returned `PROCESSING` and did no work |
| 1b | Stress: 8 simultaneous claimers × 5 rounds | `test_many_concurrent_claimers_single_winner_stress` | PASS | winners per round `[1,1,1,1,1]`, generation exactly 1 each round |
| 1c | Two concurrent `POST /v1/catalogs/url-imports/{id}/process` | `test_two_concurrent_process_http_requests_do_not_double_process` | PASS | both HTTP 200; bodies `COMPLETED` / `PROCESSING`; 3 fetches, generation 1, 3 products |
| 2 | Lease expiry during processing + takeover | `test_lease_expiry_during_processing_then_takeover` | PASS | A paused mid-fetch, lease expired, B (different backend) took over and finished; generation 2; 2 products / 2 versions; the product A fetched under a marker SKU (`BAND-STALE-A`) was **never committed** (0 rows); A returned B's persisted result |
| 3a | Old worker commit after takeover rejected | `test_old_worker_commit_after_takeover_is_rejected_and_rolled_back` | PASS | A (gen 1) `commit_fenced` raised `LeaseLostError`; job row unchanged (`PROCESSING`, owner `new-B`, gen 2); a `Product` flushed by A in the same transaction was rolled back; legitimate owner B then committed successfully |
| 3b | Fencing renewal row-locks the job | `test_renew_row_lock_blocks_competing_claimer_until_commit` | PASS | with A's renewal transaction open, B's claim **blocked** (task not done after 0.4 s) although A's original 1 s lease had lapsed; after A committed, B's re-evaluated `WHERE` saw the renewed lease → B got no lease; owner stayed `holder-A`, generation 1 |
| 4a | Duplicate submission — `idempotency.begin` race | `test_concurrent_duplicate_idempotency_keys_yield_one_reservation` | PASS | 12 concurrent callers → outcomes `{fresh: 1, http_409: 11}`; exactly 1 row; after `complete()` a replay returns the stored `response_ref`; differing fingerprint → `IdempotencyConflict` |
| 4b | Duplicate HTTP `POST /url-imports` with one `Idempotency-Key` | `test_duplicate_http_submission_with_same_key_creates_single_import` | PASS | 8 concurrent requests → statuses `[202, 409×7]`; **1** `catalog_imports` row, **1** idempotency row; later sequential replay → 202 with the same `url_import_id`; changed payload → 409 |

### Mutation checks (the tests can fail)

The lease module was temporarily sabotaged and restored afterwards (verified byte-identical):

| Mutation | Tests that failed |
|---|---|
| `claim_import_lease` ignores a live lease (steal allowed) | `two_concurrent_workers`, `many_concurrent_claimers`, `two_concurrent_http_process`, `renew_row_lock` (4 failures) |
| `renew_lease` always reports success (fencing disabled) | `lease_expiry_takeover`, `old_worker_commit_rejected` (2 failures) |

The first version of the takeover test did **not** detect the fencing mutation (stale and fresh writes were byte-identical, so the stale commit was invisible). It was strengthened with a distinguishable marker SKU for the stale worker's fetch; the mutation is now caught.

## Observations

* The loser of a concurrent claim never sees an error: it returns the current job state (`PROCESSING` or already `COMPLETED`). Clients that need completion must poll `GET /url-imports/{id}`.
* Duplicate submissions that arrive while the first is still `IN_PROGRESS` receive **HTTP 409** ("still in progress, retry shortly") rather than the first response. This is intentional (`IdempotencyInProgress`); only requests after completion get a 202 replay.
* A superseded worker may still have performed a fetch (side-effect-free) before being fenced — `fetch_calls == 3` in scenario 2 (A: 1, B: 2). Fencing protects *persisted* state, not outbound reads.

## Not covered / residual risk

* Single PostgreSQL node, READ COMMITTED (the default). Multi-node/replica lag, `SERIALIZABLE`, and failover during a lease are not exercised.
* Clock skew between app hosts: lease comparisons use the application clock (`datetime.now(timezone.utc)` bound as a parameter), not `now()` on the server. Skewed workers could shorten/extend effective TTLs; not tested.
* Real SQS redelivery / worker process crashes (SIGKILL) were simulated by expiring the lease, not by killing a process.
* Shopify publish-job concurrency (`publish_jobs`) is not part of this suite.
