"""Batch E — opportunity scoring and control tower (SW-048–050)."""
from __future__ import annotations

import pytest

from app.main import app
from app.modules.identity.dependencies import get_current_org_id
from app.modules.opportunity.models import DEFAULT_WEIGHTS
from app.modules.opportunity.scorer import SignalBundle, score_opportunity
from tests.support_remediation import db_context, make_org, make_product, make_store


def _as(org_id):
    async def _org():
        return org_id

    app.dependency_overrides[get_current_org_id] = _org


def test_default_weights_sum_100():
    assert sum(DEFAULT_WEIGHTS.values()) == 100


def test_scorer_renormalizes_and_policy_bypass():
    # Only catalog quality present
    r = score_opportunity(SignalBundle(quality_score=40, issue_count=2))
    assert "catalog_quality" in r.components["scores"]
    assert abs(sum(r.components["weights_used"].values()) - 1.0) < 1e-6
    assert r.confidence < 1.0

    # Critical policy bypasses commercial ranking
    crit = score_opportunity(
        SignalBundle(quality_score=20, issue_count=6, critical_policy=True, revenue_sum=5000)
    )
    assert crit.policy_bypass is True
    assert crit.priority == "CRITICAL"
    assert crit.score >= 90


@pytest.mark.asyncio
async def test_recompute_and_product_intelligence_api():
    async with db_context() as (sf, client):
        org = await make_org(sf, "OppOrg")
        store = await make_store(sf, org)
        ids = await make_product(sf, org, store, sku="OPP-1", snapshot={"title": "Opp Product", "brand": "Acme"})
        async with sf() as db:
            from sqlalchemy import select
            from app.modules.catalog.models import Product

            p = (await db.execute(select(Product).where(Product.id == ids["product_id"]))).scalar_one()
            p.latest_quality_score = 45.0
            p.latest_issue_count = 3
            await db.commit()

        _as(org)
        cfg = await client.get("/v1/opportunities/config")
        assert cfg.status_code == 200
        assert cfg.json()["weights"]["catalog_quality"] == 30

        recompute = await client.post(f"/v1/opportunities/recompute?product_id={ids['product_id']}")
        assert recompute.status_code == 200, recompute.text
        opp = recompute.json()["opportunity"]
        assert opp["score"] > 0
        assert "confidence" in opp

        listed = await client.get("/v1/opportunities")
        assert listed.status_code == 200
        assert len(listed.json()) >= 1

        intel = await client.get(f"/v1/opportunities/products/{ids['product_id']}/intelligence")
        assert intel.status_code == 200
        body = intel.json()
        assert body["opportunity"] is not None
        assert isinstance(body["recommendations"], list)
