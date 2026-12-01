"""Google Search Console Search Analytics adapter (SW-054).

Does not represent impressions as market search volume.
CTR and position aggregates use impression-weighted averages when rolling up.
"""
from __future__ import annotations

import logging
import os
from collections import defaultdict
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

import httpx

logger = logging.getLogger(__name__)

GSC_QUERY = "https://www.googleapis.com/webmasters/v3/sites/{site}/searchAnalytics/query"


async def query_search_analytics(
    *,
    site_url: str,
    access_token: str,
    start_date: str,
    end_date: str,
    dimensions: Optional[List[str]] = None,
    row_limit: int = 5000,
    start_row: int = 0,
) -> Dict[str, Any]:
    dimensions = dimensions or ["page", "date"]
    encoded_site = httpx.URL(site_url).raw_path.decode() if False else site_url
    # GSC expects URL-encoded site URL in path
    from urllib.parse import quote

    url = f"https://www.googleapis.com/webmasters/v3/sites/{quote(site_url, safe='')}/searchAnalytics/query"
    body = {
        "startDate": start_date,
        "endDate": end_date,
        "dimensions": dimensions,
        "rowLimit": row_limit,
        "startRow": start_row,
    }
    async with httpx.AsyncClient(timeout=60.0) as http:
        resp = await http.post(
            url,
            headers={"Authorization": f"Bearer {access_token}", "Content-Type": "application/json"},
            json=body,
        )
        if resp.status_code == 403:
            raise PermissionError("INSUFFICIENT_PERMISSION: GSC site access denied")
        if resp.status_code == 401:
            raise PermissionError("GSC authentication failed")
        if resp.status_code == 429:
            raise RuntimeError("GSC rate limited")
        if resp.status_code >= 400:
            raise RuntimeError(f"GSC API error {resp.status_code}: {resp.text[:400]}")
        return resp.json()


def map_page_to_product_key(page_url: str, path_map: Optional[Dict[str, str]] = None) -> Optional[str]:
    path_map = path_map or {}
    parsed = urlparse(page_url)
    path = parsed.path.rstrip("/")
    if path in path_map:
        return path_map[path]
    # Heuristic: /products/{handle}
    parts = [p for p in path.split("/") if p]
    if "products" in parts:
        idx = parts.index("products")
        if idx + 1 < len(parts):
            return f"handle:{parts[idx + 1]}"
    return None


def rows_from_gsc_response(
    payload: Dict[str, Any],
    *,
    path_map: Optional[Dict[str, str]] = None,
) -> Dict[str, Any]:
    matched: List[Dict[str, Any]] = []
    unmatched_pages: List[Dict[str, Any]] = []
    for row in payload.get("rows") or []:
        keys = row.get("keys") or []
        page = keys[0] if keys else None
        metric_date = keys[1] if len(keys) > 1 else None
        clicks = float(row.get("clicks") or 0)
        impressions = float(row.get("impressions") or 0)
        ctr = float(row.get("ctr") or 0)
        position = float(row.get("position") or 0)
        product_key = map_page_to_product_key(page or "", path_map) if page else None
        entry = {
            "external_product_key": product_key or f"page:{page}",
            "metric_date": metric_date,
            "clicks": clicks,
            "impressions": impressions,
            "ctr": ctr,
            "position": position,
            "page_url": page,
        }
        if product_key:
            matched.append(entry)
        else:
            unmatched_pages.append(entry)
            matched.append(entry)  # still ingestable as unmatched page key

    return {
        "rows": matched,
        "unmatched_pages": unmatched_pages[:100],
        "live_validated": True,
        "mode": "live_gsc",
        "meta": {
            "row_count": len(matched),
            "unmatched_count": len(unmatched_pages),
            "note": (
                "Search Console is incomplete by design; impressions ≠ market keyword volume. "
                "Per-row CTR/position are as reported by GSC for that page/date."
            ),
        },
    }


def weighted_rollup(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Impression-weighted CTR and position — never unweighted averages."""
    clicks = sum(float(r.get("clicks") or 0) for r in rows)
    impressions = sum(float(r.get("impressions") or 0) for r in rows)
    if impressions <= 0:
        return {"clicks": clicks, "impressions": 0, "ctr": None, "position": None}
    ctr = clicks / impressions
    position = sum(float(r.get("position") or 0) * float(r.get("impressions") or 0) for r in rows) / impressions
    return {
        "clicks": clicks,
        "impressions": impressions,
        "ctr": round(ctr, 6),
        "position": round(position, 4),
    }


async def fetch_gsc_metric_rows(config: Dict[str, Any]) -> Dict[str, Any]:
    site_url = config.get("site_url") or os.getenv("GSC_SITE_URL")
    token = config.get("oauth_token") or os.getenv("GSC_OAUTH_TOKEN")
    if not site_url or not token:
        raise RuntimeError("NOT_CONFIGURED: GSC_SITE_URL and GSC_OAUTH_TOKEN required")
    start = config.get("start_date") or "2026-11-01"
    end = config.get("end_date") or "2026-11-30"
    # Paginate
    all_rows: List[Dict[str, Any]] = []
    unmatched: List[Dict[str, Any]] = []
    start_row = 0
    while True:
        payload = await query_search_analytics(
            site_url=site_url,
            access_token=token,
            start_date=start,
            end_date=end,
            start_row=start_row,
            row_limit=5000,
        )
        mapped = rows_from_gsc_response(payload, path_map=config.get("path_map"))
        batch = mapped["rows"]
        all_rows.extend(batch)
        unmatched.extend(mapped["unmatched_pages"])
        if len(payload.get("rows") or []) < 5000:
            break
        start_row += 5000
        if start_row > 50000:
            break
    return {
        "rows": [
            {
                "external_product_key": r["external_product_key"],
                "metric_date": r["metric_date"],
                "clicks": r["clicks"],
                "impressions": r["impressions"],
                "ctr": r["ctr"],
                "position": r["position"],
            }
            for r in all_rows
            if r.get("metric_date")
        ],
        "live_validated": True,
        "mode": "live_gsc",
        "meta": {
            "site_url": site_url,
            "row_count": len(all_rows),
            "unmatched_count": len(unmatched),
            "rollup_sample": weighted_rollup(all_rows) if all_rows else None,
            "note": (
                "Search Console is incomplete by design; impressions ≠ market keyword volume."
            ),
        },
    }
