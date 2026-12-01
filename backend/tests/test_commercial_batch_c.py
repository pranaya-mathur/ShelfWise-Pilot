"""Batch C — audit rule packs (v2.0.0), coverage metrics, SEO intelligence (SW-021/022/023)."""
import copy
import uuid

import pytest

from app.main import app
from app.modules.audit.rules.base import RuleStatus
from app.modules.audit.rules.registry import RuleRegistry, rule_registry
from app.modules.audit.rules.ruleset import (
    RULE_SET_VERSION_V2,
    UnknownRuleSetVersion,
    evaluate_v2,
    normalize_version,
    resolved_pack,
    v2_specs,
)
from app.modules.audit.rules.v2.view import gtin_valid
from app.modules.audit.seo import seo_audit_snapshot
from app.modules.audit.service import audit_snapshot_sync
from app.modules.identity.dependencies import get_current_org_id
from tests.support_remediation import db_context, make_org, make_product, make_store

RICH = {
    "sku": "ACME-100",
    "title": "Acme Wireless Bluetooth Headphones Over-Ear with Noise Cancelling",
    "description": (
        "Acme headphones deliver balanced sound for daily commuting. The over-ear cushions are padded for long sessions. "
        "Bluetooth 5.3 pairs quickly with phones and laptops. A USB-C port charges the battery. "
        "The folding frame fits inside the included case for travel and storage."
    ),
    "brand": "Acme",
    "category": "Electronics > Headphones",
    "price": "129.00",
    "images": ["https://cdn.example/a.jpg", "https://cdn.example/b.jpg", "https://cdn.example/c.png"],
    "tags": ["headphones", "wireless"],
    "variants": [
        {"sku": "ACME-100-BK", "price": "129.00", "option_values": {"Color": "Black"}, "availability": "available", "barcode": "4006381333931"},
        {"sku": "ACME-100-WH", "price": "129.00", "option_values": {"Color": "White"}, "availability": "available"},
    ],
    "attributes": {"battery_life": "30 hours", "connectivity": "Bluetooth 5.3", "warranty": "2 years", "model": "AH-100"},
}


def results_by_id(evals):
    return {e.rule_id: e for e in evals}


# ------------------------------------------------------------------ versioning / reproducibility

def test_v1_registry_unchanged_and_reproducible():
    assert RuleRegistry.RULE_SET_VERSION == "v1.0.0"
    assert len(rule_registry.get_all_rules()) == 16
    r1, e1 = audit_snapshot_sync(copy.deepcopy(RICH))
    r2, e2 = audit_snapshot_sync(copy.deepcopy(RICH), "v1.0.0")
    assert r1.overall_score == r2.overall_score
    assert [(e.rule_id, e.status) for e in e1] == [(e.rule_id, e.status) for e in e2]
    # v1 never emits NOT_EVALUATED and never carries v2 metadata
    assert all(e.status != RuleStatus.NOT_EVALUATED and e.area is None for e in e1)
    assert r1.not_evaluated_count == 0


def test_v2_rule_count_and_areas():
    specs = v2_specs()
    assert 50 <= len(specs) <= 75
    areas = {s.area for s in specs}
    assert areas == {"completeness", "content", "accuracy", "seo", "images", "taxonomy", "variants", "policy"}
    assert len({s.rule_id for s in specs}) == len(specs)
    packs = {s.pack for s in specs if s.pack}
    assert packs == {"electronics", "apparel", "beauty", "furniture", "general"}


def test_v2_is_deterministic_and_v1_vs_v2_differ():
    a, ea = audit_snapshot_sync(copy.deepcopy(RICH), RULE_SET_VERSION_V2)
    b, eb = audit_snapshot_sync(copy.deepcopy(RICH), RULE_SET_VERSION_V2)
    assert a.overall_score == b.overall_score
    assert [(e.rule_id, e.status.value) for e in ea] == [(e.rule_id, e.status.value) for e in eb]
    v1, e1 = audit_snapshot_sync(copy.deepcopy(RICH), "v1.0.0")
    assert len(ea) > len(e1) * 3
    assert {e.rule_version for e in ea} == {"v2.0.0"}
    assert {e.rule_version for e in e1} == {"v1.0.0"}


def test_unknown_rule_set_version_rejected():
    with pytest.raises(UnknownRuleSetVersion):
        normalize_version("v9.9.9")
    with pytest.raises(UnknownRuleSetVersion):
        audit_snapshot_sync(RICH, "v3")


# ------------------------------------------------------------------ outcomes: NOT_EVALUATED vs FAIL vs N/A

def test_missing_inputs_are_not_evaluated_not_failed():
    snap = {"sku": "S1", "title": "Plain Mug For Coffee Lovers", "description": "A mug. " * 10, "brand": "Mugco", "category": "Kitchen"}
    evals = results_by_id(evaluate_v2(snap))
    # source never captured these -> NOT_EVALUATED (never silently PASS/FAIL)
    for rid in (
        "v2.seo.seo_title_present",
        "v2.seo.meta_description_present",
        "v2.images.image_present",
        "v2.images.image_alt_text_present",
        "v2.variants.variant_skus_unique",
        "v2.seo.tags_present",
        "v2.completeness.price_present",
    ):
        assert evals[rid].status == RuleStatus.NOT_EVALUATED, rid
        assert evals[rid].missing_inputs, rid


def test_empty_captured_field_fails_rather_than_not_evaluated():
    snap = dict(RICH, images=[], tags=[], price="", variants=[])
    evals = results_by_id(evaluate_v2(snap))
    assert evals["v2.images.image_present"].status == RuleStatus.FAIL
    assert evals["v2.seo.tags_present"].status == RuleStatus.FAIL
    assert evals["v2.completeness.price_present"].status == RuleStatus.FAIL


def test_alt_text_only_evaluated_when_source_captures_it():
    plain = results_by_id(evaluate_v2(RICH))["v2.images.image_alt_text_present"]
    assert plain.status == RuleStatus.NOT_EVALUATED
    with_alt = dict(RICH, images=[{"url": "https://cdn.example/a.jpg", "alt": "Front"}, {"url": "https://cdn.example/b.jpg", "alt": ""}])
    assert results_by_id(evaluate_v2(with_alt))["v2.images.image_alt_text_present"].status == RuleStatus.FAIL
    full = dict(RICH, images=[{"url": "https://cdn.example/a.jpg", "alt": "Front"}])
    assert results_by_id(evaluate_v2(full))["v2.images.image_alt_text_present"].status == RuleStatus.PASS


def test_not_evaluated_excluded_from_score_and_reported_in_coverage():
    sparse = {"sku": "S1", "title": "Plain Mug For Coffee Lovers", "description": "A mug for coffee. " * 10, "brand": "Mugco", "category": "Kitchen"}
    report, evals = audit_snapshot_sync(sparse, RULE_SET_VERSION_V2)
    ne = [e for e in evals if e.status == RuleStatus.NOT_EVALUATED]
    assert ne and report.not_evaluated_count == len(ne)
    cov = report.coverage
    assert cov["not_evaluated"] == len(ne)
    assert cov["evaluated"] + cov["not_evaluated"] == cov["applicable"]
    assert 0 < cov["evaluated_ratio"] < 1
    assert "seo_title" in cov["missing_inputs"]
    assert set(cov["by_area"]) >= {"seo", "images", "variants"}
    # Fill the missing inputs: coverage must improve, never degrade
    rich_report, _ = audit_snapshot_sync(RICH, RULE_SET_VERSION_V2)
    assert rich_report.coverage["evaluated_ratio"] > cov["evaluated_ratio"]
    # dimension counts expose not_evaluated
    assert sum(d.not_evaluated_count for d in report.dimension_scores.values()) == len(ne)


def test_not_applicable_when_nothing_to_check():
    evals = results_by_id(evaluate_v2(RICH))
    assert evals["v2.accuracy.compare_at_consistent"].status == RuleStatus.NOT_APPLICABLE
    single = dict(RICH, variants=[{"sku": "X", "price": "1.00", "option_values": {}}])
    assert results_by_id(evaluate_v2(single))["v2.variants.variant_options_defined"].status == RuleStatus.NOT_APPLICABLE


# ------------------------------------------------------------------ rule behaviours

def test_gtin_checksum():
    assert gtin_valid("4006381333931")
    assert not gtin_valid("4006381333932")
    assert not gtin_valid("12345")
    bad = dict(RICH, barcode="4006381333932")
    assert results_by_id(evaluate_v2(bad))["v2.accuracy.gtin_checksum_valid"].status == RuleStatus.FAIL


def test_variant_rules():
    dup = dict(RICH, variants=[
        {"sku": "A", "price": "1.00", "option_values": {"Color": "Red"}},
        {"sku": "A", "price": "1.00", "option_values": {"Color": "Red"}},
    ])
    ev = results_by_id(evaluate_v2(dup))
    assert ev["v2.variants.variant_skus_unique"].status == RuleStatus.FAIL
    assert ev["v2.variants.variant_option_combos_unique"].status == RuleStatus.FAIL
    noprice = dict(RICH, variants=[{"sku": "A", "price": None, "option_values": {"C": "R"}}, {"sku": "B", "price": "2", "option_values": {"C": "B"}}])
    assert results_by_id(evaluate_v2(noprice))["v2.variants.variant_prices_present"].status == RuleStatus.FAIL
    assert results_by_id(evaluate_v2(RICH))["v2.variants.variant_skus_unique"].status == RuleStatus.PASS


def test_policy_rules():
    snap = dict(RICH, description="This miracle cure heals everything. Act now, clinically proven, the best ever! Email sales@x.com")
    ev = results_by_id(evaluate_v2(snap))
    assert ev["v2.policy.medical_claims"].status == RuleStatus.FAIL
    assert ev["v2.policy.superlative_claims"].status == RuleStatus.FAIL
    assert ev["v2.policy.urgency_language"].status == RuleStatus.FAIL
    assert ev["v2.policy.no_external_contact_info"].status == RuleStatus.FAIL
    assert ev["v2.policy.unsupported_claims"].status in (RuleStatus.PASS, RuleStatus.FAIL)


def test_compare_at_consistency():
    snap = dict(RICH, variants=[{"sku": "A", "price": "50", "compare_at_price": "40", "option_values": {"C": "R"}}])
    assert results_by_id(evaluate_v2(snap))["v2.accuracy.compare_at_consistent"].status == RuleStatus.FAIL
    snap["variants"][0]["compare_at_price"] = "80"
    assert results_by_id(evaluate_v2(snap))["v2.accuracy.compare_at_consistent"].status == RuleStatus.PASS


# ------------------------------------------------------------------ category packs

@pytest.mark.parametrize(
    "category,title,expected",
    [
        ("Electronics > Headphones", "Acme Headphones", "electronics"),
        ("Apparel", "Cotton T-Shirt", "apparel"),
        ("Skincare", "Hydrating Serum", "beauty"),
        ("Home > Furniture > Sofas", "Corner Sofa", "furniture"),
        ("General", "Mystery Thing", "general"),
        ("", "", "general"),
    ],
)
def test_pack_resolution(category, title, expected):
    assert resolved_pack({"category": category, "title": title}) == expected


def test_pack_override_via_context():
    assert resolved_pack({"category": "Apparel", "title": "Shirt"}, {"pack": "beauty"}) == "beauty"


def test_pack_rules_only_apply_to_resolved_pack():
    ev = results_by_id(evaluate_v2(RICH))
    assert ev["v2.pack.electronics.power_source"].status == RuleStatus.PASS
    assert ev["v2.pack.electronics.connectivity"].status == RuleStatus.PASS
    assert ev["v2.pack.apparel.material"].status == RuleStatus.NOT_APPLICABLE
    assert ev["v2.pack.furniture.dimensions"].status == RuleStatus.NOT_APPLICABLE

    gap = dict(RICH, attributes={})
    ev2 = results_by_id(evaluate_v2(gap))
    assert ev2["v2.pack.electronics.power_source"].status == RuleStatus.FAIL
    assert ev2["v2.pack.electronics.power_source"].pack == "electronics"


def test_apparel_size_satisfied_by_variant_options():
    snap = {
        "sku": "T1", "title": "Organic Cotton T-Shirt for Men", "description": "Soft shirt. " * 10, "brand": "Wear", "category": "Apparel",
        "attributes": {"material": "100% cotton"},
        "variants": [{"sku": "T1-S", "option_values": {"Size": "S"}, "price": "10"}, {"sku": "T1-M", "option_values": {"Size": "M"}, "price": "10"}],
    }
    ev = results_by_id(evaluate_v2(snap))
    assert ev["v2.pack.apparel.size"].status == RuleStatus.PASS
    assert ev["v2.pack.apparel.material"].status == RuleStatus.PASS
    assert ev["v2.pack.apparel.care_instructions"].status == RuleStatus.FAIL


def test_beauty_furniture_and_general_packs():
    beauty = {"sku": "B1", "title": "Hydrating Face Serum 30ml", "description": "A serum. " * 12, "brand": "Glow", "category": "Skincare",
              "attributes": {"ingredients": "Water, Glycerin", "volume": "30 ml"}}
    ev = results_by_id(evaluate_v2(beauty))
    assert ev["v2.pack.beauty.ingredients"].status == RuleStatus.PASS
    assert ev["v2.pack.beauty.skin_or_hair_type"].status == RuleStatus.FAIL
    furn = {"sku": "F1", "title": "Oak Dining Table Seats Six", "description": "Table. " * 12, "brand": "Oak", "category": "Furniture",
            "attributes": {"material": "Oak", "dimensions": "180x90x75 cm"}}
    evf = results_by_id(evaluate_v2(furn))
    assert evf["v2.pack.furniture.dimensions"].status == RuleStatus.PASS
    assert evf["v2.pack.furniture.assembly"].status == RuleStatus.FAIL
    gen = {"sku": "G1", "title": "Mystery Object Thing Item", "description": "Item. " * 12, "brand": "Z", "category": "Misc"}
    assert results_by_id(evaluate_v2(gen))["v2.pack.general.concrete_specification"].status == RuleStatus.FAIL


# ------------------------------------------------------------------ API: persisted v2 audit + coverage

@pytest.mark.asyncio
async def test_v2_audit_run_persists_coverage_pack_and_updates_workspace_scores():
    async with db_context() as (session_factory, client):
        org_id = await make_org(session_factory)
        store_id = await make_store(session_factory, org_id, platform="csv")
        await make_product(session_factory, org_id, store_id, sku="ACME-100", snapshot=RICH)
        await make_product(
            session_factory, org_id, store_id, sku="BARE-1",
            snapshot={"sku": "BARE-1", "title": "Bare", "description": "x", "brand": "", "category": "Electronics"},
        )

        async def _org():
            return org_id

        app.dependency_overrides[get_current_org_id] = _org
        try:
            res = await client.post("/v1/audits", json={"rule_set_version": "v2.0.0"})
            assert res.status_code == 201, res.text
            run = res.json()
            assert run["rule_set_version"] == "v2.0.0"
            ss = run["summary_scores"]
            assert ss["rule_set_version"] == "v2.0.0"
            assert ss["coverage"]["total_rules"] > 100
            assert 0 < ss["coverage"]["evaluated_ratio"] <= 1
            assert ss["pack_distribution"].get("electronics") == 2

            results = (await client.get(f"/v1/audits/{run['id']}/results")).json()
            assert len(results) == 2
            assert results[0]["score"] < results[1]["score"]
            for r in results:
                assert r["pack"] == "electronics"
                assert r["coverage"]["by_area"]["seo"]
            assert any(i["rule_id"].startswith("v2.") for i in results[0]["issues"])

            # workspace denormalized fields now populated by the audit
            ws = (await client.get("/v1/products?workspace=true")).json()
            by_sku = {i["sku"]: i for i in ws["items"]}
            assert by_sku["ACME-100"]["quality_score"] is not None
            assert by_sku["BARE-1"]["issue_count"] > by_sku["ACME-100"]["issue_count"]

            # v1 run on same data still works and is pinned to v1
            v1 = (await client.post("/v1/audits", json={"rule_set_version": "v1.0.0"})).json()
            assert v1["rule_set_version"] == "v1.0.0"
            v1_results = (await client.get(f"/v1/audits/{v1['id']}/results")).json()
            assert all(r["pack"] is None and r["coverage"] is None for r in v1_results)

            # unknown version is a clear client error
            bad = await client.post("/v1/audits", json={"rule_set_version": "v7"})
            assert bad.status_code == 422
        finally:
            app.dependency_overrides.pop(get_current_org_id, None)


@pytest.mark.asyncio
async def test_rules_and_packs_endpoints():
    async with db_context() as (session_factory, client):
        v1 = (await client.get("/v1/audits/rules")).json()
        assert len(v1) == 16
        v2 = (await client.get("/v1/audits/rules?rule_set_version=v2.0.0")).json()
        assert 50 <= len(v2) <= 75
        assert all(r["area"] for r in v2)
        assert (await client.get("/v1/audits/rules?rule_set_version=nope")).status_code == 422
        packs = (await client.get("/v1/audits/packs")).json()
        assert [p["pack"] for p in packs["packs"]] == ["electronics", "apparel", "beauty", "furniture", "general"]
        assert packs["packs"][0]["required"]


@pytest.mark.asyncio
async def test_audit_tenant_isolation_with_v2():
    async with db_context() as (session_factory, client):
        org_a = await make_org(session_factory, "A")
        org_b = await make_org(session_factory, "B")
        await make_product(session_factory, org_a, None, sku="A-1", snapshot=RICH)
        current = {"org": org_a}

        async def _org():
            return current["org"]

        app.dependency_overrides[get_current_org_id] = _org
        try:
            run = (await client.post("/v1/audits", json={"rule_set_version": "v2.0.0"})).json()
            assert run["summary_scores"]["items_evaluated"] == 1
            current["org"] = org_b
            assert (await client.get(f"/v1/audits/{run['id']}")).status_code == 404
            run_b = (await client.post("/v1/audits", json={"rule_set_version": "v2.0.0"})).json()
            assert run_b["summary_scores"]["items_evaluated"] == 0
        finally:
            app.dependency_overrides.pop(get_current_org_id, None)


# ------------------------------------------------------------------ SEO intelligence honesty

def test_seo_audit_is_grounded_and_has_no_fabricated_volumes():
    snap = {"sku": "S", "title": "Wireless Headphones", "description": "Good sound. " * 10, "brand": "Acme", "category": "Electronics"}
    out = seo_audit_snapshot(snap)
    assert out["search_volume"] is None
    assert "search-volume" in out["data_limits"]
    recs = {r["rule_id"]: r for r in out["recommendations"]}
    assert recs["v2.seo.brand_in_title"]["suggested_value"] == "Acme Wireless Headphones"
    # SEO title/meta were never captured -> NOT evaluated, not recommended as failures
    ne_ids = {x["rule_id"] for x in out["not_evaluated"]}
    assert "v2.seo.seo_title_present" in ne_ids and "v2.seo.meta_description_present" in ne_ids
    assert "v2.seo.seo_title_present" not in recs
    assert out["checks_not_evaluated"] >= 2
    # recommendations never contain invented numbers like volumes/traffic
    blob = str(out["recommendations"]).lower()
    assert "monthly searches" not in blob and "traffic" not in blob and "volume" not in blob


def test_seo_suggestion_only_when_fact_available():
    snap = {"sku": "S", "title": "", "description": "", "brand": "", "category": ""}
    out = seo_audit_snapshot(snap)
    for r in out["recommendations"]:
        assert r["suggested_value"] is None


@pytest.mark.asyncio
async def test_seo_api_overview_and_product_with_isolation():
    async with db_context() as (session_factory, client):
        org_a = await make_org(session_factory, "A")
        org_b = await make_org(session_factory, "B")
        created = await make_product(session_factory, org_a, None, sku="A-1", snapshot=RICH)
        await make_product(session_factory, org_b, None, sku="B-1", snapshot=RICH)
        current = {"org": org_a}

        async def _org():
            return current["org"]

        app.dependency_overrides[get_current_org_id] = _org
        try:
            ov = (await client.get("/v1/seo/overview")).json()
            assert ov["products_analyzed"] == 1
            assert ov["search_volume"] is None
            assert "seo_title" in ov["missing_inputs"]
            one = await client.get(f"/v1/seo/products/{created['product_id']}")
            assert one.status_code == 200
            assert one.json()["sku"] == "A-1"
            current["org"] = org_b
            assert (await client.get(f"/v1/seo/products/{created['product_id']}")).status_code == 404
            assert (await client.get(f"/v1/seo/products/{uuid.uuid4()}")).status_code == 404
        finally:
            app.dependency_overrides.pop(get_current_org_id, None)


# ------------------------------------------------------------------ migration

def test_migration_0008_chain_and_idempotent(tmp_path):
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
    cols = {c["name"] for c in inspect(engine).get_columns("audit_results")}
    assert {"pack", "coverage"} <= cols
    engine.dispose()
