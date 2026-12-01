"""Competitor intelligence HTTP API (SW-031–033)."""
from __future__ import annotations

import uuid
from typing import List, Optional

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_async_db
from app.modules.competitors import benchmark as bench_svc
from app.modules.competitors import change_monitor as change_svc
from app.modules.competitors import pricing as price_svc
from app.modules.competitors import service
from app.modules.competitors.models import CompetitorObservation, CompetitorProduct, ProductMatch
from app.modules.competitors.schemas import (
    CompetitorObservationOut,
    CompetitorProductOut,
    CompetitorSourceCreate,
    CompetitorSourceOut,
    CompetitorSourceUpdate,
    CsvIngestIn,
    MatchDecisionIn,
    MatchRunIn,
    ProductMatchOut,
)
from app.modules.identity.dependencies import get_current_org_id
from app.modules.identity.permissions import Permission, require_permission
from app.modules.jobs import service as jobs_svc

router = APIRouter(prefix="/competitors", tags=["competitors"])


def _actor(auth) -> str:
    return str(auth.user.id) if auth else "soft-tenancy-local"


@router.post("/sources", response_model=CompetitorSourceOut, status_code=status.HTTP_201_CREATED)
async def create_competitor_source(
    body: CompetitorSourceCreate,
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    auth=Depends(require_permission(Permission.CATALOG_WRITE)),
):
    try:
        src = await service.create_source(
            db,
            org_id=org_id,
            name=body.name,
            website_domain=body.website_domain,
            seed_url=body.seed_url,
            source_config=body.source_config,
            categories=body.categories,
            monitoring_enabled=body.monitoring_enabled,
            monitoring_interval_minutes=body.monitoring_interval_minutes,
            crawl_limits=body.crawl_limits,
            retention_days=body.retention_days,
            created_by=_actor(auth),
        )
        await db.commit()
        await db.refresh(src)
        return src
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/sources", response_model=List[CompetitorSourceOut])
async def list_competitor_sources(
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    _auth=Depends(require_permission(Permission.CATALOG_READ)),
):
    return await service.list_sources(db, org_id)


@router.get("/sources/{source_id}", response_model=CompetitorSourceOut)
async def get_competitor_source(
    source_id: uuid.UUID,
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    _auth=Depends(require_permission(Permission.CATALOG_READ)),
):
    src = await service.get_source(db, org_id, source_id)
    if not src:
        raise HTTPException(status_code=404, detail="source_not_found")
    return src


@router.patch("/sources/{source_id}", response_model=CompetitorSourceOut)
async def patch_competitor_source(
    source_id: uuid.UUID,
    body: CompetitorSourceUpdate,
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    _auth=Depends(require_permission(Permission.CATALOG_WRITE)),
):
    src = await service.get_source(db, org_id, source_id)
    if not src:
        raise HTTPException(status_code=404, detail="source_not_found")
    updated = await service.update_source(db, src, **body.model_dump(exclude_unset=True))
    await db.commit()
    await db.refresh(updated)
    return updated


@router.post("/sources/{source_id}/ingest-csv")
async def ingest_competitor_csv(
    source_id: uuid.UUID,
    file: UploadFile = File(...),
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    _auth=Depends(require_permission(Permission.CATALOG_WRITE)),
):
    src = await service.get_source(db, org_id, source_id)
    if not src:
        raise HTTPException(status_code=404, detail="source_not_found")
    raw = (await file.read()).decode("utf-8", errors="replace")
    result = await service.ingest_csv_text(db, org_id=org_id, source=src, csv_text=raw)
    await db.commit()
    return result


@router.post("/sources/{source_id}/ingest-rows")
async def ingest_competitor_rows(
    source_id: uuid.UUID,
    body: CsvIngestIn,
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    _auth=Depends(require_permission(Permission.CATALOG_WRITE)),
):
    src = await service.get_source(db, org_id, source_id)
    if not src:
        raise HTTPException(status_code=404, detail="source_not_found")
    result = await service.ingest_rows(db, org_id=org_id, source=src, rows=body.rows)
    await db.commit()
    return result


@router.post("/sources/{source_id}/sync")
async def enqueue_competitor_sync(
    source_id: uuid.UUID,
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    auth=Depends(require_permission(Permission.CATALOG_WRITE)),
):
    src = await service.get_source(db, org_id, source_id)
    if not src:
        raise HTTPException(status_code=404, detail="source_not_found")
    job = await jobs_svc.create_job(
        db,
        org_id=org_id,
        job_type="COMPETITOR_SYNC",
        payload={"source_id": str(source_id)},
        created_by=_actor(auth),
        idempotency_key=f"competitor-sync:{source_id}",
    )
    await db.commit()
    return {"job_id": str(job.id), "status": job.status}


@router.get("/products", response_model=List[CompetitorProductOut])
async def list_competitor_products(
    source_id: Optional[uuid.UUID] = None,
    limit: int = Query(default=100, ge=1, le=500),
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    _auth=Depends(require_permission(Permission.CATALOG_READ)),
):
    q = select(CompetitorProduct).where(CompetitorProduct.org_id == org_id)
    if source_id:
        q = q.where(CompetitorProduct.source_id == source_id)
    q = q.order_by(CompetitorProduct.created_at.desc()).limit(limit)
    return list((await db.execute(q)).scalars().all())


@router.get("/products/{product_id}/observations", response_model=List[CompetitorObservationOut])
async def list_observations(
    product_id: uuid.UUID,
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    _auth=Depends(require_permission(Permission.CATALOG_READ)),
):
    q = (
        select(CompetitorObservation)
        .where(
            CompetitorObservation.org_id == org_id,
            CompetitorObservation.competitor_product_id == product_id,
        )
        .order_by(CompetitorObservation.observed_at.desc())
        .limit(50)
    )
    return list((await db.execute(q)).scalars().all())


@router.post("/matches/run")
async def run_product_matching(
    body: MatchRunIn,
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    auth=Depends(require_permission(Permission.CATALOG_WRITE)),
):
    job = await jobs_svc.create_job(
        db,
        org_id=org_id,
        job_type="PRODUCT_MATCHING",
        payload={
            "merchant_product_ids": [str(x) for x in (body.merchant_product_ids or [])],
            "competitor_product_ids": [str(x) for x in (body.competitor_product_ids or [])],
            "source_id": str(body.source_id) if body.source_id else None,
            "force": body.force,
        },
        created_by=_actor(auth),
    )
    summary = await service.run_matching(
        db,
        org_id=org_id,
        merchant_product_ids=body.merchant_product_ids,
        competitor_product_ids=body.competitor_product_ids,
        source_id=body.source_id,
    )
    await db.commit()
    return {"job_id": str(job.id), **summary}


@router.get("/matches", response_model=List[ProductMatchOut])
async def list_matches(
    match_class: Optional[str] = None,
    merchant_product_id: Optional[uuid.UUID] = None,
    limit: int = Query(default=100, ge=1, le=500),
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    _auth=Depends(require_permission(Permission.CATALOG_READ)),
):
    q = select(ProductMatch).where(ProductMatch.org_id == org_id)
    if match_class:
        q = q.where(ProductMatch.match_class == match_class)
    if merchant_product_id:
        q = q.where(ProductMatch.merchant_product_id == merchant_product_id)
    q = q.order_by(ProductMatch.score.desc()).limit(limit)
    return list((await db.execute(q)).scalars().all())


@router.post("/matches/{match_id}/decision", response_model=ProductMatchOut)
async def decide_match(
    match_id: uuid.UUID,
    body: MatchDecisionIn,
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    auth=Depends(require_permission(Permission.CATALOG_WRITE)),
):
    try:
        match = await service.apply_match_decision(
            db,
            org_id=org_id,
            match_id=match_id,
            decision=body.decision,
            actor=_actor(auth),
            override_class=body.override_class,
            note=body.note,
        )
        await db.commit()
        await db.refresh(match)
        return match
    except LookupError:
        raise HTTPException(status_code=404, detail="match_not_found")


@router.get("/matches/{match_id}/benchmark")
async def get_match_benchmark(
    match_id: uuid.UUID,
    rule_set_version: str = Query("v2.0.0"),
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    _auth=Depends(require_permission(Permission.CATALOG_READ)),
):
    try:
        return await bench_svc.benchmark_match(
            db, org_id=org_id, match_id=match_id, rule_set_version=rule_set_version
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/products/merchant/{merchant_product_id}/benchmarks")
async def get_merchant_benchmarks(
    merchant_product_id: uuid.UUID,
    rule_set_version: str = Query("v2.0.0"),
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    _auth=Depends(require_permission(Permission.CATALOG_READ)),
):
    return await bench_svc.benchmark_for_merchant_product(
        db,
        org_id=org_id,
        merchant_product_id=merchant_product_id,
        rule_set_version=rule_set_version,
    )


@router.get("/matches/{match_id}/price-compare")
async def get_price_compare(
    match_id: uuid.UUID,
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    _auth=Depends(require_permission(Permission.CATALOG_READ)),
):
    try:
        return await price_svc.price_compare_match(db, org_id=org_id, match_id=match_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/assortment-gaps")
async def get_assortment_gaps(
    source_id: Optional[uuid.UUID] = None,
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    _auth=Depends(require_permission(Permission.CATALOG_READ)),
):
    return await price_svc.assortment_gap(db, org_id=org_id, source_id=source_id)


@router.post("/sources/{source_id}/scan-changes")
async def scan_competitor_changes(
    source_id: uuid.UUID,
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    _auth=Depends(require_permission(Permission.CATALOG_WRITE)),
):
    try:
        result = await change_svc.scan_source_for_changes(db, org_id=org_id, source_id=source_id)
        await db.commit()
        return result
    except LookupError:
        raise HTTPException(status_code=404, detail="source_not_found")
