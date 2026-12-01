"""Commercial connectors — CSV first-class; Shopify/GA4/GSC capability detection (SW-043/044)."""
from __future__ import annotations

import os
from typing import Any, Dict, List


def detect_capabilities(connector_type: str, config: Dict[str, Any] | None = None) -> Dict[str, Any]:
    config = config or {}
    base = {
        "connector_type": connector_type,
        "live_validated": False,
        "supports_csv_fallback": True,
    }
    if connector_type in ("csv", "xlsx"):
        return {
            **base,
            "available": True,
            "live_validated": True,
            "metrics": ["revenue", "orders", "units", "sessions", "conversion_rate"],
            "note": "CSV/XLSX always available",
        }
    if connector_type == "shopify_orders":
        has_token = bool(
            config.get("access_token")
            or config.get("access_token_enc")
            or os.getenv("SHOPIFY_TEST_TOKEN")
        )
        has_creds = bool(config.get("shop_domain") and has_token)
        return {
            **base,
            "available": has_creds,
            "live_validated": False,
            "metrics": ["revenue", "orders", "units"],
            "requires": ["shop_domain", "access_token", "read_orders scope"],
            "implementation": "live_graphql_adapter",
            "note": "Real Orders adapter implemented; LIVE requires read_orders. Mocks only via allow_contract_mock.",
        }
    if connector_type == "ga4":
        has_creds = bool(
            (config.get("property_id") or os.getenv("GA4_PROPERTY_ID"))
            and (
                config.get("service_account_json")
                or config.get("service_account_json_enc")
                or os.getenv("GA4_CREDENTIALS")
            )
        )
        return {
            **base,
            "available": has_creds,
            "live_validated": False,
            "metrics": ["sessions", "users", "conversions", "revenue", "units"],
            "requires": ["property_id", "service account"],
            "implementation": "live_data_api_adapter",
            "note": "Real GA4 adapter implemented; LIVE requires GA4_PROPERTY_ID + GA4_CREDENTIALS",
        }
    if connector_type == "gsc":
        has_creds = bool(
            (config.get("site_url") or os.getenv("GSC_SITE_URL"))
            and (
                config.get("oauth_token")
                or config.get("oauth_token_enc")
                or os.getenv("GSC_OAUTH_TOKEN")
            )
        )
        return {
            **base,
            "available": has_creds,
            "live_validated": False,
            "metrics": ["clicks", "impressions", "ctr", "position"],
            "requires": ["site_url", "oauth"],
            "implementation": "live_search_analytics_adapter",
            "note": "Real GSC adapter implemented; LIVE requires GSC_SITE_URL + GSC_OAUTH_TOKEN",
        }
    return {**base, "available": False, "note": f"Unknown connector {connector_type}"}


def mock_shopify_orders_rows() -> List[Dict[str, Any]]:
    """Contract mock for Shopify Orders GraphQL — no live call."""
    return [
        {
            "external_product_key": "gid://shopify/Product/1",
            "metric_date": "2026-11-01",
            "revenue": 120.0,
            "orders": 3,
            "units": 4,
            "currency": "USD",
        },
        {
            "external_product_key": "gid://shopify/Product/1",
            "metric_date": "2026-11-02",
            "revenue": 0.0,
            "orders": 0,
            "units": 0,
            "currency": "USD",
        },
    ]


def mock_ga4_rows() -> List[Dict[str, Any]]:
    return [
        {
            "external_product_key": "sku-1",
            "metric_date": "2026-11-01",
            "sessions": 100,
            "users": 80,
            "conversions": 5,
            "revenue": 200.0,
        }
    ]


def mock_gsc_rows() -> List[Dict[str, Any]]:
    return [
        {
            "external_product_key": "sku-1",
            "metric_date": "2026-11-01",
            "clicks": 40,
            "impressions": 1000,
            "ctr": 0.04,
            "position": 12.5,
        }
    ]
