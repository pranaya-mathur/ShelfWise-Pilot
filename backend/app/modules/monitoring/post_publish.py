"""Post-publish pipeline + governed rollback (SW-028).

After a Shopify publish reaches SUCCEEDED (writeback already independently re-fetched the live product):
  live product -> normalized snapshot -> NEW ProductVersion (origin ``post_publish_refetch``)
  -> re-audit of that version -> ``PostPublishCheck`` linked to the ``PublishEvent``/``PublishJob``.

Rollback never mutates Shopify directly. It creates a NEW approved changeset (with its own Suggestion +
ReviewDecision rows, pinned to the current version hash) that restores the pre-publish values recorded in
``PublishJob.before_state`` and, when ``execute`` is requested, sends it through the same controlled
writeback path (preflight drift check, idempotency, verification, post-publish).
"""
from __future__ import annotations

import html as html_lib
import logging
import re
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from fastapi import HTTPException, status
from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.modules.audit.models import AuditResult, AuditRun, Issue
from app.modules.audit.rules.base import RuleStatus
from app.modules.audit.rules.ruleset import RULE_SET_VERSION_V2, UnknownRuleSetVersion, normalize_version, resolved_pack
from app.modules.audit.scoring import Dimension
from app.modules.audit.service import _build_context, _compact_coverage, audit_snapshot_sync
from app.modules.catalog.models import Product, ProductVersion
from app.modules.generation.models import Suggestion
from app.modules.monitoring import service as mon
from app.modules.monitoring.models import PostPublishCheck
from app.modules.review.invariants import ChangeSetInvariantEngine
from app.modules.review.models import ApprovedChangeset, ReviewDecision

logger = logging.getLogger(__name__)

ROLLBACK_FIELDS = ("title", "description")
LIVE_ROLLBACK_BLOCKING = ("PENDING_EXPORT", "EXPORTED", "PUBLISHING", "PUBLISHED", "PUBLISH_UNCERTAIN")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _norm_text(value: Any) -> str:
    text = html_lib.unescape(str(value or ""))
    text = re.sub(r"<[^>]+>", " ", text)
    return " ".join(text.split()).strip().lower()


async def _latest_version(db: AsyncSession, product_id: uuid.UUID) -> Optional[ProductVersion]:
    return (
        await db.execute(
            select(ProductVersion).where(ProductVersion.product_id == product_id).order_by(desc(ProductVersion.version_seq)).limit(1)
        )
    ).scalars().first()


async def _rule_set_for_org(db: AsyncSession, org_id: uuid.UUID) -> str:
    """Re-audit with the same rule set as the org's most recent full audit (default v1.0.0)."""
    latest = (
        await db.execute(
            select(AuditRun.rule_set_version)
            .where(AuditRun.org_id == org_id, AuditRun.status == "COMPLETED")
            .order_by(AuditRun.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    try:
        return normalize_version(latest)
    except UnknownRuleSetVersion:
        return normalize_version(None)


async def _score(db: AsyncSession, org_id: uuid.UUID, product: Product, snapshot: Dict[str, Any], rule_set: str):
    ctx = None
    if rule_set == RULE_SET_VERSION_V2:
        from app.modules.knowledge.policy import resolve_effective_policy

        pol = await resolve_effective_policy(db, org_id=org_id, store_id=product.store_id)
        ctx = _build_context(product, snapshot, pol)
    report, evals = audit_snapshot_sync(snapshot, rule_set, ctx)
    return report, evals, ctx


def _issue_total(report) -> int:
    return int(report.critical_issues_count + report.warning_issues_count + report.info_issues_count)


async def run_post_publish(
    db: AsyncSession,
    *,
    org_id: uuid.UUID,
    job_id: uuid.UUID,
    changeset: ApprovedChangeset,
    live_product: Dict[str, Any],
    publish_event_id: Optional[uuid.UUID],
    store_id: Optional[uuid.UUID] = None,
) -> PostPublishCheck:
    from app.modules.catalog.product_workspace import upsert_variants_from_snapshot
    from app.modules.delivery.shopify.sync import ShopifySyncEngine

    product = (
        await db.execute(
            select(Product)
            .options(selectinload(Product.variants))
            .where(Product.id == changeset.product_id, Product.org_id == org_id)
        )
    ).scalar_one()
    rollback_meta = (changeset.policy_meta or {}) if isinstance(changeset.policy_meta, dict) else {}
    kind = "ROLLBACK" if rollback_meta.get("rollback_of_job_id") else "PUBLISH"
    fields = sorted((changeset.applied_patch or {}).keys())

    prev = await _latest_version(db, product.id)
    snapshot = ShopifySyncEngine.normalize_shopify_product(live_product)
    checksum = ChangeSetInvariantEngine.compute_canonical_hash(snapshot)
    rule_set = await _rule_set_for_org(db, org_id)

    # "before" is the version the changeset was approved against, re-scored with the SAME rules/context
    src_version = (
        await db.execute(select(ProductVersion).where(ProductVersion.id == changeset.source_version_id))
    ).scalars().first() or prev
    before_report, _, _ = await _score(db, org_id, product, (src_version.source_snapshot if src_version else {}) or {}, rule_set)

    if prev is not None and prev.checksum == checksum:
        new_version, status_label = prev, "VERSION_UNCHANGED"
    else:
        new_version = ProductVersion(
            id=uuid.uuid4(),
            product_id=product.id,
            version_seq=(prev.version_seq + 1) if prev else 1,
            source_snapshot=snapshot,
            checksum=checksum,
            origin="post_publish_refetch",
        )
        db.add(new_version)
        await db.flush()
        product.current_version_id = new_version.id
        if snapshot.get("brand"):
            product.brand = snapshot.get("brand")
        product.last_synced_at = _now()
        await upsert_variants_from_snapshot(db, org_id=org_id, product=product, variants_data=snapshot.get("variants") or [])
        await db.flush()
        await db.refresh(product, ["variants"])  # the "after" score must see the refreshed variant rows
        status_label = "VERIFIED"

    after_report, evals, ctx = await _score(db, org_id, product, snapshot, rule_set)

    run = AuditRun(
        id=uuid.uuid4(), org_id=org_id, rule_set_version=rule_set, status="POST_PUBLISH",
        summary_scores={
            "scope": "post_publish", "rule_set_version": rule_set, "overall_score": after_report.overall_score,
            "items_evaluated": 1, "publish_job_id": str(job_id), "product_id": str(product.id),
        },
    )
    db.add(run)
    await db.flush()
    result = AuditResult(
        id=uuid.uuid4(), audit_run_id=run.id, product_version_id=new_version.id, score=after_report.overall_score,
        dimension_scores={
            d.value: {
                "score": after_report.dimension_scores[d].score,
                "passed": after_report.dimension_scores[d].passed_count,
                "failed": after_report.dimension_scores[d].failed_count,
            }
            for d in Dimension
        },
        pack=resolved_pack(snapshot, ctx) if rule_set == RULE_SET_VERSION_V2 else None,
        coverage=_compact_coverage(after_report, evals) if rule_set == RULE_SET_VERSION_V2 else None,
    )
    db.add(result)
    await db.flush()
    for ev in evals:
        if ev.status == RuleStatus.FAIL:
            db.add(
                Issue(
                    id=uuid.uuid4(), audit_result_id=result.id, rule_id=ev.rule_id, field_path=ev.field_path,
                    severity=ev.severity.value, evidence=ev.evidence, message=ev.message,
                )
            )
    product.latest_quality_score = float(after_report.overall_score)
    product.latest_issue_count = _issue_total(after_report)
    product.last_audited_at = _now()

    check = PostPublishCheck(
        id=uuid.uuid4(), org_id=org_id, publish_job_id=job_id, publish_event_id=publish_event_id,
        changeset_id=changeset.id, product_id=product.id, status=status_label, kind=kind,
        previous_version_id=prev.id if prev else None, new_version_id=new_version.id, audit_result_id=result.id,
        rule_set_version=rule_set, score_before=before_report.overall_score, score_after=after_report.overall_score,
        issues_before=_issue_total(before_report), issues_after=_issue_total(after_report), fields=fields,
        details={
            "source_version_id": str(changeset.source_version_id),
            "new_version_seq": new_version.version_seq,
            "checksum": checksum,
            "same_rules_and_context_for_before_and_after": True,
            **({"rollback_of_job_id": rollback_meta.get("rollback_of_job_id")} if kind == "ROLLBACK" else {}),
        },
    )
    db.add(check)

    if kind == "ROLLBACK":
        orig = (
            await db.execute(select(PostPublishCheck).where(PostPublishCheck.rollback_changeset_id == changeset.id))
        ).scalars().first()
        if orig is not None:
            orig.rolled_back_at = _now()

    # a successful publish clears earlier failure events for the same changeset
    await mon.auto_resolve(
        db, org_id=org_id, event_types=list(mon.PUBLISH_FAILURE_EVENTS), key_like=f"publish:%:{changeset.id}",
        note=f"Superseded by successful publish job {job_id}", commit=False,
    )
    if kind == "PUBLISH" and after_report.overall_score < before_report.overall_score:
        await mon.emit(
            db, org_id=org_id, event_type="QUALITY_REGRESSION", severity="WARNING",
            title=f"Quality score dropped after publish ({before_report.overall_score} -> {after_report.overall_score})",
            detail="Re-audit of the live product after publish scored lower than the version that was approved. Consider rollback.",
            dedupe_key=f"quality_regression:{job_id}", product_id=product.id, store_id=store_id or product.store_id,
            payload={"job_id": str(job_id), "score_before": before_report.overall_score, "score_after": after_report.overall_score},
            commit=False,
        )
    await db.commit()
    return check


async def run_post_publish_safe(db: AsyncSession, **kwargs: Any) -> Optional[PostPublishCheck]:
    """Never lets a post-publish problem change the (already committed) publish outcome."""
    org_id = kwargs["org_id"]
    try:
        return await run_post_publish(db, **kwargs)
    except Exception as exc:  # noqa: BLE001 - deliberately broad: publish already succeeded
        logger.exception("post-publish pipeline failed")
        try:
            await db.rollback()
            await mon.emit(
                db, org_id=org_id, event_type="POST_PUBLISH_FAILED", severity="WARNING",
                title="Post-publish verification pipeline failed",
                detail=f"{type(exc).__name__}: {exc}"[:500],
                dedupe_key=f"post_publish_failed:{kwargs['job_id']}",
                payload={"job_id": str(kwargs["job_id"]), "changeset_id": str(kwargs["changeset"].id)},
            )
        except Exception:  # noqa: BLE001
            logger.exception("could not record post-publish failure event")
            await db.rollback()
        return None


def serialize_check(c: PostPublishCheck) -> Dict[str, Any]:
    return {
        "id": c.id, "publish_job_id": c.publish_job_id, "publish_event_id": c.publish_event_id,
        "changeset_id": c.changeset_id, "product_id": c.product_id, "status": c.status, "kind": c.kind,
        "previous_version_id": c.previous_version_id, "new_version_id": c.new_version_id,
        "audit_result_id": c.audit_result_id, "rule_set_version": c.rule_set_version,
        "score_before": c.score_before, "score_after": c.score_after,
        "score_delta": (c.score_after - c.score_before) if c.score_before is not None and c.score_after is not None else None,
        "issues_before": c.issues_before, "issues_after": c.issues_after, "fields": c.fields or [],
        "details": c.details or {}, "rollback_changeset_id": c.rollback_changeset_id,
        "rolled_back_at": c.rolled_back_at, "created_at": c.created_at,
    }


async def list_checks(db: AsyncSession, *, org_id: uuid.UUID, limit: int = 50, offset: int = 0) -> List[Dict[str, Any]]:
    rows = (
        await db.execute(
            select(PostPublishCheck).where(PostPublishCheck.org_id == org_id).order_by(PostPublishCheck.created_at.desc()).limit(limit).offset(offset)
        )
    ).scalars().all()
    return [serialize_check(r) for r in rows]


async def get_check_for_job(db: AsyncSession, *, org_id: uuid.UUID, job_id: uuid.UUID) -> Dict[str, Any]:
    c = (
        await db.execute(
            select(PostPublishCheck).where(PostPublishCheck.org_id == org_id, PostPublishCheck.publish_job_id == job_id)
        )
    ).scalars().first()
    if c is None:
        raise HTTPException(status_code=404, detail="No post-publish check recorded for this publish job")
    return serialize_check(c)


# ----------------------------------------------------------------------------- rollback

async def create_rollback(
    db: AsyncSession,
    *,
    org_id: uuid.UUID,
    job_id: uuid.UUID,
    actor: str,
    reason: str,
    execute: bool = False,
    idempotency_key: Optional[str] = None,
) -> Dict[str, Any]:
    from app.modules.delivery.shopify.models import PublishJob
    from app.modules.delivery.shopify.writeback import ShopifyWritebackEngine

    reason = (reason or "").strip()
    if len(reason) < 3:
        raise HTTPException(status_code=422, detail="A rollback reason (>= 3 characters) is required")
    job = (
        await db.execute(select(PublishJob).where(PublishJob.id == job_id, PublishJob.org_id == org_id))
    ).scalars().first()
    if job is None:
        raise HTTPException(status_code=404, detail="Publish job not found")
    if job.status != "SUCCEEDED":
        raise HTTPException(status_code=409, detail=f"Only SUCCEEDED publishes can be rolled back (job is {job.status})")
    if not job.before_state:
        raise HTTPException(status_code=409, detail="No pre-publish state was recorded for this job; cannot roll back")
    orig_cs = (
        await db.execute(select(ApprovedChangeset).where(ApprovedChangeset.id == job.approved_changeset_id, ApprovedChangeset.org_id == org_id))
    ).scalars().first()
    if orig_cs is None:
        raise HTTPException(status_code=404, detail="Original changeset not found")
    if (orig_cs.policy_meta or {}).get("rollback_of_job_id"):
        raise HTTPException(status_code=409, detail="A rollback publish cannot itself be rolled back; create a new governed change instead")
    product = (await db.execute(select(Product).where(Product.id == orig_cs.product_id, Product.org_id == org_id))).scalars().first()
    if product is None:
        raise HTTPException(status_code=404, detail="Product not found")

    check = (
        await db.execute(
            select(PostPublishCheck).where(PostPublishCheck.org_id == org_id, PostPublishCheck.publish_job_id == job.id, PostPublishCheck.kind == "PUBLISH")
        )
    ).scalars().first()
    if check is not None and check.rollback_changeset_id:
        existing = (
            await db.execute(select(ApprovedChangeset).where(ApprovedChangeset.id == check.rollback_changeset_id, ApprovedChangeset.org_id == org_id))
        ).scalars().first()
        if existing is not None and existing.status in LIVE_ROLLBACK_BLOCKING:
            raise HTTPException(
                status_code=409,
                detail={"message": "A rollback already exists for this publish", "rollback_changeset_id": str(existing.id), "status": existing.status},
            )

    before = job.before_state or {}
    restore: Dict[str, Any] = {}
    if "title" in (orig_cs.applied_patch or {}) and before.get("title") is not None:
        restore["title"] = before["title"]
    if "description" in (orig_cs.applied_patch or {}) and before.get("descriptionHtml") is not None:
        restore["description"] = before["descriptionHtml"]
    if not restore:
        raise HTTPException(status_code=422, detail="Nothing restorable: pre-publish values for the published fields were not recorded")

    current = await _latest_version(db, product.id)
    if current is None:
        raise HTTPException(status_code=409, detail="Product has no version to pin the rollback to")
    snap = current.source_snapshot or {}
    for fld in restore:
        published = (orig_cs.applied_patch or {}).get(fld)
        if _norm_text(snap.get(fld)) != _norm_text(published):
            raise HTTPException(
                status_code=409,
                detail=f"Product '{fld}' changed after the publish; refusing to overwrite newer changes. Re-sync and review manually.",
            )

    now = _now()
    suggestion = Suggestion(
        id=uuid.uuid4(), product_version_id=current.id, prompt_version="rollback", model_id="human-rollback",
        proposed_patch={
            "proposals": [
                {"field": f, "proposed_text": v, "supported_by": ["pre_publish_state"], "rationale": f"Restore pre-publish value (job {job.id})", "review_required": False}
                for f, v in restore.items()
            ],
            "warnings": [],
            "rollback_of_job_id": str(job.id),
        },
        validation_result={"passed_all": True, "status": "ROLLBACK", "gates": {}, "reasons": [], "rollback": True},
        status="APPROVED",
    )
    db.add(suggestion)
    await db.flush()
    decision = ReviewDecision(
        id=uuid.uuid4(), suggestion_id=suggestion.id, actor_id=actor[:100], decision="APPROVE",
        approved_fields=sorted(restore.keys()), custom_edits={}, rejection_reason=None, decision_at=now,
    )
    db.add(decision)
    await db.flush()
    cs = ApprovedChangeset(
        id=uuid.uuid4(), org_id=org_id, product_id=product.id, source_version_id=current.id,
        source_version_hash=current.checksum, suggestion_id=suggestion.id, review_decision_id=decision.id,
        applied_patch=restore, status="PENDING_EXPORT", brand_policy_version_id=None,
        policy_meta={
            "rollback_of_job_id": str(job.id), "rollback_of_changeset_id": str(orig_cs.id), "reason": reason[:500],
            "requested_by": actor,
            "note": "Restores previously-live merchant content; brand policy and claim gates are not re-applied to it.",
        },
    )
    db.add(cs)
    if check is not None:
        check.rollback_changeset_id = cs.id
    await db.commit()
    out: Dict[str, Any] = {
        "rollback_changeset_id": cs.id, "source_job_id": job.id, "fields": sorted(restore.keys()),
        "status": cs.status, "executed": False, "publish_job": None,
    }
    if execute:
        resp = await ShopifyWritebackEngine.execute_controlled_publish(
            db=db, org_id=org_id, changeset_id=cs.id, store_id=None, idempotency_key=idempotency_key, actor_id=actor,
        )
        out["executed"] = True
        out["publish_job"] = resp.model_dump(mode="json") if hasattr(resp, "model_dump") else resp
        out["status"] = "PUBLISHED" if resp.status == "SUCCEEDED" else resp.status
    return out
