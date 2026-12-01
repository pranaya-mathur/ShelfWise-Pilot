#!/usr/bin/env python
"""Phase 3 Advanced Intelligence synthetic E2E (23 steps).

Uses in-memory SQLite + FastAPI. Never claims live Shopify/GA4/GSC/embedding validation.
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))
os.environ.setdefault("ENVIRONMENT", "local")


class Recorder:
    def __init__(self) -> None:
        self.steps: List[Dict[str, Any]] = []
        self._t = time.perf_counter()

    def check(self, name: str, ok: bool, detail: Any = "") -> bool:
        now = time.perf_counter()
        self.steps.append(
            {"step": name, "ok": bool(ok), "detail": str(detail)[:400], "seconds": round(now - self._t, 3)}
        )
        self._t = now
        return bool(ok)

    @property
    def passed(self) -> bool:
        return all(s["ok"] for s in self.steps)


async def run_e2e(db_url: str = "sqlite+aiosqlite:///:memory:") -> Dict[str, Any]:
    from httpx import ASGITransport, AsyncClient
    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
    from sqlalchemy.pool import StaticPool

    from app.core.database import Base, get_async_db
    from app.main import app
    from app.modules.identity.dependencies import get_current_org_id
    from app.modules.identity.models import Organization
    from app.modules.catalog.models import Product, ProductVersion, Store

    engine = create_async_engine(db_url, connect_args={"check_same_thread": False}, poolclass=StaticPool)
    sf = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    org_id = uuid.uuid4()
    store_id = uuid.uuid4()
    product_id = uuid.uuid4()
    async with sf() as db:
        db.add(Organization(id=org_id, name="AdvIntel Demo", status="active", plan="enterprise"))
        db.add(Store(id=store_id, org_id=org_id, platform="csv", external_store_id="demo"))
        prod = Product(id=product_id, org_id=org_id, store_id=store_id, sku="ADV-1", brand="Acme", latest_quality_score=55.0, latest_issue_count=2)
        db.add(prod)
        await db.flush()
        ver = ProductVersion(
            id=uuid.uuid4(),
            product_id=product_id,
            version_seq=1,
            source_snapshot={"title": "Acme Pro Widget", "brand": "Acme", "gtin": "0123456789012", "price": "20.00", "currency": "USD", "description": "Demo"},
            checksum="a" * 64,
        )
        db.add(ver)
        await db.flush()
        prod.current_version_id = ver.id
        await db.commit()

    async def override_db():
        async with sf() as session:
            yield session

    async def override_org():
        return org_id

    app.dependency_overrides[get_async_db] = override_db
    app.dependency_overrides[get_current_org_id] = override_org
    rec = Recorder()

    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            # 1-5 competitor
            r = await client.post("/v1/competitors/sources", json={"name": "Rival", "website_domain": "rival.example.com"})
            rec.check("01_create_competitor_source", r.status_code == 201, r.text)
            src_id = r.json()["id"] if r.status_code == 201 else None

            r = await client.post(
                f"/v1/competitors/sources/{src_id}/ingest-rows",
                json={"rows": [{"title": "Acme Pro Widget", "brand": "Acme", "gtin": "123456789012", "price": "18.00", "currency": "USD"}]},
            )
            rec.check("02_ingest_competitor_rows", r.status_code == 200 and r.json().get("created", 0) >= 1, r.text)

            r = await client.post("/v1/competitors/matches/run", json={"source_id": src_id})
            rec.check("03_run_matching", r.status_code == 200 and r.json().get("matches_written", 0) >= 1, r.text)

            matches = (await client.get("/v1/competitors/matches")).json()
            mid = matches[0]["id"] if matches else None
            rec.check("04_list_matches", bool(mid), matches)

            r = await client.get(f"/v1/competitors/matches/{mid}/benchmark?rule_set_version=v1.0.0")
            rec.check("05_benchmark", r.status_code == 200 and "coverage_disclosure" in r.json(), r.text)

            r = await client.get(f"/v1/competitors/matches/{mid}/price-compare")
            rec.check("06_price_compare", r.status_code == 200 and r.json().get("mutates_prices") is False, r.text)

            r = await client.get("/v1/competitors/assortment-gaps")
            rec.check("07_assortment_gaps", r.status_code == 200, r.text)

            # re-ingest for change scan
            await client.post(
                f"/v1/competitors/sources/{src_id}/ingest-rows",
                json={"rows": [{"title": "Acme Pro Widget", "brand": "Acme", "gtin": "123456789012", "price": "17.00", "currency": "USD"}]},
            )
            r = await client.post(f"/v1/competitors/sources/{src_id}/scan-changes")
            rec.check("08_scan_competitor_changes", r.status_code == 200 and r.json().get("changed", 0) >= 1, r.text)

            # 9-13 visual
            fixtures = BACKEND_DIR / "tests" / "fixtures" / "visual"
            png = (fixtures / "product_ok.png").read_bytes()
            r = await client.post(
                f"/v1/visual/assets/upload?product_id={product_id}",
                files={"file": ("product_ok.png", png, "image/png")},
            )
            rec.check("09_upload_image", r.status_code == 200 and r.json().get("perceptual_hash"), r.text)
            asset_id = r.json()["id"] if r.status_code == 200 else None

            import base64

            b64 = base64.b64encode(png).decode()
            ocr_text = (fixtures / "ocr_fixture.txt").read_text()
            r = await client.post(
                f"/v1/visual/assets/{asset_id}/analyze",
                json={"image_base64": b64, "fixture_ocr_text": ocr_text},
            )
            rec.check("10_visual_analyze", r.status_code == 200 and r.json()["analysis"].get("consistency_outcome"), r.text)

            await client.post(
                f"/v1/visual/assets/upload?product_id={product_id}",
                files={"file": ("product_dup.png", (fixtures / "product_dup.png").read_bytes(), "image/png")},
            )
            r = await client.post("/v1/visual/duplicates/scan")
            rec.check("11_duplicate_scan", r.status_code == 200 and len(r.json().get("groups", [])) >= 1, r.text)

            r = await client.get("/v1/visual/analyses")
            rec.check("12_list_analyses", r.status_code == 200 and len(r.json()) >= 1, r.text)

            r = await client.get("/v1/visual/assets")
            rec.check("13_list_assets", r.status_code == 200 and len(r.json()) >= 2, r.text)

            # 14-18 commercial
            r = await client.post("/v1/commercial/sources", json={"name": "CSV", "connector_type": "csv"})
            rec.check("14_create_commercial_source", r.status_code == 201, r.text)
            cs_id = r.json()["id"] if r.status_code == 201 else None

            from datetime import date

            r = await client.post(
                f"/v1/commercial/sources/{cs_id}/ingest-rows",
                json={"rows": [{"sku": "ADV-1", "metric_date": date.today().isoformat(), "revenue": 50, "orders": 1, "currency": "USD"}]},
            )
            rec.check("15_ingest_commercial_rows", r.status_code == 200 and r.json().get("metrics_upserted", 0) >= 1, r.text)

            r = await client.get(f"/v1/commercial/revenue/overview?source_id={cs_id}")
            rec.check("16_revenue_overview", r.status_code == 200 and r.json().get("empty") is False, r.text)

            r = await client.get("/v1/commercial/connectors/capabilities")
            rec.check("17_connector_caps", r.status_code == 200 and r.json()["csv"]["live_validated"] is True and r.json()["ga4"]["live_validated"] is False, r.text)

            r = await client.get("/v1/commercial/impact-windows")
            rec.check("18_impact_windows_disclaimer", r.status_code == 200 and "correlation" in r.json()["disclaimer"].lower(), r.text)

            # 19-23 opportunity
            r = await client.get("/v1/opportunities/config")
            rec.check("19_opportunity_config", r.status_code == 200 and r.json()["weights"]["catalog_quality"] == 30, r.text)

            r = await client.post(f"/v1/opportunities/recompute?product_id={product_id}")
            rec.check("20_recompute_opportunity", r.status_code == 200 and r.json().get("opportunity", {}).get("score", 0) >= 0, r.text)

            r = await client.get("/v1/opportunities")
            rec.check("21_list_opportunities", r.status_code == 200 and len(r.json()) >= 1, r.text)

            r = await client.get(f"/v1/opportunities/products/{product_id}/intelligence")
            rec.check("22_product_intelligence", r.status_code == 200 and r.json().get("opportunity") is not None, r.text)

            # job types registered smoke
            from app.modules.jobs.models import JOB_TYPES

            needed = {
                "COMPETITOR_SYNC",
                "PRODUCT_MATCHING",
                "COMPETITOR_BENCHMARK",
                "IMAGE_RETRIEVAL",
                "VISUAL_ANALYSIS",
                "OCR_PROCESSING",
                "COMMERCIAL_SYNC",
                "OPPORTUNITY_RECOMPUTE",
            }
            rec.check("23_job_types_registered", needed.issubset(set(JOB_TYPES)), sorted(needed - set(JOB_TYPES)))
    finally:
        app.dependency_overrides.pop(get_async_db, None)
        app.dependency_overrides.pop(get_current_org_id, None)
        await engine.dispose()

    return {
        "label": "SYNTHETIC Phase 3 Advanced Intelligence E2E",
        "passed": rec.passed,
        "steps": rec.steps,
        "step_count": len(rec.steps),
    }


def main() -> int:
    result = asyncio.run(run_e2e())
    print(json.dumps({k: v for k, v in result.items() if k != "steps"}, indent=2))
    for s in result["steps"]:
        mark = "OK" if s["ok"] else "FAIL"
        print(f"[{mark}] {s['step']}: {s['detail'][:120]}")
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
