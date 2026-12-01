"""Registered durable handlers for CATALOG_AUDIT / AI_GENERATION / EXPORT (Phase 4 closure)."""
from __future__ import annotations

import uuid
from typing import Any, Dict, List, Optional

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.audit.rules.ruleset import RULE_SET_VERSION_V2
from app.modules.audit.service import execute_audit_run
from app.modules.catalog.models import Product
from app.modules.delivery.schemas import ExportJobCreate
from app.modules.delivery.service import DeliveryService
from app.modules.generation.schemas import SuggestionGenerateRequest
from app.modules.generation.service import GenerationService
from app.modules.jobs.handlers import JobOutcome, _uuid, register
from app.modules.jobs.models import DurableJob


def _parse_product_ids(payload: Dict[str, Any]) -> List[uuid.UUID]:
    raw = payload.get("product_ids") or []
    out: List[uuid.UUID] = []
    for item in raw:
        uid = _uuid(item)
        if uid:
            out.append(uid)
    return out


@register("CATALOG_AUDIT")
async def handle_catalog_audit(db: AsyncSession, job: DurableJob) -> JobOutcome:
    payload = job.payload or {}
    product_ids = _parse_product_ids(payload)
    # Empty product_ids with an explicit store_id is a bounded store-scope audit.
    # Completely unbounded audits are rejected at MCP submission; worker still
    # accepts legacy payloads with neither filter for API-enqueued jobs.
    try:
        audit_run = await execute_audit_run(
            db=db,
            org_id=job.org_id,
            store_id=job.store_id or _uuid(payload.get("store_id")),
            product_ids=product_ids or None,
            rule_set_version=payload.get("rule_set_version") or RULE_SET_VERSION_V2,
        )
    except HTTPException as exc:
        detail = exc.detail if isinstance(exc.detail, str) else str(exc.detail)
        return JobOutcome("FAILED", {}, "AUDIT_REJECTED", detail[:2000])

    summary_scores = audit_run.summary_scores or {}
    summary = {
        "audit_run_id": str(audit_run.id),
        "rule_set_version": audit_run.rule_set_version,
        "evaluated_products": summary_scores.get("items_evaluated", 0),
        "overall_score": summary_scores.get("overall_score"),
        "coverage": summary_scores.get("coverage"),
        "issues_summary": summary_scores.get("issues_summary"),
        "score_distribution": summary_scores.get("score_distribution"),
        "result_ref": f"/v1/audit/runs/{audit_run.id}",
    }
    return JobOutcome("COMPLETED", summary)


@register("AI_GENERATION")
async def handle_ai_generation(db: AsyncSession, job: DurableJob) -> JobOutcome:
    payload = job.payload or {}
    product_ids = _parse_product_ids(payload)
    if not product_ids:
        return JobOutcome("FAILED", {}, "INVALID_PAYLOAD", "product_ids required")

    owned = list(
        (
            await db.execute(
                select(Product.id).where(
                    Product.org_id == job.org_id,
                    Product.id.in_(product_ids),
                    Product.archived.is_(False),
                )
            )
        ).scalars().all()
    )
    owned_set = set(owned)
    missing = [str(pid) for pid in product_ids if pid not in owned_set]
    if missing:
        return JobOutcome(
            "FAILED",
            {"missing_product_ids": missing},
            "PRODUCTS_NOT_FOUND",
            f"Unauthorized or missing products: {', '.join(missing[:10])}",
        )

    fields = payload.get("fields")
    request = SuggestionGenerateRequest(
        product_ids=product_ids,
        store_id=job.store_id or _uuid(payload.get("store_id")),
        model_id=payload.get("model_id"),
        max_items=min(int(payload.get("max_items") or len(product_ids) or 25), 100),
        force_regenerate=bool(payload.get("force_regenerate") or False),
        fields=fields if isinstance(fields, list) else None,
    )
    try:
        result = await GenerationService.generate_batch_suggestions(
            db=db,
            org_id=job.org_id,
            request=request,
        )
    except HTTPException as exc:
        detail = exc.detail if isinstance(exc.detail, str) else str(exc.detail)
        return JobOutcome("FAILED", {}, "GENERATION_REJECTED", detail[:2000])

    proposals = result.proposals_summary or {}
    suggestion_ids = list(result.suggestion_ids or [])
    summary = {
        "suggestion_ids": suggestion_ids,
        "generated_count": result.generated_suggestions_count,
        "eligible_products_count": result.eligible_products_count,
        "blocked_count": int(proposals.get("blocked") or 0),
        "clarification_required_count": int(proposals.get("clarification_required") or 0),
        "review_eligible_count": int(proposals.get("validated_pending_review") or 0),
        "provider_usage": result.usage,
        "generation_status": result.status,
        "review_links": [f"/v1/suggestions/{sid}" for sid in suggestion_ids],
        "human_approval_required": True,
    }
    status = "COMPLETED" if result.status.startswith("COMPLETED") else "PARTIAL_SUCCESS"
    if result.generated_suggestions_count == 0 and result.status == "COMPLETED_NO_ELIGIBLE_PRODUCTS":
        status = "COMPLETED"
    return JobOutcome(status, summary)


_EXPORT_FORMAT_MAP = {
    "csv": "CSV",
    "pdf": "PDF",
    "bundle": "BUNDLE",
    "report": "PDF",
    "diagnostic": "PDF",
}


@register("EXPORT")
async def handle_export(db: AsyncSession, job: DurableJob) -> JobOutcome:
    payload = job.payload or {}
    raw_format = str(payload.get("format") or payload.get("export_type") or "PDF").strip().lower()
    export_type = _EXPORT_FORMAT_MAP.get(raw_format)
    if not export_type:
        return JobOutcome(
            "FAILED",
            {"supported_formats": sorted(_EXPORT_FORMAT_MAP)},
            "UNSUPPORTED_FORMAT",
            f"Unsupported report format '{raw_format}'. Use csv, pdf, or bundle.",
        )

    audit_run_id = _uuid(payload.get("audit_run_id"))
    request = ExportJobCreate(
        export_type=export_type,  # type: ignore[arg-type]
        audit_run_id=audit_run_id,
        include_traceability_columns=bool(payload.get("include_traceability_columns", True)),
    )
    idem = job.idempotency_key or f"durable-export:{job.id}"
    try:
        export = await DeliveryService.create_export_job(
            db=db,
            org_id=job.org_id,
            request=request,
            idempotency_key=idem,
        )
    except HTTPException as exc:
        detail = exc.detail if isinstance(exc.detail, str) else str(exc.detail)
        return JobOutcome("FAILED", {}, "EXPORT_REJECTED", detail[:2000])

    download_path = export.download_url or f"/v1/exports/{export.id}/download"
    summary = {
        "export_id": str(export.id),
        "export_type": export.export_type,
        "export_status": export.status,
        "record_count": export.record_count,
        "file_size_bytes": export.file_size_bytes,
        "checksum": export.checksum,
        "download_path": download_path,
        "application_link": download_path,
        "public_unrestricted": False,
    }
    if export.status != "COMPLETED":
        return JobOutcome("FAILED", summary, "EXPORT_INCOMPLETE", f"Export ended as {export.status}")
    return JobOutcome("COMPLETED", summary)
