"""Visual intelligence HTTP API (SW-037–042)."""
from __future__ import annotations

import uuid
from typing import List, Optional

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_async_db
from app.modules.identity.dependencies import get_current_org_id
from app.modules.identity.permissions import Permission, require_permission
from app.modules.jobs import service as jobs_svc
from app.modules.visual import service as visual_svc
from app.modules.visual.models import DuplicateImageGroup, ImageAsset, VisualAnalysis

router = APIRouter(prefix="/visual", tags=["visual"])


def _actor(auth) -> str:
    return str(auth.user.id) if auth else "soft-tenancy-local"


class RegisterUrlIn(BaseModel):
    url: str = Field(..., min_length=8, max_length=2048)
    product_id: Optional[uuid.UUID] = None


class AnalyzeIn(BaseModel):
    fixture_ocr_text: Optional[str] = None
    image_base64: Optional[str] = None


@router.post("/assets/upload")
async def upload_asset(
    product_id: Optional[uuid.UUID] = None,
    file: UploadFile = File(...),
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    _auth=Depends(require_permission(Permission.CATALOG_WRITE)),
):
    data = await file.read()
    if not data:
        raise HTTPException(status_code=400, detail="empty_file")
    asset = await visual_svc.register_asset_from_bytes(
        db, org_id=org_id, data=data, product_id=product_id, meta={"filename": file.filename}
    )
    await db.commit()
    await db.refresh(asset)
    return _asset_out(asset)


@router.post("/assets/from-url")
async def register_from_url(
    body: RegisterUrlIn,
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    auth=Depends(require_permission(Permission.CATALOG_WRITE)),
):
    asset = await visual_svc.register_asset_from_url(
        db, org_id=org_id, url=body.url, product_id=body.product_id
    )
    job = await jobs_svc.create_job(
        db,
        org_id=org_id,
        job_type="IMAGE_RETRIEVAL",
        payload={"asset_id": str(asset.id), "url": body.url},
        created_by=_actor(auth),
    )
    await db.commit()
    return {"asset": _asset_out(asset), "job_id": str(job.id)}


@router.get("/assets")
async def list_assets(
    product_id: Optional[uuid.UUID] = None,
    limit: int = Query(50, ge=1, le=200),
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    _auth=Depends(require_permission(Permission.CATALOG_READ)),
):
    q = select(ImageAsset).where(ImageAsset.org_id == org_id)
    if product_id:
        q = q.where(ImageAsset.product_id == product_id)
    rows = list((await db.execute(q.order_by(ImageAsset.created_at.desc()).limit(limit))).scalars().all())
    return [_asset_out(a) for a in rows]


@router.post("/assets/{asset_id}/analyze")
async def analyze_asset(
    asset_id: uuid.UUID,
    body: AnalyzeIn = AnalyzeIn(),
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    auth=Depends(require_permission(Permission.CATALOG_WRITE)),
):
    image_bytes = None
    if body.image_base64:
        image_bytes = visual_svc.decode_data_url(body.image_base64)
    try:
        analysis = await visual_svc.analyze_asset(
            db,
            org_id=org_id,
            asset_id=asset_id,
            image_bytes=image_bytes,
            fixture_ocr_text=body.fixture_ocr_text,
        )
    except LookupError:
        raise HTTPException(status_code=404, detail="asset_not_found")
    job = await jobs_svc.create_job(
        db,
        org_id=org_id,
        job_type="VISUAL_ANALYSIS",
        payload={"asset_id": str(asset_id), "analysis_id": str(analysis.id)},
        created_by=_actor(auth),
    )
    await db.commit()
    return {"analysis": _analysis_out(analysis), "job_id": str(job.id)}


@router.get("/analyses")
async def list_analyses(
    product_id: Optional[uuid.UUID] = None,
    limit: int = Query(50, ge=1, le=200),
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    _auth=Depends(require_permission(Permission.CATALOG_READ)),
):
    q = select(VisualAnalysis).where(VisualAnalysis.org_id == org_id)
    if product_id:
        q = q.where(VisualAnalysis.product_id == product_id)
    rows = list((await db.execute(q.order_by(VisualAnalysis.created_at.desc()).limit(limit))).scalars().all())
    return [_analysis_out(a) for a in rows]


@router.post("/duplicates/scan")
async def scan_duplicates(
    threshold: int = Query(8, ge=0, le=32),
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    _auth=Depends(require_permission(Permission.CATALOG_WRITE)),
):
    groups = await visual_svc.find_duplicates(db, org_id=org_id, threshold=threshold)
    await db.commit()
    return {
        "groups": [
            {
                "id": str(g.id),
                "perceptual_hash": g.perceptual_hash,
                "member_asset_ids": g.member_asset_ids,
                "distance_threshold": g.distance_threshold,
            }
            for g in groups
        ]
    }


@router.get("/duplicates")
async def list_duplicate_groups(
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    _auth=Depends(require_permission(Permission.CATALOG_READ)),
):
    rows = list(
        (
            await db.execute(
                select(DuplicateImageGroup)
                .where(DuplicateImageGroup.org_id == org_id)
                .order_by(DuplicateImageGroup.created_at.desc())
                .limit(100)
            )
        ).scalars().all()
    )
    return [
        {
            "id": str(g.id),
            "perceptual_hash": g.perceptual_hash,
            "member_asset_ids": g.member_asset_ids,
            "status": g.status,
        }
        for g in rows
    ]


def _asset_out(a: ImageAsset) -> dict:
    return {
        "id": str(a.id),
        "product_id": str(a.product_id) if a.product_id else None,
        "source_url": a.source_url,
        "content_hash": a.content_hash,
        "perceptual_hash": a.perceptual_hash,
        "width": a.width,
        "height": a.height,
        "format": a.format,
        "byte_size": a.byte_size,
        "status": a.status,
        "fetch_error": a.fetch_error,
    }


def _analysis_out(a: VisualAnalysis) -> dict:
    return {
        "id": str(a.id),
        "image_asset_id": str(a.image_asset_id),
        "product_id": str(a.product_id) if a.product_id else None,
        "quality_score": a.quality_score,
        "quality_metrics": a.quality_metrics,
        "ocr_text": a.ocr_text,
        "ocr_candidates": a.ocr_candidates,
        "consistency_outcome": a.consistency_outcome,
        "consistency_detail": a.consistency_detail,
        "recommendations": a.recommendations,
        "algorithm_version": a.algorithm_version,
    }
