"""Durable job APIs (SW-030)."""
from __future__ import annotations

import uuid
from typing import List, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_async_db
from app.modules.identity.dependencies import get_current_org_id
from app.modules.identity.permissions import Permission, require_permission
from app.modules.jobs.schemas import (
    DurableJobCreate,
    DurableJobProgressResponse,
    DurableJobResponse,
)
from app.modules.jobs import service as job_service

router = APIRouter(prefix="/jobs", tags=["Durable Jobs (SW-030)"])


def _serialize(job, include_items: bool = False) -> DurableJobResponse:
    data = DurableJobResponse(
        id=job.id,
        org_id=job.org_id,
        store_id=job.store_id,
        job_type=job.job_type,
        status=job.status,
        payload=job.payload or {},
        result_summary=job.result_summary or {},
        progress_current=job.progress_current,
        progress_total=job.progress_total,
        attempt_count=job.attempt_count,
        max_attempts=job.max_attempts,
        error_code=job.error_code,
        error_message=job.error_message,
        checkpoint=job.checkpoint or {},
        cancel_requested=bool(job.cancel_requested),
        created_by=job.created_by,
        started_at=job.started_at,
        completed_at=job.completed_at,
        heartbeat_at=job.heartbeat_at,
        created_at=job.created_at,
        items=None,
    )
    if include_items:
        from app.modules.jobs.schemas import DurableJobItemResponse
        from sqlalchemy import inspect as sa_inspect

        state = sa_inspect(job)
        if "items" not in state.unloaded:
            data.items = [DurableJobItemResponse.model_validate(i) for i in (job.items or [])]
    return data


@router.post("", response_model=DurableJobResponse, status_code=status.HTTP_202_ACCEPTED)
async def submit_job(
    body: DurableJobCreate,
    idempotency_key: Optional[str] = Header(None, alias="Idempotency-Key"),
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    auth=Depends(require_permission(Permission.CATALOG_WRITE)),
):
    job = await job_service.create_job(
        db,
        org_id=org_id,
        job_type=body.job_type,
        payload=body.payload,
        store_id=body.store_id,
        progress_total=body.progress_total,
        max_attempts=body.max_attempts,
        created_by=str(auth.user.id) if auth else "soft-tenancy-local",
        idempotency_key=idempotency_key,
        enqueue=True,
    )
    return _serialize(job)


@router.get("", response_model=List[DurableJobResponse])
async def list_jobs(
    job_type: Optional[str] = Query(None),
    status_filter: Optional[str] = Query(None, alias="status"),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    _auth=Depends(require_permission(Permission.CATALOG_READ)),
):
    jobs = await job_service.list_jobs(
        db,
        org_id=org_id,
        job_type=job_type,
        status_filter=status_filter,
        limit=limit,
        offset=offset,
    )
    return [_serialize(j) for j in jobs]


@router.get("/{job_id}", response_model=DurableJobResponse)
async def get_job(
    job_id: uuid.UUID,
    include_items: bool = Query(False),
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    _auth=Depends(require_permission(Permission.CATALOG_READ)),
):
    job = await job_service.get_job(
        db, org_id=org_id, job_id=job_id, include_items=include_items
    )
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    return _serialize(job, include_items=include_items)


@router.get("/{job_id}/progress", response_model=DurableJobProgressResponse)
async def get_progress(
    job_id: uuid.UUID,
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    _auth=Depends(require_permission(Permission.CATALOG_READ)),
):
    job = await job_service.get_job(db, org_id=org_id, job_id=job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    total = job.progress_total or 0
    pct = (100.0 * job.progress_current / total) if total else 0.0
    return DurableJobProgressResponse(
        id=job.id,
        status=job.status,
        progress_current=job.progress_current,
        progress_total=total,
        percent=round(pct, 2),
        error_code=job.error_code,
        error_message=job.error_message,
        cancel_requested=job.cancel_requested,
        heartbeat_at=job.heartbeat_at,
    )


@router.post("/{job_id}/cancel", response_model=DurableJobResponse)
async def cancel_job(
    job_id: uuid.UUID,
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    _auth=Depends(require_permission(Permission.CATALOG_WRITE)),
):
    job = await job_service.request_cancel(db, org_id=org_id, job_id=job_id)
    return _serialize(job)


@router.post("/{job_id}/retry", response_model=DurableJobResponse, status_code=status.HTTP_202_ACCEPTED)
async def retry_job(
    job_id: uuid.UUID,
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    auth=Depends(require_permission(Permission.CATALOG_WRITE)),
):
    job = await job_service.retry_job(
        db,
        org_id=org_id,
        job_id=job_id,
        created_by=str(auth.user.id) if auth else "soft-tenancy-local",
    )
    return _serialize(job)


@router.get("/{job_id}/results", response_model=DurableJobResponse)
async def get_results(
    job_id: uuid.UUID,
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    _auth=Depends(require_permission(Permission.CATALOG_READ)),
):
    job = await job_service.get_job(
        db, org_id=org_id, job_id=job_id, include_items=True
    )
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    return _serialize(job, include_items=True)
