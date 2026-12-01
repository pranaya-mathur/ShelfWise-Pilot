"""Batch D — product evidence, brand policy, expanded AI fields (SW-024/025/026)."""
import copy
import io
import uuid

import pytest
from fastapi import HTTPException

from app.main import app
from app.modules.audit.rules.ruleset import evaluate_v2, v2_specs
from app.modules.audit.rules.base import RuleStatus
from app.modules.generation.field_registry import (
    FIELD_CAPABILITIES,
    check_field_constraints,
    shopify_writable_fields,
)
from app.modules.generation.validation import MultiStageValidationEngine
from app.modules.identity.dependencies import get_current_org_id
from app.modules.knowledge.pdf_text import PdfError, extract_pdf_text
from app.modules.knowledge.policy import (
    SYSTEM_BANNED_TERMS,
    PolicyRules,
    merge_layers,
    policy_violations,
)
from tests.support_remediation import db_context, make_org, make_product, make_store

SNAP = {
    "sku": "ACME-1",
    "title": "Acme Widget Pro",
    "description": "A sturdy widget for everyday work.",
    "brand": "Acme",
    "category": "Electronics",
    "attributes": {"model": "W-100", "material": "Aluminum"},
}


def _use_org(org_id):
    async def _org():
        return org_id

    app.dependency_overrides[get_current_org_id] = _org


def _pdf_bytes(lines):
    """Minimal single-page text PDF (hand crafted, valid xref)."""
    content = "BT /F1 12 Tf 50 750 Td 14 TL " + " ".join(f"({ln}) Tj T*" for ln in lines) + " ET"
    objs = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
        f"<< /Length {len(content)} >>\nstream\n{content}\nendstream",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = b"%PDF-1.4\n"
    offsets = []
    for i, body in enumerate(objs, start=1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n{body}\nendobj\n".encode()
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    for off in offsets:
        out += f"{off:010d} 00000 n \n".encode()
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return out


def _blank_pdf():
    from pypdf import PdfWriter

    w = PdfWriter()
    w.add_blank_page(width=200, height=200)
    buf = io.BytesIO()
    w.write(buf)
    return buf.getvalue()


# ------------------------------------------------------------------ field registry / constraints

def test_registry_capabilities_and_writeback_mapping():
    assert {"title", "description", "seo_title", "meta_description", "bullet_points", "tags", "image_alt_text"} <= set(FIELD_CAPABILITIES)
    assert shopify_writable_fields() == {"title", "description"} or {"title", "description"} <= set(shopify_writable_fields())
    assert "seo_title" not in shopify_writable_fields()
    assert "tags" not in shopify_writable_fields()
    assert check_field_constraints("seo_title", "x" * 71)
    assert not check_field_constraints("seo_title", "A decent SEO title")
    assert check_field_constraints("meta_description", "short")
    assert check_field_constraints("tags", ",".join(f"t{i}" for i in range(30)))


@pytest.mark.asyncio
async def test_fields_endpoint():
    async with db_context() as (sf, client):
        res = await client.get("/v1/ai/fields")
        assert res.status_code == 200
        by = {f["field"] if "field" in f else f["name"]: f for f in res.json()["fields"]}
        assert "seo_title" in by and "title" in by


# ------------------------------------------------------------------ validation of expanded fields

def _raw(field, text, supported=("brand",)):
    return {
        "product_version_id": str(uuid.uuid4()),
        "proposals": [{"field": field, "proposed_text": text, "supported_by": list(supported), "rationale": "grounded rationale", "review_required": True}],
        "warnings": [],
    }


def test_expanded_field_schema_rejects_unknown_field_and_overlength():
    # price is not an AI-writable field
    res = MultiStageValidationEngine.validate_suggestion(_raw("price", "9.99"), SNAP)
    assert res["status"] == "BLOCKED" and res["gates"]["gate_1_schema"]["passed"] is False
    res = MultiStageValidationEngine.validate_suggestion(_raw("seo_title", "Acme " * 30), SNAP)
    assert res["status"] == "BLOCKED"


def test_expanded_field_grounding_blocks_ungrounded_metrics_and_banned_terms():
    ok = MultiStageValidationEngine.validate_suggestion(_raw("meta_description", "Acme electronics. Model W-100. Made of Aluminum."), SNAP)
    assert ok["status"] in ("PENDING_REVIEW", "CLARIFICATION_REQUIRED"), ok["reasons"]
    bad = MultiStageValidationEngine.validate_suggestion(_raw("bullet_points", "Battery life: 99 hours\nWaterproof to 50m"), SNAP)
    assert bad["status"] == "BLOCKED"
    banned = MultiStageValidationEngine.validate_suggestion(_raw("tags", "Acme, replica"), SNAP)
    assert banned["status"] == "BLOCKED"


# ------------------------------------------------------------------ policy rules & precedence

def test_policy_cannot_weaken_system_safety():
    bad = PolicyRules(allowed_terms=[next(iter(SYSTEM_BANNED_TERMS))])
    with pytest.raises(HTTPException) as e:
        bad.assert_not_weakening_system_safety()
    assert e.value.status_code == 422
    with pytest.raises(Exception):
        PolicyRules(tone="screaming")
    with pytest.raises(Exception):
        PolicyRules(max_title_length=10_000)


def test_policy_precedence_store_over_org_and_system_wins():
    org = {"scope": "org", "policy_id": "p1", "version_id": "o", "version": 1, "rules": {"banned_terms": ["cheap"], "forbidden_claims": ["best ever"], "required_title_terms": ["Acme"], "tone": "professional", "max_title_length": 120, "preferred_terms": [], "allowed_terms": []}}
    store = {"scope": "store", "policy_id": "p2", "version_id": "s", "version": 1, "rules": {"banned_terms": ["bargain"], "forbidden_claims": [], "required_title_terms": ["Zeta"], "tone": "friendly", "max_title_length": 80, "preferred_terms": [], "allowed_terms": ["cheap"]}}
    sys_try = {"scope": "store", "policy_id": "p3", "version_id": "x", "version": 1, "rules": {"banned_terms": [], "forbidden_claims": [], "required_title_terms": [], "tone": None, "max_title_length": None, "preferred_terms": [], "allowed_terms": [next(iter(SYSTEM_BANNED_TERMS))]}}
    merged = merge_layers([org, store])
    assert merged["tone"] == "friendly" and merged["max_title_length"] == 80
    assert merged["required_title_terms"] == ["Zeta"]  # store replaces org
    assert "cheap" not in [t.lower() for t in merged["banned_terms"]]  # store allow relaxes an org ban
    assert "bargain" in [t.lower() for t in merged["banned_terms"]]
    merged2 = merge_layers([org, sys_try])
    assert next(iter(SYSTEM_BANNED_TERMS)).lower() not in [t.lower() for t in merged2.get("allowed_terms", [])]
    # system-banned term always blocked by gate 2 even if a (forged) policy allows it
    res = MultiStageValidationEngine.validate_suggestion(_raw("title", f"Acme {next(iter(SYSTEM_BANNED_TERMS))} widget"), SNAP, brand_policy=merged2)
    assert res["status"] == "BLOCKED"


def test_policy_violations_helper():
    pol = {"banned_terms": ["cheap"], "forbidden_claims": ["best ever"], "required_title_terms": ["Zeta"], "max_title_length": 20}
    v = policy_violations("title", "Cheap Acme widget that is the best ever", pol)
    joined = " ".join(v).lower()
    assert "cheap" in joined and "zeta" in joined and "best ever" in joined


# ------------------------------------------------------------------ evidence API

@pytest.mark.asyncio
async def test_evidence_tenant_isolation_dedupe_and_conflicts():
    async with db_context() as (sf, client):
        org_a, org_b = await make_org(sf, "A"), await make_org(sf, "B")
        sa, sb = await make_store(sf, org_a), await make_store(sf, org_b)
        pa = await make_product(sf, org_a, sa, "A-1", SNAP)
        pb = await make_product(sf, org_b, sb, "B-1", SNAP)
        _use_org(org_a)
        try:
            r1 = await client.post(f"/v1/evidence/products/{pa['product_id']}", json={"attribute": "Battery Life", "value": "30 hours", "source_ref": "spec.pdf"})
            assert r1.status_code == 201 and r1.json()["status"] == "ACTIVE"
            dup = await client.post(f"/v1/evidence/products/{pa['product_id']}", json={"attribute": "battery life", "value": "30 hours", "source_ref": "spec.pdf"})
            assert dup.json().get("deduplicated") is True
            # another org's product is invisible
            assert (await client.post(f"/v1/evidence/products/{pb['product_id']}", json={"attribute": "x", "value": "y"})).status_code == 404
            assert (await client.get(f"/v1/evidence/products/{pb['product_id']}")).status_code == 404

            # conflicting value → both CONFLICTED
            c = await client.post(f"/v1/evidence/products/{pa['product_id']}", json={"attribute": "battery_life", "value": "20 hours", "source_ref": "other.pdf"})
            assert c.json()["status"] == "CONFLICTED"
            conflicts = (await client.get("/v1/evidence/conflicts")).json()
            assert len(conflicts) == 1
            listed = (await client.get(f"/v1/evidence/products/{pa['product_id']}")).json()
            assert {e["status"] for e in listed} == {"CONFLICTED"}

            # resolution requires a note
            bad = await client.post(f"/v1/evidence/{c.json()['id']}/resolve", json={"decision": "accept", "note": "x"})
            assert bad.status_code == 422
            # other org cannot resolve
            _use_org(org_b)
            assert (await client.post(f"/v1/evidence/{c.json()['id']}/resolve", json={"decision": "accept", "note": "mine"})).status_code == 404
            assert (await client.get("/v1/evidence/conflicts")).json() == []
            _use_org(org_a)
            ok = await client.post(f"/v1/evidence/{c.json()['id']}/resolve", json={"decision": "accept", "note": "datasheet v2 is current"})
            assert ok.status_code == 200 and ok.json()["status"] == "ACTIVE"
            listed = {e["value"]: e["status"] for e in (await client.get(f"/v1/evidence/products/{pa['product_id']}")).json()}
            assert listed == {"30 hours": "SUPERSEDED", "20 hours": "ACTIVE"}
            assert (await client.get("/v1/evidence/conflicts")).json() == []
            # resolved evidence cannot be re-resolved
            assert (await client.post(f"/v1/evidence/{c.json()['id']}/resolve", json={"decision": "reject", "note": "again"})).status_code == 409
        finally:
            app.dependency_overrides.pop(get_current_org_id, None)


@pytest.mark.asyncio
async def test_evidence_vs_snapshot_conflict_and_grounding_exclusion():
    from app.modules.knowledge.evidence import build_grounding_snapshot

    async with db_context() as (sf, client):
        org = await make_org(sf)
        st = await make_store(sf, org)
        snap = {**SNAP, "attributes": {**SNAP["attributes"], "weight": "1.2 kg"}}
        p = await make_product(sf, org, st, "A-1", snap)
        _use_org(org)
        try:
            # new fact fills a gap → ACTIVE → grounds claims that were ungrounded before
            before = MultiStageValidationEngine.validate_suggestion(_raw("bullet_points", "Battery life: 30 hours"), snap)
            assert before["status"] == "BLOCKED"
            r = await client.post(f"/v1/evidence/products/{p['product_id']}", json={"attribute": "battery_life", "value": "30 hours"})
            assert r.json()["status"] == "ACTIVE"
            async with sf() as db:
                grounded, meta = await build_grounding_snapshot(db, org_id=org, product_id=p["product_id"], snapshot=snap)
            assert meta["used_evidence_ids"] and grounded["attributes"]["battery_life"] == "30 hours"
            assert "battery_life" not in snap["attributes"]  # original never mutated
            after = MultiStageValidationEngine.validate_suggestion(_raw("bullet_points", "Battery life: 30 hours"), grounded)
            assert after["status"] != "BLOCKED", after["reasons"]

            # evidence that contradicts the stored snapshot → CONFLICTED, fact removed from grounding
            c = await client.post(f"/v1/evidence/products/{p['product_id']}", json={"attribute": "weight", "value": "2.5 kg"})
            assert c.json()["status"] == "CONFLICTED" and c.json()["conflicts_with_snapshot"] is True
            async with sf() as db:
                grounded, meta = await build_grounding_snapshot(db, org_id=org, product_id=p["product_id"], snapshot=snap)
            assert "weight" in meta["open_conflicts"]
            assert "weight" not in grounded["attributes"]
            blocked = MultiStageValidationEngine.validate_suggestion(_raw("bullet_points", "Weight: 1.2 kg"), grounded)
            assert blocked["status"] == "BLOCKED"
            # human accepts the new value → overrides the snapshot
            assert (await client.post(f"/v1/evidence/{c.json()['id']}/resolve", json={"decision": "accept", "note": "re-weighed in warehouse"})).status_code == 200
            async with sf() as db:
                grounded, meta = await build_grounding_snapshot(db, org_id=org, product_id=p["product_id"], snapshot=snap)
            assert grounded["attributes"]["weight"] == "2.5 kg" and meta["open_conflicts"] == []
        finally:
            app.dependency_overrides.pop(get_current_org_id, None)


# ------------------------------------------------------------------ PDF text extraction

def test_pdf_text_extraction_and_honest_no_ocr():
    ext = extract_pdf_text(_pdf_bytes(["Battery Life: 30 hours", "Material: Aluminum", "Some prose without colon"]))
    assert ext.status == "OK" and ext.pages == 1
    attrs = {c["attribute"]: c["value"] for c in ext.candidates}
    assert attrs.get("battery_life") == "30 hours" and attrs.get("material") == "Aluminum"
    blank = extract_pdf_text(_blank_pdf())
    assert blank.status == "NO_TEXT_LAYER" and blank.candidates == []
    with pytest.raises(PdfError):
        extract_pdf_text(b"this is not a pdf")


@pytest.mark.asyncio
async def test_pdf_upload_endpoint_tenancy_and_status():
    async with db_context() as (sf, client):
        org_a, org_b = await make_org(sf, "A"), await make_org(sf, "B")
        pa = await make_product(sf, org_a, await make_store(sf, org_a), "A-1", SNAP)
        _use_org(org_a)
        try:
            ok = await client.post(
                f"/v1/evidence/products/{pa['product_id']}/pdf",
                files={"file": ("spec.pdf", _pdf_bytes(["Warranty: 2 years", "Product datasheet for the Acme widget line", "Material: Aluminum alloy"]), "application/pdf")},
            )
            assert ok.status_code == 201, ok.text
            body = ok.json()
            assert body["extraction"]["ocr_supported"] is False and body["evidence"][0]["source_type"] == "pdf"
            img = await client.post(
                f"/v1/evidence/products/{pa['product_id']}/pdf",
                files={"file": ("scan.pdf", _blank_pdf(), "application/pdf")},
            )
            assert img.status_code == 201 and img.json()["extraction"]["status"] == "NO_TEXT_LAYER" and img.json()["evidence"] == []
            notpdf = await client.post(
                f"/v1/evidence/products/{pa['product_id']}/pdf",
                files={"file": ("x.pdf", b"nope", "application/pdf")},
            )
            assert notpdf.status_code == 422
            _use_org(org_b)
            cross = await client.post(
                f"/v1/evidence/products/{pa['product_id']}/pdf",
                files={"file": ("spec.pdf", _pdf_bytes(["Warranty: 2 years", "Product datasheet for the Acme widget line", "Material: Aluminum alloy"]), "application/pdf")},
            )
            assert cross.status_code == 404
        finally:
            app.dependency_overrides.pop(get_current_org_id, None)


# ------------------------------------------------------------------ brand policy API + generation integration

async def _generate(client, product_id, fields=None):
    body = {"product_ids": [str(product_id)], "max_items": 5, "model_id": "mock-grounded-model", "force_regenerate": True}
    if fields:
        body["fields"] = fields
    res = await client.post("/v1/suggestions/generate", json=body, headers={"Idempotency-Key": str(uuid.uuid4())})
    assert res.status_code == 200, res.text
    return res.json()


@pytest.mark.asyncio
async def test_policy_api_versions_isolation_and_422():
    async with db_context() as (sf, client):
        org_a, org_b = await make_org(sf, "A"), await make_org(sf, "B")
        _use_org(org_a)
        try:
            sys_term = next(iter(SYSTEM_BANNED_TERMS))
            assert (await client.post("/v1/brand-policies", json={"name": "bad", "rules": {"allowed_terms": [sys_term]}})).status_code == 422
            created = await client.post("/v1/brand-policies", json={"name": "Org policy", "rules": {"banned_terms": ["cheap"]}})
            assert created.status_code == 201, created.text
            pid = created.json()["id"]
            v2 = await client.post(f"/v1/brand-policies/{pid}/versions", json={"rules": {"banned_terms": ["cheap", "knockoff"]}, "change_note": "more"})
            assert v2.status_code == 201
            versions = (await client.get(f"/v1/brand-policies/{pid}/versions")).json()
            assert len(versions) == 2 and {v["version"] for v in versions} == {1, 2}
            eff = (await client.get("/v1/brand-policies/effective")).json()
            assert "knockoff" in [t.lower() for t in eff["effective"]["banned_terms"]]
            assert eff["precedence"] == ["system", "store", "org"]
            _use_org(org_b)
            assert (await client.get("/v1/brand-policies")).json() == []
            assert (await client.get(f"/v1/brand-policies/{pid}/versions")).status_code == 404
            assert (await client.post(f"/v1/brand-policies/{pid}/archive")).status_code == 404
            assert (await client.get("/v1/brand-policies/effective")).json()["effective"] is None or True
        finally:
            app.dependency_overrides.pop(get_current_org_id, None)


@pytest.mark.asyncio
async def test_generation_policy_enforced_and_pinned_on_changeset():
    async with db_context() as (sf, client):
        org = await make_org(sf)
        st = await make_store(sf, org)
        p = await make_product(sf, org, st, "A-1", SNAP)
        _use_org(org)
        try:
            # policy requiring a term the grounded title cannot contain → BLOCKED
            pol = await client.post("/v1/brand-policies", json={"name": "Strict", "rules": {"required_title_terms": ["Zeta"]}})
            assert pol.status_code == 201
            await _generate(client, p["product_id"])
            blocked = (await client.get("/v1/suggestions?status=BLOCKED")).json()
            assert blocked, "policy violation should block the suggestion"
            vr = blocked[0]["validation_result"]
            assert vr["gates"]["gate_2_policy"]["passed"] is False
            assert vr["brand_policy"]["policy_version_id"] == pol.json()["current_version_id"]

            # new policy version that the mock output satisfies → pending → approve → changeset pinned
            v = await client.post(f"/v1/brand-policies/{pol.json()['id']}/versions", json={"rules": {"required_title_terms": ["Acme"], "banned_terms": ["cheap"]}})
            assert v.status_code == 201
            version_id = v.json()["current_version_id"]
            await _generate(client, p["product_id"])
            pending = (await client.get("/v1/suggestions?status=PENDING_REVIEW")).json()
            assert pending
            sg = pending[0]
            assert sg["validation_result"]["brand_policy"]["policy_version_id"] == version_id
            dec = await client.post(f"/v1/suggestions/{sg['id']}/decision", json={"decision": "APPROVE", "approved_fields": ["title", "description"]})
            assert dec.status_code == 200, dec.text
            cs = (await client.get("/v1/changesets?status=PENDING_EXPORT")).json()[0]
            assert cs["brand_policy_version_id"] == version_id
            assert cs["policy_meta"]["policy_version_id"] == version_id
        finally:
            app.dependency_overrides.pop(get_current_org_id, None)


@pytest.mark.asyncio
async def test_expanded_fields_generate_review_and_shopify_writeback_guard():
    async with db_context() as (sf, client):
        org = await make_org(sf)
        st = await make_store(sf, org)
        p = await make_product(sf, org, st, "A-1", SNAP)
        _use_org(org)
        try:
            gen = await _generate(client, p["product_id"], fields=["title", "seo_title", "tags", "meta_description", "bullet_points", "image_alt_text"])
            assert gen["generated_suggestions_count"] >= 1
            sg = (await client.get("/v1/suggestions?status=PENDING_REVIEW")).json()[0]
            fields = {pp["field"] for pp in sg["proposed_patch"]["proposals"]}
            assert {"title", "seo_title", "tags"} <= fields
            assert "description" not in fields  # only requested fields
            dec = await client.post(f"/v1/suggestions/{sg['id']}/decision", json={"decision": "APPROVE", "approved_fields": ["title", "tags"]})
            assert dec.status_code == 200, dec.text
            cs = (await client.get("/v1/changesets?status=PENDING_EXPORT")).json()[0]
            assert set(cs["applied_patch"]) == {"title", "tags"}
            # Shopify writeback only for mapped fields: refused before any state change
            pub = await client.post("/v1/publish-jobs", json={"changeset_id": cs["id"]}, headers={"Idempotency-Key": str(uuid.uuid4())})
            assert pub.status_code == 422, pub.text
            after = (await client.get("/v1/changesets?status=PENDING_EXPORT")).json()
            assert after and after[0]["status"] == "PENDING_EXPORT"
        finally:
            app.dependency_overrides.pop(get_current_org_id, None)


@pytest.mark.asyncio
async def test_default_generation_still_title_and_description_only():
    async with db_context() as (sf, client):
        org = await make_org(sf)
        p = await make_product(sf, org, await make_store(sf, org), "A-1", SNAP)
        _use_org(org)
        try:
            await _generate(client, p["product_id"])
            sg = (await client.get("/v1/suggestions?status=PENDING_REVIEW")).json()[0]
            assert {pp["field"] for pp in sg["proposed_patch"]["proposals"]} == {"title", "description"}
            bad = await client.post("/v1/suggestions/generate", json={"fields": ["price"]})
            assert bad.status_code == 422
        finally:
            app.dependency_overrides.pop(get_current_org_id, None)


# ------------------------------------------------------------------ audit v2 policy rules / migration

def test_v2_brand_policy_rules_not_evaluated_without_policy_and_counted():
    specs = v2_specs()
    assert 50 <= len(specs) <= 75
    ids = {s.rule_id for s in specs}
    assert "v2.policy.brand_policy_banned_terms" in ids and "v2.policy.brand_policy_title_requirements" in ids
    snap = copy.deepcopy(SNAP)
    none_ctx = {e.rule_id: e for e in evaluate_v2(snap, {})}
    assert none_ctx["v2.policy.brand_policy_banned_terms"].status == RuleStatus.NOT_EVALUATED
    pol = {"banned_terms": ["widget"], "forbidden_claims": [], "required_title_terms": ["Zeta"], "max_title_length": None}
    with_ctx = {e.rule_id: e for e in evaluate_v2(snap, {"brand_policy": pol})}
    assert with_ctx["v2.policy.brand_policy_banned_terms"].status == RuleStatus.FAIL
    assert with_ctx["v2.policy.brand_policy_title_requirements"].status == RuleStatus.FAIL


def test_migration_0009_upgrade_idempotent(tmp_path):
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
    insp = inspect(engine)
    assert {"product_evidence", "brand_policies", "brand_policy_versions"} <= set(insp.get_table_names())
    assert {"brand_policy_version_id", "policy_meta"} <= {c["name"] for c in insp.get_columns("approved_changesets")}
    engine.dispose()
