"""Price and assortment comparison with currency/pack/variant guards (SW-035).

Never mutates merchant or competitor prices — observation and analysis only.
"""
from __future__ import annotations

import re
import uuid
from decimal import Decimal, InvalidOperation
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.catalog.models import Product, ProductVariant, ProductVersion
from app.modules.competitors.models import CompetitorObservation, CompetitorProduct, ProductMatch


def parse_money(value: Optional[str]) -> Optional[Decimal]:
    if value is None:
        return None
    text = str(value).strip()
    if text == "":
        return None
    # Strip currency symbols / commas
    cleaned = re.sub(r"[^\d.\-]", "", text.replace(",", ""))
    if cleaned in ("", "-", ".", "-."):
        return None
    try:
        return Decimal(cleaned)
    except InvalidOperation:
        return None


def extract_pack_size(text: Optional[str]) -> Optional[str]:
    if not text:
        return None
    m = re.search(r"(\d+(?:\.\d+)?)\s*(oz|ml|l|g|kg|lb|ct|count|pk|pack)\b", text.lower())
    if not m:
        return None
    return f"{m.group(1)}{m.group(2)}"


def currencies_compatible(a: Optional[str], b: Optional[str]) -> bool:
    if not a or not b:
        return False  # unknown currency → do not invent FX conversion
    return a.strip().upper() == b.strip().upper()


def compare_prices(
    merchant_price: Optional[str],
    merchant_currency: Optional[str],
    competitor_price: Optional[str],
    competitor_currency: Optional[str],
    *,
    merchant_pack: Optional[str] = None,
    competitor_pack: Optional[str] = None,
    merchant_variant: Optional[str] = None,
    competitor_variant: Optional[str] = None,
) -> Dict[str, Any]:
    guards: List[str] = []
    mp, cp = parse_money(merchant_price), parse_money(competitor_price)
    if mp is None or cp is None:
        return {
            "comparable": False,
            "reason": "MISSING_PRICE",
            "merchant_price": merchant_price,
            "competitor_price": competitor_price,
            "delta": None,
            "delta_pct": None,
            "guards": ["price_unknown_not_zero"],
        }
    if not currencies_compatible(merchant_currency, competitor_currency):
        return {
            "comparable": False,
            "reason": "CURRENCY_MISMATCH_OR_UNKNOWN",
            "merchant_currency": merchant_currency,
            "competitor_currency": competitor_currency,
            "merchant_price": str(mp),
            "competitor_price": str(cp),
            "delta": None,
            "delta_pct": None,
            "guards": ["no_fx_conversion"],
        }
    if merchant_pack and competitor_pack and merchant_pack != competitor_pack:
        guards.append("pack_size_mismatch")
    if merchant_variant and competitor_variant and merchant_variant != competitor_variant:
        guards.append("variant_mismatch")
    if guards:
        return {
            "comparable": False,
            "reason": "PACK_OR_VARIANT_GUARD",
            "merchant_price": str(mp),
            "competitor_price": str(cp),
            "currency": merchant_currency.upper() if merchant_currency else None,
            "delta": None,
            "delta_pct": None,
            "guards": guards,
            "merchant_pack": merchant_pack,
            "competitor_pack": competitor_pack,
        }
    delta = mp - cp
    delta_pct = float((delta / cp) * 100) if cp != 0 else None
    return {
        "comparable": True,
        "reason": "OK",
        "merchant_price": str(mp),
        "competitor_price": str(cp),
        "currency": merchant_currency.upper() if merchant_currency else None,
        "delta": str(delta),
        "delta_pct": round(delta_pct, 2) if delta_pct is not None else None,
        "position": "higher" if delta > 0 else ("lower" if delta < 0 else "equal"),
        "guards": guards,
    }


async def price_compare_match(
    db: AsyncSession,
    *,
    org_id: uuid.UUID,
    match_id: uuid.UUID,
) -> Dict[str, Any]:
    match = (
        await db.execute(
            select(ProductMatch).where(ProductMatch.id == match_id, ProductMatch.org_id == org_id)
        )
    ).scalar_one_or_none()
    if not match:
        raise LookupError("match_not_found")

    merchant = (
        await db.execute(select(Product).where(Product.id == match.merchant_product_id))
    ).scalar_one_or_none()
    competitor = (
        await db.execute(select(CompetitorProduct).where(CompetitorProduct.id == match.competitor_product_id))
    ).scalar_one_or_none()
    if not merchant or not competitor:
        raise LookupError("product_not_found")

    # Merchant price from primary variant or version snapshot
    m_price = m_currency = m_variant = m_pack = None
    variants = list(
        (
            await db.execute(
                select(ProductVariant)
                .where(ProductVariant.product_id == merchant.id)
                .order_by(ProductVariant.position)
                .limit(1)
            )
        ).scalars().all()
    )
    if variants:
        m_price = variants[0].price
        m_currency = variants[0].currency
        m_variant = variants[0].title or variants[0].sku
    mver = None
    if merchant.current_version_id:
        mver = (
            await db.execute(select(ProductVersion).where(ProductVersion.id == merchant.current_version_id))
        ).scalar_one_or_none()
    if mver and isinstance(mver.source_snapshot, dict):
        snap = mver.source_snapshot
        m_price = m_price if m_price is not None else snap.get("price")
        m_currency = m_currency or snap.get("currency")
        m_pack = extract_pack_size(str(snap.get("title") or ""))

    obs = None
    if competitor.current_observation_id:
        obs = (
            await db.execute(
                select(CompetitorObservation).where(CompetitorObservation.id == competitor.current_observation_id)
            )
        ).scalar_one_or_none()
    c_price = obs.price if obs else None
    c_currency = obs.currency if obs else None
    c_pack = extract_pack_size(competitor.title or "")
    c_variant = competitor.model

    comparison = compare_prices(
        m_price,
        m_currency,
        c_price,
        c_currency,
        merchant_pack=m_pack,
        competitor_pack=c_pack,
        merchant_variant=m_variant,
        competitor_variant=c_variant,
    )
    return {
        "match_id": str(match.id),
        "merchant_product_id": str(merchant.id),
        "competitor_product_id": str(competitor.id),
        "comparison": comparison,
        "mutates_prices": False,
    }


async def assortment_gap(
    db: AsyncSession,
    *,
    org_id: uuid.UUID,
    source_id: Optional[uuid.UUID] = None,
) -> Dict[str, Any]:
    """Competitor SKUs with no HIGH/EXACT merchant match, and merchant SKUs lacking competitor coverage."""
    cq = select(CompetitorProduct).where(CompetitorProduct.org_id == org_id)
    if source_id:
        cq = cq.where(CompetitorProduct.source_id == source_id)
    competitors = list((await db.execute(cq)).scalars().all())
    merchants = list((await db.execute(select(Product).where(Product.org_id == org_id))).scalars().all())

    matches = list(
        (
            await db.execute(select(ProductMatch).where(ProductMatch.org_id == org_id))
        ).scalars().all()
    )
    strong = {"EXACT_MATCH", "HIGH_CONFIDENCE_MATCH"}
    covered_merchant = {m.merchant_product_id for m in matches if m.match_class in strong}
    covered_competitor = {m.competitor_product_id for m in matches if m.match_class in strong}

    competitor_only = [
        {"id": str(c.id), "title": c.title, "brand": c.brand, "sku": c.sku}
        for c in competitors
        if c.id not in covered_competitor
    ]
    merchant_uncovered = [
        {"id": str(p.id), "sku": p.sku, "brand": p.brand}
        for p in merchants
        if p.id not in covered_merchant
    ]
    return {
        "competitor_only_count": len(competitor_only),
        "merchant_uncovered_count": len(merchant_uncovered),
        "competitor_only": competitor_only[:100],
        "merchant_uncovered": merchant_uncovered[:100],
        "note": "Assortment gaps are match-class based; REVIEW_REQUIRED pairs are treated as uncovered.",
    }
