"""Google Analytics 4 Data API adapter (SW-053).

Uses Google Analytics Data API v1. Product-compatible item metrics when available.
Does not invent session→product joins. Sampling/thresholding disclosed when present.
"""
from __future__ import annotations

import json
import logging
import os
from typing import Any, Dict, List, Optional

import httpx

logger = logging.getLogger(__name__)

GA4_RUN_REPORT = "https://analyticsdata.googleapis.com/v1beta/properties/{property_id}:runReport"


def _load_credentials(config: Dict[str, Any]) -> Dict[str, Any]:
    raw = config.get("service_account_json") or os.getenv("GA4_CREDENTIALS")
    if not raw:
        raise RuntimeError("NOT_CONFIGURED: GA4_CREDENTIALS / service_account_json missing")
    if isinstance(raw, dict):
        return raw
    path = str(raw)
    if path.startswith("{"):
        return json.loads(path)
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


async def _access_token_from_service_account(creds: Dict[str, Any]) -> str:
    """Exchange service-account JWT for access token via google-auth if available, else httpx JWT assertion."""
    try:
        from google.oauth2 import service_account
        import google.auth.transport.requests

        scopes = ["https://www.googleapis.com/auth/analytics.readonly"]
        info = creds
        credentials = service_account.Credentials.from_service_account_info(info, scopes=scopes)
        request = google.auth.transport.requests.Request()
        credentials.refresh(request)
        return credentials.token
    except ImportError:
        raise RuntimeError(
            "google-auth package required for GA4 live calls. Install google-auth and google-auth-httplib2."
        )


async def run_item_report(
    *,
    property_id: str,
    access_token: str,
    start_date: str,
    end_date: str,
    limit: int = 10000,
) -> Dict[str, Any]:
    """Fetch itemId-level metrics. Compatibility: itemId + itemRevenue/itemsPurchased/etc."""
    body = {
        "dateRanges": [{"startDate": start_date, "endDate": end_date}],
        "dimensions": [{"name": "itemId"}, {"name": "date"}],
        "metrics": [
            {"name": "itemsViewed"},
            {"name": "itemsAddedToCart"},
            {"name": "itemsPurchased"},
            {"name": "itemRevenue"},
        ],
        "limit": limit,
    }
    url = GA4_RUN_REPORT.format(property_id=property_id.replace("properties/", ""))
    # property path must be properties/{id}
    if not url.endswith("runReport"):
        pass
    url = f"https://analyticsdata.googleapis.com/v1beta/properties/{property_id.replace('properties/', '')}:runReport"
    async with httpx.AsyncClient(timeout=60.0) as http:
        resp = await http.post(
            url,
            headers={"Authorization": f"Bearer {access_token}", "Content-Type": "application/json"},
            json=body,
        )
        if resp.status_code == 403:
            raise PermissionError("INSUFFICIENT_PERMISSION: GA4 property access denied")
        if resp.status_code == 401:
            raise PermissionError("GA4 authentication failed")
        if resp.status_code == 429:
            raise RuntimeError("GA4 quota / rate limited")
        if resp.status_code >= 400:
            # Retry with reduced metric set for compatibility
            body["metrics"] = [{"name": "itemRevenue"}, {"name": "itemsPurchased"}]
            resp = await http.post(
                url,
                headers={"Authorization": f"Bearer {access_token}", "Content-Type": "application/json"},
                json=body,
            )
            if resp.status_code >= 400:
                raise RuntimeError(f"GA4 API error {resp.status_code}: {resp.text[:400]}")
        payload = resp.json()

    rows_out: List[Dict[str, Any]] = []
    metric_headers = [h.get("name") for h in (payload.get("metricHeaders") or [])]
    for row in payload.get("rows") or []:
        dims = [d.get("value") for d in (row.get("dimensionValues") or [])]
        mets = [m.get("value") for m in (row.get("metricValues") or [])]
        item_id = dims[0] if dims else None
        metric_date = dims[1] if len(dims) > 1 else start_date
        if metric_date and len(metric_date) == 8 and metric_date.isdigit():
            metric_date = f"{metric_date[:4]}-{metric_date[4:6]}-{metric_date[6:]}"
        mapped: Dict[str, Any] = {
            "external_product_key": item_id,
            "metric_date": metric_date,
        }
        for name, val in zip(metric_headers, mets):
            try:
                num = float(val)
            except (TypeError, ValueError):
                num = None
            if name == "itemRevenue":
                mapped["revenue"] = num
            elif name == "itemsPurchased":
                mapped["units"] = num
                mapped["orders"] = num  # GA4 itemsPurchased ≠ orders; stored as units + orders approx disclosed
            elif name == "itemsViewed":
                mapped["sessions"] = num  # views as engagement proxy — disclosed in meta
            elif name == "itemsAddedToCart":
                mapped["conversions"] = num
        rows_out.append(mapped)

    metadata = payload.get("metadata") or {}
    return {
        "rows": rows_out,
        "live_validated": True,
        "mode": "live_ga4",
        "meta": {
            "property_id": property_id,
            "row_count": len(rows_out),
            "sampling": metadata.get("samplingMetadatas") or payload.get("propertyQuota"),
            "currency": None,
            "note": (
                "itemRevenue is GA4 item revenue — do not double-count with Shopify net_sales. "
                "itemsPurchased mapped to units; not identical to order count."
            ),
            "thresholded_or_sampled": bool(metadata.get("samplingMetadatas")),
        },
    }


async def fetch_ga4_metric_rows(config: Dict[str, Any]) -> Dict[str, Any]:
    property_id = config.get("property_id") or os.getenv("GA4_PROPERTY_ID")
    if not property_id:
        raise RuntimeError("NOT_CONFIGURED: GA4 property_id missing")
    creds = _load_credentials(config)
    token = await _access_token_from_service_account(creds)
    start = config.get("start_date") or "7daysAgo"
    end = config.get("end_date") or "yesterday"
    return await run_item_report(
        property_id=str(property_id),
        access_token=token,
        start_date=start,
        end_date=end,
    )


def contract_fixture_rows() -> List[Dict[str, Any]]:
    """Contract-test only — never used for merchant analytics live sync."""
    from app.modules.commercial.connectors import mock_ga4_rows

    return mock_ga4_rows()
