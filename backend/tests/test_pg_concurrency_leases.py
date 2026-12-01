"""
AUD-002 / AUD-007 against a REAL PostgreSQL server (asyncpg + SQLAlchemy async engines).

SQLite serialises writers and cannot exercise row locks, READ COMMITTED re-checks or
unique-index races, so lease fencing and durable idempotency are re-verified here with
genuinely separate server connections.

Opt in
------
    export DATABASE_URL=postgresql://postgres:postgres@127.0.0.1:5433/postgres   # any reachable server
    .venv/bin/python -m pytest tests/test_pg_concurrency_leases.py -q -m postgres -s

The tests are skipped unless ``DATABASE_URL`` points at PostgreSQL. They never touch the
database named in the URL: a *disposable* database ``shelfwise_test_<random>`` is created on
that server, populated with ``Base.metadata.create_all`` and dropped afterwards.

Set ``PG_EVIDENCE_FILE=/path/evidence.jsonl`` to append one JSON line of evidence per test.
"""
from __future__ import annotations

import asyncio
import dataclasses
import ipaddress
import json
import os
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine, func, select, text, update
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core import idempotency
from app.core.database import Base, get_async_db
from app.main import app
from app.modules.catalog.lease import LeaseLostError, assert_lease, claim_import_lease, commit_fenced
from app.modules.catalog.models import CatalogImport, Product, ProductVersion, URLImportItem
from app.modules.catalog.service import process_url_import_batch
from app.modules.catalog.url_ingestion.fetcher import FetchResult, SafeHttpFetcher
from app.modules.catalog.url_ingestion.ssrf import SSRFValidator
from app.modules.identity.models import Organization


def _configured_url():
    raw = os.environ.get("DATABASE_URL", "")
    if not raw.startswith(("postgresql", "postgres:")):
        return None
    return make_url(raw.replace("postgres://", "postgresql://", 1))


_BASE_URL = _configured_url()

pytestmark = [
    pytest.mark.postgres,
    pytest.mark.skipif(_BASE_URL is None, reason="DATABASE_URL is not a PostgreSQL URL; PG concurrency tests skipped"),
]

HTML = """
<html><head><script type="application/ld+json">
{"@context":"https://schema.org","@type":"Product","name":"Smart Band %(n)s",
 "description":"Fitness tracker with heart rate monitor.","sku":"BAND-%(n)s","brand":"FitLife"}
</script></head><body><h1>Smart Band</h1></body></html>
"""


# --------------------------------------------------------------------------- infrastructure


def _evidence(name: str, **kv) -> None:
    line = json.dumps({"test": name, **kv}, default=str, sort_keys=True)
    print(f"\n[pg-evidence] {line}")
    path = os.environ.get("PG_EVIDENCE_FILE")
    if path:
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(line + "\n")


@pytest.fixture(scope="module")
def pg_urls():
    """Create a disposable database on the configured server; drop it at module teardown."""
    admin_url = _BASE_URL.set(drivername="postgresql+psycopg2")
    admin = create_engine(admin_url, isolation_level="AUTOCOMMIT")
    dbname = f"shelfwise_test_{uuid.uuid4().hex[:10]}"
    with admin.connect() as conn:
        conn.execute(text(f'CREATE DATABASE "{dbname}"'))
        server_version = conn.execute(text("select version()")).scalar_one()
    sync_url = admin_url.set(database=dbname)
    async_url = _BASE_URL.set(drivername="postgresql+asyncpg", database=dbname)

    sync_engine = create_engine(sync_url)
    Base.metadata.create_all(sync_engine)
    sync_engine.dispose()
    try:
        yield {"async": async_url, "sync": sync_url, "dbname": dbname, "version": server_version}
    finally:
        with admin.connect() as conn:
            conn.execute(text(f'DROP DATABASE IF EXISTS "{dbname}" WITH (FORCE)'))
        admin.dispose()


@asynccontextmanager
async def pg_context(pg_urls):
    """Real asyncpg engine with a pool large enough for many truly concurrent connections."""
    engine = create_async_engine(pg_urls["async"], pool_size=20, max_overflow=10)
    sf = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)

    async def override_db():
        async with sf() as session:
            yield session

    app.dependency_overrides[get_async_db] = override_db
    try:
        yield sf
    finally:
        app.dependency_overrides.pop(get_async_db, None)
        await engine.dispose()


async def _make_org(sf) -> uuid.UUID:
    org_id = uuid.uuid4()
    async with sf() as db:
        db.add(Organization(id=org_id, name="PG Org", status="active", plan="enterprise"))
        await db.commit()
    return org_id


async def _seed_import(sf, org_id, n_items=3, **fields) -> uuid.UUID:
    import_id = uuid.uuid4()
    async with sf() as db:
        db.add(
            CatalogImport(
                id=import_id,
                org_id=org_id,
                source="BULK_URL",
                status=fields.pop("status", "QUEUED"),
                total_rows=n_items,
                field_mapping={"run_audit": False},
                **fields,
            )
        )
        await db.flush()
        for i in range(n_items):
            db.add(
                URLImportItem(
                    id=uuid.uuid4(),
                    org_id=org_id,
                    import_id=import_id,
                    normalized_url=f"https://merchant.example/p/{import_id.hex[:6]}-{i}",
                    item_status="QUEUED",
                )
            )
        await db.commit()
    return import_id


def _fake_fetch(calls, delay=0.0, hook=None, first_call_marker=None):
    """``first_call_marker``: the very first fetch returns a distinguishable SKU so that any stale
    write by a superseded worker shows up as an extra product row."""

    async def fetch(url: str) -> FetchResult:
        calls.append(url)
        is_first = len(calls) == 1
        if hook is not None:
            await hook(url)
        if delay:
            await asyncio.sleep(delay)
        n = first_call_marker if (first_call_marker and is_first) else uuid.uuid5(uuid.NAMESPACE_URL, url).hex[:8]
        html = HTML % {"n": n}
        return FetchResult(
            html_content=html,
            status_code=200,
            final_url=url,
            content_type="text/html",
            fetched_at=datetime.now(timezone.utc),
            content_length=len(html),
        )

    return fetch


async def _backend_pid(sf) -> int:
    async with sf() as s:
        return (await s.execute(text("select pg_backend_pid()"))).scalar_one()


async def _state(sf, import_id):
    async with sf() as db:
        imp = (
            await db.execute(
                select(CatalogImport).where(CatalogImport.id == import_id).execution_options(populate_existing=True)
            )
        ).scalar_one()
        n_prod = (await db.execute(select(func.count(Product.id)).where(Product.org_id == imp.org_id))).scalar_one()
        n_ver = (
            await db.execute(
                select(func.count(ProductVersion.id)).join(Product, Product.id == ProductVersion.product_id).where(
                    Product.org_id == imp.org_id
                )
            )
        ).scalar_one()
        items = (await db.execute(select(URLImportItem.item_status).where(URLImportItem.import_id == import_id))).scalars().all()
        return {
            "status": imp.status,
            "claim_owner": imp.claim_owner,
            "lease_token": imp.lease_token,
            "lease_generation": imp.lease_generation,
            "processed_rows": imp.processed_rows,
            "products": n_prod,
            "versions": n_ver,
            "item_statuses": sorted(items),
        }


def _public_dns(monkeypatch):
    monkeypatch.setattr(SSRFValidator, "_resolve_host_ips", lambda h: [ipaddress.ip_address("93.184.216.34")])


# --------------------------------------------------------------------------- sanity: it really is PostgreSQL


@pytest.mark.asyncio
async def test_connection_is_real_postgres_with_distinct_backends(pg_urls):
    async with pg_context(pg_urls) as sf:
        # hold several sessions open at once so each must own its own server connection
        sessions = [sf() for _ in range(4)]
        opened = [await s.__aenter__() for s in sessions]
        try:
            pids = [(await s.execute(text("select pg_backend_pid()"))).scalar_one() for s in opened]
            dialect = opened[0].bind.dialect.name
            driver = opened[0].bind.dialect.driver
        finally:
            for s in sessions:
                await s.__aexit__(None, None, None)
    assert dialect == "postgresql" and driver == "asyncpg"
    assert len(set(pids)) == 4
    _evidence("real_postgres", server=pg_urls["version"], driver=f"{dialect}+{driver}", backend_pids=pids)


# --------------------------------------------------------------------------- 1. two concurrent processing requests


@pytest.mark.asyncio
async def test_two_concurrent_workers_process_job_exactly_once(pg_urls, monkeypatch):
    calls: list = []
    monkeypatch.setattr(SafeHttpFetcher, "fetch", _fake_fetch(calls, delay=0.05))
    async with pg_context(pg_urls) as sf:
        org_id = await _make_org(sf)
        import_id = await _seed_import(sf, org_id, n_items=3)

        async def run(owner):
            async with sf() as db:
                pid = (await db.execute(text("select pg_backend_pid()"))).scalar_one()
                res = await process_url_import_batch(db, org_id, import_id, claim_owner=owner)
                return owner, pid, res.status

        results = await asyncio.gather(run("worker-A"), run("worker-B"))
        state = await _state(sf, import_id)

    assert len(calls) == 3 and len(set(calls)) == 3, f"each URL must be fetched exactly once, got {calls}"
    assert state["status"] == "COMPLETED"
    assert state["lease_generation"] == 1, "exactly one successful lease claim"
    assert state["claim_owner"] is None and state["lease_token"] is None
    assert state["products"] == 3 and state["versions"] == 3
    assert state["item_statuses"] == ["NORMALIZED"] * 3
    assert results[0][1] != results[1][1], "workers must be on distinct PostgreSQL backends"
    _evidence("two_concurrent_workers", results=results, fetch_calls=len(calls), final=state)


@pytest.mark.asyncio
async def test_many_concurrent_claimers_single_winner_stress(pg_urls, monkeypatch):
    calls: list = []
    monkeypatch.setattr(SafeHttpFetcher, "fetch", _fake_fetch(calls, delay=0.02))
    rounds, workers, winners_per_round = 5, 8, []
    async with pg_context(pg_urls) as sf:
        org_id = await _make_org(sf)
        for _ in range(rounds):
            import_id = await _seed_import(sf, org_id, n_items=2)

            async def claim(i):
                async with sf() as db:
                    lease = await claim_import_lease(
                        db,
                        import_id=import_id,
                        org_id=org_id,
                        owner=f"w{i}",
                        claimable_statuses=("QUEUED", "PROCESSING"),
                        duration_seconds=60,
                        set_status="PROCESSING",
                    )
                    return None if lease is None else lease.generation

            got = await asyncio.gather(*(claim(i) for i in range(workers)))
            winners = [g for g in got if g is not None]
            winners_per_round.append(len(winners))
            assert len(winners) == 1, f"expected a single lease winner, got {got}"
            st = await _state(sf, import_id)
            assert st["lease_generation"] == 1 and st["claim_owner"] is not None
    _evidence("claim_stress", rounds=rounds, workers=workers, winners_per_round=winners_per_round)


@pytest.mark.asyncio
async def test_two_concurrent_process_http_requests_do_not_double_process(pg_urls, monkeypatch):
    from httpx import ASGITransport, AsyncClient

    calls: list = []
    monkeypatch.setattr(SafeHttpFetcher, "fetch", _fake_fetch(calls, delay=0.05))
    async with pg_context(pg_urls) as sf:
        org_id = await _make_org(sf)
        import_id = await _seed_import(sf, org_id, n_items=3)
        hdr = {"X-Tenant-Id": str(org_id)}
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            r1, r2 = await asyncio.gather(
                client.post(f"/v1/catalogs/url-imports/{import_id}/process", headers=hdr),
                client.post(f"/v1/catalogs/url-imports/{import_id}/process", headers=hdr),
            )
        state = await _state(sf, import_id)
    assert r1.status_code == 200 and r2.status_code == 200, (r1.text, r2.text)
    assert len(calls) == 3, f"URLs fetched {len(calls)} times; expected exactly once each"
    assert state["status"] == "COMPLETED" and state["lease_generation"] == 1
    assert state["products"] == 3
    _evidence(
        "two_concurrent_http_process",
        http=[r1.status_code, r2.status_code],
        body_status=[r1.json()["status"], r2.json()["status"]],
        fetch_calls=len(calls),
        final=state,
    )


# --------------------------------------------------------------------------- 2. lease expiry during processing + takeover


@pytest.mark.asyncio
async def test_lease_expiry_during_processing_then_takeover(pg_urls, monkeypatch):
    calls: list = []
    ctx: dict = {"done": False}

    async def stall_then_takeover(url: str):
        if ctx["done"]:
            return
        ctx["done"] = True
        sf = ctx["sf"]
        # Worker A is "paused" mid-fetch (GC pause / partition): its lease TTL elapses...
        async with sf() as other:
            await other.execute(
                update(CatalogImport)
                .where(CatalogImport.id == ctx["import_id"])
                .values(lease_expires_at=datetime.now(timezone.utc) - timedelta(seconds=1))
            )
            await other.commit()
        # ...and worker B legitimately takes over and finishes the whole job.
        async with sf() as db_b:
            ctx["b_result"] = await process_url_import_batch(db_b, ctx["org_id"], ctx["import_id"], claim_owner="worker-B")
            ctx["b_pid"] = (await db_b.execute(text("select pg_backend_pid()"))).scalar_one()

    monkeypatch.setattr(SafeHttpFetcher, "fetch", _fake_fetch(calls, hook=stall_then_takeover, first_call_marker="STALE-A"))
    async with pg_context(pg_urls) as sf:
        org_id = await _make_org(sf)
        import_id = await _seed_import(sf, org_id, n_items=2)
        ctx.update(sf=sf, org_id=org_id, import_id=import_id)

        async with sf() as db_a:
            a_pid = (await db_a.execute(text("select pg_backend_pid()"))).scalar_one()
            a_result = await process_url_import_batch(db_a, org_id, import_id, claim_owner="worker-A")
        state = await _state(sf, import_id)

    assert ctx["b_result"].status == "COMPLETED"
    # A discovered it was superseded and reported B's persisted outcome instead of its own
    assert a_result.status == "COMPLETED" and a_result.claim_owner is None
    assert state["lease_generation"] == 2, "takeover must bump the fencing generation"
    assert state["products"] == 2 and state["versions"] == 2, "A's stale work must not leak extra rows"
    async with pg_context(pg_urls) as sf2:
        async with sf2() as db:
            stale_rows = (await db.execute(select(func.count(Product.id)).where(Product.sku == "BAND-STALE-A"))).scalar_one()
    assert stale_rows == 0, "the superseded worker's product must never be committed"
    assert state["item_statuses"] == ["NORMALIZED", "NORMALIZED"]
    assert state["processed_rows"] == 2
    assert len(calls) == 3  # A fetched item0 before losing the lease; B fetched both
    assert a_pid != ctx["b_pid"]
    _evidence("lease_expiry_takeover", a_pid=a_pid, b_pid=ctx["b_pid"], fetch_calls=len(calls), final=state)


# --------------------------------------------------------------------------- 3. old worker commit after takeover rejected


@pytest.mark.asyncio
async def test_old_worker_commit_after_takeover_is_rejected_and_rolled_back(pg_urls):
    async with pg_context(pg_urls) as sf:
        org_id = await _make_org(sf)
        import_id = await _seed_import(sf, org_id, n_items=1)

        async with sf() as db_a:
            lease_a = await claim_import_lease(
                db_a, import_id=import_id, org_id=org_id, owner="old-A",
                claimable_statuses=("QUEUED", "PROCESSING"), duration_seconds=300, set_status="PROCESSING",
            )
        assert lease_a is not None and lease_a.generation == 1

        # lease lapses, B takes over
        async with sf() as s:
            await s.execute(update(CatalogImport).values(lease_expires_at=datetime.now(timezone.utc) - timedelta(seconds=1)))
            await s.commit()
        async with sf() as db_b:
            lease_b = await claim_import_lease(
                db_b, import_id=import_id, org_id=org_id, owner="new-B",
                claimable_statuses=("QUEUED", "PROCESSING"), duration_seconds=300, set_status="PROCESSING",
            )
        assert lease_b is not None and lease_b.generation == 2 and lease_b.token != lease_a.token

        # old worker A wakes up and tries to persist results (job row + a brand-new product)
        stale_product = uuid.uuid4()
        async with sf() as db_a2:
            imp = (await db_a2.execute(select(CatalogImport).where(CatalogImport.id == import_id))).scalar_one()
            imp.status = "COMPLETED"
            imp.processed_rows = 999
            db_a2.add(Product(id=stale_product, org_id=org_id, sku="STALE-1", category="x"))
            with pytest.raises(LeaseLostError):
                await commit_fenced(db_a2, lease_a, release=True)

        async with sf() as db:
            imp = (await db.execute(select(CatalogImport).where(CatalogImport.id == import_id))).scalar_one()
            ghost = (await db.execute(select(Product).where(Product.id == stale_product))).scalar_one_or_none()
        assert imp.status == "PROCESSING" and imp.processed_rows == 0
        assert imp.claim_owner == "new-B" and imp.lease_token == lease_b.token and imp.lease_generation == 2
        assert ghost is None, "rows flushed by the superseded worker must be rolled back"

        # the legitimate owner can still commit
        async with sf() as db_b2:
            imp_b = (await db_b2.execute(select(CatalogImport).where(CatalogImport.id == import_id))).scalar_one()
            imp_b.status = "COMPLETED"
            imp_b.processed_rows = 1
            await commit_fenced(db_b2, lease_b, release=True)
        final = await _state(sf, import_id)
    assert final["status"] == "COMPLETED" and final["claim_owner"] is None
    _evidence("old_worker_commit_rejected", stale_generation=lease_a.generation, new_generation=lease_b.generation, final=final)


@pytest.mark.asyncio
async def test_renew_row_lock_blocks_competing_claimer_until_commit(pg_urls):
    """
    Genuine PostgreSQL row-lock semantics. A's fenced renewal UPDATE row-locks the job inside
    an open transaction. B tries to claim *after* A's old lease would have expired: B must
    BLOCK on the lock, then (READ COMMITTED re-check) see the extended lease and get nothing.
    """
    async with pg_context(pg_urls) as sf:
        org_id = await _make_org(sf)
        import_id = await _seed_import(sf, org_id, n_items=1)
        async with sf() as db:
            short = await claim_import_lease(
                db, import_id=import_id, org_id=org_id, owner="holder-A",
                claimable_statuses=("QUEUED", "PROCESSING"), duration_seconds=1, set_status="PROCESSING",
            )
        assert short is not None
        lease_a = dataclasses.replace(short, duration_seconds=300)  # renewal extends by 5 minutes

        async with sf() as db_a:
            await assert_lease(db_a, lease_a)  # renewal UPDATE; transaction (and row lock) stays open
            await asyncio.sleep(1.3)  # the ORIGINAL 1s lease would now be expired for anyone reading it

            async def competing_claim():
                async with sf() as db_b:
                    return await claim_import_lease(
                        db_b, import_id=import_id, org_id=org_id, owner="thief-B",
                        claimable_statuses=("QUEUED", "PROCESSING"), duration_seconds=60, set_status="PROCESSING",
                    )

            task = asyncio.create_task(competing_claim())
            await asyncio.sleep(0.4)
            blocked = not task.done()
            await db_a.commit()  # release the row lock
            thief_lease = await asyncio.wait_for(task, timeout=5)

        st = await _state(sf, import_id)
    assert blocked, "competing claim must block on A's row lock while A's transaction is open"
    assert thief_lease is None, "after the lock is released B must see the renewed lease and fail"
    assert st["claim_owner"] == "holder-A" and st["lease_generation"] == 1
    _evidence("row_lock_blocks_claimer", blocked_while_locked=blocked, thief_got_lease=thief_lease is not None, final=st)


# --------------------------------------------------------------------------- 4. duplicate submission idempotency


@pytest.mark.asyncio
async def test_concurrent_duplicate_idempotency_keys_yield_one_reservation(pg_urls):
    async with pg_context(pg_urls) as sf:
        org_id = await _make_org(sf)
        fp = idempotency.fingerprint_request({"urls": ["https://merchant.example/p/1"]})
        n = 12

        async def attempt(i):
            async with sf() as db:
                try:
                    d = await idempotency.begin(
                        db, org_id=org_id, operation="catalog.url_import.create", key="dup-key", request_fingerprint=fp
                    )
                    return ("fresh" if not d.replay else "replay"), d.record.id
                except HTTPException as exc:
                    return (f"http_{exc.status_code}", None)

        outcomes = await asyncio.gather(*(attempt(i) for i in range(n)))
        kinds = [o[0] for o in outcomes]
        async with sf() as db:
            rows = (
                await db.execute(
                    select(idempotency.IdempotencyRecord).where(
                        idempotency.IdempotencyRecord.org_id == org_id, idempotency.IdempotencyRecord.key == "dup-key"
                    )
                )
            ).scalars().all()
            # completing then replaying returns the stored reference
            await idempotency.complete(db, rows[0], {"import_id": "abc"})
        async with sf() as db:
            replay = await idempotency.begin(
                db, org_id=org_id, operation="catalog.url_import.create", key="dup-key", request_fingerprint=fp
            )
            with pytest.raises(idempotency.IdempotencyConflict):
                await idempotency.begin(
                    db, org_id=org_id, operation="catalog.url_import.create", key="dup-key",
                    request_fingerprint=idempotency.fingerprint_request({"urls": ["https://merchant.example/p/OTHER"]}),
                )
    assert kinds.count("fresh") == 1, kinds
    assert all(k in ("fresh", "http_409") for k in kinds), kinds
    assert len(rows) == 1
    assert replay.replay is True and replay.response_ref == {"import_id": "abc"}
    _evidence("idempotency_begin_race", attempts=n, outcomes=dict((k, kinds.count(k)) for k in set(kinds)), rows=len(rows))


@pytest.mark.asyncio
async def test_duplicate_http_submission_with_same_key_creates_single_import(pg_urls, monkeypatch):
    from httpx import ASGITransport, AsyncClient
    from app.modules.catalog import router as catalog_router

    _public_dns(monkeypatch)

    async def _noop(*a, **k):
        return None

    monkeypatch.setattr(catalog_router, "run_background_url_batch", _noop)
    async with pg_context(pg_urls) as sf:
        org_id = await _make_org(sf)
        hdr = {"X-Tenant-Id": str(org_id), "Idempotency-Key": "http-dup-1"}
        payload = {"urls": ["https://merchant.example/p/dup"], "run_audit_after_import": False}
        n = 8
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            responses = await asyncio.gather(*(client.post("/v1/catalogs/url-imports", json=payload, headers=hdr) for _ in range(n)))
            # a sequential replay after the burst is a pure replay of the first response
            replay = await client.post("/v1/catalogs/url-imports", json=payload, headers=hdr)
            conflict = await client.post(
                "/v1/catalogs/url-imports",
                json={"urls": ["https://merchant.example/p/other"], "run_audit_after_import": False},
                headers=hdr,
            )
        async with sf() as db:
            imports = (await db.execute(select(func.count(CatalogImport.id)).where(CatalogImport.org_id == org_id))).scalar_one()
            records = (
                await db.execute(
                    select(func.count(idempotency.IdempotencyRecord.id)).where(idempotency.IdempotencyRecord.org_id == org_id)
                )
            ).scalar_one()
    codes = sorted(r.status_code for r in responses)
    created = {r.json()["url_import_id"] for r in responses if r.status_code == 202}
    assert set(codes) <= {202, 409}, codes
    assert codes.count(202) >= 1
    assert imports == 1, f"duplicate submissions created {imports} imports"
    assert records == 1
    assert len(created) == 1 and replay.status_code == 202 and replay.json()["url_import_id"] in created
    assert conflict.status_code == 409
    _evidence("duplicate_http_submission", status_codes=codes, imports_created=imports, idempotency_rows=records)
