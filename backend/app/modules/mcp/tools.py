"""MCP tool registry scaffolding (SW-055). Full 16-tool handlers land in Batch C."""
from __future__ import annotations

from typing import Any, Dict, List

from app.modules.mcp.context import McpAuthContext

# Public names reserved for Batch C — discovery lists them with honest not_implemented status.
TOOL_NAMES = [
    "get_workspace_overview",
    "list_catalog_products",
    "get_product_intelligence",
    "discover_website_catalog",
    "run_catalog_audit",
    "get_catalog_audit_results",
    "get_seo_recommendations",
    "get_competitor_benchmark",
    "get_visual_intelligence",
    "get_commercial_performance",
    "get_optimization_opportunities",
    "generate_optimization_drafts",
    "get_pending_reviews",
    "get_optimization_impact",
    "generate_catalog_report",
    "get_job_status",
]


def list_tools() -> List[Dict[str, Any]]:
    tools = []
    for name in TOOL_NAMES:
        tools.append(
            {
                "name": name,
                "description": (
                    f"ShelfWise tool '{name}'. Handler wiring completes in Batch C; "
                    "calls currently return status=not_implemented."
                ),
                "inputSchema": {
                    "type": "object",
                    "properties": {},
                    "additionalProperties": True,
                },
                "annotations": {
                    "readOnlyHint": True,
                    "destructiveHint": False,
                    "idempotentHint": True,
                    "openWorldHint": False,
                },
            }
        )
    return tools


async def call_tool(
    name: str,
    arguments: Dict[str, Any] | None,
    auth: McpAuthContext,
) -> Dict[str, Any]:
    """Execute tool. Tenant is always auth.org_id — tool-arg org_id is ignored."""
    arguments = arguments or {}
    if "org_id" in arguments:
        # Soft tenancy forbidden: never switch org via tool args
        arguments = {k: v for k, v in arguments.items() if k != "org_id"}

    if name not in TOOL_NAMES:
        return {
            "content": [{"type": "text", "text": f"Unknown tool: {name}"}],
            "isError": True,
            "structuredContent": {
                "status": "error",
                "error": "unknown_tool",
                "correlation_id": auth.correlation_id,
            },
        }

    envelope = {
        "status": "not_implemented",
        "tool": name,
        "org_id": str(auth.org_id),
        "provenance": "mcp_batch_b_scaffold",
        "freshness": None,
        "coverage": None,
        "confidence": None,
        "warnings": ["Tool handler lands in Batch C (SW-057)"],
        "job_id": None,
        "correlation_id": auth.correlation_id,
        "arguments_echo": {k: arguments[k] for k in list(arguments)[:20]},
    }
    return {
        "content": [
            {
                "type": "text",
                "text": (
                    f"{name} is registered but not yet implemented "
                    f"(org={auth.org_id}). See Batch C."
                ),
            }
        ],
        "isError": False,
        "structuredContent": envelope,
    }
