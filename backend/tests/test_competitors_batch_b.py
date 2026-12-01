"""Batch B — benchmarking, pricing guards, competitor change monitoring (SW-034–036)."""
from __future__ import annotations

import pytest

from app.main import app
from app.modules.competitors.pricing import compare_prices, parse_money
from app.modules.identity.dependencies import get_current_org_id
from tests.support_remediation import db_context, make_org, make_product, make_store


def _as(org_id):
    async def _org():
        return org_id

    app.dependency_overrides[get_current_org_id] = _org


def test_parse_money_unknown_not_zero():
    assert parse_money(None) is None
    assert parse_money("") is None
    assert parse_money("0") is not None
    assert str(parse_money("$12.50")) == "12.50"


def test_price_guards_currency_and_pack():
    r = compare_prices("10.00", "USD", "9.00", "EUR")
    assert r["comparable"] is False
    assert r["reason"] == "CURRENCY_MISMATCH_OR_UNKNOWN"

    r2 = compare_prices("10.00", "USD", "9.00", "USD", merchant_pack="12oz", competitor_pack="16oz")
    assert r2["comparable"] is False
    assert "pack_size_mismatch" in r2["guards"]

    r3 = compare_prices("10.00", "USD", "8.00", "USD")
    assert r3["comparable"] is True
    assert r3["position"] == "higher"


@pytest.mark.asyncio
async def test_benchmark_price_and_change_monitoring():
    async with db_context() as (sf, client):
        org = await make_org(sf, "BenchOrg")
        store = await make_store(sf, org)
        ids = await make_product(
            sf,
            org,
            store,
            sku="B-1",
            snapshot={
                "title": "Acme Pro Widget",
                "brand": "Acme",
                "description": "A solid widget with specs.",
                "gtin": "0123456789012",
                "price": "20.00",
                "currency": "USD",
            },
        )
        async with sf() as db:
            from sqlalchemy import select
            from app.modules.catalog.models import Product

            p = (await db.execute(select(Product).where(Product.id == ids["product_id"]))).scalar_one()
            p.brand = "Acme"
            await db.commit()

        _as(org)
        src = (
            await client.post(
                "/v1/competitors/sources",
                json={"name": "Rival", "website_domain": "bench.example.com"},
            )
        ).json()
        await client.post(
            f"/v1/competitors/sources/{src['id']}/ingest-rows",
            json={
                "rows": [
                    {
                        "title": "Acme Pro Widget",
                        "brand": "Acme",
                        "gtin": "123456789012",
                        "price": "18.00",
                        "currency": "USD",
                        "description": "Competitor listing",
                    }
                ]
            },
        )
        # Second ingest with price change to create history
        await client.post(
            f"/v1/competitors/sources/{src['id']}/ingest-rows",
            json={
                "rows": [
                    {
                        "title": "Acme Pro Widget",
                        "brand": "Acme",
                        "gtin": "123456789012",
                        "price": "16.50",
                        "currency": "USD",
                        "description": "Competitor listing updated",
                    }
                ]
            },
        )
        run = await client.post("/v1/competitors/matches/run", json={"source_id": src["id"]})
        assert run.status_code == 200
        matches = (await client.get("/v1/competitors/matches")).json()
        assert matches
        mid = matches[0]["id"]

        bench = await client.get(f"/v1/competitors/matches/{mid}/benchmark?rule_set_version=v1.0.0")
        assert bench.status_code == 200, bench.text
        body = bench.json()
        assert body["rule_set_version"] == "v1.0.0"
        assert "coverage_disclosure" in body
        assert body["merchant"]["overall_score"] is not None

        price = await client.get(f"/v1/competitors/matches/{mid}/price-compare")
        assert price.status_code == 200
        assert price.json()["mutates_prices"] is False
        assert price.json()["comparison"]["comparable"] is True

        gaps = await client.get("/v1/competitors/assortment-gaps")
        assert gaps.status_code == 200

        scan = await client.post(f"/v1/competitors/sources/{src['id']}/scan-changes")
        assert scan.status_code == 200, scan.text
        assert scan.json()["changed"] >= 1
