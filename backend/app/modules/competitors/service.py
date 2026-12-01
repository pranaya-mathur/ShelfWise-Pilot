"""Competitor source CRUD, observation ingest, and matching persistence (SW-031–033)."""
from __future__ import annotations

import csv
import hashlib
import io
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlsplit

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.acquisition.domain import DomainPolicyError, build_allowlist
from app.modules.catalog.models import Product, ProductVersion
from app.modules.competitors.matching import ProductSignals, match_products
from app.modules.competitors.models import (
    CompetitorObservation,
    CompetitorProduct,
    CompetitorSource,
    ProductMatch,
)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _fingerprint(payload: Dict[str, Any]) -> str:
    blob = repr(sorted(payload.items())).encode("utf-8")
    return hashlib.sha256(blob).hexdigest()


async def create_source(
    db: AsyncSession,
    *,
    org_id: uuid.UUID,
    name: str,
    website_domain: str,
    seed_url: Optional[str] = None,
    source_config: Optional[Dict[str, Any]] = None,
    categories: Optional[List[str]] = None,
    monitoring_enabled: bool = True,
    monitoring_interval_minutes: Optional[int] = 1440,
    crawl_limits: Optional[Dict[str, Any]] = None,
    retention_days: int = 90,
    created_by: Optional[str] = None,
) -> CompetitorSource:
    seed = seed_url or f"https://{website_domain}/"
    # Validate domain policy reuse (allowlist = seed host + www)
    try:
        build_allowlist(seed)
    except DomainPolicyError as exc:
        raise ValueError(f"{exc.code}: {exc.message}") from exc

    limits = {
        "max_pages": 200,
        "max_products": 500,
        "rate_limit_rps": 1.0,
        **(crawl_limits or {}),
    }
    src = CompetitorSource(
        org_id=org_id,
        name=name,
        website_domain=website_domain.lower(),
        seed_url=seed,
        source_config=source_config or {"mode": "sitemap_or_csv"},
        categories=categories or [],
        monitoring_enabled=monitoring_enabled,
        monitoring_interval_minutes=monitoring_interval_minutes,
        crawl_limits=limits,
        retention_days=retention_days,
        status="ACTIVE",
        created_by=created_by,
    )
    db.add(src)
    await db.flush()
    return src


async def list_sources(db: AsyncSession, org_id: uuid.UUID) -> List[CompetitorSource]:
    result = await db.execute(
        select(CompetitorSource)
        .where(CompetitorSource.org_id == org_id)
        .order_by(CompetitorSource.created_at.desc())
    )
    return list(result.scalars().all())


async def get_source(
    db: AsyncSession, org_id: uuid.UUID, source_id: uuid.UUID
) -> Optional[CompetitorSource]:
    result = await db.execute(
        select(CompetitorSource).where(
            CompetitorSource.id == source_id, CompetitorSource.org_id == org_id
        )
    )
    return result.scalar_one_or_none()


async def update_source(
    db: AsyncSession,
    source: CompetitorSource,
    **fields: Any,
) -> CompetitorSource:
    for key, value in fields.items():
        if value is not None and hasattr(source, key):
            setattr(source, key, value)
    await db.flush()
    return source


def _row_external_key(row: Dict[str, Any], domain: str) -> str:
    for key in ("external_key", "id", "sku", "gtin", "url", "product_url"):
        val = row.get(key)
        if val:
            return f"{domain}:{str(val).strip()}"
    title = (row.get("title") or row.get("name") or "unknown").strip().lower()
    digest = hashlib.sha1(title.encode("utf-8")).hexdigest()[:12]
    return f"{domain}:title:{digest}"


async def upsert_observation_from_row(
    db: AsyncSession,
    *,
    org_id: uuid.UUID,
    source: CompetitorSource,
    row: Dict[str, Any],
    provenance: Optional[Dict[str, Any]] = None,
) -> Tuple[CompetitorProduct, CompetitorObservation]:
    """Idempotent product + observation upsert. Missing fields stay null (unknown ≠ zero)."""
    external_key = _row_external_key(row, source.website_domain)
    result = await db.execute(
        select(CompetitorProduct).where(
            CompetitorProduct.source_id == source.id,
            CompetitorProduct.external_key == external_key,
        )
    )
    product = result.scalar_one_or_none()
    if not product:
        product = CompetitorProduct(
            org_id=org_id,
            source_id=source.id,
            external_key=external_key,
        )
        db.add(product)
        await db.flush()

    product.product_url = row.get("product_url") or row.get("url") or product.product_url
    product.title = row.get("title") or row.get("name") or product.title
    product.brand = row.get("brand") or product.brand
    product.model = row.get("model") or product.model
    product.sku = row.get("sku") or product.sku
    product.gtin = row.get("gtin") or row.get("upc") or row.get("ean") or product.gtin
    product.mpn = row.get("mpn") or product.mpn
    product.category = row.get("category") or product.category

    snapshot = {
        "title": product.title,
        "brand": product.brand,
        "model": product.model,
        "sku": product.sku,
        "gtin": product.gtin,
        "mpn": product.mpn,
        "category": product.category,
        "description": row.get("description"),
        "attributes": row.get("attributes") or row.get("specs") or {},
        "image_urls": row.get("image_urls") or [],
    }
    # Mark incomplete when core identity sparse
    incomplete = not (product.title or product.gtin or product.sku)
    price = row.get("price")
    # Preserve null vs zero: empty string → None; "0" stays "0"
    if price is not None and str(price).strip() == "":
        price = None
    else:
        price = str(price) if price is not None else None

    fp = _fingerprint({**snapshot, "price": price, "currency": row.get("currency")})

    # Deactivate prior current observations
    await db.execute(
        update(CompetitorObservation)
        .where(
            CompetitorObservation.competitor_product_id == product.id,
            CompetitorObservation.is_current.is_(True),
        )
        .values(is_current=False)
    )

    obs = CompetitorObservation(
        org_id=org_id,
        competitor_product_id=product.id,
        source_id=source.id,
        observed_at=_utcnow(),
        snapshot=snapshot,
        price=price,
        currency=row.get("currency"),
        availability=row.get("availability"),
        extraction_confidence=float(row["extraction_confidence"])
        if row.get("extraction_confidence") is not None
        else None,
        content_fingerprint=fp,
        provenance=provenance or {"ingest": "csv"},
        is_current=True,
        incomplete=incomplete,
        failed_extraction=bool(row.get("failed_extraction")),
        error_code=row.get("error_code"),
    )
    db.add(obs)
    await db.flush()
    product.current_observation_id = obs.id
    await db.flush()
    return product, obs


async def ingest_csv_text(
    db: AsyncSession,
    *,
    org_id: uuid.UUID,
    source: CompetitorSource,
    csv_text: str,
) -> Dict[str, Any]:
    reader = csv.DictReader(io.StringIO(csv_text))
    created = 0
    updated = 0
    errors: List[Dict[str, Any]] = []
    for i, row in enumerate(reader):
        try:
            # Normalize keys
            norm = { (k or "").strip().lower(): (v.strip() if isinstance(v, str) else v) for k, v in row.items() }
            before = await db.execute(
                select(CompetitorProduct.id).where(
                    CompetitorProduct.source_id == source.id,
                    CompetitorProduct.external_key == _row_external_key(norm, source.website_domain),
                )
            )
            existed = before.scalar_one_or_none() is not None
            await upsert_observation_from_row(
                db, org_id=org_id, source=source, row=norm, provenance={"ingest": "csv", "row": i}
            )
            if existed:
                updated += 1
            else:
                created += 1
        except Exception as exc:
            errors.append({"row": i, "error": str(exc)[:300]})
    source.last_success_at = _utcnow()
    source.last_error_code = None
    source.last_error_message = None
    await db.flush()
    return {"created": created, "updated": updated, "errors": errors, "rows": created + updated}


async def ingest_rows(
    db: AsyncSession,
    *,
    org_id: uuid.UUID,
    source: CompetitorSource,
    rows: List[Dict[str, Any]],
) -> Dict[str, Any]:
    created = updated = 0
    errors: List[Dict[str, Any]] = []
    for i, row in enumerate(rows):
        try:
            before = await db.execute(
                select(CompetitorProduct.id).where(
                    CompetitorProduct.source_id == source.id,
                    CompetitorProduct.external_key == _row_external_key(row, source.website_domain),
                )
            )
            existed = before.scalar_one_or_none() is not None
            await upsert_observation_from_row(db, org_id=org_id, source=source, row=row)
            if existed:
                updated += 1
            else:
                created += 1
        except Exception as exc:
            errors.append({"row": i, "error": str(exc)[:300]})
    source.last_success_at = _utcnow()
    await db.flush()
    return {"created": created, "updated": updated, "errors": errors, "rows": created + updated}


def _product_to_signals(product: Product, version: Optional[ProductVersion] = None) -> ProductSignals:
    snap: Dict[str, Any] = {}
    if version and isinstance(version.source_snapshot, dict):
        snap = version.source_snapshot
    attrs = snap.get("attributes") or snap.get("specs") or {}
    if not isinstance(attrs, dict):
        attrs = {}
    return ProductSignals(
        title=snap.get("title") or snap.get("name") or product.sku,
        brand=product.brand or snap.get("brand"),
        model=snap.get("model") or attrs.get("model"),
        sku=product.sku or snap.get("sku"),
        gtin=snap.get("gtin") or snap.get("barcode") or snap.get("upc") or attrs.get("gtin"),
        mpn=snap.get("mpn") or attrs.get("mpn"),
        category=product.category or snap.get("category"),
        attributes=attrs,
    )


def _competitor_to_signals(cp: CompetitorProduct, obs: Optional[CompetitorObservation]) -> ProductSignals:
    attrs = {}
    if obs and isinstance(obs.snapshot, dict):
        attrs = obs.snapshot.get("attributes") or {}
    return ProductSignals(
        title=cp.title,
        brand=cp.brand,
        model=cp.model,
        sku=cp.sku,
        gtin=cp.gtin,
        mpn=cp.mpn,
        category=cp.category,
        attributes=attrs if isinstance(attrs, dict) else {},
    )


async def run_matching(
    db: AsyncSession,
    *,
    org_id: uuid.UUID,
    merchant_product_ids: Optional[List[uuid.UUID]] = None,
    competitor_product_ids: Optional[List[uuid.UUID]] = None,
    source_id: Optional[uuid.UUID] = None,
) -> Dict[str, Any]:
    mq = select(Product).where(Product.org_id == org_id)
    if merchant_product_ids:
        mq = mq.where(Product.id.in_(merchant_product_ids))
    merchants = list((await db.execute(mq)).scalars().all())

    version_ids = [m.current_version_id for m in merchants if m.current_version_id]
    version_map: Dict[uuid.UUID, ProductVersion] = {}
    if version_ids:
        vrows = (
            await db.execute(select(ProductVersion).where(ProductVersion.id.in_(version_ids)))
        ).scalars().all()
        version_map = {v.id: v for v in vrows}

    cq = select(CompetitorProduct).where(CompetitorProduct.org_id == org_id)
    if competitor_product_ids:
        cq = cq.where(CompetitorProduct.id.in_(competitor_product_ids))
    if source_id:
        cq = cq.where(CompetitorProduct.source_id == source_id)
    competitors = list((await db.execute(cq)).scalars().all())

    # Prefetch current observations
    obs_map: Dict[uuid.UUID, CompetitorObservation] = {}
    if competitors:
        obs_ids = [c.current_observation_id for c in competitors if c.current_observation_id]
        if obs_ids:
            obs_rows = (
                await db.execute(select(CompetitorObservation).where(CompetitorObservation.id.in_(obs_ids)))
            ).scalars().all()
            obs_map = {o.competitor_product_id: o for o in obs_rows}

    written = 0
    review = 0
    for merchant in merchants:
        ver = version_map.get(merchant.current_version_id) if merchant.current_version_id else None
        msig = _product_to_signals(merchant, ver)
        for comp in competitors:
            csig = _competitor_to_signals(comp, obs_map.get(comp.id))
            result = match_products(msig, csig)
            existing = (
                await db.execute(
                    select(ProductMatch).where(
                        ProductMatch.org_id == org_id,
                        ProductMatch.merchant_product_id == merchant.id,
                        ProductMatch.competitor_product_id == comp.id,
                    )
                )
            ).scalar_one_or_none()
            if existing and existing.human_decision in ("CONFIRM", "REJECT"):
                continue  # respect human lock
            if existing:
                existing.match_class = result.match_class
                existing.score = result.score
                existing.method = result.method
                existing.confidence = result.confidence
                existing.matched_identifiers = result.matched_identifiers
                existing.supporting_attributes = result.supporting_attributes
                existing.contradictory_attributes = result.contradictory_attributes
                existing.algorithm_version = result.algorithm_version
            else:
                db.add(
                    ProductMatch(
                        org_id=org_id,
                        merchant_product_id=merchant.id,
                        competitor_product_id=comp.id,
                        match_class=result.match_class,
                        score=result.score,
                        method=result.method,
                        confidence=result.confidence,
                        matched_identifiers=result.matched_identifiers,
                        supporting_attributes=result.supporting_attributes,
                        contradictory_attributes=result.contradictory_attributes,
                        algorithm_version=result.algorithm_version,
                    )
                )
            written += 1
            if result.match_class == "REVIEW_REQUIRED":
                review += 1
    await db.flush()
    return {
        "merchant_count": len(merchants),
        "competitor_count": len(competitors),
        "matches_written": written,
        "review_required": review,
    }


async def apply_match_decision(
    db: AsyncSession,
    *,
    org_id: uuid.UUID,
    match_id: uuid.UUID,
    decision: str,
    actor: str,
    override_class: Optional[str] = None,
    note: Optional[str] = None,
) -> ProductMatch:
    match = (
        await db.execute(
            select(ProductMatch).where(ProductMatch.id == match_id, ProductMatch.org_id == org_id)
        )
    ).scalar_one_or_none()
    if not match:
        raise LookupError("match_not_found")
    match.human_decision = decision
    match.human_note = note
    match.decided_by = actor
    match.decided_at = _utcnow()
    if decision == "CONFIRM":
        if match.match_class in ("NO_MATCH", "REVIEW_REQUIRED"):
            match.match_class = "HIGH_CONFIDENCE_MATCH"
    elif decision == "REJECT":
        match.match_class = "NO_MATCH"
    elif decision == "OVERRIDE" and override_class:
        match.match_class = override_class
    await db.flush()
    return match


def seed_url_host_allowed(seed_url: str, website_domain: str) -> bool:
    """Ensure crawl seed stays on the configured competitor domain allowlist."""
    try:
        allowed = build_allowlist(seed_url)
    except DomainPolicyError:
        return False
    host = website_domain.lower().rstrip(".")
    return host in allowed or f"www.{host}" in allowed or host.startswith("www.") and host[4:] in allowed
