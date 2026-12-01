"""Monitoring, post-publish/rollback and analytics APIs (SW-027/028/029)."""
from __future__ import annotations

import uuid
from typing import Optional

from fastapi import APIRouter, Depends, Header, Query
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_async_db
from app.modules.identity.dependencies import get_current_org_id
from app.modules.identity.permissions import Permission, require_permission
from app.modules.monitoring import analytics as analytics_svc
from app.modules.monitoring import post_publish as pp
from app.modules.monitoring import service as mon

monitoring_router = APIRouter(prefix="/monitoring", tags=["Monitoring"])
post_publish_router = APIRouter(prefix="/post-publish", tags=["Post-publish & Rollback"])
analytics_router = APIRouter(prefix="/analytics", tags=["Impact Analytics"])


def _actor(auth) -> str:
    return str(auth.user.id) if auth else "soft-tenancy-local"


class ResolveBody(BaseModel):
    note: str = Field(..., min_length=3, max_length=500)


class RollbackBody(BaseModel):
    reason: str = Field(..., min_length=3, max_length=500)
    execute: bool = Field(False, description="When true the rollback changeset is immediately sent through controlled writeback")


# ----------------------------------------------------------------------------- monitoring

@monitoring_router.get("/events")
async def list_events(
    status: Optional[str] = None,
    severity: Optional[str] = None,
    event_type: Optional[str] = None,
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    _auth=Depends(require_permission(Permission.CATALOG_READ)),
):
    return await mon.list_events(db, org_id=org_id, status_filter=status, severity=severity, event_type=event_type, limit=limit, offset=offset)


@monitoring_router.get("/summary")
async def monitoring_summary(
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    _auth=Depends(require_permission(Permission.CATALOG_READ)),
):
    return await mon.summary(db, org_id=org_id)


@monitoring_router.post("/scan")
async def run_scan(
    lookback_days: int = Query(7, ge=1, le=90),
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    _auth=Depends(require_permission(Permission.CATALOG_WRITE)),
):
    return await mon.scan(db, org_id=org_id, lookback_days=lookback_days)


@monitoring_router.post("/events/{event_id}/acknowledge")
async def acknowledge_event(
    event_id: uuid.UUID,
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    auth=Depends(require_permission(Permission.CATALOG_WRITE)),
):
    return await mon.acknowledge(db, org_id=org_id, event_id=event_id, actor=_actor(auth))


@monitoring_router.post("/events/{event_id}/resolve")
async def resolve_event(
    event_id: uuid.UUID,
    body: ResolveBody,
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    auth=Depends(require_permission(Permission.CATALOG_WRITE)),
):
    return await mon.resolve(db, org_id=org_id, event_id=event_id, actor=_actor(auth), note=body.note)


@monitoring_router.get("/notifications")
async def list_notifications(
    unread_only: bool = False,
    limit: int = Query(50, ge=1, le=200),
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    _auth=Depends(require_permission(Permission.CATALOG_READ)),
):
    return await mon.list_notifications(db, org_id=org_id, unread_only=unread_only, limit=limit)


@monitoring_router.post("/notifications/{notification_id}/read")
async def read_notification(
    notification_id: uuid.UUID,
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    _auth=Depends(require_permission(Permission.CATALOG_READ)),
):
    return await mon.mark_notification_read(db, org_id=org_id, notification_id=notification_id)


# ----------------------------------------------------------------------------- post-publish / rollback

@post_publish_router.get("")
async def list_post_publish_checks(
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    _auth=Depends(require_permission(Permission.CATALOG_READ)),
):
    return await pp.list_checks(db, org_id=org_id, limit=limit, offset=offset)


@post_publish_router.get("/{job_id}")
async def get_post_publish_check(
    job_id: uuid.UUID,
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    _auth=Depends(require_permission(Permission.CATALOG_READ)),
):
    return await pp.get_check_for_job(db, org_id=org_id, job_id=job_id)


@post_publish_router.post("/{job_id}/rollback", status_code=201)
async def rollback_publish(
    job_id: uuid.UUID,
    body: RollbackBody,
    idempotency_key: Optional[str] = Header(None, alias="Idempotency-Key"),
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    auth=Depends(require_permission(Permission.PUBLISH_SHOPIFY)),
):
    return await pp.create_rollback(
        db, org_id=org_id, job_id=job_id, actor=_actor(auth), reason=body.reason, execute=body.execute, idempotency_key=idempotency_key
    )


# ----------------------------------------------------------------------------- analytics

@analytics_router.get("/impact")
async def impact_analytics(
    days: int = Query(30, ge=1, le=365),
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    _auth=Depends(require_permission(Permission.CATALOG_READ)),
):
    return await analytics_svc.impact(db, org_id=org_id, days=days)


@analytics_router.get("/overview")
async def overview_metrics(
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    _auth=Depends(require_permission(Permission.CATALOG_READ)),
):
    return await analytics_svc.overview(db, org_id=org_id)
