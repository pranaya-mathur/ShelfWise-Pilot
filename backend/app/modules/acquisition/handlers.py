"""Durable job handlers for WEBSITE_DISCOVERY / SITEMAP_INGESTION / COLLECTION_INGESTION / SHOPIFY_SYNC."""
from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.acquisition import discovery as discovery_svc
from app.modules.acquisition import sync as sync_svc
from app.modules.jobs.handlers import JobOutcome, _uuid, register
from app.modules.jobs.models import DurableJob


async def _handle_sync_or_discovery(db: AsyncSession, job: DurableJob) -> JobOutcome:
    payload = job.payload or {}
    run_id = _uuid(payload.get("sync_run_id"))
    if run_id:
        run = await sync_svc.execute_sync_run(db, org_id=job.org_id, run_id=run_id)
        summary = {
            "sync_run_id": str(run.id),
            "run_status": run.status,
            "items_seen": run.items_seen,
            "items_created": run.items_created,
            "items_updated": run.items_updated,
            "items_unchanged": run.items_unchanged,
            "items_failed": run.items_failed,
            "deletions_applied": run.deletions_applied,
            "pagination_complete": run.pagination_complete,
        }
        if run.status == "COMPLETED":
            return JobOutcome("COMPLETED", summary)
        if run.status == "PARTIAL":
            return JobOutcome("PARTIAL_SUCCESS", summary, run.error_code, run.error_message)
        return JobOutcome("FAILED", summary, run.error_code or "SYNC_FAILED", run.error_message)

    discovery_id = _uuid(payload.get("discovery_id"))
    if discovery_id:
        session = await discovery_svc.run_discovery(db, org_id=job.org_id, discovery_id=discovery_id)
        counts = (session.stats or {}).get("counts", {}) if isinstance(session.stats, dict) else {}
        summary = {
            "discovery_id": str(session.id),
            "discovery_session_id": str(session.id),
            "discovery_status": session.status,
            "candidate_counts": counts,
            "preview_ref": f"/v1/acquisition/discoveries/{session.id}",
            "application_link": f"/v1/acquisition/discoveries/{session.id}",
            "auto_import": False,
            **counts,
        }
        if session.status == "PREVIEW_READY":
            return JobOutcome("COMPLETED", summary)
        return JobOutcome("FAILED", summary, session.error_code or "DISCOVERY_FAILED", session.error_message)

    return JobOutcome("FAILED", {}, "INVALID_PAYLOAD", "Job payload missing sync_run_id/discovery_id")


for _t in ("WEBSITE_DISCOVERY", "SITEMAP_INGESTION", "COLLECTION_INGESTION", "SHOPIFY_SYNC"):
    register(_t)(_handle_sync_or_discovery)
