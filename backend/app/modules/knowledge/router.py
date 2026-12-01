"""Product knowledge APIs: /v1/evidence, /v1/brand-policies, /v1/ai/fields (SW-024/025/026)."""
from __future__ import annotations

import uuid
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_async_db
from app.modules.generation.field_registry import FIELD_CAPABILITIES
from app.modules.identity.dependencies import get_current_org_id
from app.modules.identity.permissions import Permission, require_permission
from app.modules.knowledge import evidence as evidence_svc
from app.modules.knowledge import policy as policy_svc
from app.modules.knowledge.pdf_text import PdfError, extract_pdf_text

evidence_router = APIRouter(prefix="/evidence", tags=["Product Evidence"])
policy_router = APIRouter(prefix="/brand-policies", tags=["Brand Policies"])
fields_router = APIRouter(prefix="/ai", tags=["AI Field Capabilities"])


def _actor(auth) -> str:
    return str(auth.user.id) if auth else "soft-tenancy-local"


class EvidenceCreate(BaseModel):
    attribute: str = Field(..., min_length=1, max_length=128)
    value: str = Field(..., min_length=1, max_length=4000)
    source_type: str = "manual"
    source_ref: str = Field("", max_length=2048)
    quote: Optional[str] = Field(None, max_length=1000)


class EvidenceResolve(BaseModel):
    decision: str
    note: str = Field(..., min_length=3, max_length=500)


# ----------------------------------------------------------------------------- evidence

@evidence_router.post("/products/{product_id}", status_code=status.HTTP_201_CREATED)
async def add_product_evidence(
    product_id: uuid.UUID,
    body: EvidenceCreate,
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    auth=Depends(require_permission(Permission.CATALOG_WRITE)),
):
    return await evidence_svc.add_evidence(
        db, org_id=org_id, product_id=product_id, attribute=body.attribute, value=body.value,
        source_type=body.source_type, source_ref=body.source_ref, quote=body.quote, created_by=_actor(auth),
    )


@evidence_router.get("/products/{product_id}")
async def list_product_evidence(
    product_id: uuid.UUID,
    status_filter: Optional[str] = Query(None, alias="status"),
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    _auth=Depends(require_permission(Permission.CATALOG_READ)),
):
    return await evidence_svc.list_evidence(db, org_id=org_id, product_id=product_id, status_filter=status_filter)


@evidence_router.get("/conflicts")
async def list_conflicts(
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    _auth=Depends(require_permission(Permission.CATALOG_READ)),
):
    return await evidence_svc.open_conflicts(db, org_id=org_id)


@evidence_router.post("/{evidence_id}/resolve")
async def resolve_evidence_conflict(
    evidence_id: uuid.UUID,
    body: EvidenceResolve,
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    auth=Depends(require_permission(Permission.CATALOG_WRITE)),
):
    return await evidence_svc.resolve_conflict(
        db, org_id=org_id, evidence_id=evidence_id, decision=body.decision, note=body.note, actor=_actor(auth)
    )


@evidence_router.post("/products/{product_id}/pdf", status_code=status.HTTP_201_CREATED)
async def add_evidence_from_pdf(
    product_id: uuid.UUID,
    file: UploadFile = File(...),
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    auth=Depends(require_permission(Permission.CATALOG_WRITE)),
):
    """Extract labelled facts ("Key: Value") from a TEXT-layer PDF. No OCR: image-only PDFs yield nothing."""
    from app.modules.knowledge.pdf_text import MAX_PDF_BYTES

    data = await file.read(MAX_PDF_BYTES + 1)
    try:
        extraction = extract_pdf_text(data)
    except PdfError as exc:
        raise HTTPException(status_code=422, detail={"code": exc.code, "message": exc.message})
    created: List[Dict[str, Any]] = []
    for cand in extraction.candidates:
        created.append(
            await evidence_svc.add_evidence(
                db, org_id=org_id, product_id=product_id, attribute=cand["attribute"], value=cand["value"],
                source_type="pdf", source_ref=(file.filename or "upload.pdf")[:500], quote=cand["quote"],
                created_by=_actor(auth),
            )
        )
    if not extraction.candidates:
        # still enforce tenancy of product_id for the empty case
        await evidence_svc._product_for_org(db, org_id, product_id)
    return {
        "extraction": {"status": extraction.status, "pages": extraction.pages, "chars": extraction.chars, "message": extraction.message, "ocr_supported": False},
        "evidence": created,
    }


# ----------------------------------------------------------------------------- brand policies

class PolicyCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=255)
    store_id: Optional[uuid.UUID] = None
    rules: policy_svc.PolicyRules
    change_note: Optional[str] = Field(None, max_length=500)


class PolicyVersionCreate(BaseModel):
    rules: policy_svc.PolicyRules
    change_note: Optional[str] = Field(None, max_length=500)


@policy_router.post("", status_code=status.HTTP_201_CREATED)
async def create_brand_policy(
    body: PolicyCreate,
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    auth=Depends(require_permission(Permission.ORG_ADMIN)),
):
    return await policy_svc.create_policy(
        db, org_id=org_id, name=body.name, rules=body.rules, store_id=body.store_id,
        created_by=_actor(auth), change_note=body.change_note,
    )


@policy_router.get("")
async def list_brand_policies(
    include_archived: bool = False,
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    _auth=Depends(require_permission(Permission.CATALOG_READ)),
):
    return await policy_svc.list_policies(db, org_id=org_id, include_archived=include_archived)


@policy_router.get("/effective")
async def effective_brand_policy(
    store_id: Optional[uuid.UUID] = None,
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    _auth=Depends(require_permission(Permission.CATALOG_READ)),
):
    eff = await policy_svc.resolve_effective_policy(db, org_id=org_id, store_id=store_id)
    return {"effective": eff, "system_banned_terms": list(policy_svc.SYSTEM_BANNED_TERMS), "precedence": ["system", "store", "org"]}


@policy_router.get("/{policy_id}/versions")
async def brand_policy_versions(
    policy_id: uuid.UUID,
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    _auth=Depends(require_permission(Permission.CATALOG_READ)),
):
    return await policy_svc.list_versions(db, org_id=org_id, policy_id=policy_id)


@policy_router.post("/{policy_id}/versions", status_code=status.HTTP_201_CREATED)
async def add_brand_policy_version(
    policy_id: uuid.UUID,
    body: PolicyVersionCreate,
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    auth=Depends(require_permission(Permission.ORG_ADMIN)),
):
    return await policy_svc.add_version(
        db, org_id=org_id, policy_id=policy_id, rules=body.rules, created_by=_actor(auth), change_note=body.change_note
    )


@policy_router.post("/{policy_id}/archive")
async def archive_brand_policy(
    policy_id: uuid.UUID,
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    _auth=Depends(require_permission(Permission.ORG_ADMIN)),
):
    return await policy_svc.archive_policy(db, org_id=org_id, policy_id=policy_id)


# ----------------------------------------------------------------------------- field registry

@fields_router.get("/fields")
async def list_ai_fields(_auth=Depends(require_permission(Permission.CATALOG_READ))):
    return {
        "fields": [c.to_dict() for c in FIELD_CAPABILITIES.values()],
        "writeback_note": "Only fields marked shopify_writable are written to Shopify; others are reviewable/exportable only.",
    }
