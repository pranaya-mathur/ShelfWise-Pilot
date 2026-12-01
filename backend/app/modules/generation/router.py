import uuid
from typing import List, Optional
from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.core import idempotency
from app.core.database import get_async_db
from app.modules.identity.dependencies import get_current_org_id
from app.modules.identity.permissions import Permission, require_permission
from app.modules.generation.schemas import (
    SuggestionGenerateRequest,
    SuggestionResponse,
    BatchGenerationResult,
    UsageSummaryResponse,
)
from app.modules.generation.service import GenerationService
from app.modules.generation.models import Suggestion
from app.modules.catalog.models import Product, ProductVersion

router = APIRouter(prefix="", tags=["Phase 4: AI Generation & Validation Engine"])


@router.post(
    "/suggestions/generate",
    response_model=BatchGenerationResult,
    summary="Generate Grounded AI Suggestions",
    description="Runs eligibility filtering, fact-grounded prompting, and 4-gate validation for defective SKUs.",
)
async def generate_suggestions(
    request: SuggestionGenerateRequest,
    idempotency_key: Optional[str] = Header(None, alias="Idempotency-Key"),
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    _auth=Depends(require_permission(Permission.GENERATION_RUN)),
) -> BatchGenerationResult:
    """
    Executes grounded AI generation for catalog products failing Phase 3 audit rules.
    """
    # AUD-007: durable idempotency. An identical replay returns the stored result without
    # calling the (paid) model again; same key + different payload -> 409.
    idem_decision = None
    if idempotency_key:
        idem_decision = await idempotency.begin(
            db,
            org_id=org_id,
            operation=idempotency.OP_GENERATION_GENERATE,
            key=idempotency_key,
            request_fingerprint=idempotency.fingerprint_request(
                request.model_dump(mode="json")
            ),
        )
        if idem_decision.replay and idem_decision.response_ref:
            return BatchGenerationResult(**idem_decision.response_ref)

    try:
        result = await GenerationService.generate_batch_suggestions(
            db=db,
            org_id=org_id,
            request=request,
        )
    except HTTPException:
        if idem_decision is not None:
            await idempotency.release(db, idem_decision.record)
        raise
    except Exception as e:
        if idem_decision is not None:
            await idempotency.release(db, idem_decision.record)
        import traceback
        traceback.print_exc()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"{type(e).__name__}: {str(e)}",
        )

    if idem_decision is not None:
        await idempotency.complete(
            db, idem_decision.record, result.model_dump(mode="json")
        )
    return result


@router.get(
    "/suggestions",
    response_model=List[SuggestionResponse],
    summary="Query Suggestions Review Queue",
    description="Retrieves version-pinned AI suggestions with before/after diffs and gate validation logs.",
)
async def list_suggestions(
    status: Optional[str] = Query(None, description="Filter by status: PENDING_REVIEW, VALIDATED, BLOCKED, APPROVED"),
    product_id: Optional[uuid.UUID] = Query(None, description="Filter by master product UUID"),
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    _auth=Depends(require_permission(Permission.CATALOG_READ)),
) -> List[SuggestionResponse]:
    """
    Queries suggestions queue for reviewer inspection and human approval.
    """
    return await GenerationService.list_suggestions(
        db=db,
        org_id=org_id,
        status_filter=status,
        product_id=product_id,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/suggestions/{suggestion_id}",
    response_model=SuggestionResponse,
    summary="Get Suggestion Details",
)
async def get_suggestion_detail(
    suggestion_id: uuid.UUID,
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    _auth=Depends(require_permission(Permission.CATALOG_READ)),
) -> SuggestionResponse:
    """
    Retrieves full details for a single suggestion.
    """
    stmt = (
        select(Suggestion, ProductVersion, Product)
        .join(ProductVersion, Suggestion.product_version_id == ProductVersion.id)
        .join(Product, ProductVersion.product_id == Product.id)
        .where(Suggestion.id == suggestion_id, Product.org_id == org_id)
    )
    res = await db.execute(stmt)
    row = res.first()
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Suggestion not found")

    sugg, version, prod = row
    product_title = (
        version.source_snapshot.get("title")
        or version.source_snapshot.get("name")
        or prod.sku
    )
    return SuggestionResponse(
        id=sugg.id,
        product_version_id=sugg.product_version_id,
        product_id=prod.id,
        sku=prod.sku,
        product_title=product_title,
        prompt_version=sugg.prompt_version,
        model_id=sugg.model_id,
        proposed_patch=sugg.proposed_patch,
        validation_result=sugg.validation_result,
        status=sugg.status,
        created_at=sugg.created_at,
        source_url=version.source_url,
        extractor_version=version.extractor_version,
        field_provenance=version.field_provenance,
    )


@router.get(
    "/usage",
    response_model=UsageSummaryResponse,
    summary="Get Tenant AI Token Usage & Spend",
    description="Retrieves current calendar month token consumption, quota percentage, and estimated USD spend.",
)
async def get_usage_summary(
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    _auth=Depends(require_permission(Permission.CATALOG_READ)),
) -> UsageSummaryResponse:
    """
    Returns monthly token consumption, remaining quota, and model breakdown.
    """
    return await GenerationService.get_usage_summary(
        db=db,
        org_id=org_id,
    )

