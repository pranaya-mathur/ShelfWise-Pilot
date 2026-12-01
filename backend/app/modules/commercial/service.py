"""Commercial source CRUD + idempotent metric ingest (SW-043–046)."""
from __future__ import annotations

import csv
import io
import uuid
from datetime import date, datetime, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.catalog.models import Product
from app.modules.commercial.connectors import (
    detect_capabilities,
    mock_ga4_rows,
    mock_gsc_rows,
    mock_shopify_orders_rows,
)
from app.modules.commercial.models import (
    CONNECTOR_TYPES,
    CommercialImportJob,
    CommercialSource,
    ProductPerformanceRecord,
)

METRIC_FIELDS = (
    "revenue",
    "orders",
    "units",
    "sessions",
    "users",
    "conversions",
    "conversion_rate",
    "clicks",
    "impressions",
    "ctr",
    "position",
)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _parse_date(value: Any) -> date:
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    text = str(value).strip()[:10]
    return date.fromisoformat(text)


def _metric_payload(raw: Any) -> tuple[Optional[float], bool]:
    """Return (value, is_zero). Empty/missing → (None, False); literal 0 → (0.0, True)."""
    if raw is None:
        return None, False
    if isinstance(raw, str) and raw.strip() == "":
        return None, False
    try:
        val = float(raw)
    except (TypeError, ValueError):
        return None, False
    if val == 0.0:
        return 0.0, True
    return val, False


async def create_source(
    db: AsyncSession,
    *,
    org_id: uuid.UUID,
    name: str,
    connector_type: str = "csv",
    config: Optional[Dict[str, Any]] = None,
    store_id: Optional[uuid.UUID] = None,
    created_by: Optional[str] = None,
) -> CommercialSource:
    if connector_type not in CONNECTOR_TYPES:
        raise ValueError(f"connector_type must be one of {CONNECTOR_TYPES}")
    caps = detect_capabilities(connector_type, config)
    src = CommercialSource(
        org_id=org_id,
        store_id=store_id,
        name=name,
        connector_type=connector_type,
        config=config or {},
        capabilities=caps,
        status="ACTIVE" if caps.get("available") else "NEEDS_CREDENTIALS",
        created_by=created_by,
    )
    db.add(src)
    await db.flush()
    return src


async def list_sources(db: AsyncSession, org_id: uuid.UUID) -> List[CommercialSource]:
    return list(
        (
            await db.execute(
                select(CommercialSource)
                .where(CommercialSource.org_id == org_id)
                .order_by(CommercialSource.created_at.desc())
            )
        ).scalars().all()
    )


async def get_source(db: AsyncSession, org_id: uuid.UUID, source_id: uuid.UUID) -> Optional[CommercialSource]:
    return (
        await db.execute(
            select(CommercialSource).where(
                CommercialSource.id == source_id, CommercialSource.org_id == org_id
            )
        )
    ).scalar_one_or_none()


async def _resolve_product_id(
    db: AsyncSession,
    org_id: uuid.UUID,
    row: Dict[str, Any],
) -> tuple[Optional[uuid.UUID], Optional[str]]:
    pid = row.get("product_id")
    if pid:
        try:
            return uuid.UUID(str(pid)), None
        except ValueError:
            pass
    sku = row.get("sku") or row.get("external_product_key")
    if sku:
        product = (
            await db.execute(
                select(Product).where(Product.org_id == org_id, Product.sku == str(sku)).limit(1)
            )
        ).scalar_one_or_none()
        if product:
            return product.id, str(sku)
        return None, str(sku)
    return None, row.get("external_product_key")


async def upsert_metrics_from_rows(
    db: AsyncSession,
    *,
    org_id: uuid.UUID,
    source: CommercialSource,
    rows: List[Dict[str, Any]],
    idempotency_key: Optional[str] = None,
) -> Dict[str, Any]:
    job = CommercialImportJob(
        org_id=org_id,
        source_id=source.id,
        status="PROCESSING",
        idempotency_key=idempotency_key,
    )
    db.add(job)
    await db.flush()

    upserted = skipped = 0
    errors: List[Dict[str, Any]] = []
    for i, row in enumerate(rows):
        try:
            metric_date = _parse_date(row.get("metric_date") or row.get("date"))
        except Exception as exc:
            errors.append({"row": i, "error": f"bad_date:{exc}"})
            skipped += 1
            continue
        product_id, external_key = await _resolve_product_id(db, org_id, row)
        currency = row.get("currency")
        for name in METRIC_FIELDS:
            if name not in row:
                continue
            value, is_zero = _metric_payload(row.get(name))
            # Skip entirely missing metrics; allow explicit zeros
            if value is None and not is_zero:
                # distinguish: key present with empty → null record? Plan: zero vs null
                if row.get(name) is None or (isinstance(row.get(name), str) and row.get(name).strip() == ""):
                    # persist null as unknown only when key explicitly present as empty string
                    if isinstance(row.get(name), str) and row.get(name).strip() == "":
                        value, is_zero = None, False
                    else:
                        continue
                else:
                    continue

            existing = (
                await db.execute(
                    select(ProductPerformanceRecord).where(
                        ProductPerformanceRecord.org_id == org_id,
                        ProductPerformanceRecord.source_id == source.id,
                        ProductPerformanceRecord.product_id == product_id,
                        ProductPerformanceRecord.metric_date == metric_date,
                        ProductPerformanceRecord.metric_name == name,
                    )
                )
            ).scalar_one_or_none()
            # Also match by external key when product_id is null
            if existing is None and product_id is None and external_key:
                existing = (
                    await db.execute(
                        select(ProductPerformanceRecord).where(
                            ProductPerformanceRecord.org_id == org_id,
                            ProductPerformanceRecord.source_id == source.id,
                            ProductPerformanceRecord.external_product_key == external_key,
                            ProductPerformanceRecord.metric_date == metric_date,
                            ProductPerformanceRecord.metric_name == name,
                        )
                    )
                ).scalar_one_or_none()

            if existing:
                existing.metric_value = value
                existing.is_zero = is_zero
                existing.currency = currency
                existing.provenance = {"row": i, "idempotent": True}
            else:
                db.add(
                    ProductPerformanceRecord(
                        org_id=org_id,
                        source_id=source.id,
                        product_id=product_id,
                        external_product_key=external_key,
                        metric_date=metric_date,
                        metric_name=name,
                        metric_value=value,
                        is_zero=is_zero,
                        currency=currency,
                        provenance={"row": i},
                    )
                )
            upserted += 1
        job.rows_seen += 1

    job.rows_upserted = upserted
    job.rows_skipped = skipped
    job.error_summary = {"errors": errors[:50]}
    job.status = "COMPLETED"
    source.last_sync_at = _utcnow()
    source.last_error = None
    await db.flush()
    return {
        "job_id": str(job.id),
        "rows_seen": job.rows_seen,
        "metrics_upserted": upserted,
        "rows_skipped": skipped,
        "errors": errors[:20],
    }


async def ingest_csv_text(
    db: AsyncSession,
    *,
    org_id: uuid.UUID,
    source: CommercialSource,
    csv_text: str,
    idempotency_key: Optional[str] = None,
) -> Dict[str, Any]:
    reader = csv.DictReader(io.StringIO(csv_text))
    rows = []
    for row in reader:
        rows.append({(k or "").strip().lower(): (v.strip() if isinstance(v, str) else v) for k, v in row.items()})
    return await upsert_metrics_from_rows(
        db, org_id=org_id, source=source, rows=rows, idempotency_key=idempotency_key
    )


async def sync_connector(
    db: AsyncSession,
    *,
    org_id: uuid.UUID,
    source: CommercialSource,
    use_mock: bool = True,
) -> Dict[str, Any]:
    caps = detect_capabilities(source.connector_type, source.config)
    source.capabilities = caps
    if source.connector_type in ("csv", "xlsx"):
        return {"status": "awaiting_upload", "capabilities": caps}
    if not caps.get("available") and not use_mock:
        source.status = "NEEDS_CREDENTIALS"
        return {"status": "needs_credentials", "capabilities": caps, "live_validated": False}
    # Contract mocks only — live NOT VALIDATED
    if source.connector_type == "shopify_orders":
        rows = mock_shopify_orders_rows()
    elif source.connector_type == "ga4":
        rows = mock_ga4_rows()
    elif source.connector_type == "gsc":
        rows = mock_gsc_rows()
    else:
        rows = []
    result = await upsert_metrics_from_rows(db, org_id=org_id, source=source, rows=rows)
    result["live_validated"] = False
    result["mode"] = "contract_mock"
    result["capabilities"] = caps
    return result
