"""MCP tool registry + dispatch (SW-057)."""
from __future__ import annotations

from typing import Any, Dict, List

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.mcp.context import McpAuthContext
from app.modules.mcp.envelope import envelope
from app.modules.mcp.tool_handlers import HANDLERS, _sanitize_args

TOOL_META: Dict[str, Dict[str, Any]] = {
    "get_workspace_overview": {
        "description": "Workspace quotas, plan, and role for the token-bound org.",
        "readOnlyHint": True,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": False,
        "inputSchema": {"type": "object", "properties": {}},
    },
    "list_catalog_products": {
        "description": "List merchant catalog products with optional search.",
        "readOnlyHint": True,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": False,
        "inputSchema": {
            "type": "object",
            "properties": {
                "q": {"type": "string"},
                "limit": {"type": "integer"},
                "offset": {"type": "integer"},
                "store_id": {"type": "string"},
            },
        },
    },
    "get_product_intelligence": {
        "description": "Cross-module intelligence panel for one product.",
        "readOnlyHint": True,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": False,
        "inputSchema": {
            "type": "object",
            "properties": {"product_id": {"type": "string"}},
            "required": ["product_id"],
        },
    },
    "discover_website_catalog": {
        "description": "Queue website catalog discovery (async durable job).",
        "readOnlyHint": False,
        "destructiveHint": False,
        "idempotentHint": False,
        "openWorldHint": True,
        "inputSchema": {
            "type": "object",
            "properties": {"url": {"type": "string"}},
            "required": ["url"],
        },
    },
    "run_catalog_audit": {
        "description": "Queue a catalog quality audit job (no publish).",
        "readOnlyHint": False,
        "destructiveHint": False,
        "idempotentHint": False,
        "openWorldHint": False,
        "inputSchema": {
            "type": "object",
            "properties": {
                "product_ids": {"type": "array", "items": {"type": "string"}},
                "store_id": {"type": "string"},
            },
        },
    },
    "get_catalog_audit_results": {
        "description": "Fetch latest or specific audit run summary.",
        "readOnlyHint": True,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": False,
        "inputSchema": {"type": "object", "properties": {"audit_run_id": {"type": "string"}}},
    },
    "get_seo_recommendations": {
        "description": "Deterministic SEO recommendations for a product snapshot.",
        "readOnlyHint": True,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": False,
        "inputSchema": {
            "type": "object",
            "properties": {"product_id": {"type": "string"}},
            "required": ["product_id"],
        },
    },
    "get_competitor_benchmark": {
        "description": "Competitor match/benchmark rows for a merchant product.",
        "readOnlyHint": True,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": False,
        "inputSchema": {
            "type": "object",
            "properties": {
                "product_id": {"type": "string"},
                "match_id": {"type": "string"},
            },
        },
    },
    "get_visual_intelligence": {
        "description": "Visual analysis + sanitized OCR evidence for a product.",
        "readOnlyHint": True,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": False,
        "inputSchema": {"type": "object", "properties": {"product_id": {"type": "string"}}},
    },
    "get_commercial_performance": {
        "description": "Commercial revenue overview (source-scoped; no silent fixtures).",
        "readOnlyHint": True,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": False,
        "inputSchema": {"type": "object", "properties": {"days": {"type": "integer"}}},
    },
    "get_optimization_opportunities": {
        "description": "Ranked optimization opportunities for the org.",
        "readOnlyHint": True,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": False,
        "inputSchema": {
            "type": "object",
            "properties": {"priority": {"type": "string"}, "limit": {"type": "integer"}},
        },
    },
    "generate_optimization_drafts": {
        "description": "Queue AI draft generation; human review required (never auto-publish).",
        "readOnlyHint": False,
        "destructiveHint": False,
        "idempotentHint": False,
        "openWorldHint": False,
        "inputSchema": {
            "type": "object",
            "properties": {
                "product_ids": {"type": "array", "items": {"type": "string"}},
                "product_id": {"type": "string"},
            },
        },
    },
    "get_pending_reviews": {
        "description": "Suggestions awaiting human review.",
        "readOnlyHint": True,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": False,
        "inputSchema": {"type": "object", "properties": {"limit": {"type": "integer"}}},
    },
    "get_optimization_impact": {
        "description": "Before/after commercial windows around publish events (correlation ≠ causality).",
        "readOnlyHint": True,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": False,
        "inputSchema": {
            "type": "object",
            "properties": {
                "product_id": {"type": "string"},
                "window_days": {"type": "integer"},
            },
        },
    },
    "generate_catalog_report": {
        "description": "Queue catalog export/report job (requires export scope for full export).",
        "readOnlyHint": False,
        "destructiveHint": False,
        "idempotentHint": False,
        "openWorldHint": False,
        "inputSchema": {"type": "object", "properties": {"format": {"type": "string"}}},
    },
    "get_job_status": {
        "description": "Authoritative durable job status for async MCP operations.",
        "readOnlyHint": True,
        "destructiveHint": False,
        "idempotentHint": True,
        "openWorldHint": False,
        "inputSchema": {
            "type": "object",
            "properties": {"job_id": {"type": "string"}},
            "required": ["job_id"],
        },
    },
}

# Forbidden tool names — registry must never expose these
FORBIDDEN_TOOL_NAMES = frozenset(
    {
        "execute_sql",
        "run_shell",
        "read_secrets",
        "publish_to_shopify",
        "rollback_publish",
        "delete_product",
        "http_request",
        "admin_impersonate",
    }
)


def list_tools() -> List[Dict[str, Any]]:
    tools = []
    for name, meta in TOOL_META.items():
        assert name not in FORBIDDEN_TOOL_NAMES
        tools.append(
            {
                "name": name,
                "description": meta["description"],
                "inputSchema": meta["inputSchema"],
                "annotations": {
                    "readOnlyHint": meta["readOnlyHint"],
                    "destructiveHint": meta["destructiveHint"],
                    "idempotentHint": meta["idempotentHint"],
                    "openWorldHint": meta["openWorldHint"],
                },
            }
        )
    return tools


async def call_tool(
    name: str,
    arguments: Dict[str, Any] | None,
    auth: McpAuthContext,
    db: AsyncSession,
) -> Dict[str, Any]:
    if name in FORBIDDEN_TOOL_NAMES:
        return envelope(auth=auth, status="forbidden", error="forbidden_tool")
    handler = HANDLERS.get(name)
    if not handler:
        return envelope(auth=auth, status="error", error="unknown_tool")
    args = _sanitize_args(arguments or {})
    try:
        return await handler(db, auth, args)
    except Exception as exc:
        return envelope(
            auth=auth,
            status="error",
            error="handler_exception",
            warnings=[str(exc)[:300]],
        )
