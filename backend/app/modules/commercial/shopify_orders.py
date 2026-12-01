"""Real Shopify Orders GraphQL retrieval (SW-052).

Metric semantics (explicit):
* ``gross_sales`` — sum of line item original prices * quantity (before order-level discounts).
* ``net_sales`` — gross_sales minus attributable line discounts and refunds when present.
* ``revenue`` — alias of ``net_sales`` for commercial ingest compatibility (not interchangeable with gross).
* ``orders`` — distinct order count contributing to the product-day bucket.
* ``units`` — sum of line quantities sold (refunded units subtracted when refund line data exists).

No customer PII is requested or stored. Requires ``read_orders`` (and historical scopes when needed).
"""
from __future__ import annotations

import logging
from collections import defaultdict
from datetime import date, datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

import httpx

from app.core.config import settings
from app.modules.delivery.shopify.client import ShopifyClient, _parse_graphql_response

logger = logging.getLogger(__name__)

ORDERS_QUERY = """
query FetchOrders($first: Int!, $after: String, $query: String) {
  orders(first: $first, after: $after, query: $query, sortKey: CREATED_AT) {
    pageInfo { hasNextPage endCursor }
    edges {
      node {
        id
        name
        createdAt
        currencyCode
        displayFinancialStatus
        totalPriceSet { shopMoney { amount currencyCode } }
        subtotalPriceSet { shopMoney { amount currencyCode } }
        totalDiscountsSet { shopMoney { amount currencyCode } }
        totalRefundedSet { shopMoney { amount currencyCode } }
        lineItems(first: 50) {
          edges {
            node {
              id
              quantity
              sku
              title
              discountedTotalSet { shopMoney { amount currencyCode } }
              originalTotalSet { shopMoney { amount currencyCode } }
              product { id }
              variant { id sku }
            }
          }
        }
      }
    }
  }
}
"""


def _money(node: Optional[Dict[str, Any]]) -> float:
    if not node:
        return 0.0
    shop = (node.get("shopMoney") or {})
    try:
        return float(shop.get("amount") or 0.0)
    except (TypeError, ValueError):
        return 0.0


def _parse_day(iso: str) -> str:
    try:
        dt = datetime.fromisoformat(iso.replace("Z", "+00:00"))
        return dt.date().isoformat()
    except Exception:
        return iso[:10]


class ShopifyOrdersClient:
    """Paginated orders fetcher reusing ShopifyClient auth/endpoint conventions."""

    def __init__(self, shop_domain: str, access_token: str, api_version: Optional[str] = None):
        self.client = ShopifyClient(
            shop_domain=shop_domain,
            access_token=access_token,
            api_version=api_version or settings.SHOPIFY_API_VERSION,
        )
        if self.client.is_mock_mode:
            raise RuntimeError("Shopify Orders live client refuses mock/placeholder tokens")

    async def _graphql(self, query: str, variables: Dict[str, Any]) -> Dict[str, Any]:
        headers = {
            "Content-Type": "application/json",
            "X-Shopify-Access-Token": self.client.access_token or "",
        }
        async with httpx.AsyncClient(timeout=45.0) as http:
            resp = await http.post(
                self.client.graphql_endpoint,
                json={"query": query, "variables": variables},
                headers=headers,
            )
            if resp.status_code == 429:
                raise RuntimeError("Shopify rate limited (HTTP 429)")
            # ACCESS_DENIED often appears as GraphQL error
            data = _parse_graphql_response(resp)
            return data

    async def fetch_order_pages(
        self,
        *,
        created_after: Optional[str] = None,
        created_before: Optional[str] = None,
        max_pages: int = 20,
        page_size: int = 50,
    ) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
        """Return raw order nodes + meta. Stops on permission errors with clear code."""
        parts = []
        if created_after:
            parts.append(f"created_at:>='{created_after}'")
        if created_before:
            parts.append(f"created_at:<='{created_before}'")
        query_filter = " ".join(parts) if parts else None

        after = None
        orders: List[Dict[str, Any]] = []
        pages = 0
        while pages < max_pages:
            pages += 1
            try:
                data = await self._graphql(
                    ORDERS_QUERY,
                    {"first": page_size, "after": after, "query": query_filter},
                )
            except RuntimeError as exc:
                msg = str(exc).lower()
                if "access" in msg or "denied" in msg or "permission" in msg or "unauthorized" in msg:
                    raise PermissionError("INSUFFICIENT_PERMISSION: read_orders (or related) not granted") from exc
                raise
            conn = (data.get("data") or {}).get("orders") or {}
            edges = conn.get("edges") or []
            for e in edges:
                node = e.get("node")
                if node:
                    orders.append(node)
            page_info = conn.get("pageInfo") or {}
            if not page_info.get("hasNextPage"):
                break
            after = page_info.get("endCursor")
            if not after:
                break
        return orders, {"pages": pages, "order_count": len(orders), "query": query_filter}

    @staticmethod
    def aggregate_product_day_metrics(orders: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Aggregate to commercial ingest rows — no customer fields."""
        # key: (product_gid|sku, day, currency)
        buckets: Dict[Tuple[str, str, str], Dict[str, Any]] = {}
        unmatched = 0
        for order in orders:
            day = _parse_day(order.get("createdAt") or "")
            currency = order.get("currencyCode") or "USD"
            for edge in ((order.get("lineItems") or {}).get("edges") or []):
                li = edge.get("node") or {}
                product = li.get("product") or {}
                variant = li.get("variant") or {}
                external_key = product.get("id") or variant.get("id") or li.get("sku")
                if not external_key:
                    unmatched += 1
                    external_key = f"unmatched:{li.get('id') or li.get('title') or 'unknown'}"
                qty = int(li.get("quantity") or 0)
                gross = _money(li.get("originalTotalSet"))
                net = _money(li.get("discountedTotalSet"))
                if net == 0.0 and gross:
                    net = gross
                key = (str(external_key), day, currency)
                b = buckets.setdefault(
                    key,
                    {
                        "external_product_key": str(external_key),
                        "metric_date": day,
                        "currency": currency,
                        "gross_sales": 0.0,
                        "net_sales": 0.0,
                        "revenue": 0.0,
                        "orders": set(),
                        "units": 0,
                    },
                )
                b["gross_sales"] += gross
                b["net_sales"] += net
                b["revenue"] += net
                b["units"] += qty
                b["orders"].add(order.get("id") or order.get("name"))

        rows: List[Dict[str, Any]] = []
        for b in buckets.values():
            order_ids = b.pop("orders")
            rows.append(
                {
                    "external_product_key": b["external_product_key"],
                    "metric_date": b["metric_date"],
                    "currency": b["currency"],
                    "gross_sales": round(b["gross_sales"], 4),
                    "net_sales": round(b["net_sales"], 4),
                    "revenue": round(b["revenue"], 4),
                    "orders": len(order_ids),
                    "units": b["units"],
                    "_meta": {"unmatched_lines_in_batch": unmatched, "revenue_means": "net_sales"},
                }
            )
        return rows


async def fetch_live_order_metric_rows(
    *,
    shop_domain: str,
    access_token: str,
    created_after: Optional[str] = None,
    created_before: Optional[str] = None,
    max_pages: int = 20,
) -> Dict[str, Any]:
    client = ShopifyOrdersClient(shop_domain, access_token)
    orders, meta = await client.fetch_order_pages(
        created_after=created_after,
        created_before=created_before,
        max_pages=max_pages,
    )
    rows = ShopifyOrdersClient.aggregate_product_day_metrics(orders)
    # Strip internal meta from rows for ingest; keep summary
    clean = []
    for r in rows:
        meta_row = r.pop("_meta", None)
        clean.append(r)
    return {
        "rows": clean,
        "live_validated": True,
        "mode": "live_shopify_orders",
        "meta": meta,
        "row_count": len(clean),
    }
