"""Visual asset retrieval, analysis, duplicates, OCR evidence (SW-037–042)."""
from __future__ import annotations

import base64
import uuid
from typing import Any, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.catalog.models import Product, ProductVersion
from app.modules.knowledge import evidence as evidence_svc
from app.modules.visual.consistency import assess_consistency, build_recommendations
from app.modules.visual.models import DuplicateImageGroup, ImageAsset, VisualAnalysis
from app.modules.visual.ocr import run_ocr
from app.modules.visual.quality import analyze_image_bytes, hamming_distance


async def register_asset_from_bytes(
    db: AsyncSession,
    *,
    org_id: uuid.UUID,
    data: bytes,
    product_id: Optional[uuid.UUID] = None,
    source_url: Optional[str] = None,
    meta: Optional[Dict[str, Any]] = None,
) -> ImageAsset:
    analysis = analyze_image_bytes(data)
    asset = ImageAsset(
        org_id=org_id,
        product_id=product_id,
        source_url=source_url,
        content_hash=analysis["content_hash"],
        perceptual_hash=analysis.get("perceptual_hash"),
        width=analysis.get("width"),
        height=analysis.get("height"),
        format=analysis.get("format"),
        byte_size=analysis.get("byte_size"),
        status="READY",
        meta={**(meta or {}), "preview_b64_len": len(data)},
    )
    db.add(asset)
    await db.flush()
    return asset


async def register_asset_from_url(
    db: AsyncSession,
    *,
    org_id: uuid.UUID,
    url: str,
    product_id: Optional[uuid.UUID] = None,
) -> ImageAsset:
    """SSRF-safe image fetch via SafeHttpFetcher."""
    from app.modules.catalog.url_ingestion.fetcher import FetchError, SafeHttpFetcher

    try:
        result = await SafeHttpFetcher.fetch_resource(
            url,
            max_bytes=min(getattr(SafeHttpFetcher, "MAX_BYTES", 5_000_000), 8_000_000),
            allowed_content_types=(
                "image/",
                "application/octet-stream",
            ),
        )
        data = getattr(result, "content", b"") or b""
        if not data:
            raise FetchError("empty_body")
        return await register_asset_from_bytes(
            db, org_id=org_id, data=data, product_id=product_id, source_url=url
        )
    except Exception as exc:
        asset = ImageAsset(
            org_id=org_id,
            product_id=product_id,
            source_url=url,
            status="FETCH_FAILED",
            fetch_error=str(exc)[:500],
        )
        db.add(asset)
        await db.flush()
        return asset


async def analyze_asset(
    db: AsyncSession,
    *,
    org_id: uuid.UUID,
    asset_id: uuid.UUID,
    image_bytes: Optional[bytes] = None,
    fixture_ocr_text: Optional[str] = None,
) -> VisualAnalysis:
    asset = (
        await db.execute(
            select(ImageAsset).where(ImageAsset.id == asset_id, ImageAsset.org_id == org_id)
        )
    ).scalar_one_or_none()
    if not asset:
        raise LookupError("asset_not_found")

    if image_bytes:
        quality = analyze_image_bytes(image_bytes)
        asset.width = quality.get("width")
        asset.height = quality.get("height")
        asset.format = quality.get("format")
        asset.byte_size = quality.get("byte_size")
        asset.content_hash = quality.get("content_hash")
        asset.perceptual_hash = quality.get("perceptual_hash")
        asset.status = "READY"
        ocr = run_ocr(image_bytes, fixture_text=fixture_ocr_text)
    else:
        # Re-score from stored dimensions when bytes unavailable
        quality = {
            "quality_score": None,
            "metrics": {"note": "bytes_not_provided"},
            "issues": ["BYTES_UNAVAILABLE"] if asset.status != "READY" else [],
            "perceptual_hash": asset.perceptual_hash,
        }
        ocr = run_ocr(b"", fixture_text=fixture_ocr_text) if fixture_ocr_text is not None else {
            "text": "",
            "engine": "skipped",
            "error": None,
            "candidates": [],
        }

    catalog_snap: Dict[str, Any] = {}
    if asset.product_id:
        product = (
            await db.execute(select(Product).where(Product.id == asset.product_id))
        ).scalar_one_or_none()
        if product and product.current_version_id:
            ver = (
                await db.execute(
                    select(ProductVersion).where(ProductVersion.id == product.current_version_id)
                )
            ).scalar_one_or_none()
            if ver and isinstance(ver.source_snapshot, dict):
                catalog_snap = dict(ver.source_snapshot)
                catalog_snap.setdefault("brand", product.brand)
                catalog_snap.setdefault("sku", product.sku)

    consistency = assess_consistency(
        catalog_snapshot=catalog_snap,
        ocr_candidates=ocr.get("candidates") or [],
        quality_issues=quality.get("issues") or [],
    )
    recs = build_recommendations(
        consistency_outcome=consistency["outcome"],
        quality_issues=quality.get("issues") or [],
        ocr_candidates=ocr.get("candidates") or [],
    )

    analysis = VisualAnalysis(
        org_id=org_id,
        image_asset_id=asset.id,
        product_id=asset.product_id,
        quality_score=quality.get("quality_score"),
        quality_metrics=quality.get("metrics") or {},
        ocr_text=ocr.get("text") or None,
        ocr_candidates=ocr.get("candidates") or [],
        consistency_outcome=consistency["outcome"],
        consistency_detail=consistency.get("detail") or {},
        recommendations=recs,
    )
    db.add(analysis)
    await db.flush()

    # Promote OCR candidates into evidence conflict workflow (candidate status via evidence service)
    if asset.product_id and ocr.get("candidates"):
        for cand in ocr["candidates"][:20]:
            try:
                await evidence_svc.add_evidence(
                    db,
                    org_id=org_id,
                    product_id=asset.product_id,
                    attribute=str(cand["attribute"]),
                    value=str(cand["value"]),
                    source_type="ocr",
                    source_ref=f"image_asset:{asset.id}",
                    quote=str(cand.get("quote") or "")[:500],
                    created_by="visual.ocr",
                    commit=False,
                )
            except Exception:
                # Conflicts / validation should not fail the analysis
                continue

    return analysis


async def find_duplicates(
    db: AsyncSession,
    *,
    org_id: uuid.UUID,
    threshold: int = 8,
) -> List[DuplicateImageGroup]:
    assets = list(
        (
            await db.execute(
                select(ImageAsset).where(
                    ImageAsset.org_id == org_id,
                    ImageAsset.perceptual_hash.isnot(None),
                    ImageAsset.status == "READY",
                )
            )
        ).scalars().all()
    )
    used = set()
    groups: List[DuplicateImageGroup] = []
    for i, a in enumerate(assets):
        if a.id in used or not a.perceptual_hash:
            continue
        members = [str(a.id)]
        used.add(a.id)
        for b in assets[i + 1 :]:
            if b.id in used or not b.perceptual_hash:
                continue
            dist = hamming_distance(a.perceptual_hash, b.perceptual_hash)
            if dist is not None and dist <= threshold:
                members.append(str(b.id))
                used.add(b.id)
        if len(members) > 1:
            grp = DuplicateImageGroup(
                org_id=org_id,
                perceptual_hash=a.perceptual_hash,
                member_asset_ids=members,
                distance_threshold=threshold,
            )
            db.add(grp)
            groups.append(grp)
    await db.flush()
    return groups


def decode_data_url(data_url: str) -> bytes:
    if "," in data_url and data_url.startswith("data:"):
        return base64.b64decode(data_url.split(",", 1)[1])
    return base64.b64decode(data_url)
