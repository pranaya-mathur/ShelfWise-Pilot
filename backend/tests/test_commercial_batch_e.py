"""Batch E — monitoring, post-publish verification, rollback, impact analytics (SW-027/028/029)."""
import copy
import uuid

import pytest
import pytest_asyncio  # noqa: F401
from sqlalchemy import select

from app.core.config import settings as app_settings
from app.main import app
from app.modules.catalog.models import Product, ProductVersion
from app.modules.delivery.models import PublishEvent
from app.modules.delivery.shopify import client as client_mod
from app.modules.delivery.shopify.models import PublishJob
from app.modules.identity.dependencies import get_current_org_id
from app.modules.monitoring import service as mon
from app.modules.monitoring.models import MonitoringEvent, Notification, PostPublishCheck
from app.modules.review.models import ApprovedChangeset
from tests.support_remediation import db_context, make_org, make_product, make_store

NEW_TITLE = "SoundMaster AcousticNoise Pro Wireless Headphones"


@pytest.fixture(autouse=True)
def _shopify_mock(monkeypatch):
    monkeypatch.setattr(app_settings, "SHOPIFY_ALLOW_MOCK", True)
    monkeypatch.setattr(app_settings, "ENVIRONMENT", "local")
    monkeypatch.setattr(app_settings, "SHOPIFY_CLIENT_ID", None)
    monkeypatch.setattr(app_settings, "SHOPIFY_CLIENT_SECRET", None)


@pytest.fixture
def live(monkeypatch):
    """A single persistent fake Shopify catalog shared by every ShopifyClient instance."""
    store = {p["id"]: copy.deepcopy(p) for p in client_mod.PILOT_SANDBOX_PRODUCTS}
    calls = {"update": 0}

    async def fetch(self, external_id):
        p = store.get(external_id)
        return copy.deepcopy(p) if p else None

    async def update(self, external_id, patch):
        calls["update"] += 1
        target = store[external_id]
        if "title" in patch:
            target["title"] = patch["title"]
        if "description" in patch:
            target["descriptionHtml"] = f"<p>{patch['description']}</p>"
        return copy.deepcopy(target), []

    monkeypatch.setattr(client_mod.ShopifyClient, "fetch_single_product", fetch)
    monkeypatch.setattr(client_mod.ShopifyClient, "update_product", update)
    store["_calls"] = calls
    return store


async def _publishable(client, sf, patch=None):
    await client.post("/v1/stores/shopify/connect", json={"shop_domain": "pilot-test-store.myshopify.com"})
    await client.post("/v1/stores/shopify/sync", json={"max_products": 5})
    async with sf() as session:
        product = (await session.execute(select(Product).order_by(Product.created_at))).scalars().first()
        version = (await session.execute(select(ProductVersion).where(ProductVersion.id == product.current_version_id))).scalars().first()
        cs = ApprovedChangeset(
            id=uuid.uuid4(), org_id=product.org_id, product_id=product.id, source_version_id=version.id,
            source_version_hash=version.checksum, suggestion_id=uuid.uuid4(), review_decision_id=uuid.uuid4(),
            applied_patch=patch or {"title": NEW_TITLE}, status="PENDING_EXPORT",
        )
        session.add(cs)
        await session.commit()
        return {"changeset_id": cs.id, "product_id": product.id, "org_id": product.org_id, "store_id": product.store_id,
                "external_id": product.external_product_id, "version_id": version.id}


async def _publish(client, ids):
    res = await client.post("/v1/publish-jobs", json={"changeset_id": str(ids["changeset_id"])}, headers={"Idempotency-Key": str(uuid.uuid4())})
    assert res.status_code == 201, res.text
    return res.json()


def _as(org_id):
    async def _org():
        return org_id

    app.dependency_overrides[get_current_org_id] = _org


# ------------------------------------------------------------------ monitoring events / notifications

@pytest.mark.asyncio
async def test_event_dedupe_ack_resolve_and_tenant_isolation():
    async with db_context() as (sf, client):
        org_a, org_b = await make_org(sf, "A"), await make_org(sf, "B")
        async with sf() as db:
            e1 = await mon.emit(db, org_id=org_a, event_type="SYNC_FAILED", title="Sync failed", dedupe_key="k1", severity="WARNING")
            e2 = await mon.emit(db, org_id=org_a, event_type="SYNC_FAILED", title="Sync failed", dedupe_key="k1", severity="WARNING")
            other_org = await mon.emit(db, org_id=org_b, event_type="SYNC_FAILED", title="Sync failed", dedupe_key="k1")
            assert e1["id"] == e2["id"] and e2["deduplicated"] is True and e2["occurrence_count"] == 2
            assert other_org["id"] != e1["id"]  # dedupe is per tenant
            notes = (await db.execute(select(Notification).where(Notification.org_id == org_a))).scalars().all()
            assert len(notes) == 1
        _as(org_a)
        try:
            ev = (await client.get("/v1/monitoring/events")).json()
            assert ev["total"] == 1 and ev["items"][0]["occurrence_count"] == 2
            assert (await client.get("/v1/monitoring/summary")).json()["unread_notifications"] == 1
            ack = await client.post(f"/v1/monitoring/events/{e1['id']}/acknowledge")
            assert ack.status_code == 200 and ack.json()["status"] == "ACKNOWLEDGED"
            assert (await client.get("/v1/monitoring/summary")).json()["unread_notifications"] == 0
            # acknowledged events still dedupe
            async with sf() as db:
                again = await mon.emit(db, org_id=org_a, event_type="SYNC_FAILED", title="Sync failed", dedupe_key="k1")
            assert again["id"] == e1["id"] and again["occurrence_count"] == 3
            assert (await client.post(f"/v1/monitoring/events/{e1['id']}/resolve", json={"note": "x"})).status_code == 422
            res = await client.post(f"/v1/monitoring/events/{e1['id']}/resolve", json={"note": "fixed credentials"})
            assert res.status_code == 200 and res.json()["status"] == "RESOLVED"
            assert (await client.post(f"/v1/monitoring/events/{e1['id']}/resolve", json={"note": "again"})).status_code == 409
            # a recurrence after resolution is a NEW event
            async with sf() as db:
                fresh = await mon.emit(db, org_id=org_a, event_type="SYNC_FAILED", title="Sync failed", dedupe_key="k1")
            assert fresh["id"] != e1["id"] and fresh["deduplicated"] is False
            _as(org_b)
            assert (await client.post(f"/v1/monitoring/events/{e1['id']}/acknowledge")).status_code == 404
            assert (await client.post(f"/v1/monitoring/events/{e1['id']}/resolve", json={"note": "intruder"})).status_code == 404
            assert (await client.get("/v1/monitoring/events")).json()["total"] == 1
            nid = (await client.get("/v1/monitoring/notifications")).json()[0]["id"]
            _as(org_a)
            assert (await client.post(f"/v1/monitoring/notifications/{nid}/read")).status_code == 404
        finally:
            app.dependency_overrides.pop(get_current_org_id, None)


@pytest.mark.asyncio
async def test_scan_detects_dedupes_and_auto_resolves():
    async with db_context() as (sf, client):
        org = await make_org(sf)
        st = await make_store(sf, org)
        p = await make_product(sf, org, st, "A-1", {"sku": "A-1", "title": "Acme", "description": "d", "brand": "Acme", "attributes": {"weight": "1 kg"}})
        # a stale pending changeset + an uncertain one
        async with sf() as db:
            other_ver = ProductVersion(id=uuid.uuid4(), product_id=p["product_id"], version_seq=2, source_snapshot={"sku": "A-1", "title": "Acme 2", "attributes": {"weight": "1 kg"}}, checksum="y" * 64, origin="shopify_sync")
            db.add(other_ver)
            await db.flush()
            prod = (await db.execute(select(Product).where(Product.id == p["product_id"]))).scalar_one()
            prod.current_version_id = other_ver.id
            for status in ("PENDING_EXPORT", "PUBLISH_UNCERTAIN"):
                db.add(ApprovedChangeset(id=uuid.uuid4(), org_id=org, product_id=p["product_id"], source_version_id=p["version_id"], source_version_hash="x" * 64,
                                         suggestion_id=uuid.uuid4(), review_decision_id=uuid.uuid4(), applied_patch={"title": "T"}, status=status))
            await db.commit()
        _as(org)
        try:
            # evidence conflict
            await client.post(f"/v1/evidence/products/{p['product_id']}", json={"attribute": "weight", "value": "2 kg"})
            first = (await client.post("/v1/monitoring/scan")).json()
            assert first["new_events"] == 3
            types = {e["event_type"]: e for e in (await client.get("/v1/monitoring/events")).json()["items"]}
            assert set(types) == {"STALE_CHANGESET", "PUBLISH_UNCERTAIN", "EVIDENCE_CONFLICT"}
            assert types["PUBLISH_UNCERTAIN"]["severity"] == "CRITICAL"
            second = (await client.post("/v1/monitoring/scan")).json()
            assert second["new_events"] == 0 and second["conditions_detected"] == 3
            assert (await client.get("/v1/monitoring/events")).json()["total"] == 3
            # resolve the underlying conflict -> next scan auto-resolves the event
            conflicts = (await client.get("/v1/evidence/conflicts")).json()
            ev_id = conflicts[0]["evidence"][0]["id"]
            assert (await client.post(f"/v1/evidence/{ev_id}/resolve", json={"decision": "accept", "note": "verified weight"})).status_code == 200
            third = (await client.post("/v1/monitoring/scan")).json()
            assert third["auto_resolved"] == 1
            statuses = {e["event_type"]: e["status"] for e in (await client.get("/v1/monitoring/events")).json()["items"]}
            assert statuses["EVIDENCE_CONFLICT"] == "RESOLVED" and statuses["PUBLISH_UNCERTAIN"] == "OPEN"
        finally:
            app.dependency_overrides.pop(get_current_org_id, None)


# ------------------------------------------------------------------ post-publish pipeline

@pytest.mark.asyncio
async def test_post_publish_creates_version_reaudit_and_links_publish_event(live):
    async with db_context() as (sf, client):
        ids = await _publishable(client, sf)
        job = await _publish(client, ids)
        assert job["status"] == "SUCCEEDED"
        async with sf() as db:
            check = (await db.execute(select(PostPublishCheck))).scalar_one()
            event = (await db.execute(select(PublishEvent).where(PublishEvent.resource_type == "SHOPIFY_PUBLISH"))).scalar_one()
            versions = (await db.execute(select(ProductVersion).where(ProductVersion.product_id == ids["product_id"]).order_by(ProductVersion.version_seq))).scalars().all()
            prod = (await db.execute(select(Product).where(Product.id == ids["product_id"]))).scalar_one()
        assert check.publish_event_id == event.id and str(check.publish_job_id) == job["id"]
        assert check.status == "VERIFIED" and check.kind == "PUBLISH" and check.fields == ["title"]
        assert len(versions) == 2 and versions[-1].origin == "post_publish_refetch"
        assert versions[-1].source_snapshot["title"] == NEW_TITLE
        assert check.new_version_id == versions[-1].id and check.previous_version_id == versions[0].id
        assert prod.current_version_id == versions[-1].id
        assert check.score_before is not None and check.score_after is not None
        assert prod.latest_quality_score == float(check.score_after)
        # the post-publish audit is attached to the NEW version and never hides the org's real latest audit
        assert (await client.get("/v1/audits/latest")).json() is None
        got = (await client.get(f"/v1/post-publish/{job['id']}")).json()
        assert got["status"] == "VERIFIED" and got["score_delta"] == check.score_after - check.score_before
        assert len((await client.get("/v1/post-publish")).json()) == 1


@pytest.mark.asyncio
async def test_publish_failures_raise_events_and_success_resolves_them(live, monkeypatch):
    async with db_context() as (sf, client):
        ids = await _publishable(client, sf)
        orig = client_mod.ShopifyClient.update_product

        async def reject(self, external_id, patch):
            return {}, [{"field": ["title"], "message": "Title is invalid"}]

        monkeypatch.setattr(client_mod.ShopifyClient, "update_product", reject)
        res = await client.post("/v1/publish-jobs", json={"changeset_id": str(ids["changeset_id"])})
        assert res.json()["status"] == "FAILED"
        res = await client.post("/v1/publish-jobs", json={"changeset_id": str(ids["changeset_id"])})
        events = (await client.get("/v1/monitoring/events")).json()["items"]
        assert len(events) == 1 and events[0]["event_type"] == "PUBLISH_FAILED" and events[0]["occurrence_count"] == 2

        async def timeout(self, external_id, patch):
            raise RuntimeError("timeout")

        monkeypatch.setattr(client_mod.ShopifyClient, "update_product", timeout)
        res = await client.post("/v1/publish-jobs", json={"changeset_id": str(ids["changeset_id"])})
        assert res.json().get("status") == "UNCERTAIN", res.text
        by_type = {e["event_type"]: e for e in (await client.get("/v1/monitoring/events")).json()["items"]}
        assert by_type["PUBLISH_UNCERTAIN"]["severity"] == "CRITICAL"


@pytest.mark.asyncio
async def test_live_drift_raises_stale_conflict_event(live):
    async with db_context() as (sf, client):
        ids = await _publishable(client, sf)
        live[ids["external_id"]]["title"] = "Changed on Shopify by merchant"
        res = await client.post("/v1/publish-jobs", json={"changeset_id": str(ids["changeset_id"])})
        assert res.json()["status"] == "FAILED"
        ev = (await client.get("/v1/monitoring/events")).json()["items"]
        assert [e["event_type"] for e in ev] == ["STALE_CONFLICT"]
        scan = (await client.post("/v1/monitoring/scan")).json()
        assert scan["new_events"] == 0  # the scan re-detects the same condition without duplicating


@pytest.mark.asyncio
async def test_successful_publish_resolves_earlier_failure_event(live, monkeypatch):
    async with db_context() as (sf, client):
        ids = await _publishable(client, sf)
        orig = client_mod.ShopifyClient.update_product

        async def reject(self, external_id, patch):
            return {}, [{"field": ["title"], "message": "nope"}]

        monkeypatch.setattr(client_mod.ShopifyClient, "update_product", reject)
        await client.post("/v1/publish-jobs", json={"changeset_id": str(ids["changeset_id"])})
        assert (await client.get("/v1/monitoring/events?status=OPEN")).json()["total"] == 1
        monkeypatch.setattr(client_mod.ShopifyClient, "update_product", orig)
        ok = await client.post("/v1/publish-jobs", json={"changeset_id": str(ids["changeset_id"])})
        assert ok.json()["status"] == "SUCCEEDED"
        ev = (await client.get("/v1/monitoring/events")).json()["items"]
        assert ev[0]["status"] == "RESOLVED" and ev[0]["resolved_by"] == "system"


# ------------------------------------------------------------------ rollback

@pytest.mark.asyncio
async def test_rollback_is_a_new_governed_changeset_through_writeback(live):
    async with db_context() as (sf, client):
        ids = await _publishable(client, sf)
        original_title = live[ids["external_id"]]["title"]
        job = await _publish(client, ids)
        assert live[ids["external_id"]]["title"] == NEW_TITLE

        assert (await client.post(f"/v1/post-publish/{job['id']}/rollback", json={"reason": "x"})).status_code == 422
        planned = await client.post(f"/v1/post-publish/{job['id']}/rollback", json={"reason": "wrong brand voice", "execute": False})
        assert planned.status_code == 201, planned.text
        pj = planned.json()
        assert pj["executed"] is False and pj["fields"] == ["title"]
        # nothing was written to Shopify yet
        assert live[ids["external_id"]]["title"] == NEW_TITLE
        async with sf() as db:
            cs = (await db.execute(select(ApprovedChangeset).where(ApprovedChangeset.id == uuid.UUID(pj["rollback_changeset_id"])))).scalar_one()
            orig_cs = (await db.execute(select(ApprovedChangeset).where(ApprovedChangeset.id == ids["changeset_id"]))).scalar_one()
        assert cs.id != orig_cs.id and cs.status == "PENDING_EXPORT"
        assert cs.applied_patch == {"title": original_title}
        assert cs.policy_meta["rollback_of_job_id"] == job["id"] and cs.policy_meta["reason"] == "wrong brand voice"
        assert cs.source_version_id != ids["version_id"]  # pinned to the post-publish version
        # second rollback while one is pending is refused
        dup = await client.post(f"/v1/post-publish/{job['id']}/rollback", json={"reason": "again please"})
        assert dup.status_code == 409

        # publish the rollback changeset through the NORMAL controlled path
        res = await client.post("/v1/publish-jobs", json={"changeset_id": pj["rollback_changeset_id"]}, headers={"Idempotency-Key": str(uuid.uuid4())})
        assert res.status_code == 201 and res.json()["status"] == "SUCCEEDED"
        assert live[ids["external_id"]]["title"] == original_title
        async with sf() as db:
            checks = (await db.execute(select(PostPublishCheck).order_by(PostPublishCheck.created_at))).scalars().all()
        assert [c.kind for c in checks] == ["PUBLISH", "ROLLBACK"]
        assert checks[0].rolled_back_at is not None and checks[0].rollback_changeset_id == cs.id
        # a rollback cannot itself be rolled back
        again = await client.post(f"/v1/post-publish/{checks[1].publish_job_id}/rollback", json={"reason": "undo the undo"})
        assert again.status_code == 409


@pytest.mark.asyncio
async def test_rollback_execute_flag_refuses_when_product_drifted_and_non_succeeded(live):
    async with db_context() as (sf, client):
        ids = await _publishable(client, sf)
        job = await _publish(client, ids)
        # newer change landed after the publish -> refuse to overwrite it
        async with sf() as db:
            ver = (await db.execute(select(ProductVersion).where(ProductVersion.product_id == ids["product_id"]).order_by(ProductVersion.version_seq.desc()))).scalars().first()
            snap = dict(ver.source_snapshot)
            snap["title"] = "A newer merchant title"
            db.add(ProductVersion(id=uuid.uuid4(), product_id=ids["product_id"], version_seq=ver.version_seq + 1, source_snapshot=snap, checksum="z" * 64, origin="shopify_sync"))
            await db.commit()
        res = await client.post(f"/v1/post-publish/{job['id']}/rollback", json={"reason": "revert it", "execute": True})
        assert res.status_code == 409 and "changed after the publish" in res.json()["detail"]
        assert (await client.post(f"/v1/post-publish/{uuid.uuid4()}/rollback", json={"reason": "no such job"})).status_code == 404
        async with sf() as db:
            j = (await db.execute(select(PublishJob))).scalar_one()
            j.status = "FAILED"
            await db.commit()
        assert (await client.post(f"/v1/post-publish/{job['id']}/rollback", json={"reason": "failed job"})).status_code == 409


@pytest.mark.asyncio
async def test_rollback_execute_true_runs_through_writeback_and_is_tenant_scoped(live):
    async with db_context() as (sf, client):
        ids = await _publishable(client, sf)
        original_title = live[ids["external_id"]]["title"]
        job = await _publish(client, ids)
        other = await make_org(sf, "intruder")
        _as(other)
        try:
            assert (await client.post(f"/v1/post-publish/{job['id']}/rollback", json={"reason": "not mine"})).status_code == 404
            assert (await client.get(f"/v1/post-publish/{job['id']}")).status_code == 404
            assert (await client.get("/v1/post-publish")).json() == []
        finally:
            _as(ids["org_id"])
        try:
            res = await client.post(f"/v1/post-publish/{job['id']}/rollback", json={"reason": "restore original", "execute": True}, headers={"Idempotency-Key": str(uuid.uuid4())})
            assert res.status_code == 201, res.text
            body = res.json()
            assert body["executed"] is True and body["status"] == "PUBLISHED" and body["publish_job"]["status"] == "SUCCEEDED"
            assert live[ids["external_id"]]["title"] == original_title
            impact = (await client.get("/v1/analytics/impact")).json()
            assert impact["totals"]["rollbacks"] == 1 and impact["totals"]["publishes_rolled_back"] == 1
        finally:
            app.dependency_overrides.pop(get_current_org_id, None)


# ------------------------------------------------------------------ analytics (persisted data only)

@pytest.mark.asyncio
async def test_impact_analytics_empty_is_honest_and_never_fabricates():
    async with db_context() as (sf, client):
        await make_org(sf)
        res = (await client.get("/v1/analytics/impact")).json()
        assert res["totals"]["publishes_verified"] == 0 and res["quality"]["avg_score_delta"] is None
        assert res["timeline"] == [] and res["products"] == []
        assert res["revenue"] is None and res["traffic"] is None and res["conversion"] is None
        assert "No revenue" in res["data_limits"]
        ov = (await client.get("/v1/analytics/overview")).json()
        assert ov["catalog"]["products"] == 0 and ov["catalog"]["avg_quality_score"] is None and ov["last_audit"] is None


@pytest.mark.asyncio
async def test_impact_analytics_aggregates_only_persisted_checks(live):
    async with db_context() as (sf, client):
        ids = await _publishable(client, sf)
        await _publish(client, ids)
        impact = (await client.get("/v1/analytics/impact")).json()
        assert impact["totals"]["publishes_verified"] == 1 and impact["totals"]["fields_published"] == {"title": 1}
        q = impact["quality"]
        async with sf() as db:
            c = (await db.execute(select(PostPublishCheck))).scalar_one()
        assert q["checks_with_scores"] == 1 and q["avg_score_before"] == c.score_before and q["avg_score_after"] == c.score_after
        assert q["avg_score_delta"] == c.score_after - c.score_before
        assert len(impact["products"]) == 1 and impact["products"][0]["net_score_delta"] == c.score_after - c.score_before
        assert impact["revenue"] is None
        ov = (await client.get("/v1/analytics/overview")).json()
        assert ov["catalog"]["products"] >= 1 and ov["publishing"]["published"] == 1
        # other tenants see nothing
        other = await make_org(sf, "other")
        _as(other)
        try:
            assert (await client.get("/v1/analytics/impact")).json()["totals"]["publishes_verified"] == 0
        finally:
            app.dependency_overrides.pop(get_current_org_id, None)


# ------------------------------------------------------------------ migration

def test_migration_0010_upgrade_idempotent(tmp_path):
    from pathlib import Path

    from alembic import command
    from alembic.config import Config
    from sqlalchemy import create_engine, inspect

    backend = Path(__file__).resolve().parents[1]
    engine = create_engine(f"sqlite:///{tmp_path / 'm.db'}")

    def run(fn, *args):
        cfg = Config(str(backend / "alembic.ini"))
        cfg.set_main_option("script_location", str(backend / "alembic"))
        with engine.begin() as conn:
            cfg.attributes["connection"] = conn
            fn(cfg, *args)

    run(command.upgrade, "head")
    run(command.upgrade, "head")
    assert {"monitoring_events", "notifications", "post_publish_checks"} <= set(inspect(engine).get_table_names())
    engine.dispose()
