"""Batch A — competitor sources, CSV ingest, matching persistence (SW-031–033)."""
from __future__ import annotations

import uuid

import pytest

from app.main import app
from app.modules.identity.dependencies import get_current_org_id
from tests.support_remediation import db_context, make_org, make_product, make_store


def _as(org_id):
    async def _org():
        return org_id

    app.dependency_overrides[get_current_org_id] = _org


@pytest.mark.asyncio
async def test_competitor_source_crud_and_csv_ingest():
    async with db_context() as (sf, client):
        org = await make_org(sf, "CompA")
        _as(org)
        res = await client.post(
            "/v1/competitors/sources",
            json={
                "name": "Rival Shop",
                "website_domain": "rival.example.com",
                "seed_url": "https://rival.example.com/",
            },
        )
        assert res.status_code == 201, res.text
        src = res.json()
        assert src["website_domain"] == "rival.example.com"
        assert src["status"] == "ACTIVE"

        listed = await client.get("/v1/competitors/sources")
        assert listed.status_code == 200
        assert len(listed.json()) >= 1

        ingest = await client.post(
            f"/v1/competitors/sources/{src['id']}/ingest-rows",
            json={
                "rows": [
                    {
                        "title": "Acme Pro Widget",
                        "brand": "Acme",
                        "gtin": "0123456789012",
                        "price": "19.99",
                        "currency": "USD",
                        "sku": "RIV-1",
                    },
                    {
                        "external_key": "sparse-1",
                        "price": "",
                    },
                ]
            },
        )
        assert ingest.status_code == 200, ingest.text
        body = ingest.json()
        assert body["created"] == 2

        products = await client.get(f"/v1/competitors/products?source_id={src['id']}")
        assert products.status_code == 200
        plist = products.json()
        assert len(plist) == 2
        # unknown price stays null — not coerced to zero; missing identity → incomplete
        sparse = next(p for p in plist if p["title"] is None)
        obs = await client.get(f"/v1/competitors/products/{sparse['id']}/observations")
        assert obs.status_code == 200
        assert obs.json()[0]["price"] is None
        assert obs.json()[0]["incomplete"] is True


@pytest.mark.asyncio
async def test_product_matching_run_persists_matches():
    async with db_context() as (sf, client):
        org = await make_org(sf, "CompMatch")
        store = await make_store(sf, org)
        ids = await make_product(
            sf,
            org,
            store,
            sku="M-1",
            snapshot={"title": "Acme Pro Widget", "brand": "Acme", "gtin": "0123456789012"},
        )
        # denormalized brand used by matcher signals
        async with sf() as db:
            from app.modules.catalog.models import Product
            from sqlalchemy import select

            p = (
                await db.execute(select(Product).where(Product.id == ids["product_id"]))
            ).scalar_one()
            p.brand = "Acme"
            await db.commit()
        _as(org)
        src = (
            await client.post(
                "/v1/competitors/sources",
                json={"name": "Rival", "website_domain": "match.example.com"},
            )
        ).json()
        await client.post(
            f"/v1/competitors/sources/{src['id']}/ingest-rows",
            json={
                "rows": [
                    {
                        "title": "Acme Pro Widget Official",
                        "brand": "Acme",
                        "gtin": "123456789012",
                        "sku": "C-1",
                    }
                ]
            },
        )
        run = await client.post("/v1/competitors/matches/run", json={"source_id": src["id"]})
        assert run.status_code == 200, run.text
        assert run.json()["matches_written"] >= 1
        matches = await client.get("/v1/competitors/matches")
        assert matches.status_code == 200
        rows = matches.json()
        assert any(m["match_class"] == "EXACT_MATCH" for m in rows)
        assert any(m["merchant_product_id"] == str(ids["product_id"]) for m in rows)
