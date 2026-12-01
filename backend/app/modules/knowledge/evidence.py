"""Product evidence service (SW-025): add / list / conflict detection / resolution / grounding merge."""
from __future__ import annotations

import copy
import hashlib
import re
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.catalog.models import Product, ProductVersion
from app.modules.knowledge.models import EVIDENCE_SOURCE_TYPES, ProductEvidence


def norm_attribute(attr: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", (attr or "").strip().lower()).strip("_")


def norm_value(value: str) -> str:
    v = re.sub(r"\s+", " ", (value or "").strip().lower())
    v = re.sub(r"(\d)\s+([a-z%\"']+)", r"\1\2", v)  # "30 hours" == "30hours"
    return v.strip(" .;,")[:512]


def _hash(value_norm: str) -> str:
    return hashlib.sha256(value_norm.encode()).hexdigest()


def serialize(e: ProductEvidence) -> Dict[str, Any]:
    return {
        "id": e.id,
        "product_id": e.product_id,
        "attribute": e.attribute,
        "value": e.value,
        "source_type": e.source_type,
        "source_ref": e.source_ref,
        "quote": e.quote,
        "status": e.status,
        "conflict_group": e.conflict_group,
        "conflicts_with_snapshot": e.conflicts_with_snapshot,
        "resolution_note": e.resolution_note,
        "resolved_by": e.resolved_by,
        "resolved_at": e.resolved_at,
        "created_by": e.created_by,
        "created_at": e.created_at,
    }


async def _product_for_org(db: AsyncSession, org_id: uuid.UUID, product_id: uuid.UUID) -> Product:
    res = await db.execute(select(Product).where(Product.id == product_id, Product.org_id == org_id))
    p = res.scalar_one_or_none()
    if p is None:
        raise HTTPException(status_code=404, detail="Product not found")
    return p


async def _latest_snapshot(db: AsyncSession, product_id: uuid.UUID) -> Dict[str, Any]:
    res = await db.execute(
        select(ProductVersion).where(ProductVersion.product_id == product_id).order_by(ProductVersion.version_seq.desc()).limit(1)
    )
    v = res.scalar_one_or_none()
    return dict(v.source_snapshot or {}) if v else {}


def snapshot_value(snapshot: Dict[str, Any], attribute: str) -> Optional[str]:
    attrs = snapshot.get("attributes") if isinstance(snapshot.get("attributes"), dict) else {}
    for src in (attrs, snapshot):
        for k, v in src.items():
            if norm_attribute(str(k)) == attribute and v not in (None, "", [], {}) and not isinstance(v, (dict, list)):
                return str(v)
    return None


async def add_evidence(
    db: AsyncSession,
    *,
    org_id: uuid.UUID,
    product_id: uuid.UUID,
    attribute: str,
    value: str,
    source_type: str = "manual",
    source_ref: str = "",
    quote: Optional[str] = None,
    created_by: Optional[str] = None,
    commit: bool = True,
) -> Dict[str, Any]:
    product = await _product_for_org(db, org_id, product_id)
    attr = norm_attribute(attribute)
    val = (value or "").strip()
    if not attr or not val:
        raise HTTPException(status_code=422, detail="attribute and value are required")
    if len(val) > 4000:
        raise HTTPException(status_code=422, detail="value too long (max 4000)")
    if source_type not in EVIDENCE_SOURCE_TYPES:
        raise HTTPException(status_code=422, detail=f"source_type must be one of {', '.join(EVIDENCE_SOURCE_TYPES)}")
    vnorm = norm_value(val)
    vhash = _hash(vnorm)
    source_ref = (source_ref or "")[:2048]

    existing_same = await db.execute(
        select(ProductEvidence).where(
            ProductEvidence.product_id == product.id,
            ProductEvidence.attribute == attr,
            ProductEvidence.source_ref == source_ref,
            ProductEvidence.value_hash == vhash,
        )
    )
    dup = existing_same.scalar_one_or_none()
    if dup is not None:
        out = serialize(dup)
        out["deduplicated"] = True
        return out

    rows = (
        await db.execute(
            select(ProductEvidence).where(
                ProductEvidence.product_id == product.id,
                ProductEvidence.attribute == attr,
                ProductEvidence.status.in_(("ACTIVE", "CONFLICTED")),
            )
        )
    ).scalars().all()
    snap = await _latest_snapshot(db, product.id)
    snap_val = snapshot_value(snap, attr)

    conflicting = [r for r in rows if r.value_norm != vnorm]
    conflicts_snapshot = snap_val is not None and norm_value(snap_val) != vnorm

    ev = ProductEvidence(
        id=uuid.uuid4(), org_id=org_id, product_id=product.id, attribute=attr, value=val,
        value_norm=vnorm, value_hash=vhash, source_type=source_type, source_ref=source_ref,
        quote=(quote or None), status="ACTIVE", created_by=created_by, meta={},
    )
    if conflicting or conflicts_snapshot:
        group = next((r.conflict_group for r in rows if r.conflict_group), None) or uuid.uuid4()
        ev.status = "CONFLICTED"
        ev.conflict_group = group
        ev.conflicts_with_snapshot = bool(conflicts_snapshot)
        for r in rows:
            if r.value_norm != vnorm or r.status == "CONFLICTED":
                r.status = "CONFLICTED"
                r.conflict_group = group
        if conflicts_snapshot:
            for r in rows:
                r.conflicts_with_snapshot = r.conflicts_with_snapshot or (norm_value(snap_val) != r.value_norm)
            ev.meta = {"snapshot_value": snap_val}
    db.add(ev)
    await db.flush()
    if commit:
        await db.commit()
    return serialize(ev)


async def list_evidence(
    db: AsyncSession,
    *,
    org_id: uuid.UUID,
    product_id: Optional[uuid.UUID] = None,
    status_filter: Optional[str] = None,
    limit: int = 200,
) -> List[Dict[str, Any]]:
    stmt = select(ProductEvidence).where(ProductEvidence.org_id == org_id)
    if product_id:
        await _product_for_org(db, org_id, product_id)
        stmt = stmt.where(ProductEvidence.product_id == product_id)
    if status_filter:
        stmt = stmt.where(ProductEvidence.status == status_filter.upper())
    stmt = stmt.order_by(ProductEvidence.created_at.desc()).limit(limit)
    return [serialize(e) for e in (await db.execute(stmt)).scalars().all()]


async def resolve_conflict(
    db: AsyncSession,
    *,
    org_id: uuid.UUID,
    evidence_id: uuid.UUID,
    decision: str,
    note: str,
    actor: str,
) -> Dict[str, Any]:
    if decision not in ("accept", "reject"):
        raise HTTPException(status_code=422, detail="decision must be 'accept' or 'reject'")
    note = (note or "").strip()
    if len(note) < 3:
        raise HTTPException(status_code=422, detail="A resolution note (>= 3 characters) is required")
    res = await db.execute(select(ProductEvidence).where(ProductEvidence.id == evidence_id, ProductEvidence.org_id == org_id))
    ev = res.scalar_one_or_none()
    if ev is None:
        raise HTTPException(status_code=404, detail="Evidence not found")
    if ev.status != "CONFLICTED" or ev.conflict_group is None:
        raise HTTPException(status_code=409, detail=f"Evidence is {ev.status}; only CONFLICTED evidence can be resolved")
    group = (
        await db.execute(
            select(ProductEvidence).where(
                ProductEvidence.org_id == org_id,
                ProductEvidence.conflict_group == ev.conflict_group,
                ProductEvidence.status == "CONFLICTED",
            )
        )
    ).scalars().all()
    now = datetime.now(timezone.utc)
    if decision == "accept":
        ev.status = "ACTIVE"
        ev.meta = {**(ev.meta or {}), "override_snapshot": bool(ev.conflicts_with_snapshot)}
        for r in group:
            if r.id == ev.id:
                continue
            r.status = "ACTIVE" if r.value_norm == ev.value_norm else "SUPERSEDED"
            r.resolved_by, r.resolved_at = actor, now
            r.resolution_note = f"Resolved in favour of evidence {ev.id}: {note}"[:500]
            r.conflicts_with_snapshot = False
        ev.conflicts_with_snapshot = ev.conflicts_with_snapshot  # kept for provenance
    else:
        ev.status = "REJECTED"
        remaining = [r for r in group if r.id != ev.id]
        distinct = {r.value_norm for r in remaining}
        snapshot_conflict = any(r.conflicts_with_snapshot for r in remaining)
        if remaining and len(distinct) <= 1 and not snapshot_conflict:
            for r in remaining:
                r.status = "ACTIVE"
                r.resolved_by, r.resolved_at = actor, now
                r.resolution_note = f"Conflict cleared after rejecting evidence {ev.id}: {note}"[:500]
    ev.resolved_by, ev.resolved_at, ev.resolution_note = actor, now, note[:500]
    await db.commit()
    return serialize(ev)


async def open_conflicts(db: AsyncSession, *, org_id: uuid.UUID) -> List[Dict[str, Any]]:
    rows = (
        await db.execute(
            select(ProductEvidence).where(ProductEvidence.org_id == org_id, ProductEvidence.status == "CONFLICTED").order_by(ProductEvidence.created_at.desc())
        )
    ).scalars().all()
    groups: Dict[uuid.UUID, Dict[str, Any]] = {}
    for r in rows:
        g = groups.setdefault(
            r.conflict_group,
            {"conflict_group": r.conflict_group, "product_id": r.product_id, "attribute": r.attribute, "evidence": [], "conflicts_with_snapshot": False},
        )
        g["evidence"].append(serialize(r))
        g["conflicts_with_snapshot"] = g["conflicts_with_snapshot"] or r.conflicts_with_snapshot
    return list(groups.values())


async def build_grounding_snapshot(
    db: AsyncSession, *, org_id: uuid.UUID, product_id: uuid.UUID, snapshot: Dict[str, Any]
) -> "tuple[Dict[str, Any], Dict[str, Any]]":
    """Snapshot used for prompts + validation: merchant snapshot + ACTIVE evidence.

    * ACTIVE evidence fills missing attributes (or overrides when a human accepted a conflict).
    * Attributes with an OPEN conflict are removed from the grounded facts entirely, so claims about
      them are blocked / routed to clarification instead of silently choosing a side.
    * Returns ``(grounded_snapshot, meta)``; ``meta`` carries used evidence ids + open conflicts for the
      audit trail (kept out of the snapshot so it can never be mistaken for a source fact).
    """
    rows = (
        await db.execute(
            select(ProductEvidence).where(
                ProductEvidence.org_id == org_id,
                ProductEvidence.product_id == product_id,
                ProductEvidence.status.in_(("ACTIVE", "CONFLICTED")),
            )
        )
    ).scalars().all()
    if not rows:
        return snapshot, {"used_evidence_ids": [], "open_conflicts": []}
    out = copy.deepcopy(snapshot)
    attrs = out.get("attributes") if isinstance(out.get("attributes"), dict) else {}
    out["attributes"] = attrs
    conflicted = {r.attribute for r in rows if r.status == "CONFLICTED"}
    used: List[str] = []
    for r in rows:
        if r.attribute in conflicted or r.status != "ACTIVE":
            continue
        present = snapshot_value(snapshot, r.attribute) is not None
        override = bool((r.meta or {}).get("override_snapshot"))
        if not present or override:
            attrs[r.attribute] = r.value
            if override:
                for k in list(out.keys()):
                    if norm_attribute(str(k)) == r.attribute and k != "attributes":
                        out[k] = r.value
            used.append(str(r.id))
    for attr in conflicted:
        for k in list(attrs.keys()):
            if norm_attribute(str(k)) == attr:
                attrs.pop(k, None)
        for k in list(out.keys()):
            if k != "attributes" and norm_attribute(str(k)) == attr:
                out.pop(k, None)
    return out, {"used_evidence_ids": used, "open_conflicts": sorted(conflicted)}
