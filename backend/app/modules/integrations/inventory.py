"""Sanitized integration inventory — never exposes secrets (SW-051)."""
from __future__ import annotations

import os
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from app.core.config import settings


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _status(
    *,
    configured: bool,
    connection_verified: Optional[bool] = None,
    live_verified: bool = False,
    blocker: Optional[str] = None,
) -> Dict[str, Any]:
    if not configured:
        config_status = "NOT_CONFIGURED"
    elif live_verified:
        config_status = "LIVE_VERIFIED"
    elif connection_verified:
        config_status = "CONNECTION_VERIFIED"
    else:
        config_status = "CONFIGURED"
    return {
        "configuration_status": config_status,
        "live_verified": live_verified,
        "connection_verified": connection_verified,
        "blocker": blocker,
        "verified_at": _now_iso() if connection_verified or live_verified else None,
    }


def build_inventory(
    *,
    shopify_store_connected: bool = False,
    shopify_scopes: Optional[str] = None,
    shopify_connectivity: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, Any]]:
    """Return sanitized inventory rows for all Phase 4-relevant integrations."""
    scopes = shopify_scopes or settings.SHOPIFY_SCOPES or ""
    has_orders_scope = "read_orders" in {s.strip() for s in scopes.split(",") if s.strip()}
    shopify_oauth = bool(settings.SHOPIFY_CLIENT_ID and settings.SHOPIFY_CLIENT_SECRET)
    shopify_conn = shopify_connectivity or {}

    shopify_blocker = None
    if not shopify_oauth and not shopify_store_connected:
        shopify_blocker = "Shopify OAuth client or store connection missing"
    elif shopify_store_connected and not has_orders_scope:
        shopify_blocker = "Connected store lacks read_orders scope; reconnect required for Orders LIVE"

    ai_configured = bool(settings.AI_API_KEY) and settings.AI_PROVIDER != "mock"

    rows = [
        {
            "name": "shopify_catalog",
            "auth": "oauth_admin_api",
            "environment": settings.ENVIRONMENT,
            "permissions": scopes,
            "write_capability": "title_description_only",
            "read_only_connectivity": shopify_conn.get("ok"),
            **_status(
                configured=shopify_oauth or shopify_store_connected,
                connection_verified=shopify_conn.get("ok"),
                live_verified=bool(shopify_conn.get("live_verified")),
                blocker=shopify_blocker if not shopify_conn.get("ok") else (
                    None if has_orders_scope else "Orders scope not granted (catalog may still work)"
                ),
            ),
        },
        {
            "name": "shopify_orders",
            "auth": "oauth_admin_api_read_orders",
            "environment": settings.ENVIRONMENT,
            "permissions": "read_orders (+ historical if granted)",
            "write_capability": "none",
            "read_only_connectivity": None,
            **_status(
                configured=shopify_store_connected and has_orders_scope,
                connection_verified=False,
                live_verified=False,
                blocker=(
                    None
                    if (shopify_store_connected and has_orders_scope)
                    else "INSUFFICIENT_PERMISSION: read_orders not on current SHOPIFY_SCOPES / store grant"
                ),
            ),
        },
        {
            "name": "openai_ai_provider",
            "auth": "api_key",
            "environment": settings.ENVIRONMENT,
            "permissions": "generation",
            "write_capability": "none_external",
            "provider": settings.AI_PROVIDER,
            "model": settings.AI_MODEL_ID,
            "read_only_connectivity": None,
            **_status(
                configured=ai_configured,
                connection_verified=False,
                live_verified=False,
                blocker=None if ai_configured else "AI_API_KEY / non-mock AI_PROVIDER required for LIVE generation",
            ),
        },
        {
            "name": "ga4",
            "auth": "service_account_or_oauth",
            "environment": settings.ENVIRONMENT,
            "permissions": "analytics_readonly",
            "write_capability": "none",
            "read_only_connectivity": None,
            **_status(
                configured=bool(os.getenv("GA4_CREDENTIALS") and os.getenv("GA4_PROPERTY_ID")),
                live_verified=False,
                blocker="NOT_CONFIGURED: GA4_PROPERTY_ID + GA4_CREDENTIALS"
                if not (os.getenv("GA4_CREDENTIALS") and os.getenv("GA4_PROPERTY_ID"))
                else None,
            ),
        },
        {
            "name": "gsc",
            "auth": "oauth_or_service_account",
            "environment": settings.ENVIRONMENT,
            "permissions": "webmasters_readonly",
            "write_capability": "none",
            "read_only_connectivity": None,
            **_status(
                configured=bool(os.getenv("GSC_OAUTH_TOKEN") and os.getenv("GSC_SITE_URL")),
                live_verified=False,
                blocker="NOT_CONFIGURED: GSC_SITE_URL + GSC_OAUTH_TOKEN"
                if not (os.getenv("GSC_OAUTH_TOKEN") and os.getenv("GSC_SITE_URL"))
                else None,
            ),
        },
        {
            "name": "postgresql",
            "auth": "connection_string",
            "environment": settings.ENVIRONMENT,
            "permissions": "db_rw",
            "write_capability": "schema_and_data",
            "read_only_connectivity": True,
            **_status(configured=bool(settings.POSTGRES_SERVER), connection_verified=None, live_verified=False),
        },
        {
            "name": "s3_compatible",
            "auth": "aws_keys",
            "environment": settings.ENVIRONMENT,
            "permissions": "object_rw",
            "write_capability": "object_store",
            "endpoint_configured": bool(settings.AWS_ENDPOINT_URL),
            **_status(configured=bool(settings.S3_BUCKET_NAME and settings.AWS_ACCESS_KEY_ID)),
        },
        {
            "name": "sqs_compatible",
            "auth": "aws_keys",
            "environment": settings.ENVIRONMENT,
            "permissions": "queue_rw",
            "write_capability": "enqueue",
            **_status(configured=bool(settings.SQS_IMPORT_QUEUE_URL)),
        },
    ]
    return rows
