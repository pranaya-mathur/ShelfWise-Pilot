import uuid
from datetime import datetime
from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, Field

from app.modules.generation.schemas import ProposalField


class ReviewDecisionCreate(BaseModel):
    """
    Payload for submitting a review decision on an AI suggestion.
    Supports granular field selection and custom edits prior to approval.
    """
    decision: Literal["APPROVE", "REJECT", "EDIT_AND_APPROVE"] = Field(
        ...,
        description="Reviewer action: APPROVE (accepts suggested text), REJECT, or EDIT_AND_APPROVE",
    )
    approved_fields: List[ProposalField] = Field(
        default_factory=lambda: ["title", "description"],
        description="Granular field list to approve (e.g. approve title only, or both)",
    )
    custom_edits: Dict[str, str] = Field(
        default_factory=dict,
        description="Optional reviewer-tweaked field texts: {'title': 'Tweaked text'}",
    )
    rejection_reason: Optional[str] = Field(
        default=None,
        max_length=500,
        description="Optional feedback reason explaining why proposal was declined",
    )


class BulkDecisionCreate(BaseModel):
    """
    Payload for batch approving or rejecting multiple suggestions in one transaction.
    """
    suggestion_ids: List[uuid.UUID] = Field(
        ...,
        min_length=1,
        max_length=100,
        description="List of suggestion UUIDs to process",
    )
    decision: Literal["APPROVE", "REJECT"] = Field(
        ...,
        description="Batch action to apply across all specified suggestions",
    )
    approved_fields: List[ProposalField] = Field(
        default_factory=lambda: ["title", "description"],
    )
    rejection_reason: Optional[str] = Field(
        default=None,
        max_length=500,
    )

    model_config = {
        "json_schema_extra": {
            "example": {
                "suggestion_ids": [],
                "decision": "APPROVE",
                "approved_fields": ["title", "description"],
            }
        }
    }


class ReviewDecisionResponse(BaseModel):
    """
    Append-only review decision audit response.
    """
    id: uuid.UUID
    suggestion_id: uuid.UUID
    actor_id: str
    decision: str
    approved_fields: List[str]
    custom_edits: Dict[str, Any]
    rejection_reason: Optional[str]
    decision_at: datetime

    model_config = {"from_attributes": True}


class ApprovedChangesetResponse(BaseModel):
    """
    Cryptographically pinned approved change-set ready for Phase 6 export/publishing.
    """
    id: uuid.UUID
    org_id: uuid.UUID
    product_id: uuid.UUID
    sku: str
    product_title: Optional[str] = None
    source_version_id: uuid.UUID
    source_version_hash: str
    suggestion_id: uuid.UUID
    review_decision_id: uuid.UUID
    applied_patch: Dict[str, Any]
    status: str
    created_at: datetime
    updated_at: datetime
    brand_policy_version_id: Optional[uuid.UUID] = None
    policy_meta: Optional[Dict[str, Any]] = None

    model_config = {"from_attributes": True}


class ChangesetVerificationResult(BaseModel):
    """
    Preflight invariant evaluation output.
    Detects version drift and cryptographic hash tampering.
    """
    changeset_id: uuid.UUID
    is_valid: bool
    status: str
    version_drift_detected: bool
    current_version_seq: int
    expected_version_seq: int
    checksum_match: bool
    details: str


class ReviewSummaryResponse(BaseModel):
    """
    Overview metrics for the review and changeset approval queue.
    """
    total_suggestions: int
    pending_review: int
    approved: int
    partially_approved: int
    rejected: int
    blocked: int
    changesets_pending_export: int

