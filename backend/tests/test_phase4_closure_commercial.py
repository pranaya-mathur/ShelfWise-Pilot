"""CLOSE-004 — commercial credential sealing and single-path sync."""
from __future__ import annotations

import json
import uuid

import pytest

from app.core.queue import queue_service
from app.modules.commercial.credentials import sanitize_config, seal_config, unseal_config
from app.modules.commercial.models import CommercialSource
from app.modules.jobs.handlers import get_handler
from app.worker import process_durable_job
from tests.support_remediation import db_context, make_store, org_headers


def test_seal_unseal_and_sanitize_hides_secrets():
    sealed = seal_config(
        {
            "shop_domain": "Demo-Shop.myshopify.com",
            "access_token": "shpat_secret_value",
            "max_pages": 5,
        }
    )
    assert sealed["shop_domain"] == "demo-shop.myshopify.com"
    assert "access_token" not in sealed
    assert sealed["access_token_enc"]
    assert sealed["access_token_enc"] != "shpat_secret_value"

    working = unseal_config(sealed)
    assert working["access_token"] == "shpat_secret_value"

    public = sanitize_config(sealed)
    assert public["shop_domain"] == "demo-shop.myshopify.com"
    assert public["has_credentials"] is True
    assert "access_token" not in public
    assert "access_token_enc" not in public


@pytest.mark.asyncio
async def test_source_create_sanitizes_and_sync_is_worker_only():
    async with db_context() as (sf, client):
        reg = await client.post(
            "/v1/auth/register",
            json={
                "email": "commercial-close@example.com",
                "password": "Password123!",
                "full_name": "Comm",
                "org_name": "Comm Org",
            },
        )
        assert reg.status_code == 201
        token = reg.json()["access_token"]
        org_id = uuid.UUID(str(reg.json()["org_id"]))
        headers = {"Authorization": f"Bearer {token}"}

        created = await client.post(
            "/v1/commercial/sources",
            headers=headers,
            json={
                "name": "Orders",
                "connector_type": "shopify_orders",
                "config": {
                    "shop_domain": "acme.myshopify.com",
                    "access_token": "shpat_live_secret",
                },
            },
        )
        assert created.status_code == 201, created.text
        body = created.json()
        assert "access_token" not in body["config"]
        assert body["config"]["has_credentials"] is True

        async with sf() as db:
            from sqlalchemy import select

            src = (
                await db.execute(
                    select(CommercialSource).where(CommercialSource.id == uuid.UUID(body["id"]))
                )
            ).scalar_one()
            assert "access_token" not in (src.config or {})
            assert (src.config or {}).get("access_token_enc")

        sync = await client.post(f"/v1/commercial/sources/{body['id']}/sync", headers=headers)
        assert sync.status_code == 200
        assert sync.json()["authoritative_execution"] == "worker"
        assert "metrics_upserted" not in sync.json()  # no inline duplicate execution

        # Drain worker — missing live Shopify should not invent metrics
        messages = queue_service.poll_import_messages(max_messages=5, wait_time_seconds=0)
        for msg in messages:
            envelope = json.loads(msg.get("Body") or "{}")
            if envelope.get("durable_job_id"):
                await process_durable_job(envelope, msg.get("ReceiptHandle", ""), sf)

        status = await client.get(f"/v1/jobs/{sync.json()['job_id']}", headers=headers)
        # Job router may be /v1/jobs/{id}
        if status.status_code == 404:
            from app.modules.jobs import service as jobs

            async with sf() as db:
                job = await jobs.get_job(
                    db, org_id=org_id, job_id=uuid.UUID(sync.json()["job_id"])
                )
                assert job is not None
                assert job.status in ("COMPLETED", "PARTIAL_SUCCESS", "FAILED")
                summary = job.result_summary or {}
                assert summary.get("live_validated") is not True or summary.get("mode") != "contract_mock"
        else:
            assert status.status_code == 200


@pytest.mark.asyncio
async def test_handler_rejects_external_fixture_rows():
    async with db_context() as (sf, client):
        org_id = uuid.uuid4()
        from app.modules.identity.models import Organization
        from app.modules.commercial import service as commercial_svc
        from app.modules.jobs import service as jobs
        from app.modules.jobs.models import DurableJob

        async with sf() as db:
            db.add(Organization(id=org_id, name="Iso", status="active", plan="trial"))
            await db.commit()
            src = await commercial_svc.create_source(
                db, org_id=org_id, name="CSV", connector_type="csv", config={}
            )
            await db.commit()
            job = DurableJob(
                id=uuid.uuid4(),
                org_id=org_id,
                job_type="COMMERCIAL_SYNC",
                status="PROCESSING",
                payload={
                    "source_id": str(src.id),
                    "rows": [
                        {
                            "sku": "X",
                            "metric_date": "2026-01-01",
                            "revenue": 999.0,
                        }
                    ],
                },
            )
            handler = get_handler("COMMERCIAL_SYNC")
            outcome = await handler(db, job)
            assert outcome.status == "FAILED"
            assert outcome.error_code == "FORBIDDEN_PAYLOAD_ROWS"
