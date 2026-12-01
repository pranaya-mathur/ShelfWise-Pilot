import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from fastapi import HTTPException, status
from sqlalchemy import select, func, and_, desc
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.modules.catalog.models import Product, ProductVersion
from app.modules.generation.models import Suggestion
from app.modules.review.models import ReviewDecision, ApprovedChangeset
from app.modules.review.schemas import (
    ReviewDecisionCreate,
    BulkDecisionCreate,
    ApprovedChangesetResponse,
    ChangesetVerificationResult,
    ReviewSummaryResponse,
)
from app.modules.review.invariants import ChangeSetInvariantEngine


def _policy_meta(policy: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    if not policy:
        return None
    return {
        "policy_version_id": str(policy.get("policy_version_id")),
        "hash": policy.get("hash"),
        "sources": policy.get("sources"),
        "ignored_overrides": policy.get("ignored_overrides"),
    }


class ReviewService:
    """
    Production-grade review decision state machine and changeset manager.
    Implements optimistic concurrency, field-level selectivity, and cryptographic invariants.
    """

    # AUD-008 state machine
    TERMINAL_SUGGESTION_STATUSES = frozenset({"APPROVED", "REJECTED", "PARTIALLY_APPROVED"})
    UNSAFE_SUGGESTION_STATUSES = frozenset({"BLOCKED", "CLARIFICATION_REQUIRED"})
    # Changesets that lock a product against a second (different) approval.
    LOCKING_CHANGESET_STATUSES = ("PENDING_EXPORT", "PUBLISHING", "PUBLISH_UNCERTAIN")

    @classmethod
    async def submit_decision(
        cls,
        db: AsyncSession,
        org_id: uuid.UUID,
        suggestion_id: uuid.UUID,
        payload: ReviewDecisionCreate,
        actor_id: str = "soft-tenancy-local",
    ) -> Dict[str, Any]:
        """
        Step 5.1 & 5.2:
        Executes state machine transition, records append-only review_decision,
        and creates/updates cryptographically pinned approved_changeset.
        """
        # Fetch Suggestion, ProductVersion, and Product
        stmt = (
            select(Suggestion, ProductVersion, Product)
            .join(ProductVersion, Suggestion.product_version_id == ProductVersion.id)
            .join(Product, ProductVersion.product_id == Product.id)
            .where(Suggestion.id == suggestion_id, Product.org_id == org_id)
        )
        res = await db.execute(stmt)
        row = res.first()
        if not row:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Suggestion '{suggestion_id}' not found for active tenant.",
            )

        suggestion, version, product = row

        is_approval = payload.decision in ("APPROVE", "EDIT_AND_APPROVE")

        # AUD-008: terminal suggestion states are immutable (no re-approve / re-reject / flip).
        if suggestion.status in cls.TERMINAL_SUGGESTION_STATUSES:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    f"Suggestion is already {suggestion.status}; terminal review states are immutable."
                ),
            )

        # AUD-008: approvals require at least one approved field.
        if is_approval and not [f for f in payload.approved_fields if str(f).strip()]:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="approved_fields must contain at least one field for APPROVE / EDIT_AND_APPROVE.",
            )

        # AUD-008: approvals must target the product's current version (stale -> 409).
        if is_approval:
            current_version_id = product.current_version_id
            if current_version_id is None:
                latest_res = await db.execute(
                    select(ProductVersion.id)
                    .where(ProductVersion.product_id == product.id)
                    .order_by(ProductVersion.version_seq.desc())
                )
                current_version_id = latest_res.scalars().first()
            if current_version_id is not None and current_version_id != suggestion.product_version_id:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=(
                        "Stale suggestion: the product has a newer version than the one this "
                        "suggestion was generated for. Regenerate suggestions before approving."
                    ),
                )

        # Guard: BLOCKED / CLARIFICATION_REQUIRED suggestions can never be approved as-is.
        # A human EDIT_AND_APPROVE may only proceed when every approved field carries a
        # reviewer edit AND the final effective text passes the hard revalidation gates below.
        if suggestion.status in cls.UNSAFE_SUGGESTION_STATUSES and is_approval:
            edits_ok = payload.decision == "EDIT_AND_APPROVE" and all(
                str((payload.custom_edits or {}).get(f, "")).strip()
                for f in payload.approved_fields
            )
            if not edits_ok:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=(
                        f"Cannot approve {suggestion.status} suggestion failing safety/policy gates. "
                        "Only EDIT_AND_APPROVE with a reviewer edit for every approved field that "
                        "passes revalidation is permitted."
                    ),
                )

        proposals = suggestion.proposed_patch.get("proposals", [])
        proposed_fields = {p.get("field", "").lower() for p in proposals}
        approved_fields_set = {f.lower() for f in payload.approved_fields}

        if is_approval:
            not_proposed = sorted(approved_fields_set - proposed_fields)
            if not_proposed:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Approved fields not present in suggestion proposals: {not_proposed}",
                )

        # AUD-008: do not silently overwrite another suggestion's pending/locked changeset.
        existing_cs: Optional[ApprovedChangeset] = None
        if is_approval:
            conflict_stmt = select(ApprovedChangeset).where(
                and_(
                    ApprovedChangeset.product_id == product.id,
                    ApprovedChangeset.org_id == org_id,
                    ApprovedChangeset.status.in_(list(cls.LOCKING_CHANGESET_STATUSES)),
                )
            )
            conflict_res = await db.execute(conflict_stmt)
            for pending_cs in conflict_res.scalars().all():
                if pending_cs.suggestion_id != suggestion.id:
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail=(
                            f"Product already has a {pending_cs.status} changeset from a different "
                            "suggestion. Publish, export, or reject it before approving another."
                        ),
                    )
                existing_cs = pending_cs

        changeset_id: Optional[uuid.UUID] = None
        source_version_hash = ChangeSetInvariantEngine.compute_canonical_hash(version.source_snapshot)
        applied_patch: Dict[str, Any] = {}
        revalidation_meta: Optional[Dict[str, Any]] = None
        effective_policy: Optional[Dict[str, Any]] = None

        # SW-003: revalidate final effective patch BEFORE any persistence
        if payload.decision in ("APPROVE", "EDIT_AND_APPROVE"):
            applied_patch = ChangeSetInvariantEngine.construct_applied_patch(
                proposals=proposals,
                approved_fields=payload.approved_fields,
                custom_edits=payload.custom_edits,
            )
            unauthorized = [
                k for k in applied_patch.keys() if k.lower() not in approved_fields_set
            ]
            if unauthorized:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Unauthorized mutation fields: {unauthorized}",
                )

            from app.modules.generation.validation import MultiStageValidationEngine

            support_map: Dict[str, List[str]] = {}
            for prop in proposals:
                field = str(prop.get("field", "")).lower()
                support_map[field] = list(prop.get("supported_by") or [])

            # SW-025/026: validate against evidence-merged facts and the CURRENT effective brand policy
            from app.modules.knowledge.evidence import build_grounding_snapshot
            from app.modules.knowledge.policy import resolve_effective_policy

            grounding_snapshot, _evidence_meta = await build_grounding_snapshot(
                db, org_id=org_id, product_id=product.id, snapshot=version.source_snapshot or {}
            )
            effective_policy = await resolve_effective_policy(db, org_id=org_id, store_id=product.store_id)
            revalidation = MultiStageValidationEngine.validate_field_texts(
                applied_patch,
                grounding_snapshot,
                supported_by=support_map,
                approved_fields=payload.approved_fields,
                brand_policy=effective_policy,
            )
            revalidation_meta = {
                "passed": revalidation["passed_all"],
                "status": revalidation["status"],
                "reasons": revalidation.get("reasons", []),
                "claim_evidence": revalidation.get("claim_evidence", []),
            }
            if not revalidation["passed_all"]:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail={
                        "message": "Human-edited or final patch failed mandatory validation gates",
                        "reasons": revalidation.get("reasons", []),
                        "gates": revalidation.get("gates", {}),
                    },
                )

        # 1. Record Append-Only Review Decision (only after validation succeeds)
        custom_edits_record = dict(payload.custom_edits or {})
        if revalidation_meta is not None:
            custom_edits_record["_revalidation"] = revalidation_meta

        review_decision = ReviewDecision(
            suggestion_id=suggestion.id,
            actor_id=actor_id or "soft-tenancy-local",
            decision=payload.decision,
            approved_fields=payload.approved_fields,
            custom_edits=custom_edits_record or None,
            rejection_reason=payload.rejection_reason,
            decision_at=datetime.now(timezone.utc),
        )
        db.add(review_decision)
        await db.flush()

        # 2. State Machine Transitions
        if payload.decision == "REJECT":
            suggestion.status = "REJECTED"

            # If there was a pending changeset for this product, mark it as cancelled/stale
            cs_stmt = select(ApprovedChangeset).where(
                and_(
                    ApprovedChangeset.product_id == product.id,
                    ApprovedChangeset.status == "PENDING_EXPORT",
                )
            )
            cs_res = await db.execute(cs_stmt)
            existing_cs = cs_res.scalars().first()
            if existing_cs and existing_cs.suggestion_id == suggestion.id:
                existing_cs.status = "REJECTED"

        elif payload.decision in ("APPROVE", "EDIT_AND_APPROVE"):
            # Determine if fully or partially approved
            if proposed_fields and approved_fields_set.issuperset(proposed_fields):
                suggestion.status = "APPROVED"
            else:
                suggestion.status = "PARTIALLY_APPROVED"

            # existing_cs was resolved (and conflict-checked) before any persistence.
            if existing_cs:
                existing_cs.source_version_id = version.id
                existing_cs.source_version_hash = source_version_hash
                existing_cs.suggestion_id = suggestion.id
                existing_cs.review_decision_id = review_decision.id
                existing_cs.applied_patch = applied_patch
                existing_cs.brand_policy_version_id = effective_policy["policy_version_id"] if effective_policy else None
                existing_cs.policy_meta = _policy_meta(effective_policy)
                existing_cs.updated_at = datetime.now(timezone.utc)
                changeset_id = existing_cs.id
            else:
                new_changeset = ApprovedChangeset(
                    org_id=org_id,
                    product_id=product.id,
                    source_version_id=version.id,
                    source_version_hash=source_version_hash,
                    suggestion_id=suggestion.id,
                    review_decision_id=review_decision.id,
                    applied_patch=applied_patch,
                    status="PENDING_EXPORT",
                    brand_policy_version_id=effective_policy["policy_version_id"] if effective_policy else None,
                    policy_meta=_policy_meta(effective_policy),
                )
                db.add(new_changeset)
                await db.flush()
                changeset_id = new_changeset.id

        await db.commit()

        return {
            "decision_id": review_decision.id,
            "suggestion_id": suggestion.id,
            "status": suggestion.status,
            "decision": review_decision.decision,
            "approved_fields": review_decision.approved_fields,
            "changeset_id": changeset_id,
            "source_version_hash": source_version_hash,
            "decision_at": review_decision.decision_at,
        }

    @classmethod
    async def submit_bulk_decision(
        cls,
        db: AsyncSession,
        org_id: uuid.UUID,
        payload: BulkDecisionCreate,
        actor_id: str = "soft-tenancy-local",
    ) -> Dict[str, Any]:
        """
        Executes atomic batch review decisions across specified suggestions.
        """
        processed_count = 0
        decision_payload = ReviewDecisionCreate(
            decision=payload.decision,
            approved_fields=payload.approved_fields,
            rejection_reason=payload.rejection_reason,
        )

        for sugg_id in payload.suggestion_ids:
            try:
                await cls.submit_decision(
                    db=db,
                    org_id=org_id,
                    suggestion_id=sugg_id,
                    payload=decision_payload,
                    actor_id=actor_id,
                )
                processed_count += 1
            except HTTPException:
                continue

        return {
            "status": "COMPLETED",
            "total_requested": len(payload.suggestion_ids),
            "processed_count": processed_count,
            "decision_applied": payload.decision,
        }

    @classmethod
    async def list_changesets(
        cls,
        db: AsyncSession,
        org_id: uuid.UUID,
        status_filter: Optional[str] = None,
        product_id: Optional[uuid.UUID] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> List[ApprovedChangesetResponse]:
        """
        Queries approved changesets ready for Phase 6 export/publishing.
        """
        stmt = (
            select(ApprovedChangeset, Product, ProductVersion)
            .join(Product, ApprovedChangeset.product_id == Product.id)
            .join(ProductVersion, ApprovedChangeset.source_version_id == ProductVersion.id)
            .where(ApprovedChangeset.org_id == org_id)
        )

        if status_filter:
            stmt = stmt.where(ApprovedChangeset.status == status_filter.upper())
        if product_id:
            stmt = stmt.where(ApprovedChangeset.product_id == product_id)

        stmt = stmt.order_by(desc(ApprovedChangeset.updated_at)).limit(limit).offset(offset)
        result = await db.execute(stmt)

        responses: List[ApprovedChangesetResponse] = []
        for cs, prod, version in result.all():
            product_title = (
                version.source_snapshot.get("title")
                or version.source_snapshot.get("name")
                or prod.sku
            )
            responses.append(
                ApprovedChangesetResponse(
                    id=cs.id,
                    org_id=cs.org_id,
                    product_id=cs.product_id,
                    sku=prod.sku,
                    product_title=product_title,
                    source_version_id=cs.source_version_id,
                    source_version_hash=cs.source_version_hash,
                    suggestion_id=cs.suggestion_id,
                    review_decision_id=cs.review_decision_id,
                    applied_patch=cs.applied_patch,
                    status=cs.status,
                    created_at=cs.created_at,
                    updated_at=cs.updated_at,
                    brand_policy_version_id=cs.brand_policy_version_id,
                    policy_meta=cs.policy_meta,
                )
            )

        return responses

    @classmethod
    async def verify_changeset(
        cls,
        db: AsyncSession,
        org_id: uuid.UUID,
        changeset_id: uuid.UUID,
    ) -> ChangesetVerificationResult:
        """
        Step 5.2 Preflight Invariant Verification:
        Recomputes hash and checks version alignment against live catalog state.
        """
        stmt = (
            select(ApprovedChangeset, Product)
            .join(Product, ApprovedChangeset.product_id == Product.id)
            .where(ApprovedChangeset.id == changeset_id, ApprovedChangeset.org_id == org_id)
            .options(selectinload(Product.versions))
        )
        res = await db.execute(stmt)
        row = res.first()
        if not row:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Approved changeset '{changeset_id}' not found.",
            )

        changeset, product = row
        if not product.versions:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Product '{product.id}' has no immutable versions.",
            )

        # Latest version
        latest_version = sorted(product.versions, key=lambda v: v.version_seq, reverse=True)[0]

        eval_result = ChangeSetInvariantEngine.verify_changeset_invariants(
            product=product,
            current_version=latest_version,
            changeset=changeset,
        )

        # If stale conflict detected, update changeset status in DB
        if not eval_result.is_valid and changeset.status != "STALE_CONFLICT":
            changeset.status = "STALE_CONFLICT"
            changeset.updated_at = datetime.now(timezone.utc)
            await db.commit()

        return eval_result

    @classmethod
    async def get_review_summary(
        cls,
        db: AsyncSession,
        org_id: uuid.UUID,
    ) -> ReviewSummaryResponse:
        """
        Aggregates suggestion review queue counts and approved changesets.
        """
        # Suggestion counts joined with product to enforce org boundary
        stmt = (
            select(Suggestion.status, func.count(Suggestion.id))
            .join(ProductVersion, Suggestion.product_version_id == ProductVersion.id)
            .join(Product, ProductVersion.product_id == Product.id)
            .where(Product.org_id == org_id)
            .group_by(Suggestion.status)
        )
        res = await db.execute(stmt)
        status_counts = dict(res.all())

        # Changesets pending export
        cs_stmt = select(func.count(ApprovedChangeset.id)).where(
            and_(
                ApprovedChangeset.org_id == org_id,
                ApprovedChangeset.status == "PENDING_EXPORT",
            )
        )
        cs_res = await db.execute(cs_stmt)
        cs_pending = int(cs_res.scalar() or 0)

        total = sum(status_counts.values())

        return ReviewSummaryResponse(
            total_suggestions=total,
            pending_review=status_counts.get("PENDING_REVIEW", 0),
            approved=status_counts.get("APPROVED", 0),
            partially_approved=status_counts.get("PARTIALLY_APPROVED", 0),
            rejected=status_counts.get("REJECTED", 0),
            blocked=status_counts.get("BLOCKED", 0),
            changesets_pending_export=cs_pending,
        )

