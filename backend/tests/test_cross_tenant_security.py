import pytest
import uuid
from datetime import datetime, timezone
from httpx import AsyncClient, ASGITransport
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession
from sqlalchemy.pool import StaticPool

from app.main import app
from app.core.database import Base, get_async_db
from app.modules.identity.models import Organization
from app.modules.catalog.models import Store, Product, ProductVersion
from app.modules.audit.models import AuditRun, AuditResult, Issue
from app.modules.generation.models import Suggestion
from app.modules.review.models import ReviewDecision, ApprovedChangeset
from app.modules.delivery.models import ExportJob


@pytest.mark.asyncio
async def test_cross_tenant_security_penetration_suite():
    """
    Step 8.1: Cross-Tenant Security Test Suite per Blueprint Section 03, 08 & 13.
    Verifies that Tenant Beta cannot read, audit, suggest, review, changeset,
    export, or publish Tenant Alpha's assets. All attempts must return 404
    (Zero Existence Leakage).
    """
    async_engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    async_session = async_sessionmaker(
        bind=async_engine,
        class_=AsyncSession,
        expire_on_commit=False,
    )

    async with async_engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    async def override_get_async_db():
        async with async_session() as session:
            yield session

    app.dependency_overrides[get_async_db] = override_get_async_db

    # 1. Setup Tenant Alpha and Tenant Beta Organizations
    org_alpha_id = uuid.uuid4()
    org_beta_id = uuid.uuid4()

    async with async_session() as db:
        org_a = Organization(
            id=org_alpha_id,
            name="Tenant Alpha Corp",
            status="active",
            plan="enterprise",
        )
        org_b = Organization(
            id=org_beta_id,
            name="Tenant Beta Ltd",
            status="active",
            plan="enterprise",
        )
        db.add_all([org_a, org_b])

        # Store for Tenant Alpha
        store_a = Store(
            org_id=org_alpha_id,
            platform="shopify",
            external_store_id="tenant-alpha.myshopify.com",
            encrypted_credentials_ref="mock_encrypted_token_alpha",
        )
        db.add(store_a)
        await db.flush()

        # Product & Version for Tenant Alpha
        prod_a = Product(
            org_id=org_alpha_id,
            store_id=store_a.id,
            sku="SKU-ALPHA-999",
            category="Home Goods",
            external_product_id="gid://shopify/Product/999111",
        )
        db.add(prod_a)
        await db.flush()

        ver_a = ProductVersion(
            product_id=prod_a.id,
            version_seq=1,
            checksum="alpha_checksum_12345",
            source_snapshot={
                "sku": "SKU-ALPHA-999",
                "title": "Alpha Ergonomic Chair",
                "description": "Premium office chair for Alpha executives",
            },
        )
        db.add(ver_a)
        await db.flush()
        prod_a.current_version_id = ver_a.id

        # Audit Run for Tenant Alpha
        audit_a = AuditRun(
            org_id=org_alpha_id,
            rule_set_version="v1.0.0",
            status="COMPLETED",
            summary_scores={
                "overall_score": 85,
                "items_evaluated": 1,
                "descriptions_to_review": 0,
                "missing_specifications": 0,
            },
        )
        db.add(audit_a)
        await db.flush()

        audit_res_a = AuditResult(
            audit_run_id=audit_a.id,
            product_version_id=ver_a.id,
            score=85,
            dimension_scores={},
        )
        db.add(audit_res_a)
        await db.flush()

        issue_a = Issue(
            audit_result_id=audit_res_a.id,
            rule_id="RULE_TEST_01",
            field_path="title",
            severity="WARNING",
            evidence="Evidence for Alpha",
            message="Title issue",
        )
        db.add(issue_a)

        # AI Suggestion for Tenant Alpha
        sugg_a = Suggestion(
            product_version_id=ver_a.id,
            prompt_version="v1.0.0",
            model_id="mock-flash",
            status="PENDING_REVIEW",
            proposed_patch={
                "proposals": [
                    {
                        "field": "title",
                        "proposed_text": "Optimized Alpha Ergonomic Chair",
                        "supported_by": ["facts"],
                        "rationale": "High SEO clarity",
                    }
                ]
            },
            validation_result={"passed_all": True, "status": "PASSED", "gates": {}},
        )
        db.add(sugg_a)
        await db.flush()

        dec_a = ReviewDecision(
            suggestion_id=sugg_a.id,
            actor_id="reviewer-alpha",
            decision="APPROVE",
            approved_fields=["title"],
        )
        db.add(dec_a)
        await db.flush()

        # Approved Changeset for Tenant Alpha
        cs_a = ApprovedChangeset(
            org_id=org_alpha_id,
            product_id=prod_a.id,
            source_version_id=ver_a.id,
            source_version_hash=ver_a.checksum,
            suggestion_id=sugg_a.id,
            review_decision_id=dec_a.id,
            applied_patch={"title": "Optimized Alpha Ergonomic Chair"},
            status="PENDING_EXPORT",
        )
        db.add(cs_a)

        # Export Job for Tenant Alpha
        export_a = ExportJob(
            org_id=org_alpha_id,
            export_type="CSV",
            status="COMPLETED",
            object_key="exports/alpha_export.csv",
            record_count=1,
            file_size_bytes=1024,
            checksum="export_checksum_abc123",
        )
        db.add(export_a)

        await db.commit()

        # Store IDs for penetration testing
        p_id = str(prod_a.id)
        a_id = str(audit_a.id)
        s_id = str(sugg_a.id)
        cs_id = str(cs_a.id)
        exp_id = str(export_a.id)

    # 2. Execute Penetration Invasions as Tenant Beta
    beta_headers = {"X-Tenant-Id": str(org_beta_id)}

    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            # -------------------------------------------------------------
            # Attack 1: Attempt to read Tenant Alpha's product
            # -------------------------------------------------------------
            res = await client.get(f"/v1/products/{p_id}", headers=beta_headers)
            assert res.status_code == 404, "Tenant Beta must receive 404 for Tenant Alpha product"

            res_issues = await client.get(f"/v1/products/{p_id}/issues", headers=beta_headers)
            assert res_issues.status_code == 404, "Tenant Beta must receive 404 for Tenant Alpha product issues"

            res_list = await client.get("/v1/products", headers=beta_headers)
            assert res_list.status_code == 200
            beta_products = res_list.json()
            assert not any(p["id"] == p_id for p in beta_products), "Tenant Beta must not see Tenant Alpha product"

            # -------------------------------------------------------------
            # Attack 2: Attempt to read Tenant Alpha's audit run
            # -------------------------------------------------------------
            res_audit = await client.get(f"/v1/audits/{a_id}", headers=beta_headers)
            assert res_audit.status_code == 404, "Tenant Beta must receive 404 for Tenant Alpha audit run"

            res_latest = await client.get("/v1/audits/latest", headers=beta_headers)
            assert res_latest.status_code == 200
            assert res_latest.json() is None, "Tenant Beta latest audit must be None, not Tenant Alpha's"

            # -------------------------------------------------------------
            # Attack 3: Attempt to read or review Tenant Alpha's AI suggestions
            # -------------------------------------------------------------
            res_suggs = await client.get("/v1/suggestions", headers=beta_headers)
            assert res_suggs.status_code == 200
            assert not any(s["id"] == s_id for s in res_suggs.json()), "Tenant Beta must not list Alpha suggestions"

            res_single_sugg = await client.get(f"/v1/suggestions/{s_id}", headers=beta_headers)
            assert res_single_sugg.status_code == 404, "Tenant Beta cannot read Tenant Alpha single suggestion"

            # Attempt to approve Tenant Alpha's suggestion
            res_approve = await client.post(
                f"/v1/suggestions/{s_id}/decision",
                json={
                    "decision": "APPROVE",
                    "approved_fields": ["title"],
                },
                headers=beta_headers,
            )
            assert res_approve.status_code == 404, "Tenant Beta cannot approve Tenant Alpha suggestion"

            # -------------------------------------------------------------
            # Attack 4: Attempt to view or publish Tenant Alpha's changeset
            # -------------------------------------------------------------
            res_cs = await client.get("/v1/changesets", headers=beta_headers)
            assert res_cs.status_code == 200
            assert not any(c["id"] == cs_id for c in res_cs.json()), "Tenant Beta must not see Alpha changesets"

            res_pub = await client.post(
                "/v1/stores/shopify/publish",
                json={"approved_changeset_id": cs_id},
                headers=beta_headers,
            )
            assert res_pub.status_code == 404, "Tenant Beta cannot publish Tenant Alpha changeset"

            # -------------------------------------------------------------
            # Attack 5: Attempt to download Tenant Alpha's export artifacts
            # -------------------------------------------------------------
            res_exp = await client.get(f"/v1/exports/{exp_id}", headers=beta_headers)
            assert res_exp.status_code == 404, "Tenant Beta cannot read Tenant Alpha export job"

            res_exp_dl = await client.get(f"/v1/exports/{exp_id}/download", headers=beta_headers)
            assert res_exp_dl.status_code == 404, "Tenant Beta cannot download Tenant Alpha export file"

    finally:
        app.dependency_overrides.clear()
