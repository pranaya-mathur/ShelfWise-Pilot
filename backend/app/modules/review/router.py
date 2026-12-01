import uuid
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_async_db
from app.modules.identity.dependencies import get_current_org_id
from app.modules.identity.permissions import Permission, require_permission
from app.modules.review.schemas import (
    ReviewDecisionCreate,
    BulkDecisionCreate,
    ApprovedChangesetResponse,
    ChangesetVerificationResult,
    ReviewSummaryResponse,
)
from app.modules.review.service import ReviewService

router = APIRouter(prefix="", tags=["Phase 5: Human Review & Approvals Workflow"])


@router.post(
    "/suggestions/{suggestion_id}/decision",
    summary="Submit Human Review Decision",
    description="Records an append-only review decision (APPROVE, REJECT, EDIT_AND_APPROVE) with field-level selectivity.",
)
async def submit_review_decision(
    suggestion_id: uuid.UUID,
    payload: ReviewDecisionCreate,
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    _auth=Depends(require_permission(Permission.REVIEW_DECIDE)),
) -> Dict[str, Any]:
    """
    Submits a review decision for a specific version-pinned AI suggestion.
    """
    return await ReviewService.submit_decision(
        db=db,
        org_id=org_id,
        suggestion_id=suggestion_id,
        payload=payload,
        actor_id=str(_auth.user.id) if _auth else "soft-tenancy-local",
    )


@router.post(
    "/suggestions/bulk-decision",
    summary="Batch Review Decisions",
    description="Applies atomic approve or reject decisions across multiple suggestions in one transaction.",
)
async def submit_bulk_decisions(
    payload: BulkDecisionCreate,
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    _auth=Depends(require_permission(Permission.REVIEW_DECIDE)),
) -> Dict[str, Any]:
    """
    Applies batch review decisions.
    """
    return await ReviewService.submit_bulk_decision(
        db=db,
        org_id=org_id,
        payload=payload,
        actor_id=str(_auth.user.id) if _auth else "soft-tenancy-local",
    )


@router.get(
    "/changesets",
    response_model=List[ApprovedChangesetResponse],
    summary="List Approved Changesets",
    description="Queries cryptographically pinned approved change-sets ready for Phase 6 export or publishing.",
)
async def list_approved_changesets(
    status: Optional[str] = Query(None, description="Filter by status: PENDING_EXPORT, EXPORTED, PUBLISHED, STALE_CONFLICT"),
    product_id: Optional[uuid.UUID] = Query(None, description="Filter by master product UUID"),
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    _auth=Depends(require_permission(Permission.CATALOG_READ)),
) -> List[ApprovedChangesetResponse]:
    """
    Retrieves approved changesets for downstream export and publish workers.
    """
    return await ReviewService.list_changesets(
        db=db,
        org_id=org_id,
        status_filter=status,
        product_id=product_id,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/changesets/{changeset_id}/verify",
    response_model=ChangesetVerificationResult,
    summary="Verify Changeset Invariants",
    description="Preflight verification evaluating cryptographic hash integrity and detecting version drift.",
)
async def verify_changeset_invariants(
    changeset_id: uuid.UUID,
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    _auth=Depends(require_permission(Permission.CATALOG_READ)),
) -> ChangesetVerificationResult:
    """
    Evaluates changeset invariants against live catalog state.
    """
    return await ReviewService.verify_changeset(
        db=db,
        org_id=org_id,
        changeset_id=changeset_id,
    )


@router.get(
    "/review/summary",
    response_model=ReviewSummaryResponse,
    summary="Get Review Queue Summary",
    description="Aggregates counts of suggestions by status and approved changesets pending export.",
)
async def get_review_summary(
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    _auth=Depends(require_permission(Permission.CATALOG_READ)),
) -> ReviewSummaryResponse:
    """
    Returns high-level statistics for the review queue.
    """
    return await ReviewService.get_review_summary(
        db=db,
        org_id=org_id,
    )

