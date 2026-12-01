"""Batch D — commercial CSV ingest, connectors, impact windows (SW-043–047)."""
from __future__ import annotations

from datetime import date, timedelta

import pytest

from app.main import app
from app.modules.commercial.connectors import detect_capabilities
from app.modules.identity.dependencies import get_current_org_id
from tests.support_remediation import db_context, make_org, make_product, make_store


def _as(org_id):
    async def _org():
        return org_id

    app.dependency_overrides[get_current_org_id] = _org


def test_connector_capabilities_csv_always_live():
    csv_caps = detect_capabilities("csv")
    assert csv_caps["available"] is True
    assert csv_caps["live_validated"] is True
    shop = detect_capabilities("shopify_orders", {})
    assert shop["live_validated"] is False
    assert shop.get("implementation") == "live_graphql_adapter"
    assert "read_orders" in shop["note"] or "LIVE" in shop["note"]


@pytest.mark.asyncio
async def test_csv_ingest_zero_vs_null_and_overview():
    async with db_context() as (sf, client):
        org = await make_org(sf, "RevOrg")
        store = await make_store(sf, org)
        ids = await make_product(sf, org, store, sku="REV-1", snapshot={"title": "Rev Product", "brand": "Acme"})
        _as(org)

        src = (
            await client.post(
                "/v1/commercial/sources",
                json={"name": "CSV Sales", "connector_type": "csv"},
            )
        ).json()
        assert src["capabilities"]["available"] is True

        today = date.today().isoformat()
        yesterday = (date.today() - timedelta(days=1)).isoformat()
        ingest = await client.post(
            f"/v1/commercial/sources/{src['id']}/ingest-rows",
            json={
                "rows": [
                    {
                        "sku": "REV-1",
                        "metric_date": today,
                        "revenue": 100.0,
                        "orders": 2,
                        "currency": "USD",
                    },
                    {
                        "sku": "REV-1",
                        "metric_date": yesterday,
                        "revenue": 0,
                        "orders": 0,
                        "currency": "USD",
                    },
                    {
                        "sku": "REV-1",
                        "metric_date": (date.today() - timedelta(days=2)).isoformat(),
                        "revenue": "",
                        "orders": "",
                    },
                ]
            },
        )
        assert ingest.status_code == 200, ingest.text
        assert ingest.json()["metrics_upserted"] >= 2

        # Idempotent re-ingest
        again = await client.post(
            f"/v1/commercial/sources/{src['id']}/ingest-rows",
            json={
                "rows": [
                    {"sku": "REV-1", "metric_date": today, "revenue": 100.0, "orders": 2, "currency": "USD"}
                ]
            },
        )
        assert again.status_code == 200

        overview = await client.get(f"/v1/commercial/revenue/overview?source_id={src['id']}")
        assert overview.status_code == 200
        body = overview.json()
        assert body["empty"] is False
        totals = body["sources"][0]["totals"]
        assert totals.get("revenue") == 100.0  # zero day included as 0, empty not counted as 0 invent
        assert "Null ≠ zero" in body["note"] or "null" in body["note"].lower()

        prod = await client.get(f"/v1/commercial/revenue/products/{ids['product_id']}")
        assert prod.status_code == 200
        assert prod.json()["empty"] is False

        caps = await client.get("/v1/commercial/connectors/capabilities")
        assert caps.status_code == 200
        assert caps.json()["ga4"]["live_validated"] is False

        sync = await client.post(
            "/v1/commercial/sources",
            json={
                "name": "Shopify Mock",
                "connector_type": "shopify_orders",
                "config": {"shop_domain": "x.myshopify.com"},
            },
        )
        # without token → NEEDS_CREDENTIALS; sync is worker-authoritative (no inline duplicate)
        shop_src = sync.json()
        assert shop_src["config"]["has_credentials"] is False
        assert "access_token" not in shop_src["config"]
        shop_sync = await client.post(f"/v1/commercial/sources/{shop_src['id']}/sync")
        assert shop_sync.status_code == 200
        body = shop_sync.json()
        assert body.get("job_id")
        assert body.get("authoritative_execution") == "worker"
        assert body.get("status") in ("QUEUED", "CREATED")

        windows = await client.get("/v1/commercial/impact-windows")
        assert windows.status_code == 200
        assert "not causal" in windows.json()["disclaimer"].lower() or "correlation" in windows.json()["disclaimer"].lower()
