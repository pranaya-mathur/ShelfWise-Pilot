"""Product catalog workspace queries and mutations (SW-018 / SW-019)."""
from __future__ import annotations

import hashlib
import json
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from fastapi import HTTPException, status
from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.canonical import compute_content_fingerprint
from app.modules.audit.models import AuditResult, Issue
from app.modules.catalog.models import Product, ProductVariant, ProductVersion, Store
from app.modules.generation.models import Suggestion
from app.modules.review.models import ApprovedChangeset, ReviewDecision


async def list_products_workspace(
    db: AsyncSession,
    *,
    org_id: uuid.UUID,
    q: Optional[str] = None,
    store_id: Optional[uuid.UUID] = None,
    category: Optional[str] = None,
    data_source: Optional[str] = None,
    optimization_status: Optional[str] = None,
    min_score: Optional[float] = None,
    max_score: Optional[float] = None,
    has_issues: Optional[bool] = None,
    sort_by: str = "updated_at",
    sort_dir: str = "desc",
    limit: int = 50,
    offset: int = 0,
) -> Tuple[List[Product], int]:
    filters = [Product.org_id == org_id, Product.archived.is_(False)]
    if store_id:
        filters.append(Product.store_id == store_id)
    if category:
        filters.append(func.lower(Product.category) == category.lower())
    if data_source:
        filters.append(Product.data_source == data_source)
    if optimization_status:
        filters.append(Product.optimization_status == optimization_status.upper())
    if min_score is not None:
        filters.append(Product.latest_quality_score >= min_score)
    if max_score is not None:
        filters.append(Product.latest_quality_score <= max_score)
    if has_issues is True:
        filters.append(Product.latest_issue_count > 0)
    elif has_issues is False:
        filters.append(Product.latest_issue_count == 0)

    if q:
        like = f"%{q.strip()}%"
        filters.append(
            or_(
                Product.sku.ilike(like),
                Product.brand.ilike(like),
                Product.external_product_id.ilike(like),
                Product.category.ilike(like),
            )
        )

    count_stmt = select(func.count(Product.id)).where(and_(*filters))
    total = int((await db.execute(count_stmt)).scalar() or 0)

    sort_map = {
        "updated_at": Product.created_at,  # TimestampMixin has created_at only
        "created_at": Product.created_at,
        "sku": Product.sku,
        "score": Product.latest_quality_score,
        "issues": Product.latest_issue_count,
        "title": Product.sku,  # title lives on version; sku as stable proxy for sort
    }
    sort_col = sort_map.get(sort_by, Product.created_at)
    order = sort_col.asc().nullslast() if sort_dir.lower() == "asc" else sort_col.desc().nullslast()

    stmt = (
        select(Product)
        .options(selectinload(Product.versions), selectinload(Product.variants), selectinload(Product.store))
        .where(and_(*filters))
        .order_by(order)
        .offset(offset)
        .limit(limit)
    )
    # Secondary filter on title via loaded versions when q present
    products = list((await db.execute(stmt)).scalars().unique().all())
    if q:
        ql = q.strip().lower()
        filtered = []
        for p in products:
            title = ""
            if p.versions:
                snap = p.versions[0].source_snapshot or {}
                title = str(snap.get("title") or snap.get("name") or "").lower()
            if (
                ql in (p.sku or "").lower()
                or ql in (p.brand or "").lower()
                or ql in (p.external_product_id or "").lower()
                or ql in title
                or ql in (p.category or "").lower()
            ):
                filtered.append(p)
        # If SQL already filtered by sku/brand, keep union; for title-only hits outside page, accept page filter
        if filtered:
            products = filtered
    return products, total


def product_list_item(p: Product) -> Dict[str, Any]:
    snap = p.versions[0].source_snapshot
    title = snap.get("title") or snap.get("name") or p.sku
    price = snap.get("price")
    currency = snap.get("currency")
    if p.variants:
        v0 = p.variants[0]
        price = v0.price if v0.price is not None else price
        currency = v0.currency if v0.currency is not None else currency
    return {
        "id": p.id,
        "org_id": p.org_id,
        "store_id": p.store_id,
        "store_platform": p.store.platform if p.store else None,
        "sku": p.sku,
        "brand": p.brand or snap.get("brand"),
        "category": p.category,
        "title": title,
        "primary_image_url": p.primary_image_url
        or (snap.get("images") or [None])[0]
        if isinstance(snap.get("images"), list)
        else p.primary_image_url or snap.get("image"),
        "data_source": p.data_source or (p.versions[0].origin if p.versions else None),
        "variant_count": len(p.variants or []),
        "price": price,
        "currency": currency,
        "quality_score": p.latest_quality_score,
        "issue_count": p.latest_issue_count,
        "optimization_status": p.optimization_status,
        "last_synced_at": p.last_synced_at,
        "last_audited_at": p.last_audited_at,
        "current_version_id": p.current_version_id,
        "updated_at": getattr(p, "updated_at", None) or p.created_at,
    }


async def get_product_detail(
    db: AsyncSession,
    *,
    org_id: uuid.UUID,
    product_id: uuid.UUID,
) -> Dict[str, Any]:
    stmt = (
        select(Product)
        .options(
            selectinload(Product.versions),
            selectinload(Product.variants),
            selectinload(Product.store),
        )
        .where(Product.id == product_id, Product.org_id == org_id)
    )
    p = (await db.execute(stmt)).scalar_one_or_none()
    if not p:
        raise HTTPException(status_code=404, detail="Product not found")

    current = None
    if p.current_version_id:
        current = next((v for v in p.versions if v.id == p.current_version_id), None)
    if not current and p.versions:
        current = p.versions[0]

    # Issues for latest version
    issues: List[Any] = []
    if current:
        i_stmt = (
            select(Issue)
            .join(AuditResult, AuditResult.id == Issue.audit_result_id)
            .where(AuditResult.product_version_id == current.id)
            .order_by(Issue.created_at.desc())
            .limit(200)
        )
        issues = list((await db.execute(i_stmt)).scalars().all())

    sugg_stmt = (
        select(Suggestion)
        .where(Suggestion.product_version_id.in_([v.id for v in p.versions] or [uuid.uuid4()]))
        .order_by(Suggestion.created_at.desc())
        .limit(50)
    )
    suggestions = list((await db.execute(sugg_stmt)).scalars().all()) if p.versions else []

    cs_stmt = (
        select(ApprovedChangeset)
        .where(ApprovedChangeset.product_id == p.id, ApprovedChangeset.org_id == org_id)
        .order_by(ApprovedChangeset.updated_at.desc())
        .limit(20)
    )
    changesets = list((await db.execute(cs_stmt)).scalars().all())

    return {
        "product": product_list_item(p),
        "snapshot": current.source_snapshot if current else {},
        "current_version": {
            "id": current.id,
            "version_seq": current.version_seq,
            "checksum": current.checksum,
            "origin": current.origin,
            "source_url": current.source_url,
            "created_at": current.created_at,
            "field_provenance": current.field_provenance,
        }
        if current
        else None,
        "versions": [
            {
                "id": v.id,
                "version_seq": v.version_seq,
                "checksum": v.checksum,
                "origin": v.origin,
                "source_url": v.source_url,
                "created_at": v.created_at,
            }
            for v in p.versions
        ],
        "variants": [
            {
                "id": v.id,
                "sku": v.sku,
                "external_variant_id": v.external_variant_id,
                "barcode": v.barcode,
                "title": v.title,
                "option_values": v.option_values,
                "size": v.size,
                "color": v.color,
                "material": v.material,
                "price": v.price,
                "compare_at_price": v.compare_at_price,
                "currency": v.currency,
                "availability": v.availability,
                "inventory_quantity": v.inventory_quantity,
                "image_url": v.image_url,
                "attributes": v.attributes,
                "checksum": v.checksum,
                "position": v.position,
                "version_seq": v.version_seq,
            }
            for v in (p.variants or [])
        ],
        "issues": [
            {
                "id": i.id,
                "rule_id": i.rule_id,
                "severity": i.severity,
                "field_path": i.field_path,
                "message": i.message,
                "evidence": i.evidence,
            }
            for i in issues
        ],
        "suggestions": [
            {
                "id": s.id,
                "status": s.status,
                "model_id": s.model_id,
                "product_version_id": s.product_version_id,
                "created_at": s.created_at,
            }
            for s in suggestions
        ],
        "changesets": [
            {
                "id": c.id,
                "status": c.status,
                "suggestion_id": c.suggestion_id,
                "updated_at": c.updated_at,
            }
            for c in changesets
        ],
    }


async def create_manual_product_version(
    db: AsyncSession,
    *,
    org_id: uuid.UUID,
    product_id: uuid.UUID,
    patch: Dict[str, Any],
    actor_id: str = "soft-tenancy-local",
) -> ProductVersion:
    """Apply merchant-approved internal edits as a new immutable version (SW-018)."""
    stmt = (
        select(Product)
        .options(selectinload(Product.versions))
        .where(Product.id == product_id, Product.org_id == org_id)
    )
    p = (await db.execute(stmt)).scalar_one_or_none()
    if not p:
        raise HTTPException(status_code=404, detail="Product not found")
    latest = p.versions[0] if p.versions else None
    base = dict(latest.source_snapshot) if latest and latest.source_snapshot else {}
    allowed = {
        "title",
        "description",
        "brand",
        "category",
        "seo_title",
        "meta_description",
        "tags",
        "bullet_points",
        "image_alt_text",
    }
    unauthorized = [k for k in patch.keys() if k not in allowed]
    if unauthorized:
        raise HTTPException(status_code=400, detail=f"Unauthorized edit fields: {unauthorized}")
    if not patch:
        raise HTTPException(status_code=400, detail="Empty patch rejected")

    new_snap = {**base, **{k: v for k, v in patch.items() if v is not None}}
    checksum = compute_content_fingerprint(new_snap)
    if latest and latest.checksum == checksum:
        return latest

    version_seq = (latest.version_seq + 1) if latest else 1
    version = ProductVersion(
        id=uuid.uuid4(),
        product_id=p.id,
        version_seq=version_seq,
        source_snapshot=new_snap,
        checksum=checksum,
        origin="manual_edit",
        field_provenance={
            "edited_by": actor_id,
            "edited_fields": list(patch.keys()),
            "edited_at": datetime.now(timezone.utc).isoformat(),
        },
    )
    db.add(version)
    await db.flush()
    p.current_version_id = version.id
    if "brand" in patch:
        p.brand = str(patch["brand"]) if patch["brand"] is not None else p.brand
    if "category" in patch:
        p.category = str(patch["category"]) if patch["category"] is not None else p.category
    await db.commit()
    await db.refresh(version)
    return version


async def upsert_variants_from_snapshot(
    db: AsyncSession,
    *,
    org_id: uuid.UUID,
    product: Product,
    variants_data: List[Dict[str, Any]],
) -> List[ProductVariant]:
    """Upsert variants; skip version bump when checksum unchanged (SW-019)."""
    existing = {
        (v.external_variant_id or v.sku or str(v.id)): v
        for v in (
            (
                await db.execute(
                    select(ProductVariant).where(ProductVariant.product_id == product.id)
                )
            )
            .scalars()
            .all()
        )
    }
    result: List[ProductVariant] = []
    for idx, raw in enumerate(variants_data):
        key = str(raw.get("external_variant_id") or raw.get("sku") or f"idx-{idx}")
        checksum = hashlib.sha256(
            json.dumps(raw, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")
        ).hexdigest()
        prev = existing.get(key)
        if prev and prev.checksum == checksum:
            result.append(prev)
            continue
        if prev:
            prev.sku = raw.get("sku")
            prev.barcode = raw.get("barcode") or raw.get("gtin")
            prev.title = raw.get("title")
            prev.option_values = raw.get("option_values") or raw.get("options") or {}
            prev.size = raw.get("size")
            prev.color = raw.get("color") or raw.get("colour")
            prev.material = raw.get("material")
            prev.price = _str_or_none(raw.get("price"))
            prev.compare_at_price = _str_or_none(raw.get("compare_at_price"))
            prev.currency = raw.get("currency")
            prev.availability = raw.get("availability")
            # inventory: only set when explicitly provided (never invent 0)
            if "inventory_quantity" in raw:
                prev.inventory_quantity = raw.get("inventory_quantity")
            prev.image_url = raw.get("image_url") or raw.get("image")
            prev.attributes = raw.get("attributes") or {}
            prev.source_refs = raw.get("source_refs") or {}
            prev.checksum = checksum
            prev.position = idx
            prev.version_seq = (prev.version_seq or 1) + 1
            result.append(prev)
        else:
            v = ProductVariant(
                id=uuid.uuid4(),
                org_id=org_id,
                product_id=product.id,
                store_id=product.store_id,
                external_variant_id=raw.get("external_variant_id"),
                sku=raw.get("sku"),
                barcode=raw.get("barcode") or raw.get("gtin"),
                title=raw.get("title"),
                option_values=raw.get("option_values") or raw.get("options") or {},
                size=raw.get("size"),
                color=raw.get("color") or raw.get("colour"),
                material=raw.get("material"),
                price=_str_or_none(raw.get("price")),
                compare_at_price=_str_or_none(raw.get("compare_at_price")),
                currency=raw.get("currency"),
                availability=raw.get("availability"),
                inventory_quantity=raw.get("inventory_quantity")
                if "inventory_quantity" in raw
                else None,
                image_url=raw.get("image_url") or raw.get("image"),
                attributes=raw.get("attributes") or {},
                source_refs=raw.get("source_refs") or {},
                checksum=checksum,
                position=idx,
                version_seq=1,
            )
            db.add(v)
            result.append(v)
    await db.flush()
    return result


async def ensure_legacy_variant(
    db: AsyncSession,
    *,
    org_id: uuid.UUID,
    product: Product,
    snapshot: Optional[Dict[str, Any]] = None,
) -> Optional[ProductVariant]:
    """Backfill a single variant from product snapshot for legacy SKUs."""
    existing = (
        await db.execute(select(ProductVariant).where(ProductVariant.product_id == product.id))
    ).scalars().first()
    if existing:
        return existing
    snap = snapshot or {}
    data = {
        "sku": product.sku,
        "external_variant_id": product.external_product_id,
        "title": snap.get("title") or snap.get("name"),
        "price": snap.get("price"),
        "currency": snap.get("currency"),
        "availability": snap.get("availability"),
        "image_url": (snap.get("images") or [None])[0]
        if isinstance(snap.get("images"), list)
        else snap.get("image"),
        "option_values": {"Title": "Default Title"},
        "attributes": {},
        "source_refs": {"origin": "legacy_backfill"},
    }
    variants = await upsert_variants_from_snapshot(
        db, org_id=org_id, product=product, variants_data=[data]
    )
    return variants[0] if variants else None


def _str_or_none(value: Any) -> Optional[str]:
    if value is None:
        return None
    return str(value)


async def refresh_product_denorm_from_snapshot(product: Product, snapshot: Dict[str, Any]) -> None:
    product.brand = snapshot.get("brand") or product.brand
    images = snapshot.get("images")
    if isinstance(images, list):
        if images:
            product.primary_image_url = str(images[0])
        elif snapshot.get("image"):
            product.primary_image_url = str(snapshot.get("image"))
    elif snapshot.get("image"):
        product.primary_image_url = str(snapshot.get("image"))
