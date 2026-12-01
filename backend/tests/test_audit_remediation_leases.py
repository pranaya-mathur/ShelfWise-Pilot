"""AUD-002: job lease fencing, no force-claim, atomic item claims, worker ownership."""
import inspect
import io
import json
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import func, select, update

from app.modules.catalog import service as catalog_service
from app.modules.catalog.lease import (
    JobLease,
    LeaseLostError,
    claim_import_lease,
    commit_fenced,
)
from app.modules.catalog.models import CatalogImport, Product, URLImportItem
from app.modules.catalog.service import process_url_import_batch
from app.modules.catalog.url_ingestion.fetcher import FetchResult, SafeHttpFetcher
from tests.support_remediation import db_context, make_org, org_headers

HTML = """
<html><head><script type="application/ld+json">
{"@context":"https://schema.org","@type":"Product","name":"Smart Band %(n)s",
 "description":"Fitness tracker with heart rate monitor.","sku":"BAND-%(n)s","brand":"FitLife"}
</script></head><body><h1>Smart Band</h1></body></html>
"""


def _fetch_result(url: str, n: int) -> FetchResult:
    html = HTML % {"n": n}
    return FetchResult(
        html_content=html,
        status_code=200,
        final_url=url,
        content_type="text/html",
        fetched_at=datetime.now(timezone.utc),
        content_length=len(html),
    )


async def _seed_import(session_factory, org_id, n_items=2, **import_fields):
    import_id = uuid.uuid4()
    async with session_factory() as db:
        db.add(
            CatalogImport(
                id=import_id,
                org_id=org_id,
                source="BULK_URL",
                status=import_fields.pop("status", "QUEUED"),
                total_rows=n_items,
                field_mapping={"run_audit": False},
                **import_fields,
            )
        )
        await db.flush()
        for i in range(n_items):
            db.add(
                URLImportItem(
                    id=uuid.uuid4(),
                    org_id=org_id,
                    import_id=import_id,
                    normalized_url=f"https://merchant.example/p/{i}",
                    item_status="QUEUED",
                )
            )
        await db.commit()
    return import_id


def _install_fetch(monkeypatch, counter=None, hook=None):
    async def fake_fetch(url: str) -> FetchResult:
        if counter is not None:
            counter.append(url)
        if hook is not None:
            await hook(url)
        return _fetch_result(url, abs(hash(url)) % 10_000)

    monkeypatch.setattr(SafeHttpFetcher, "fetch", fake_fetch)


def test_force_claim_removed_from_service_and_router():
    assert "force_claim" not in inspect.signature(process_url_import_batch).parameters
    from app.modules.catalog import router

    assert "force_claim" not in inspect.getsource(router)


@pytest.mark.asyncio
async def test_live_lease_blocks_second_claimer(monkeypatch):
    calls = []
    _install_fetch(monkeypatch, counter=calls)
    async with db_context() as (sf, _client):
        org_id = await make_org(sf)
        import_id = await _seed_import(
            sf,
            org_id,
            status="PROCESSING",
            claim_owner="worker-holder",
            lease_token="holder-token",
            lease_expires_at=datetime.now(timezone.utc) + timedelta(minutes=5),
        )
        async with sf() as db:
            result = await process_url_import_batch(db, org_id, import_id, claim_owner="intruder")
            assert result.claim_owner == "worker-holder"
            assert result.status == "PROCESSING"
        assert calls == []  # nothing fetched
        async with sf() as db:
            statuses = (await db.execute(select(URLImportItem.item_status))).scalars().all()
            assert set(statuses) == {"QUEUED"}


@pytest.mark.asyncio
async def test_sync_process_endpoint_cannot_steal_live_lease(monkeypatch):
    calls = []
    _install_fetch(monkeypatch, counter=calls)
    async with db_context() as (sf, client):
        org_id = await make_org(sf)
        import_id = await _seed_import(
            sf,
            org_id,
            status="PROCESSING",
            claim_owner="worker-holder",
            lease_token="holder-token",
            lease_expires_at=datetime.now(timezone.utc) + timedelta(minutes=5),
        )
        res = await client.post(
            f"/v1/catalogs/url-imports/{import_id}/process", headers=org_headers(org_id)
        )
        assert res.status_code == 200
        assert res.json()["status"] == "PROCESSING"
        assert calls == []
        async with sf() as db:
            imp = (await db.execute(select(CatalogImport))).scalar_one()
            assert imp.claim_owner == "worker-holder"
            assert imp.lease_token == "holder-token"


@pytest.mark.asyncio
async def test_expired_lease_is_reclaimed_and_generation_bumps(monkeypatch):
    _install_fetch(monkeypatch)
    async with db_context() as (sf, _client):
        org_id = await make_org(sf)
        import_id = await _seed_import(
            sf,
            org_id,
            status="PROCESSING",
            claim_owner="dead-worker",
            lease_token="stale",
            lease_generation=3,
            lease_expires_at=datetime.now(timezone.utc) - timedelta(minutes=1),
        )
        async with sf() as db:
            result = await process_url_import_batch(db, org_id, import_id, claim_owner="rescuer")
            assert result.status == "COMPLETED"
            assert result.claim_owner is None
            assert result.lease_token is None
            assert result.lease_generation == 4
            assert result.processed_rows == 2


@pytest.mark.asyncio
async def test_superseded_worker_aborts_without_committing_results(monkeypatch):
    """A new owner takes over mid-fetch -> the old owner's item/job writes never commit."""
    stolen = {"done": False}

    async def steal(url: str):
        if stolen["done"]:
            return
        stolen["done"] = True
        async with sf_holder["sf"]() as other:
            await other.execute(
                update(CatalogImport).values(
                    claim_owner="thief",
                    lease_token="thief-token",
                    lease_expires_at=datetime.now(timezone.utc) + timedelta(minutes=5),
                    lease_generation=CatalogImport.lease_generation + 1,
                )
            )
            await other.commit()

    sf_holder = {}
    _install_fetch(monkeypatch, hook=steal)
    async with db_context() as (sf, _client):
        sf_holder["sf"] = sf
        org_id = await make_org(sf)
        import_id = await _seed_import(sf, org_id, n_items=2)

        async with sf() as db:
            result = await process_url_import_batch(db, org_id, import_id, claim_owner="victim")
            # Returned state is the thief's, not a completion by the victim
            assert result.claim_owner == "thief"
            assert result.status == "PROCESSING"

        async with sf() as db:
            n_products = (await db.execute(select(func.count(Product.id)))).scalar_one()
            assert n_products == 0, "superseded worker must not persist product results"
            items = (await db.execute(select(URLImportItem))).scalars().all()
            assert all(it.item_status not in ("NORMALIZED", "AUDITED") for it in items)
            imp = (await db.execute(select(CatalogImport))).scalar_one()
            assert imp.status == "PROCESSING"
            assert imp.claim_owner == "thief"
            assert imp.processed_rows == 0


@pytest.mark.asyncio
async def test_commit_fenced_rejects_stale_lease_and_rolls_back():
    async with db_context() as (sf, _client):
        org_id = await make_org(sf)
        import_id = await _seed_import(sf, org_id)
        async with sf() as db:
            lease = await claim_import_lease(
                db,
                import_id=import_id,
                org_id=org_id,
                owner="w1",
                claimable_statuses=("QUEUED",),
                duration_seconds=300,
                set_status="PROCESSING",
            )
            assert lease is not None and lease.generation == 1

        # Another claimer cannot take a live lease...
        async with sf() as db:
            assert (
                await claim_import_lease(
                    db,
                    import_id=import_id,
                    org_id=org_id,
                    owner="w2",
                    claimable_statuses=("QUEUED", "PROCESSING"),
                    duration_seconds=300,
                    set_status="PROCESSING",
                )
                is None
            )

        # ...but if the lease expires and w2 claims, w1's fenced commit must fail.
        async with sf() as db:
            await db.execute(
                update(CatalogImport).values(
                    lease_expires_at=datetime.now(timezone.utc) - timedelta(seconds=1)
                )
            )
            await db.commit()
        async with sf() as db:
            lease2 = await claim_import_lease(
                db,
                import_id=import_id,
                org_id=org_id,
                owner="w2",
                claimable_statuses=("QUEUED", "PROCESSING"),
                duration_seconds=300,
                set_status="PROCESSING",
            )
            assert lease2 is not None and lease2.generation == 2 and lease2.token != lease.token

        async with sf() as db:
            imp = (await db.execute(select(CatalogImport))).scalar_one()
            imp.status = "COMPLETED"
            imp.processed_rows = 99
            with pytest.raises(LeaseLostError):
                await commit_fenced(db, lease, release=True)

        async with sf() as db:
            imp = (await db.execute(select(CatalogImport))).scalar_one()
            assert imp.status == "PROCESSING"
            assert imp.processed_rows == 0
            assert imp.claim_owner == "w2"


@pytest.mark.asyncio
async def test_terminal_items_are_not_reprocessed(monkeypatch):
    calls = []
    _install_fetch(monkeypatch, counter=calls)
    async with db_context() as (sf, _client):
        org_id = await make_org(sf)
        import_id = await _seed_import(sf, org_id, n_items=2)
        async with sf() as db:
            first = (
                await db.execute(
                    select(URLImportItem).order_by(URLImportItem.normalized_url)
                )
            ).scalars().first()
            first.item_status = "FAILED"
            first.error_code = "HTTP_404_NOT_FOUND"
            await db.commit()
        async with sf() as db:
            result = await process_url_import_batch(db, org_id, import_id, claim_owner="w")
            assert result.status == "PARTIAL_SUCCESS"
        assert len(calls) == 1


@pytest.mark.asyncio
async def test_worker_skips_import_with_live_lease(monkeypatch):
    from app import worker

    class _Storage:
        called = False

        def get_object_stream(self, key):
            _Storage.called = True
            return io.BytesIO(b"sku,title\nA,B\n")

    deleted = []

    class _Queue:
        def delete_message(self, h):
            deleted.append(h)

        def enqueue_import_job(self, e):
            pass

        def send_to_dlq(self, e, r):
            pass

    monkeypatch.setattr(worker, "storage_service", _Storage())
    monkeypatch.setattr(worker, "queue_service", _Queue())

    async with db_context() as (sf, _client):
        org_id = await make_org(sf)
        import_id = uuid.uuid4()
        async with sf() as db:
            db.add(
                CatalogImport(
                    id=import_id,
                    org_id=org_id,
                    source="file_upload",
                    object_key="organizations/x/imports/y/raw.csv",
                    status="UPLOADED",
                    claim_owner="other-worker",
                    lease_token="tok",
                    lease_expires_at=datetime.now(timezone.utc) + timedelta(minutes=5),
                )
            )
            await db.commit()
        msg = {
            "Body": json.dumps(
                {"import_id": str(import_id), "object_key": "organizations/x/imports/y/raw.csv"}
            ),
            "ReceiptHandle": "rh-1",
        }
        assert await worker.process_sqs_job(msg, sf) is False
        assert _Storage.called is False
        assert deleted == []  # left for redelivery, not acked


@pytest.mark.asyncio
async def test_worker_processes_with_unique_owner_and_releases_lease(monkeypatch):
    from app import worker

    class _Storage:
        def get_object_stream(self, key):
            return io.BytesIO(b"sku,title,category\nSKU-1,Widget One,Electronics\nSKU-2,Widget Two,Electronics\n")

    deleted = []

    class _Queue:
        def delete_message(self, h):
            deleted.append(h)

        def enqueue_import_job(self, e):
            pass

        def send_to_dlq(self, e, r):
            pass

    monkeypatch.setattr(worker, "storage_service", _Storage())
    monkeypatch.setattr(worker, "queue_service", _Queue())

    async with db_context() as (sf, _client):
        org_id = await make_org(sf)
        import_id = uuid.uuid4()
        async with sf() as db:
            db.add(
                CatalogImport(
                    id=import_id,
                    org_id=org_id,
                    source="file_upload",
                    object_key="organizations/x/imports/y/raw.csv",
                    status="CREATED",
                )
            )
            await db.commit()
        msg = {
            "Body": json.dumps(
                {"import_id": str(import_id), "object_key": "organizations/x/imports/y/raw.csv"}
            ),
            "ReceiptHandle": "rh-2",
        }
        assert await worker.process_sqs_job(msg, sf) is True
        assert deleted == ["rh-2"]
        async with sf() as db:
            imp = (await db.execute(select(CatalogImport))).scalar_one()
            assert imp.status == "READY"
            assert imp.processed_rows == 2
            assert imp.claim_owner is None and imp.lease_token is None
            assert imp.lease_generation == 1
