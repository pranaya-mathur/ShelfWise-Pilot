"""Phase 4 Batch A — inventory + commercial connector contracts (SW-051–054)."""
from __future__ import annotations

import pytest

from app.main import app
from app.modules.commercial.connectors import detect_capabilities
from app.modules.commercial.gsc import map_page_to_product_key, weighted_rollup
from app.modules.commercial.shopify_orders import ShopifyOrdersClient
from app.modules.identity.dependencies import get_current_org_id
from app.modules.integrations.inventory import build_inventory
from tests.support_remediation import db_context, make_org


def _as(org_id):
    async def _org():
        return org_id

    app.dependency_overrides[get_current_org_id] = _org


def test_inventory_sanitized_and_orders_blocker():
    rows = build_inventory(shopify_store_connected=True, shopify_scopes="read_products,write_products")
    names = {r["name"] for r in rows}
    assert "shopify_orders" in names
    orders = next(r for r in rows if r["name"] == "shopify_orders")
    assert "read_orders" in (orders.get("blocker") or "")
    assert all("token" not in str(r).lower() or "access_token" not in str(r) for r in rows)


def test_capability_detection_marks_real_implementations():
    assert detect_capabilities("shopify_orders")["implementation"] == "live_graphql_adapter"
    assert detect_capabilities("ga4")["implementation"] == "live_data_api_adapter"
    assert detect_capabilities("gsc")["implementation"] == "live_search_analytics_adapter"


def test_shopify_orders_aggregation_semantics():
    orders = [
        {
            "id": "gid://shopify/Order/1",
            "createdAt": "2026-11-01T12:00:00Z",
            "currencyCode": "USD",
            "lineItems": {
                "edges": [
                    {
                        "node": {
                            "id": "li1",
                            "quantity": 2,
                            "sku": "SKU-1",
                            "product": {"id": "gid://shopify/Product/9"},
                            "variant": {"id": "gid://shopify/ProductVariant/1", "sku": "SKU-1"},
                            "originalTotalSet": {"shopMoney": {"amount": "40.00", "currencyCode": "USD"}},
                            "discountedTotalSet": {"shopMoney": {"amount": "36.00", "currencyCode": "USD"}},
                        }
                    }
                ]
            },
        }
    ]
    rows = ShopifyOrdersClient.aggregate_product_day_metrics(orders)
    assert len(rows) == 1
    assert rows[0]["gross_sales"] == 40.0
    assert rows[0]["net_sales"] == 36.0
    assert rows[0]["revenue"] == 36.0  # revenue == net_sales
    assert rows[0]["units"] == 2
    assert rows[0]["orders"] == 1


def test_gsc_weighted_rollup_and_path_map():
    assert map_page_to_product_key("https://ex.com/products/blue-mug") == "handle:blue-mug"
    rollup = weighted_rollup(
        [
            {"clicks": 10, "impressions": 100, "position": 5.0},
            {"clicks": 0, "impressions": 900, "position": 20.0},
        ]
    )
    assert rollup["impressions"] == 1000
    assert abs(rollup["ctr"] - 0.01) < 1e-9
    # impression-weighted position: (5*100 + 20*900)/1000 = 18.5
    assert abs(rollup["position"] - 18.5) < 1e-9


@pytest.mark.asyncio
async def test_inventory_api_and_refuses_mock_without_flag():
    async with db_context() as (sf, client):
        org = await make_org(sf, "P4A")
        _as(org)
        inv = await client.get("/v1/integrations/inventory")
        assert inv.status_code == 200, inv.text
        body = inv.json()
        assert "items" in body
        assert body["note"]

        src = (
            await client.post(
                "/v1/commercial/sources",
                json={"name": "Orders", "connector_type": "shopify_orders", "config": {}},
            )
        ).json()
        sync = await client.post(f"/v1/commercial/sources/{src['id']}/sync")
        assert sync.status_code == 200, sync.text
        # Without creds/mock flag: needs_credentials or insufficient — never live_validated true with fixtures
        payload = sync.json()
        assert payload.get("live_validated") is not True or payload.get("mode") != "contract_mock"
        assert payload.get("mode") != "contract_mock" or payload.get("status") == "refused_mock_injection"
        # Expected blocked path
        assert payload.get("status") in (
            "needs_credentials",
            "insufficient_permission",
            "refused_mock_injection",
            "awaiting_upload",
        ) or payload.get("blocker")


@pytest.mark.asyncio
async def test_contract_mock_only_via_service_flag():
    from app.modules.commercial import service as svc
    from app.modules.commercial.models import CommercialSource

    async with db_context() as (sf, client):
        org = await make_org(sf, "P4Mock")
        async with sf() as db:
            src = CommercialSource(
                org_id=org,
                name="GA4",
                connector_type="ga4",
                config={},
                capabilities={},
                status="ACTIVE",
            )
            db.add(src)
            await db.commit()
            await db.refresh(src)
            result = await svc.sync_connector(
                db, org_id=org, source=src, use_mock=False, allow_contract_mock=True
            )
            await db.commit()
            assert result["mode"] == "contract_mock"
            assert result["live_validated"] is False
            assert result["metrics_upserted"] >= 1
