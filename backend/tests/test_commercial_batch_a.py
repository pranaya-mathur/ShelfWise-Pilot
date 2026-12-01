"""Batch A — durable jobs, product workspace, variants (SW-018/019/030)."""
import uuid

import pytest
from httpx import ASGITransport, AsyncClient

from app.main import app
from app.modules.catalog.models import Product, ProductVersion
from app.modules.catalog.product_workspace import ensure_legacy_variant, upsert_variants_from_snapshot
from app.core.canonical import compute_content_fingerprint
from app.modules.identity.dependencies import get_current_org_id
from tests.support_remediation import db_context, make_org, make_store, make_product


@pytest.mark.asyncio
async def test_durable_job_create_list_cancel():
    async with db_context() as (session_factory, client):
        org_id = await make_org(session_factory)
        store_id = await make_store(session_factory, org_id, platform="csv")

        async def _org():
            return org_id

        app.dependency_overrides[get_current_org_id] = _org
        try:
            res = await client.post(
                "/v1/jobs",
                json={
                    "job_type": "CATALOG_AUDIT",
                    "payload": {"product_ids": []},
                    "store_id": str(store_id),
                },
                headers={"Idempotency-Key": "job-key-1"},
            )
            assert res.status_code == 202, res.text
            job_id = res.json()["id"]
            assert res.json()["status"] == "QUEUED"

            listed = await client.get("/v1/jobs")
            assert listed.status_code == 200
            assert any(j["id"] == job_id for j in listed.json())

            prog = await client.get(f"/v1/jobs/{job_id}/progress")
            assert prog.status_code == 200
            assert "percent" in prog.json()

            cancel = await client.post(f"/v1/jobs/{job_id}/cancel")
            assert cancel.status_code == 200
            assert cancel.json()["status"] == "CANCELLED"
        finally:
            app.dependency_overrides.pop(get_current_org_id, None)


@pytest.mark.asyncio
async def test_product_workspace_search_and_detail():
    async with db_context() as (session_factory, client):
        org_id = await make_org(session_factory)
        store_id = await make_store(session_factory, org_id, platform="csv")
        created = await make_product(
            session_factory,
            org_id,
            store_id,
            sku="SKU-A1",
            snapshot={"title": "Acme Headphones", "brand": "Acme", "price": "49.00"},
        )
        async with session_factory() as db:
            prod = await db.get(Product, created["product_id"])
            prod.brand = "Acme"
            prod.data_source = "csv"
            prod.latest_quality_score = 72.0
            prod.latest_issue_count = 2
            prod.category = "Electronics"
            await db.commit()

        async def _org():
            return org_id

        app.dependency_overrides[get_current_org_id] = _org
        try:
            res = await client.get("/v1/products", params={"workspace": "true", "q": "Acme"})
            assert res.status_code == 200, res.text
            body = res.json()
            assert body["total"] >= 1
            assert any(i["sku"] == "SKU-A1" for i in body["items"])

            detail = await client.get(f"/v1/products/{created['product_id']}/detail")
            assert detail.status_code == 200
            assert detail.json()["product"]["sku"] == "SKU-A1"
            assert detail.json()["current_version"]["checksum"]
        finally:
            app.dependency_overrides.pop(get_current_org_id, None)


@pytest.mark.asyncio
async def test_variant_upsert_and_legacy_backfill():
    async with db_context() as (session_factory, _client):
        org_id = await make_org(session_factory)
        store_id = await make_store(session_factory, org_id, platform="csv")
        async with session_factory() as db:
            prod = Product(
                id=uuid.uuid4(),
                org_id=org_id,
                store_id=store_id,
                sku="VAR-1",
                category="Apparel",
            )
            db.add(prod)
            await db.flush()

            v1 = await upsert_variants_from_snapshot(
                db,
                org_id=org_id,
                product=prod,
                variants_data=[
                    {
                        "external_variant_id": "gid://shopify/ProductVariant/1",
                        "sku": "VAR-1-S",
                        "size": "S",
                        "color": "Black",
                        "price": "20.00",
                        "option_values": {"Size": "S", "Color": "Black"},
                    },
                    {
                        "external_variant_id": "gid://shopify/ProductVariant/2",
                        "sku": "VAR-1-M",
                        "size": "M",
                        "color": "Black",
                        "price": "20.00",
                        "option_values": {"Size": "M", "Color": "Black"},
                    },
                ],
            )
            await db.commit()
            assert len(v1) == 2
            seq_before = v1[0].version_seq

            again = await upsert_variants_from_snapshot(
                db,
                org_id=org_id,
                product=prod,
                variants_data=[
                    {
                        "external_variant_id": "gid://shopify/ProductVariant/1",
                        "sku": "VAR-1-S",
                        "size": "S",
                        "color": "Black",
                        "price": "20.00",
                        "option_values": {"Size": "S", "Color": "Black"},
                    },
                    {
                        "external_variant_id": "gid://shopify/ProductVariant/2",
                        "sku": "VAR-1-M",
                        "size": "M",
                        "color": "Black",
                        "price": "20.00",
                        "option_values": {"Size": "M", "Color": "Black"},
                    },
                ],
            )
            await db.commit()
            assert again[0].version_seq == seq_before

            prod2 = Product(
                id=uuid.uuid4(),
                org_id=org_id,
                store_id=store_id,
                sku="LEGACY-1",
                category="General",
            )
            db.add(prod2)
            await db.flush()
            legacy = await ensure_legacy_variant(
                db,
                org_id=org_id,
                product=prod2,
                snapshot={"title": "Legacy", "price": "9.00"},
            )
            await db.commit()
            assert legacy is not None
            assert legacy.sku == "LEGACY-1"


@pytest.mark.asyncio
async def test_shopify_normalize_all_variants():
    from app.modules.delivery.shopify.sync import ShopifySyncEngine

    node = {
        "id": "gid://shopify/Product/1",
        "title": "Tee",
        "descriptionHtml": "<p>Nice</p>",
        "vendor": "Acme",
        "productType": "Apparel",
        "variants": {
            "edges": [
                {
                    "node": {
                        "id": "gid://shopify/ProductVariant/1",
                        "sku": "T-S",
                        "price": "10.00",
                        "selectedOptions": [{"name": "Size", "value": "S"}],
                        "availableForSale": True,
                    }
                },
                {
                    "node": {
                        "id": "gid://shopify/ProductVariant/2",
                        "sku": "T-M",
                        "price": "10.00",
                        "selectedOptions": [{"name": "Size", "value": "M"}],
                        "availableForSale": False,
                    }
                },
            ]
        },
        "images": {"edges": []},
    }
    snap = ShopifySyncEngine.normalize_shopify_product(node)
    assert len(snap["variants"]) == 2
    assert snap["variants"][0]["sku"] == "T-S"
    assert snap["variants"][1]["availability"] == "unavailable"
