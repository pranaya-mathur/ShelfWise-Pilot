#!/usr/bin/env python
"""End-to-end demo run against the REAL FastAPI app + real database schema, driven over the HTTP API.

* Data: the labelled SYNTHETIC fixture from ``synthetic_demo.py`` (never presented as merchant data).
* AI: the deterministic in-repo mock adapter (no paid AI calls).
* Shopify: the in-repo mock/fake Shopify (no live Shopify mutation). Nothing here validates live Shopify (G10/G11).

    cd backend && .venv/bin/python scripts/e2e_demo.py --products 120 [--db sqlite+aiosqlite:///./e2e.db] [--json out.json]
"""
from __future__ import annotations

import argparse
import asyncio
import copy
import json
import os
import sys
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Dict, List

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))
os.environ.setdefault("ENVIRONMENT", "local")


@contextmanager
def fake_shopify():
    """Persistent in-memory Shopify catalog shared by all ShopifyClient instances (test double)."""
    from app.core.config import settings
    from app.modules.delivery.shopify import client as client_mod

    store = {p["id"]: copy.deepcopy(p) for p in client_mod.PILOT_SANDBOX_PRODUCTS}
    orig_fetch, orig_update = client_mod.ShopifyClient.fetch_single_product, client_mod.ShopifyClient.update_product
    prev = (settings.SHOPIFY_ALLOW_MOCK, settings.SHOPIFY_CLIENT_ID, settings.SHOPIFY_CLIENT_SECRET)

    async def fetch(self, external_id):
        p = store.get(external_id)
        return copy.deepcopy(p) if p else None

    async def update(self, external_id, patch):
        t = store[external_id]
        if "title" in patch:
            t["title"] = patch["title"]
        if "description" in patch:
            t["descriptionHtml"] = f"<p>{patch['description']}</p>"
        return copy.deepcopy(t), []

    settings.SHOPIFY_ALLOW_MOCK, settings.SHOPIFY_CLIENT_ID, settings.SHOPIFY_CLIENT_SECRET = True, None, None
    client_mod.ShopifyClient.fetch_single_product, client_mod.ShopifyClient.update_product = fetch, update
    try:
        yield store
    finally:
        client_mod.ShopifyClient.fetch_single_product, client_mod.ShopifyClient.update_product = orig_fetch, orig_update
        settings.SHOPIFY_ALLOW_MOCK, settings.SHOPIFY_CLIENT_ID, settings.SHOPIFY_CLIENT_SECRET = prev


class Recorder:
    def __init__(self) -> None:
        self.steps: List[Dict[str, Any]] = []
        self._t = time.perf_counter()

    def check(self, name: str, ok: bool, detail: Any = "") -> bool:
        now = time.perf_counter()
        self.steps.append({"step": name, "ok": bool(ok), "detail": str(detail)[:400], "seconds": round(now - self._t, 3)})
        self._t = now
        return bool(ok)

    @property
    def passed(self) -> bool:
        return all(s["ok"] for s in self.steps)


async def run_e2e(products: int = 120, db_url: str = "sqlite+aiosqlite:///:memory:") -> Dict[str, Any]:
    from httpx import ASGITransport, AsyncClient
    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
    from sqlalchemy.pool import StaticPool

    from app.core.database import get_async_db
    from app.main import app
    from app.modules.identity.dependencies import get_current_org_id
    from scripts.synthetic_demo import SYNTHETIC_LABEL, build_fixture, create_schema

    import logging

    if not os.environ.get("E2E_DEBUG"):
        logging.disable(logging.CRITICAL)  # keep the demo output readable (request telemetry is JSON on stdout)
    from app.core.storage import storage_service

    storage_service.use_mock = True  # exports land in local storage; the demo must not depend on LocalStack/S3
    rec = Recorder()
    kwargs = {"connect_args": {"check_same_thread": False}, "poolclass": StaticPool} if ":memory:" in db_url else {}
    engine = create_async_engine(db_url, **kwargs)
    await create_schema(engine)
    sf = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)

    async def override_db():
        async with sf() as session:
            yield session

    app.dependency_overrides[get_async_db] = override_db
    current: Dict[str, uuid.UUID] = {}

    async def _org():
        return current["org"]

    app.dependency_overrides[get_current_org_id] = _org
    summary: Dict[str, Any] = {"label": SYNTHETIC_LABEL}
    try:
      try:
        with fake_shopify() as live:
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://e2e", timeout=120) as c:
                fx = await build_fixture(sf, products_org_a=products)
                org_a, org_b = fx["orgs"]["A"]["org_id"], fx["orgs"]["B"]["org_id"]
                counts = fx["counts"]
                rec.check(
                    "fixture: 2 orgs, 3 sources, 5 categories, >=100 products, variants, conflicts",
                    counts["organizations"] == 2 and counts["data_sources"] == 3 and counts["categories"] == 5
                    and counts["products_org_a"] >= 100 and counts["variants"] > counts["products_org_a"] and counts["conflicting_evidence_rows"] > 0,
                    counts,
                )

                # ---- tenancy over the real API
                current["org"] = org_a
                ws_a = (await c.get("/v1/products?workspace=true&limit=200")).json()
                current["org"] = org_b
                ws_b = (await c.get("/v1/products?workspace=true&limit=200")).json()
                foreign = await c.get(f"/v1/products/{fx['orgs']['A']['product_ids'][0]}")
                rec.check("tenancy: org B cannot see org A catalog", ws_a["total"] == counts["products_org_a"] and ws_b["total"] == counts["products_org_b"] and foreign.status_code == 404,
                          f"A={ws_a['total']} B={ws_b['total']} foreign={foreign.status_code}")

                # ---- audits v1 + v2
                current["org"] = org_a
                a1 = (await c.post("/v1/audits", json={"rule_set_version": "v1.0.0"})).json()
                a1b = (await c.post("/v1/audits", json={"rule_set_version": "v1.0.0"})).json()
                rec.check("audit v1.0.0 reproducible", a1["summary_scores"]["overall_score"] == a1b["summary_scores"]["overall_score"]
                          and a1["summary_scores"]["items_evaluated"] == counts["products_org_a"], a1["summary_scores"]["overall_score"])
                a2 = (await c.post("/v1/audits", json={"rule_set_version": "v2.0.0"})).json()
                ss = a2["summary_scores"]
                rec.check("audit v2.0.0 with coverage + all 5 category packs", ss["coverage"]["total_rules"] > 100 and len(ss["pack_distribution"]) == 5 and ss["coverage"]["not_evaluated"] >= 0,
                          {"packs": ss["pack_distribution"], "evaluated_ratio": ss["coverage"]["evaluated_ratio"], "score": ss["overall_score"]})
                seo = (await c.get("/v1/seo/overview")).json()
                rec.check("SEO intelligence is on-page only (no volume data)", seo["products_analyzed"] == counts["products_org_a"] and seo["search_volume"] is None, seo["average_score"])

                # ---- evidence conflicts + monitoring
                conflicts = (await c.get("/v1/evidence/conflicts")).json()
                rec.check("open evidence conflicts present", len(conflicts) == counts["conflicting_evidence_rows"], len(conflicts))
                ev_id = conflicts[0]["evidence"][0]["id"]
                no_note = await c.post(f"/v1/evidence/{ev_id}/resolve", json={"decision": "accept", "note": "x"})
                ok_res = await c.post(f"/v1/evidence/{ev_id}/resolve", json={"decision": "accept", "note": "synthetic datasheet is authoritative"})
                rec.check("conflict resolution requires a note", no_note.status_code == 422 and ok_res.status_code == 200)
                scan = (await c.post("/v1/monitoring/scan")).json()
                scan2 = (await c.post("/v1/monitoring/scan")).json()
                events = (await c.get("/v1/monitoring/events?status=OPEN")).json()
                rec.check("monitoring scan creates events once (dedupe)", scan["new_events"] == counts["conflicting_evidence_rows"] - 1 and scan2["new_events"] == 0, {"scan": scan, "events": events["total"]})
                eid = events["items"][0]["id"]
                await c.post(f"/v1/monitoring/events/{eid}/acknowledge")
                rr = await c.post(f"/v1/monitoring/events/{eid}/resolve", json={"note": "reviewed in demo"})
                rec.check("acknowledge + resolve event", rr.status_code == 200 and rr.json()["status"] == "RESOLVED")

                # ---- brand policy affects audit v2 + generation
                pol = await c.post("/v1/brand-policies", json={"name": "SYNTHETIC policy", "rules": {"banned_terms": ["miracle"], "tone": "professional"}})
                a3 = (await c.post("/v1/audits", json={"rule_set_version": "v2.0.0"})).json()
                rec.check("brand policy created and pinned in audit v2", pol.status_code == 201 and a3["summary_scores"]["coverage"]["evaluated"] >= ss["coverage"]["evaluated"], pol.status_code)

                # ---- AI generation (mock) -> review -> export
                sample = fx["orgs"]["A"]["product_ids"][20:30]
                gen = await c.post("/v1/suggestions/generate", json={"product_ids": [str(p) for p in sample], "max_items": 10, "model_id": "mock-grounded-model",
                                                                      "force_regenerate": True, "fields": ["title", "description", "seo_title", "tags"]},
                                   headers={"Idempotency-Key": str(uuid.uuid4())})
                pend = (await c.get("/v1/suggestions?status=PENDING_REVIEW")).json()
                blocked = (await c.get("/v1/suggestions?status=BLOCKED")).json()
                rec.check("AI generation produced grounded suggestions (mock provider)", gen.status_code == 200 and len(pend) + len(blocked) > 0 and len(pend) > 0,
                          {"pending": len(pend), "blocked": len(blocked)})
                s0 = pend[0]
                dec = await c.post(f"/v1/suggestions/{s0['id']}/decision", json={"decision": "APPROVE", "approved_fields": ["title", "description"]})
                cs_id = dec.json().get("changeset_id")
                verify = (await c.get(f"/v1/changesets/{cs_id}/verify")).json() if cs_id else {}
                rec.check("review approve -> pinned changeset verifies", dec.status_code == 200 and verify.get("is_valid") is True, verify)
                exp = await c.post("/v1/exports", json={"export_type": "CSV"}, headers={"Idempotency-Key": str(uuid.uuid4())})
                rec.check("CSV export of approved changes", exp.status_code in (200, 201), exp.status_code)

                # ---- Shopify (mock) publish -> post-publish -> rollback -> analytics
                await c.post("/v1/stores/shopify/connect", json={"shop_domain": "synthetic-e2e.myshopify.com"})
                sync = await c.post("/v1/stores/shopify/sync", json={"max_products": 5})
                ws = (await c.get("/v1/products?workspace=true&limit=200&q=SoundMaster")).json()
                shop_prod = next((i for i in ws["items"] if i.get("data_source") == "shopify"), None) or (ws["items"][0] if ws["items"] else None)
                rec.check("Shopify (mock) connect + sync", sync.status_code in (200, 201) and shop_prod is not None, sync.status_code)
                g2 = await c.post("/v1/suggestions/generate", json={"product_ids": [shop_prod["id"]], "max_items": 1, "model_id": "mock-grounded-model", "force_regenerate": True},
                                  headers={"Idempotency-Key": str(uuid.uuid4())})
                p2 = [s for s in (await c.get("/v1/suggestions?status=PENDING_REVIEW")).json() if s["product_id"] == shop_prod["id"]]
                d2 = await c.post(f"/v1/suggestions/{p2[0]['id']}/decision", json={"decision": "APPROVE", "approved_fields": ["title"]}) if p2 else None
                pub = None
                if d2 is not None and d2.status_code == 200:
                    pub = await c.post("/v1/publish-jobs", json={"changeset_id": d2.json()["changeset_id"]}, headers={"Idempotency-Key": str(uuid.uuid4())})
                rec.check("publish through controlled writeback (mock Shopify)", pub is not None and pub.status_code == 201 and pub.json()["status"] == "SUCCEEDED",
                          pub.text[:200] if pub is not None else "no pending suggestion for the Shopify product")
                job_id = pub.json()["id"]
                ppc = (await c.get(f"/v1/post-publish/{job_id}")).json()
                rec.check("post-publish: new version + re-audit linked to PublishEvent", ppc["status"] in ("VERIFIED", "VERSION_UNCHANGED") and ppc["publish_event_id"] and ppc["new_version_id"], {k: ppc[k] for k in ("score_before", "score_after", "status")})
                rb = await c.post(f"/v1/post-publish/{job_id}/rollback", json={"reason": "demo rollback", "execute": True}, headers={"Idempotency-Key": str(uuid.uuid4())})
                rec.check("governed rollback executed through writeback", rb.status_code == 201 and rb.json()["status"] == "PUBLISHED", rb.text[:200])
                imp = (await c.get("/v1/analytics/impact")).json()
                ov = (await c.get("/v1/analytics/overview")).json()
                rec.check("impact analytics from persisted events only (no revenue)", imp["totals"]["publishes_verified"] == 1 and imp["totals"]["rollbacks"] == 1 and imp["revenue"] is None and ov["catalog"]["products"] >= counts["products_org_a"],
                          {"quality": imp["quality"], "products": ov["catalog"]["products"]})

                # ---- final isolation
                current["org"] = org_b
                b_events = (await c.get("/v1/monitoring/events")).json()["total"]
                b_imp = (await c.get("/v1/analytics/impact")).json()["totals"]["publishes_verified"]
                b_conf = (await c.get("/v1/evidence/conflicts")).json()
                b_pol = (await c.get("/v1/brand-policies")).json()
                b_pub = await c.get(f"/v1/post-publish/{job_id}")
                rec.check("tenancy: org B sees none of org A's events/analytics/conflicts/policies/publishes", b_events == 0 and b_imp == 0 and b_conf == [] and b_pol == [] and b_pub.status_code == 404)
                summary["counts"] = counts
      except Exception as exc:  # noqa: BLE001 - report as a failed step instead of crashing the run
        import traceback

        rec.check("unexpected error", False, f"{type(exc).__name__}: {exc} @ {traceback.format_exc().splitlines()[-3].strip()}")
    finally:
        app.dependency_overrides.pop(get_async_db, None)
        app.dependency_overrides.pop(get_current_org_id, None)
        await engine.dispose()
    summary.update({"passed": rec.passed, "steps": rec.steps})
    return summary


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--products", type=int, default=120)
    ap.add_argument("--db", default="sqlite+aiosqlite:///:memory:")
    ap.add_argument("--json", default=None, help="write result JSON here")
    a = ap.parse_args()
    res = asyncio.run(run_e2e(a.products, a.db))
    for s in res["steps"]:
        print(("PASS " if s["ok"] else "FAIL ") + f"{s['step']}  [{s['seconds']}s]")
        if not s["ok"]:
            print("     ", s["detail"])
    print("RESULT:", "PASS" if res["passed"] else "FAIL", "-", res["label"])
    if a.json:
        Path(a.json).write_text(json.dumps(res, indent=2, default=str))
    return 0 if res["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
