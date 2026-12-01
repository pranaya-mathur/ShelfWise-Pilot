"""AUD-007: durable idempotency (unique org+operation+key, fingerprint, 72h retention)."""
import ipaddress
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import HTTPException
from sqlalchemy import func, select, update

from app.core import idempotency
from app.core.idempotency import IdempotencyRecord
from app.modules.catalog.models import CatalogImport
from app.modules.catalog.url_ingestion.ssrf import SSRFValidator
from tests.support_remediation import db_context, make_org, org_headers


def test_unique_constraint_and_retention_documented():
    constraint_names = {c.name for c in IdempotencyRecord.__table__.constraints}
    assert "uq_idempotency_org_op_key" in constraint_names
    assert idempotency.IDEMPOTENCY_TTL_HOURS == 72
    assert "72h" in idempotency.__doc__


@pytest.mark.asyncio
async def test_begin_complete_replay_conflict_cycle():
    async with db_context() as (sf, _client):
        org = await make_org(sf)
        fp = idempotency.fingerprint_request({"a": 1})
        async with sf() as db:
            d1 = await idempotency.begin(db, org_id=org, operation="op", key="k1", request_fingerprint=fp)
            assert d1.replay is False

            # same key while first is still IN_PROGRESS -> 409 (never run twice)
            with pytest.raises(HTTPException) as exc:
                await idempotency.begin(db, org_id=org, operation="op", key="k1", request_fingerprint=fp)
            assert exc.value.status_code == 409

            await idempotency.complete(db, d1.record, {"ref": "abc"})

            d2 = await idempotency.begin(db, org_id=org, operation="op", key="k1", request_fingerprint=fp)
            assert d2.replay is True and d2.response_ref == {"ref": "abc"}

            # conflicting payload -> 409 conflict
            with pytest.raises(idempotency.IdempotencyConflict) as exc:
                await idempotency.begin(
                    db,
                    org_id=org,
                    operation="op",
                    key="k1",
                    request_fingerprint=idempotency.fingerprint_request({"a": 2}),
                )
            assert exc.value.status_code == 409

            # scoping: same key in another operation / org is independent
            other_org = await make_org(sf, "other")
            assert (await idempotency.begin(db, org_id=org, operation="op2", key="k1", request_fingerprint=fp)).replay is False
            assert (await idempotency.begin(db, org_id=other_org, operation="op", key="k1", request_fingerprint=fp)).replay is False


@pytest.mark.asyncio
async def test_release_allows_retry_and_expired_or_stale_records_are_reclaimed():
    async with db_context() as (sf, _client):
        org = await make_org(sf)
        fp = idempotency.fingerprint_request({"x": 1})
        async with sf() as db:
            d = await idempotency.begin(db, org_id=org, operation="op", key="rel", request_fingerprint=fp)
            await idempotency.release(db, d.record)
            assert (await idempotency.begin(db, org_id=org, operation="op", key="rel", request_fingerprint=fp)).replay is False

            # expired (72h) -> reclaimed, even with a different payload
            d = await idempotency.begin(db, org_id=org, operation="op", key="exp", request_fingerprint=fp)
            await idempotency.complete(db, d.record, {"v": 1})
            await db.execute(
                update(IdempotencyRecord)
                .where(IdempotencyRecord.key == "exp")
                .values(expires_at=datetime.now(timezone.utc) - timedelta(seconds=1))
            )
            await db.commit()
            fresh = await idempotency.begin(
                db, org_id=org, operation="op", key="exp",
                request_fingerprint=idempotency.fingerprint_request({"x": 2}),
            )
            assert fresh.replay is False

            # crashed (stale IN_PROGRESS) -> reclaimed
            d = await idempotency.begin(db, org_id=org, operation="op", key="stale", request_fingerprint=fp)
            await db.execute(
                update(IdempotencyRecord)
                .where(IdempotencyRecord.key == "stale")
                .values(created_at=datetime.now(timezone.utc) - timedelta(hours=1))
            )
            await db.commit()
            assert (await idempotency.begin(db, org_id=org, operation="op", key="stale", request_fingerprint=fp)).replay is False

            assert await idempotency.purge_expired(db) == 0


def _public_dns(monkeypatch):
    monkeypatch.setattr(
        SSRFValidator, "_resolve_host_ips", lambda h: [ipaddress.ip_address("93.184.216.34")]
    )


@pytest.mark.asyncio
async def test_url_import_idempotency_is_durable_beyond_latest_50(monkeypatch):
    """The old implementation scanned only the latest 50 imports; replay must still work."""
    _public_dns(monkeypatch)
    from app.modules.catalog import router as catalog_router

    async def _noop(*a, **k):
        return None

    monkeypatch.setattr(catalog_router, "run_background_url_batch", _noop)

    async with db_context() as (sf, client):
        org = await make_org(sf)
        hdr = org_headers(org)
        payload = {"urls": ["https://merchant.example/p/first"], "run_audit_after_import": False}

        first = await client.post("/v1/catalogs/url-imports", json=payload, headers={**hdr, "Idempotency-Key": "durable-1"})
        assert first.status_code == 202
        first_id = first.json()["url_import_id"]

        for i in range(60):  # push the first job far out of any "latest 50" window
            r = await client.post(
                "/v1/catalogs/url-imports",
                json={"urls": [f"https://merchant.example/p/filler-{i}"], "run_audit_after_import": False},
                headers=hdr,
            )
            assert r.status_code == 202

        replay = await client.post("/v1/catalogs/url-imports", json=payload, headers={**hdr, "Idempotency-Key": "durable-1"})
        assert replay.status_code == 202
        assert replay.json()["url_import_id"] == first_id

        conflict = await client.post(
            "/v1/catalogs/url-imports",
            json={"urls": ["https://merchant.example/p/DIFFERENT"], "run_audit_after_import": False},
            headers={**hdr, "Idempotency-Key": "durable-1"},
        )
        assert conflict.status_code == 409

        async with sf() as db:
            total = (await db.execute(select(func.count(CatalogImport.id)))).scalar_one()
            assert total == 61  # replay + conflict created nothing
            recs = (await db.execute(select(func.count(IdempotencyRecord.id)))).scalar_one()
            assert recs == 1


@pytest.mark.asyncio
async def test_catalog_import_idempotency_replay_and_conflict():
    async with db_context() as (sf, client):
        org = await make_org(sf)
        hdr = {**org_headers(org), "Idempotency-Key": "imp-1"}
        body = {"filename": "c.csv", "content_type": "text/csv", "file_size_bytes": 1000}
        first = await client.post("/v1/catalogs/imports", json=body, headers=hdr)
        assert first.status_code == 202, first.text
        replay = await client.post("/v1/catalogs/imports", json=body, headers=hdr)
        assert replay.status_code == 202
        assert replay.json()["import_job_id"] == first.json()["import_job_id"]
        conflict = await client.post("/v1/catalogs/imports", json={**body, "file_size_bytes": 2000}, headers=hdr)
        assert conflict.status_code == 409
        async with sf() as db:
            assert (await db.execute(select(func.count(CatalogImport.id)))).scalar_one() == 1


@pytest.mark.asyncio
async def test_generation_idempotent_replay_does_not_regenerate(monkeypatch):
    from app.modules.generation.schemas import BatchGenerationResult
    from app.modules.generation.service import GenerationService

    calls = {"n": 0}

    async def fake_generate(cls, db, org_id, request):
        calls["n"] += 1
        return BatchGenerationResult(
            status="COMPLETED",
            eligible_products_count=3,
            generated_suggestions_count=calls["n"],
            proposals_summary={"validated_pending_review": 3, "blocked": 0},
            usage={"tokens_consumed": 10, "duration_seconds": 0.1, "approximate_cost_usd": 0.0},
        )

    monkeypatch.setattr(GenerationService, "generate_batch_suggestions", classmethod(fake_generate))

    async with db_context() as (sf, client):
        org = await make_org(sf)
        hdr = {**org_headers(org), "Idempotency-Key": "gen-1"}
        r1 = await client.post("/v1/suggestions/generate", json={"max_items": 5}, headers=hdr)
        r2 = await client.post("/v1/suggestions/generate", json={"max_items": 5}, headers=hdr)
        assert r1.status_code == r2.status_code == 200
        assert r1.json() == r2.json()
        assert calls["n"] == 1  # paid model path executed once

        r3 = await client.post("/v1/suggestions/generate", json={"max_items": 6}, headers=hdr)
        assert r3.status_code == 409
        assert calls["n"] == 1

        # a failure releases the reservation so the key can be retried
        async def boom(cls, db, org_id, request):
            raise HTTPException(status_code=429, detail="quota")

        monkeypatch.setattr(GenerationService, "generate_batch_suggestions", classmethod(boom))
        hdr2 = {**org_headers(org), "Idempotency-Key": "gen-2"}
        assert (await client.post("/v1/suggestions/generate", json={}, headers=hdr2)).status_code == 429
        monkeypatch.setattr(GenerationService, "generate_batch_suggestions", classmethod(fake_generate))
        assert (await client.post("/v1/suggestions/generate", json={}, headers=hdr2)).status_code == 200
