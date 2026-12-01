"""Competitor change detection → MonitoringEvent (SW-036).

Crawl/source failures are NOT product changes — they emit COMPETITOR_SYNC_FAILED.
Content fingerprint diffs emit COMPETITOR_PRODUCT_CHANGED with dedupe.
"""
from __future__ import annotations

import uuid
from typing import Any, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.competitors.models import CompetitorObservation, CompetitorProduct, CompetitorSource
from app.modules.monitoring import service as mon


async def detect_observation_changes(
    db: AsyncSession,
    *,
    org_id: uuid.UUID,
    source_id: uuid.UUID,
    product_id: uuid.UUID,
) -> Dict[str, Any]:
    """Compare current vs previous observation for a competitor product."""
    obs = list(
        (
            await db.execute(
                select(CompetitorObservation)
                .where(
                    CompetitorObservation.org_id == org_id,
                    CompetitorObservation.competitor_product_id == product_id,
                )
                .order_by(CompetitorObservation.observed_at.desc())
                .limit(2)
            )
        ).scalars().all()
    )
    if len(obs) < 2:
        return {"changed": False, "reason": "insufficient_history"}

    current, previous = obs[0], obs[1]
    if current.failed_extraction:
        # Failure is not a product change
        emitted = await mon.emit(
            db,
            org_id=org_id,
            event_type="COMPETITOR_SYNC_FAILED",
            title="Competitor observation extraction failed",
            dedupe_key=f"comp-sync-fail:{source_id}:{product_id}:{current.error_code or 'ERR'}",
            severity="WARNING",
            detail=current.error_code,
            payload={
                "source_id": str(source_id),
                "competitor_product_id": str(product_id),
                "observation_id": str(current.id),
                "error_code": current.error_code,
            },
            commit=False,
        )
        return {"changed": False, "reason": "extraction_failed", "event": emitted}

    if current.content_fingerprint and current.content_fingerprint == previous.content_fingerprint:
        return {"changed": False, "reason": "fingerprint_unchanged"}

    changes: Dict[str, Any] = {}
    if current.price != previous.price:
        changes["price"] = {"from": previous.price, "to": current.price}
    if current.availability != previous.availability:
        changes["availability"] = {"from": previous.availability, "to": current.availability}
    prev_title = (previous.snapshot or {}).get("title")
    cur_title = (current.snapshot or {}).get("title")
    if prev_title != cur_title:
        changes["title"] = {"from": prev_title, "to": cur_title}

    if not changes and current.content_fingerprint == previous.content_fingerprint:
        return {"changed": False, "reason": "no_material_diff"}

    emitted = await mon.emit(
        db,
        org_id=org_id,
        event_type="COMPETITOR_PRODUCT_CHANGED",
        title="Competitor product changed",
        dedupe_key=f"comp-change:{product_id}:{current.content_fingerprint or current.id}",
        severity="INFO",
        detail=", ".join(sorted(changes.keys())) or "content fingerprint changed",
        payload={
            "source_id": str(source_id),
            "competitor_product_id": str(product_id),
            "observation_id": str(current.id),
            "previous_observation_id": str(previous.id),
            "changes": changes,
        },
        commit=False,
    )
    return {"changed": True, "changes": changes, "event": emitted}


async def scan_source_for_changes(
    db: AsyncSession,
    *,
    org_id: uuid.UUID,
    source_id: uuid.UUID,
) -> Dict[str, Any]:
    src = (
        await db.execute(
            select(CompetitorSource).where(CompetitorSource.id == source_id, CompetitorSource.org_id == org_id)
        )
    ).scalar_one_or_none()
    if not src:
        raise LookupError("source_not_found")

    products = list(
        (
            await db.execute(
                select(CompetitorProduct).where(
                    CompetitorProduct.org_id == org_id, CompetitorProduct.source_id == source_id
                )
            )
        ).scalars().all()
    )
    changed = 0
    failures = 0
    details: List[Dict[str, Any]] = []
    for p in products:
        result = await detect_observation_changes(
            db, org_id=org_id, source_id=source_id, product_id=p.id
        )
        if result.get("changed"):
            changed += 1
        if result.get("reason") == "extraction_failed":
            failures += 1
        details.append({"product_id": str(p.id), **{k: v for k, v in result.items() if k != "event"}})
    return {
        "source_id": str(source_id),
        "products_scanned": len(products),
        "changed": changed,
        "extraction_failures": failures,
        "details": details[:100],
    }


async def record_crawl_failure(
    db: AsyncSession,
    *,
    org_id: uuid.UUID,
    source_id: uuid.UUID,
    error_code: str,
    error_message: Optional[str] = None,
) -> Dict[str, Any]:
    """Source-level crawl failure — explicitly not a product change event."""
    src = (
        await db.execute(
            select(CompetitorSource).where(CompetitorSource.id == source_id, CompetitorSource.org_id == org_id)
        )
    ).scalar_one_or_none()
    if src:
        src.last_error_code = error_code
        src.last_error_message = (error_message or "")[:2000]
        src.status = "ERROR"
    emitted = await mon.emit(
        db,
        org_id=org_id,
        event_type="COMPETITOR_CRAWL_FAILED",
        title="Competitor source crawl failed",
        dedupe_key=f"comp-crawl-fail:{source_id}:{error_code}",
        severity="WARNING",
        detail=error_message,
        payload={"source_id": str(source_id), "error_code": error_code},
        commit=False,
    )
    return {"event": emitted, "is_product_change": False}
