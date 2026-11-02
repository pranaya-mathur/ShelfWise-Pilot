import hashlib
import json
import logging
import uuid
from sqlalchemy import select
from sqlalchemy.orm import Session
from app.core.database import sync_engine
from app.modules.identity.models import Organization
from app.modules.catalog.models import Store, Product, ProductVersion
from app.modules.audit.models import AuditRun, AuditResult, Issue
from app.modules.audit.rules.base import Dimension, RuleStatus
from app.modules.audit.service import audit_snapshot_sync

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("seed")


def seed_database(db: Session) -> dict:
    """
    Seed initial tenant workspace, merchant store, and Blueprint reference products with immutable versions.
    Runs initial deterministic audit run so catalog scores and issues are immediately available.
    """
    logger.info("Checking if default workspace exists...")
    stmt = select(Organization).where(Organization.name == "Acme Commerce Demo")
    existing_org = db.scalars(stmt).first()

    if not existing_org:
        org = Organization(
            id=uuid.UUID("00000000-0000-0000-0000-000000000001"),
            name="Acme Commerce Demo",
            status="active",
            plan="pilot",
            quotas={
                "monthly_sku_quota": 10000,
                "monthly_ai_token_quota": 500000,
                "max_file_size_bytes": 52428800,
            },
        )
        db.add(org)
        db.flush()
        logger.info(f"Created default workspace '{org.name}' ({org.id})")
    else:
        org = existing_org
        logger.info(f"Workspace already exists: {org.id}")

    # 1. Ensure Store exists
    s_stmt = select(Store).where(Store.org_id == org.id)
    store = db.scalars(s_stmt).first()
    if not store:
        store = Store(
            id=uuid.uuid4(),
            org_id=org.id,
            platform="shopify",
            external_store_id="shop_acme_demo_01",
        )
        db.add(store)
        db.flush()
        logger.info(f"Created store '{store.external_store_id}'")

    # 2. Seed Blueprint Reference SKUs (Matching Blueprint Section 06 Page 8)
    blueprint_skus = [
        {
            "sku": "SKU-EB-001",
            "category": "Electronics > Audio > Headphones",
            "snapshot": {
                "sku": "SKU-EB-001",
                "title": "Wireless Earbuds 123",
                "description": "Great sound. Best quality.",
                "category": "Electronics > Audio > Headphones",
                "brand": "AcmeAudio",
                "model": "123",
                "material": "ABS plastic",
                "attributes": {
                    "material": "ABS plastic",
                    "form_factor": "In-ear",
                    "dimensions": "12cm",  # Triggers malformed units check
                },
                "image_url": "https://cdn.example.com/products/earbuds-123.jpg",
            },
        },
        {
            "sku": "SKU-TS-002",
            "category": "Apparel > Clothing > Shirts",
            "snapshot": {
                "sku": "SKU-TS-002",
                "title": "Cotton Crewneck T-Shirt",
                "description": "100% organic cotton crewneck tee with ribbed collar and double-stitched hem.",
                "category": "Apparel > Clothing > Shirts",
                "brand": "AcmeApparel",
                "material": "100% Organic Cotton",
                "size": "Medium",
                "attributes": {
                    "material": "100% Organic Cotton",
                    "size": "M",
                    "color": "Navy Blue",
                },
                "image_url": "https://cdn.example.com/products/tshirt-navy.jpg",
            },
        },
        {
            "sku": "SKU-WT-003",
            "category": "Electronics > Wearables > Smartwatches",
            "snapshot": {
                "sku": "SKU-WT-003",
                "title": "Smart Fitness Watch",
                "description": "Waterproof fitness tracker with heart rate monitor and sleep tracking.",
                "category": "Electronics > Wearables > Smartwatches",
                "brand": "PulseTech",
                "attributes": {
                    "water_resistance": "5 ATM",
                    "battery_life": "7 days",
                    "connectivity": "Bluetooth 5.2",
                },
                "image_url": "https://cdn.example.com/products/smartwatch.jpg",
            },
        },
        {
            "sku": "SKU-KB-004",
            "category": "Computers > Accessories > Keyboards",
            "snapshot": {
                "sku": "SKU-KB-004",
                "title": "RGB Mechanical Keyboard - Blue Switches",
                "description": "Tactile mechanical gaming keyboard with customizable per-key RGB backlighting and detachable USB-C cable.",
                "category": "Computers > Accessories > Keyboards",
                "brand": "KeyMaster",
                "model": "KM-87",
                "attributes": {
                    "switch_type": "Blue Mechanical",
                    "layout": "Tenkeyless 87-key",
                    "connectivity": "USB-C Wired",
                },
                "image_url": "https://cdn.example.com/products/keyboard.jpg",
            },
        },
    ]

    seeded_products = []
    for item in blueprint_skus:
        p_stmt = select(Product).where(Product.sku == item["sku"], Product.org_id == org.id)
        prod = db.scalars(p_stmt).first()

        if not prod:
            prod = Product(
                id=uuid.uuid4(),
                org_id=org.id,
                store_id=store.id,
                sku=item["sku"],
                category=item["category"],
            )
            db.add(prod)
            db.flush()

            # Canonical SHA-256 Checksum
            canonical_json = json.dumps(item["snapshot"], sort_keys=True)
            checksum = hashlib.sha256(canonical_json.encode("utf-8")).hexdigest()

            version = ProductVersion(
                id=uuid.uuid4(),
                product_id=prod.id,
                version_seq=1,
                source_snapshot=item["snapshot"],
                checksum=checksum,
                origin="seed_fixture",
            )
            db.add(version)
            db.flush()

            prod.current_version_id = version.id
            seeded_products.append((prod, version, item["snapshot"]))
            logger.info(f"Seeded product '{prod.sku}' with immutable snapshot hash #{checksum[:8]}")

    # 3. If products were newly seeded, create initial deterministic AuditRun
    if seeded_products:
        audit_run = AuditRun(
            id=uuid.uuid4(),
            org_id=org.id,
            rule_set_version="v1.0.0",
            status="COMPLETED",
            summary_scores={},
        )
        db.add(audit_run)
        db.flush()

        total_score = 0
        dim_sums = {dim.value: 0.0 for dim in Dimension}
        dist_poor = 0
        dist_fair = 0
        dist_good = 0
        tot_crit = 0
        tot_warn = 0
        tot_info = 0
        desc_review = 0
        miss_spec = 0

        for prod, version, snap in seeded_products:
            score_report, evaluations = audit_snapshot_sync(snap)

            dim_dict = {
                dim.value: {
                    "score": score_report.dimension_scores[dim].score,
                    "passed": score_report.dimension_scores[dim].passed_count,
                    "failed": score_report.dimension_scores[dim].failed_count,
                }
                for dim in Dimension
            }

            audit_res = AuditResult(
                id=uuid.uuid4(),
                audit_run_id=audit_run.id,
                product_version_id=version.id,
                score=score_report.overall_score,
                dimension_scores=dim_dict,
            )
            db.add(audit_res)
            db.flush()

            has_desc = False
            has_spec = False
            for ev in evaluations:
                if ev.status == RuleStatus.FAIL:
                    issue = Issue(
                        id=uuid.uuid4(),
                        audit_result_id=audit_res.id,
                        rule_id=ev.rule_id,
                        field_path=ev.field_path,
                        severity=ev.severity.value,
                        evidence=ev.evidence,
                        message=ev.message,
                    )
                    db.add(issue)
                    if "description" in ev.field_path or "title" in ev.field_path:
                        has_desc = True
                    if "attributes" in ev.field_path or "category" in ev.field_path:
                        has_spec = True

            if has_desc:
                desc_review += 1
            if has_spec:
                miss_spec += 1

            s = score_report.overall_score
            total_score += s
            if s <= 40:
                dist_poor += 1
            elif s <= 70:
                dist_fair += 1
            else:
                dist_good += 1

            tot_crit += score_report.critical_issues_count
            tot_warn += score_report.warning_issues_count
            tot_info += score_report.info_issues_count

            for dim in Dimension:
                dim_sums[dim.value] += score_report.dimension_scores[dim].score

        n = len(seeded_products)
        audit_run.summary_scores = {
            "overall_score": int(round(total_score / n)),
            "items_evaluated": n,
            "descriptions_to_review": desc_review,
            "missing_specifications": miss_spec,
            "score_distribution": {
                "poor_0_40": dist_poor,
                "fair_41_70": dist_fair,
                "good_71_100": dist_good,
            },
            "dimension_scores": {
                d_val: int(round(dim_sums[d_val] / n)) for d_val in dim_sums
            },
            "issues_summary": {
                "critical": tot_crit,
                "warning": tot_warn,
                "info": tot_info,
            },
        }

    db.commit()
    logger.info("Database seeding completed successfully.")
    return {"org_id": str(org.id), "name": org.name}


if __name__ == "__main__":
    with Session(sync_engine) as session:
        seed_database(session)
