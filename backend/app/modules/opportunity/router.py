"""Opportunity control tower APIs (SW-048–050)."""
from __future__ import annotations

import uuid
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_async_db
from app.modules.identity.dependencies import get_current_org_id
from app.modules.identity.permissions import Permission, require_permission
from app.modules.jobs import service as jobs_svc
from app.modules.opportunity import service
from app.modules.opportunity.models import DEFAULT_WEIGHTS

router = APIRouter(prefix="/opportunities", tags=["opportunities"])


def _actor(auth) -> str:
    return str(auth.user.id) if auth else "soft-tenancy-local"


@router.get("/config")
async def get_scoring_config(
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    _auth=Depends(require_permission(Permission.CATALOG_READ)),
):
    cfg = await service.get_or_create_config(db, org_id)
    await db.commit()
    return {
        "id": str(cfg.id),
        "name": cfg.name,
        "weights": cfg.weights or DEFAULT_WEIGHTS,
        "defaults": DEFAULT_WEIGHTS,
        "version": cfg.version,
    }


@router.post("/recompute")
async def recompute_opportunities(
    product_id: Optional[uuid.UUID] = None,
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    auth=Depends(require_permission(Permission.CATALOG_WRITE)),
):
    job = await jobs_svc.create_job(
        db,
        org_id=org_id,
        job_type="OPPORTUNITY_RECOMPUTE",
        payload={"product_id": str(product_id) if product_id else None},
        created_by=_actor(auth),
    )
    if product_id:
        try:
            opp = await service.recompute_product(db, org_id=org_id, product_id=product_id)
            await db.commit()
            return {
                "job_id": str(job.id),
                "opportunity": {
                    "id": str(opp.id),
                    "score": opp.score,
                    "priority": opp.priority,
                    "confidence": opp.confidence,
                    "policy_bypass": opp.policy_bypass,
                    "explanation": opp.explanation,
                },
            }
        except LookupError:
            raise HTTPException(status_code=404, detail="product_not_found")
    summary = await service.recompute_org(db, org_id=org_id)
    await db.commit()
    return {"job_id": str(job.id), **summary}


@router.get("")
async def list_opportunities(
    priority: Optional[str] = None,
    limit: int = Query(100, ge=1, le=500),
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    _auth=Depends(require_permission(Permission.CATALOG_READ)),
):
    rows = await service.list_opportunities(db, org_id=org_id, priority=priority, limit=limit)
    return [
        {
            "id": str(o.id),
            "product_id": str(o.product_id),
            "score": o.score,
            "priority": o.priority,
            "confidence": o.confidence,
            "explanation": o.explanation,
            "components": o.components,
            "policy_bypass": o.policy_bypass,
            "computed_at": o.computed_at,
        }
        for o in rows
    ]


@router.get("/products/{product_id}/intelligence")
async def product_intelligence(
    product_id: uuid.UUID,
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    _auth=Depends(require_permission(Permission.CATALOG_READ)),
):
    try:
        return await service.product_intelligence(db, org_id=org_id, product_id=product_id)
    except LookupError:
        raise HTTPException(status_code=404, detail="product_not_found")
