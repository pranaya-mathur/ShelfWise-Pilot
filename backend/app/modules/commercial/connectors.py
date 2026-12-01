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
        has_creds = bool(config.get("shop_domain") and (config.get("access_token") or os.getenv("SHOPIFY_TEST_TOKEN")))
        return {
            **base,
            "available": has_creds,
            "live_validated": False,
            "metrics": ["revenue", "orders", "units"],
            "requires": ["shop_domain", "access_token", "read_orders scope"],
            "note": "NOT VALIDATED without live credentials; contract-mocked in tests",
        }
    if connector_type == "ga4":
        has_creds = bool(config.get("property_id") and (config.get("service_account_json") or os.getenv("GA4_CREDENTIALS")))
        return {
            **base,
            "available": has_creds,
            "live_validated": False,
            "metrics": ["sessions", "users", "conversions", "revenue"],
            "requires": ["property_id", "service account"],
            "note": "NOT VALIDATED without GA4 credentials",
        }
    if connector_type == "gsc":
        has_creds = bool(config.get("site_url") and (config.get("oauth_token") or os.getenv("GSC_OAUTH_TOKEN")))
        return {
            **base,
            "available": has_creds,
            "live_validated": False,
            "metrics": ["clicks", "impressions", "ctr", "position"],
            "requires": ["site_url", "oauth"],
            "note": "NOT VALIDATED without GSC credentials",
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
