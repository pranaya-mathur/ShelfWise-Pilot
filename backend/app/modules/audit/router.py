import uuid
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.database import get_async_db
from app.modules.identity.dependencies import get_current_org_id
from app.modules.identity.permissions import Permission, require_permission
from app.modules.audit.models import AuditRun, AuditResult, Issue
from app.modules.audit.rules.base import DIMENSION_WEIGHTS
from app.modules.audit.rules.registry import rule_registry
from app.modules.audit.schemas import (
    AuditRunCreate,
    AuditRunResponse,
    AuditResultResponse,
    IssueResponse,
    RuleDefinitionResponse,
)
from app.modules.audit.service import execute_audit_run
from app.modules.catalog.models import Product, ProductVersion

router = APIRouter(prefix="/audits", tags=["Audit & Scoring Engine"])


@router.post("", response_model=AuditRunResponse, status_code=status.HTTP_201_CREATED)
async def create_audit_run(
    request: AuditRunCreate,
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    _auth=Depends(require_permission(Permission.AUDIT_RUN)),
):
    """
    Launch a deterministic catalog quality audit per Blueprint Section 06 & 09.
    Evaluates 5 dimensions without LLM dependencies; 100% reproducible.
    """
    audit_run = await execute_audit_run(
        db=db,
        org_id=org_id,
        store_id=request.store_id,
        product_ids=request.product_ids,
        rule_set_version=request.rule_set_version,
    )
    return audit_run


@router.get("", response_model=List[AuditRunResponse])
async def list_audit_runs(
    limit: int = Query(20, ge=1, le=100),
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    _auth=Depends(require_permission(Permission.CATALOG_READ)),
):
    """
    List audit runs for the active organization.
    """
    stmt = (
        select(AuditRun)
        .where(AuditRun.org_id == org_id)
        .order_by(AuditRun.created_at.desc())
        .limit(limit)
    )
    res = await db.execute(stmt)
    return res.scalars().all()


@router.get("/latest", response_model=Optional[AuditRunResponse])
async def get_latest_audit_run(
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    _auth=Depends(require_permission(Permission.CATALOG_READ)),
):
    """
    Get the most recent completed audit run for the active organization.
    """
    stmt = (
        select(AuditRun)
        .where(AuditRun.org_id == org_id, AuditRun.status == "COMPLETED")
        .order_by(AuditRun.created_at.desc())
    )
    res = await db.execute(stmt)
    return res.scalars().first()


@router.get("/packs")
async def list_category_packs(
    _auth=Depends(require_permission(Permission.CATALOG_READ)),
):
    """Category packs (rule set v2.0.0) with their required attributes and resolution keywords."""
    from app.modules.audit.rules.v2.packs import PACK_KEYWORDS, PACK_REQUIREMENTS

    out = []
    for pack in ("electronics", "apparel", "beauty", "furniture", "general"):
        out.append(
            {
                "pack": pack,
                "keywords": list(PACK_KEYWORDS.get(pack, ())),
                "required": [
                    {"rule": f"v2.pack.{pack}.{suffix}", "label": label, "aliases": list(aliases), "severity": sev.value}
                    for suffix, label, aliases, sev in PACK_REQUIREMENTS.get(pack, [])
                ],
            }
        )
    return {"rule_set_version": "v2.0.0", "packs": out}


@router.get("/rules", response_model=List[RuleDefinitionResponse])
async def list_registered_rules(
    rule_set_version: str = Query("v1.0.0"),
    _auth=Depends(require_permission(Permission.CATALOG_READ)),
):
    """
    Returns the declarative rule registry catalog. v1.0.0 (default, 16 rules) or v2.0.0 (rule packs).
    """
    from app.modules.audit.rules.ruleset import RULE_SET_VERSION_V2, UnknownRuleSetVersion, normalize_version, v2_specs

    try:
        version = normalize_version(rule_set_version)
    except UnknownRuleSetVersion as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    if version == RULE_SET_VERSION_V2:
        return [
            RuleDefinitionResponse(
                rule_id=sp.rule_id,
                dimension=sp.dimension.value,
                severity=sp.severity.value,
                version=version,
                description=sp.description,
                weight=DIMENSION_WEIGHTS[sp.dimension],
                category_applicability=[sp.pack] if sp.pack else None,
                area=sp.area,
                pack=sp.pack,
            )
            for sp in v2_specs()
        ]
    rules = rule_registry.get_all_rules()
    return [
        RuleDefinitionResponse(
            rule_id=r.rule_id,
            dimension=r.dimension.value,
            severity=r.severity.value,
            version=r.version,
            description=r.description,
            weight=DIMENSION_WEIGHTS[r.dimension],
            category_applicability=r.category_applicability,
        )
        for r in rules
    ]


@router.get("/{audit_id}", response_model=AuditRunResponse)
async def get_audit_run(
    audit_id: uuid.UUID,
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    _auth=Depends(require_permission(Permission.CATALOG_READ)),
):
    """
    Retrieve specific audit run summary and score distribution bands.
    """
    stmt = select(AuditRun).where(AuditRun.id == audit_id, AuditRun.org_id == org_id)
    res = await db.execute(stmt)
    audit_run = res.scalar_one_or_none()

    if not audit_run:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Audit run '{audit_id}' not found",
        )
    return audit_run


@router.get("/{audit_id}/results", response_model=List[AuditResultResponse])
async def get_audit_results(
    audit_id: uuid.UUID,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    _auth=Depends(require_permission(Permission.CATALOG_READ)),
):
    """
    Retrieve per-product audit results with embedded issues for a given audit run.
    """
    # Verify audit belongs to active org
    audit_stmt = select(AuditRun).where(AuditRun.id == audit_id, AuditRun.org_id == org_id)
    audit_res = await db.execute(audit_stmt)
    if not audit_res.scalar_one_or_none():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Audit run '{audit_id}' not found",
        )

    stmt = (
        select(AuditResult)
        .options(selectinload(AuditResult.issues))
        .where(AuditResult.audit_run_id == audit_id)
        .order_by(AuditResult.score.asc())  # Show lowest score first
        .offset(offset)
        .limit(limit)
    )
    res = await db.execute(stmt)
    return res.scalars().all()


@router.get("/products/{product_id}/issues", response_model=List[IssueResponse])
async def get_product_issues(
    product_id: uuid.UUID,
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    _auth=Depends(require_permission(Permission.CATALOG_READ)),
):
    """
    Blueprint Section 09 contract: GET /v1/products/{id}/issues
    Returns item-specific failure evidence, field path, severity, and rule version.
    """
    # Find latest version of product
    v_stmt = (
        select(ProductVersion)
        .join(Product, Product.id == ProductVersion.product_id)
        .where(Product.id == product_id, Product.org_id == org_id)
        .order_by(ProductVersion.version_seq.desc())
    )
    v_res = await db.execute(v_stmt)
    latest_version = v_res.scalars().first()

    if not latest_version:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Product '{product_id}' or product version not found",
        )

    # Find issues from latest audit result
    stmt = (
        select(Issue)
        .join(AuditResult, AuditResult.id == Issue.audit_result_id)
        .where(AuditResult.product_version_id == latest_version.id)
        .order_by(Issue.created_at.desc())
    )
    res = await db.execute(stmt)
    return res.scalars().all()

