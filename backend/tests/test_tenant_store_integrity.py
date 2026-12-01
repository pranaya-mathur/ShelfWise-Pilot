"""AUD-003: cross-tenant store_id / product_id substitution must be rejected."""
import io
import uuid

import pytest
from fastapi import HTTPException

from app.modules.identity.tenancy import (
    DUMMY_SWAGGER_UUID,
    require_optional_store_for_org,
    require_product_for_org,
    require_store_for_org,
)
from tests.support_remediation import (
    db_context,
    make_org,
    make_product,
    make_store,
    org_headers,
)


@pytest.mark.asyncio
async def test_tenancy_helpers_enforce_org_and_platform():
    async with db_context() as (sf, _client):
        org_a = await make_org(sf, "A")
        org_b = await make_org(sf, "B")
        store_a = await make_store(sf, org_a, "shopify")
        csv_store_a = await make_store(sf, org_a, "csv")
        prod_a = await make_product(sf, org_a, store_a)

        async with sf() as db:
            assert (await require_store_for_org(db, org_a, store_a)).id == store_a
            with pytest.raises(HTTPException) as exc:
                await require_store_for_org(db, org_b, store_a)
            assert exc.value.status_code == 404
            with pytest.raises(HTTPException) as exc:
                await require_store_for_org(db, org_a, uuid.uuid4())
            assert exc.value.status_code == 404
            with pytest.raises(HTTPException) as exc:
                await require_store_for_org(db, org_a, csv_store_a, platform="shopify")
            assert exc.value.status_code == 400

            assert (await require_product_for_org(db, org_a, prod_a["product_id"])).id == prod_a["product_id"]
            with pytest.raises(HTTPException) as exc:
                await require_product_for_org(db, org_b, prod_a["product_id"])
            assert exc.value.status_code == 404
            with pytest.raises(HTTPException) as exc:
                await require_product_for_org(db, org_a, prod_a["product_id"], store_id=csv_store_a)
            assert exc.value.status_code == 404

            # None / Swagger placeholder => "no store filter"
            assert await require_optional_store_for_org(db, org_a, None) is None
            assert await require_optional_store_for_org(db, org_a, DUMMY_SWAGGER_UUID) is None


@pytest.mark.asyncio
async def test_cross_tenant_store_substitution_rejected_on_all_routes():
    async with db_context() as (sf, client):
        org_a = await make_org(sf, "A")
        org_b = await make_org(sf, "B")
        store_b = await make_store(sf, org_b, "shopify")
        hdr = org_headers(org_a)
        foreign = str(store_b)

        # catalog import (presigned) — must 404 before anything is created
        res = await client.post(
            "/v1/catalogs/imports",
            json={"filename": "c.csv", "content_type": "text/csv", "file_size_bytes": 100, "store_id": foreign},
            headers=hdr,
        )
        assert res.status_code == 404, res.text

        # direct upload
        res = await client.post(
            f"/v1/catalogs/imports/upload-direct?store_id={foreign}",
            files={"file": ("c.csv", io.BytesIO(b"sku,title\nA,B\n"), "text/csv")},
            headers=hdr,
        )
        assert res.status_code == 404, res.text

        # url import
        res = await client.post(
            "/v1/catalogs/url-imports",
            json={"urls": ["https://merchant.example/p/1"], "store_id": foreign},
            headers=hdr,
        )
        assert res.status_code == 404, res.text

        # audit execute
        res = await client.post("/v1/audits", json={"store_id": foreign}, headers=hdr)
        assert res.status_code == 404, res.text

        # generation
        res = await client.post(
            "/v1/suggestions/generate", json={"store_id": foreign, "max_items": 1}, headers=hdr
        )
        assert res.status_code == 404, res.text

        # shopify sync
        res = await client.post(
            "/v1/stores/shopify/sync", json={"store_id": foreign, "max_products": 1}, headers=hdr
        )
        assert res.status_code == 404, res.text

        # nothing was created for org A as a side effect
        from sqlalchemy import func, select

        from app.modules.catalog.models import CatalogImport

        async with sf() as db:
            assert (await db.execute(select(func.count(CatalogImport.id)))).scalar_one() == 0


@pytest.mark.asyncio
async def test_own_store_is_accepted_and_non_shopify_store_rejected_for_shopify_sync():
    async with db_context() as (sf, client):
        org_a = await make_org(sf, "A")
        own = await make_store(sf, org_a, "csv")
        hdr = org_headers(org_a)

        res = await client.post("/v1/audits", json={"store_id": str(own)}, headers=hdr)
        assert res.status_code == 201, res.text

        res = await client.post(
            f"/v1/catalogs/imports/upload-direct?store_id={own}",
            files={"file": ("c.csv", io.BytesIO(b"sku,title,category\nA1,Widget,Tools\n"), "text/csv")},
            headers=hdr,
        )
        assert res.status_code == 201, res.text

        # a same-org store that is NOT shopify cannot be used for shopify sync
        res = await client.post("/v1/stores/shopify/sync", json={"store_id": str(own)}, headers=hdr)
        assert res.status_code == 400, res.text
