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
    "gross_sales",
    "net_sales",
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
    from app.modules.catalog.models import Store
    from app.modules.commercial.credentials import seal_config
    from app.modules.identity.tenancy import require_optional_store_for_org

    if connector_type not in CONNECTOR_TYPES:
        raise ValueError(f"connector_type must be one of {CONNECTOR_TYPES}")
    await require_optional_store_for_org(db, org_id, store_id)
    if store_id:
        store = (
            await db.execute(select(Store).where(Store.id == store_id, Store.org_id == org_id))
        ).scalar_one_or_none()
        if not store:
            raise ValueError("store_not_authorized")
    sealed = seal_config(config or {})
    caps = detect_capabilities(connector_type, sealed)
    src = CommercialSource(
        org_id=org_id,
        store_id=store_id,
        name=name,
        connector_type=connector_type,
        config=sealed,
        capabilities=caps,
        status="ACTIVE" if caps.get("available") else "NEEDS_CREDENTIALS",
        created_by=created_by,
    )
    db.add(src)
    await db.flush()
    return src


async def update_source_config(
    db: AsyncSession,
    *,
    org_id: uuid.UUID,
    source_id: uuid.UUID,
    config: Dict[str, Any],
) -> CommercialSource:
    from app.modules.commercial.credentials import seal_config

    src = await get_source(db, org_id, source_id)
    if not src:
        raise LookupError("source_not_found")
    merged = dict(src.config or {})
    # Drop previous ciphertext for keys being rotated.
    for key, value in (config or {}).items():
        merged.pop(f"{key}_enc", None)
        merged[key] = value
    src.config = seal_config(merged)
    src.capabilities = detect_capabilities(src.connector_type, src.config)
    if src.capabilities.get("available"):
        src.status = "ACTIVE"
        src.last_error = None
    await db.flush()
    return src


async def disconnect_source(
    db: AsyncSession,
    *,
    org_id: uuid.UUID,
    source_id: uuid.UUID,
) -> CommercialSource:
    from app.modules.commercial.credentials import SENSITIVE_KEYS

    src = await get_source(db, org_id, source_id)
    if not src:
        raise LookupError("source_not_found")
    cfg = dict(src.config or {})
    for key in SENSITIVE_KEYS:
        cfg.pop(key, None)
        cfg.pop(f"{key}_enc", None)
    cfg["credentials_encrypted"] = False
    cfg["disconnected"] = True
    src.config = cfg
    src.status = "DISCONNECTED"
    src.last_error = None
    src.capabilities = detect_capabilities(src.connector_type, src.config)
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
    use_mock: bool = False,
    allow_contract_mock: bool = False,
) -> Dict[str, Any]:
    """Sync commercial metrics.

    Live path never injects fixture rows into merchant analytics.
    ``allow_contract_mock=True`` is for automated contract tests only.
    """
    caps = detect_capabilities(source.connector_type, source.config)
    source.capabilities = caps
    if source.connector_type in ("csv", "xlsx"):
        return {"status": "awaiting_upload", "capabilities": caps}

    rows: List[Dict[str, Any]] = []
    mode = "live"
    live_validated = False
    meta: Dict[str, Any] = {}

    try:
        if source.connector_type == "shopify_orders":
            rows, mode, live_validated, meta = await _sync_shopify_orders(
                db, org_id=org_id, source=source, allow_contract_mock=allow_contract_mock or use_mock
            )
        elif source.connector_type == "ga4":
            rows, mode, live_validated, meta = await _sync_ga4(
                source, allow_contract_mock=allow_contract_mock or use_mock
            )
        elif source.connector_type == "gsc":
            rows, mode, live_validated, meta = await _sync_gsc(
                source, allow_contract_mock=allow_contract_mock or use_mock
            )
        else:
            return {"status": "unsupported", "capabilities": caps, "live_validated": False}
    except PermissionError as exc:
        source.status = "NEEDS_CREDENTIALS"
        source.last_error = str(exc)[:2000]
        return {
            "status": "insufficient_permission",
            "capabilities": caps,
            "live_validated": False,
            "blocker": str(exc),
            "mode": "blocked",
        }
    except RuntimeError as exc:
        msg = str(exc)
        if msg.startswith("NOT_CONFIGURED") and not (allow_contract_mock or use_mock):
            source.status = "NEEDS_CREDENTIALS"
            source.last_error = msg[:2000]
            return {
                "status": "needs_credentials",
                "capabilities": caps,
                "live_validated": False,
                "blocker": msg,
                "mode": "blocked",
            }
        if allow_contract_mock or use_mock:
            rows, mode, live_validated, meta = _contract_mock_rows(source.connector_type)
        else:
            source.last_error = msg[:2000]
            raise

    if mode == "contract_mock" and not (allow_contract_mock or use_mock):
        return {
            "status": "refused_mock_injection",
            "capabilities": caps,
            "live_validated": False,
            "blocker": "Refusing to inject mock rows into merchant analytics",
        }

    result = await upsert_metrics_from_rows(db, org_id=org_id, source=source, rows=rows)
    result["live_validated"] = live_validated
    result["mode"] = mode
    result["capabilities"] = caps
    result["meta"] = meta
    return result


def _contract_mock_rows(connector_type: str) -> tuple:
    if connector_type == "shopify_orders":
        return mock_shopify_orders_rows(), "contract_mock", False, {"note": "contract fixture only"}
    if connector_type == "ga4":
        return mock_ga4_rows(), "contract_mock", False, {"note": "contract fixture only"}
    if connector_type == "gsc":
        return mock_gsc_rows(), "contract_mock", False, {"note": "contract fixture only"}
    return [], "contract_mock", False, {}


async def _working_config(source: CommercialSource) -> Dict[str, Any]:
    from app.modules.commercial.credentials import migrate_plaintext_config, unseal_config

    sealed = migrate_plaintext_config(source.config or {})
    if sealed is not source.config:
        source.config = sealed
    return unseal_config(sealed)


async def _sync_shopify_orders(
    db: AsyncSession,
    *,
    org_id: uuid.UUID,
    source: CommercialSource,
    allow_contract_mock: bool,
) -> tuple:
    from app.modules.catalog.models import Store
    from app.modules.commercial.credentials import canonicalize_shop_domain
    from app.modules.commercial.shopify_orders import fetch_live_order_metric_rows
    from app.modules.delivery.shopify.crypto import decrypt_token

    cfg = await _working_config(source)
    shop_domain = cfg.get("shop_domain")
    token = cfg.get("access_token")
    if source.store_id:
        store = (
            await db.execute(
                select(Store).where(Store.id == source.store_id, Store.org_id == org_id)
            )
        ).scalar_one_or_none()
        if not store:
            raise PermissionError("Linked store is not authorized for this organization")
        shop_domain = shop_domain or store.external_store_id
        if store.encrypted_credentials_ref:
            try:
                token = token or decrypt_token(store.encrypted_credentials_ref)
            except Exception:
                # Do not log ciphertext or token material.
                token = token
    try:
        shop_domain = canonicalize_shop_domain(shop_domain) if shop_domain else None
    except ValueError as exc:
        raise RuntimeError(f"NOT_CONFIGURED: {exc}") from exc
    if not shop_domain or not token:
        if allow_contract_mock:
            return _contract_mock_rows("shopify_orders")
        raise RuntimeError("NOT_CONFIGURED: shop_domain and access_token (or linked store) required")
    try:
        live = await fetch_live_order_metric_rows(
            shop_domain=shop_domain,
            access_token=token,
            created_after=cfg.get("created_after"),
            created_before=cfg.get("created_before"),
            max_pages=int(cfg.get("max_pages") or 20),
        )
        meta = live.get("meta") or {}
        if meta.get("truncated") or meta.get("pagination_complete") is False:
            meta["completeness"] = "partial"
            meta["limitation"] = "Upstream pagination truncated; period is not complete"
        return live["rows"], live["mode"], True, meta
    except PermissionError:
        raise
    except Exception as exc:
        if allow_contract_mock:
            rows, mode, live_validated, meta = _contract_mock_rows("shopify_orders")
            meta = {**meta, "fallback_reason": type(exc).__name__}
            return rows, mode, live_validated, meta
        raise RuntimeError(f"shopify_orders_sync_failed:{type(exc).__name__}") from exc


async def _sync_ga4(source: CommercialSource, *, allow_contract_mock: bool) -> tuple:
    from app.modules.commercial import ga4 as ga4_mod

    try:
        live = await ga4_mod.fetch_ga4_metric_rows(await _working_config(source))
        meta = live.get("meta") or {}
        if meta.get("sampled") or meta.get("truncated"):
            meta["completeness"] = "partial"
        return live["rows"], live["mode"], True, meta
    except Exception as exc:
        if allow_contract_mock:
            rows, mode, live_validated, meta = _contract_mock_rows("ga4")
            meta = {**meta, "fallback_reason": type(exc).__name__}
            return rows, mode, live_validated, meta
        raise


async def _sync_gsc(source: CommercialSource, *, allow_contract_mock: bool) -> tuple:
    from app.modules.commercial import gsc as gsc_mod

    try:
        live = await gsc_mod.fetch_gsc_metric_rows(await _working_config(source))
        meta = live.get("meta") or {}
        if meta.get("truncated") or meta.get("row_limit_reached"):
            meta["completeness"] = "partial"
        return live["rows"], live["mode"], True, meta
    except Exception as exc:
        if allow_contract_mock:
            rows, mode, live_validated, meta = _contract_mock_rows("gsc")
            meta = {**meta, "fallback_reason": type(exc).__name__}
            return rows, mode, live_validated, meta
        raise
