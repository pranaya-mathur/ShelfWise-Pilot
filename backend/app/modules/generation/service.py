import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple
from fastapi import HTTPException, status
from sqlalchemy import select, func, and_, desc
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.modules.identity.models import Organization
from app.modules.identity.tenancy import require_optional_store_for_org
from app.modules.catalog.models import Product, ProductVersion
from app.modules.audit.models import AuditRun, AuditResult, Issue
from app.modules.generation.models import Suggestion, UsageEvent
from app.modules.generation.schemas import (
    SuggestionGenerateRequest,
    SuggestionResponse,
    BatchGenerationResult,
    UsageSummaryResponse,
    SuggestionStructuredOutput,
)
from app.modules.generation.adapters.factory import get_llm_adapter
from app.modules.generation.prompts import PROMPT_VERSION, build_generation_prompt
from app.modules.generation.validation import MultiStageValidationEngine


class GenerationService:
    """
    Production-grade AI generation orchestration service.
    Implements eligibility filtering, prompt engineering, multi-gate validation,
    and quota metering per Blueprint Section 07, 08, & 14.
    """

    @staticmethod
    async def check_tenant_quota(
        db: AsyncSession,
        org_id: uuid.UUID,
        estimated_tokens: int = 1000,
    ) -> Tuple[bool, int, int]:
        """
        Verifies tenant token quota against usage_events for the current calendar month.
        """
        org_result = await db.execute(select(Organization).where(Organization.id == org_id))
        org = org_result.scalars().first()
        if not org:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Tenant organization not found")

        quotas = org.quotas or {}
        monthly_quota = quotas.get("monthly_ai_token_quota", 500_000)

        # First day of the current month (UTC)
        now = datetime.now(timezone.utc)
        first_of_month = datetime(now.year, now.month, 1, tzinfo=timezone.utc)

        usage_stmt = select(func.coalesce(func.sum(UsageEvent.tokens), 0)).where(
            and_(
                UsageEvent.org_id == org_id,
                UsageEvent.created_at >= first_of_month,
            )
        )
        usage_res = await db.execute(usage_stmt)
        current_month_tokens = int(usage_res.scalar() or 0)

        has_quota = (current_month_tokens + estimated_tokens) <= monthly_quota
        return has_quota, current_month_tokens, monthly_quota

    @classmethod
    async def get_eligible_product_versions(
        cls,
        db: AsyncSession,
        org_id: uuid.UUID,
        product_ids: Optional[List[uuid.UUID]] = None,
        store_id: Optional[uuid.UUID] = None,
        limit: int = 25,
    ) -> List[Dict[str, Any]]:
        """
        Step 4.1 Eligibility Filter:
        Selects products whose latest version has active Phase 3 issues in copy fields.
        Skips high-performing products (score >= 85) with zero copy defects.
        """
        # Query products belonging to org
        stmt = (
            select(Product)
            .where(Product.org_id == org_id)
            .options(selectinload(Product.versions))
        )
        # Filter out Swagger UI default placeholder UUIDs
        DUMMY_SWAGGER_UUID = "3fa85f64-5717-4562-b3fc-2c963f66afa6"
        if product_ids:
            clean_product_ids = [
                pid for pid in product_ids
                if str(pid) != DUMMY_SWAGGER_UUID
            ]
            if clean_product_ids:
                stmt = stmt.where(Product.id.in_(clean_product_ids))
        if store_id and str(store_id) != DUMMY_SWAGGER_UUID:
            stmt = stmt.where(Product.store_id == store_id)

        result = await db.execute(stmt)
        products = result.scalars().all()

        eligible_items: List[Dict[str, Any]] = []

        for prod in products:
            if not prod.versions:
                continue

            # Latest version (highest version_seq)
            latest_version = sorted(prod.versions, key=lambda v: v.version_seq, reverse=True)[0]

            # Fetch latest audit result for this product version
            audit_stmt = (
                select(AuditResult)
                .where(AuditResult.product_version_id == latest_version.id)
                .options(selectinload(AuditResult.issues))
                .order_by(desc(AuditResult.created_at))
            )
            audit_res = await db.execute(audit_stmt)
            latest_audit = audit_res.scalars().first()

            # Check eligibility criteria
            active_issues: List[Dict[str, Any]] = []
            if latest_audit:
                # Filter for copy-related issues (title or description field paths)
                for issue in latest_audit.issues:
                    field = (issue.field_path or "").lower()
                    if "title" in field or "description" in field or "name" in field or "details" in field:
                        active_issues.append({
                            "rule_id": issue.rule_id,
                            "severity": issue.severity,
                            "field_path": issue.field_path,
                            "message": issue.message,
                            "evidence": issue.evidence,
                        })

                # If score >= 85 and no copy issues, skip to protect budget
                if latest_audit.score >= 85 and not active_issues:
                    continue
            else:
                # If un-audited, still eligible for baseline enhancement
                active_issues = []

            eligible_items.append({
                "product": prod,
                "version": latest_version,
                "audit_result": latest_audit,
                "active_issues": active_issues,
            })

            if len(eligible_items) >= limit:
                break

        return eligible_items

    @classmethod
    async def generate_batch_suggestions(
        cls,
        db: AsyncSession,
        org_id: uuid.UUID,
        request: SuggestionGenerateRequest,
    ) -> BatchGenerationResult:
        """
        Orchestrates complete Phase 4 workflow:
        1. Quota Verification
        2. Eligibility Filtering
        3. Fact-grounded Prompting
        4. Multi-Gate Hard Validation
        5. Persistence & Usage Metering
        """
        # 0. AUD-003: store filter must belong to the caller's organization
        await require_optional_store_for_org(db, org_id, request.store_id)

        # 1. Quota Check
        has_quota, current_tokens, quota_limit = await cls.check_tenant_quota(db, org_id)
        if not has_quota:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=f"Monthly AI token quota exceeded ({current_tokens}/{quota_limit} tokens). Upgrade plan to continue.",
            )

        # 2. Eligibility Filter
        eligible = await cls.get_eligible_product_versions(
            db=db,
            org_id=org_id,
            product_ids=request.product_ids,
            store_id=request.store_id,
            limit=request.max_items,
        )

        if not eligible:
            return BatchGenerationResult(
                status="COMPLETED_NO_ELIGIBLE_PRODUCTS",
                eligible_products_count=0,
                generated_suggestions_count=0,
                proposals_summary={
                    "validated_pending_review": 0,
                    "blocked": 0,
                    "clarification_required": 0,
                },
                usage={"tokens_consumed": 0, "duration_seconds": 0.0, "approximate_cost_usd": 0.0},
                suggestion_ids=[],
            )

        model_id = request.model_id
        if model_id in ("string", "", None):
            model_id = None
        adapter = get_llm_adapter(model_id=model_id)

        total_tokens = 0
        total_duration = 0.0
        total_cost = 0.0
        validated_count = 0
        blocked_count = 0
        clarification_count = 0
        generated_suggestions: List[Suggestion] = []

        batch_job_id = uuid.uuid4()

        for item in eligible:
            prod: Product = item["product"]
            version: ProductVersion = item["version"]
            active_issues: List[Dict[str, Any]] = item["active_issues"]

            # Deduplication: check if suggestion already exists for this version & prompt_version
            if not request.force_regenerate:
                existing_stmt = select(Suggestion).where(
                    and_(
                        Suggestion.product_version_id == version.id,
                        Suggestion.prompt_version == PROMPT_VERSION,
                    )
                )
                existing_res = await db.execute(existing_stmt)
                existing_sugg = existing_res.scalars().first()
                if existing_sugg:
                    continue

            # SW-025/026: evidence-merged grounding snapshot + effective brand policy (pinned to the suggestion)
            from app.modules.knowledge.evidence import build_grounding_snapshot
            from app.modules.knowledge.policy import resolve_effective_policy

            grounding_snapshot, evidence_meta = await build_grounding_snapshot(
                db, org_id=org_id, product_id=prod.id, snapshot=version.source_snapshot
            )
            brand_policy = await resolve_effective_policy(db, org_id=org_id, store_id=prod.store_id)

            # 3. Build Grounded Prompt
            system_prompt, user_prompt = build_generation_prompt(
                product_version_id=str(version.id),
                sku=prod.sku,
                category=prod.category,
                source_snapshot=grounding_snapshot,
                issues=active_issues,
                target_fields=request.fields,
                brand_policy=brand_policy,
            )

            # 4. Invoke LLM Adapter
            raw_output, usage = await adapter.generate_structured(
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                response_schema=SuggestionStructuredOutput,
            )

            if not isinstance(raw_output, dict):
                raw_output = {}

            # Ensure version id is pinned to avoid schema validation drops
            if not raw_output.get("product_version_id"):
                raw_output["product_version_id"] = str(version.id)

            total_tokens += usage.total_tokens
            total_duration += usage.duration_seconds
            total_cost += usage.estimated_cost_usd

            # 5. Execute 4 Programmatic Validation Gates
            validation_res = MultiStageValidationEngine.validate_suggestion(
                raw_output=raw_output,
                source_snapshot=grounding_snapshot,
                brand_policy=brand_policy,
            )

            if validation_res["status"] == "PENDING_REVIEW":
                validated_count += 1
            elif validation_res["status"] == "CLARIFICATION_REQUIRED":
                clarification_count += 1
            else:
                blocked_count += 1

            # Prefer validated parsed output; retain claim evidence (SW-002)
            parsed = validation_res.get("parsed_output") or {}
            proposals_list = parsed.get("proposals") or raw_output.get("proposals", [])
            proposed_patch: Dict[str, Any] = {
                "schema_version": "v1.1",
                "proposals": proposals_list,
                "warnings": parsed.get("warnings") or raw_output.get("warnings", []),
                "reasons": validation_res.get("reasons", []),
                "claim_evidence": validation_res.get("claim_evidence", []),
                "brand_policy": (
                    {
                        "policy_version_id": str(brand_policy.get("policy_version_id")),
                        "hash": brand_policy.get("hash"),
                        "sources": brand_policy.get("sources"),
                    }
                    if brand_policy
                    else None
                ),
                "evidence": evidence_meta,
                "requested_fields": list(request.fields or ["title", "description"]),
            }

            suggestion = Suggestion(
                product_version_id=version.id,
                prompt_version=PROMPT_VERSION,
                model_id=adapter.model_id,
                proposed_patch=proposed_patch,
                validation_result={
                    "gates": validation_res["gates"],
                    "claim_evidence": validation_res.get("claim_evidence", []),
                    "reasons": validation_res.get("reasons", []),
                    "passed_all": validation_res.get("passed_all"),
                    "status": validation_res.get("status"),
                    "brand_policy": proposed_patch["brand_policy"],
                    "evidence": evidence_meta,
                },
                status=validation_res["status"],
            )
            db.add(suggestion)
            generated_suggestions.append(suggestion)

        # 6. Record Token Usage Event
        if total_tokens > 0:
            usage_event = UsageEvent(
                org_id=org_id,
                job_id=batch_job_id,
                model=adapter.model_id,
                tokens=total_tokens,
                duration=round(total_duration, 4),
                approximate_cost=round(total_cost, 6),
            )
            db.add(usage_event)

        await db.commit()
        for suggestion in generated_suggestions:
            await db.refresh(suggestion)

        return BatchGenerationResult(
            status="COMPLETED",
            eligible_products_count=len(eligible),
            generated_suggestions_count=len(generated_suggestions),
            proposals_summary={
                "validated_pending_review": validated_count,
                "blocked": blocked_count,
                "clarification_required": clarification_count,
            },
            usage={
                "tokens_consumed": total_tokens,
                "duration_seconds": round(total_duration, 4),
                "approximate_cost_usd": round(total_cost, 6),
                "provider": getattr(adapter, "provider_name", None) or adapter.__class__.__name__,
                "model_id": adapter.model_id,
            },
            suggestion_ids=[str(s.id) for s in generated_suggestions],
        )

    @classmethod
    async def list_suggestions(
        cls,
        db: AsyncSession,
        org_id: uuid.UUID,
        status_filter: Optional[str] = None,
        product_id: Optional[uuid.UUID] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> List[SuggestionResponse]:
        """
        Retrieves suggestions joined with Product and ProductVersion for the review queue.
        """
        stmt = (
            select(Suggestion, ProductVersion, Product)
            .join(ProductVersion, Suggestion.product_version_id == ProductVersion.id)
            .join(Product, ProductVersion.product_id == Product.id)
            .where(Product.org_id == org_id)
        )

        if status_filter:
            stmt = stmt.where(Suggestion.status == status_filter.upper())
        if product_id:
            stmt = stmt.where(Product.id == product_id)

        stmt = stmt.order_by(desc(Suggestion.created_at)).limit(limit).offset(offset)
        result = await db.execute(stmt)

        responses: List[SuggestionResponse] = []
        for sugg, version, prod in result.all():
            product_title = (
                version.source_snapshot.get("title")
                or version.source_snapshot.get("name")
                or prod.sku
            )
            responses.append(
                SuggestionResponse(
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
            )

        return responses

    @classmethod
    async def get_usage_summary(
        cls,
        db: AsyncSession,
        org_id: uuid.UUID,
    ) -> UsageSummaryResponse:
        """
        Aggregates AI token consumption and cost for current calendar month.
        """
        org_result = await db.execute(select(Organization).where(Organization.id == org_id))
        org = org_result.scalars().first()
        if not org:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Tenant organization not found")

        quotas = org.quotas or {}
        monthly_quota = quotas.get("monthly_ai_token_quota", 500_000)

        now = datetime.now(timezone.utc)
        first_of_month = datetime(now.year, now.month, 1, tzinfo=timezone.utc)

        events_stmt = select(UsageEvent).where(
            and_(
                UsageEvent.org_id == org_id,
                UsageEvent.created_at >= first_of_month,
            )
        )
        events_res = await db.execute(events_stmt)
        events = events_res.scalars().all()

        current_month_tokens = sum(e.tokens for e in events)
        approx_cost = sum(float(e.approximate_cost) for e in events)
        used_pct = round((current_month_tokens / max(monthly_quota, 1)) * 100.0, 2)

        # Breakdown by model
        by_model: Dict[str, Dict[str, Any]] = {}
        for e in events:
            if e.model not in by_model:
                by_model[e.model] = {"tokens": 0, "cost_usd": 0.0, "requests": 0}
            by_model[e.model]["tokens"] += e.tokens
            by_model[e.model]["cost_usd"] += float(e.approximate_cost)
            by_model[e.model]["requests"] += 1

        for m in by_model.values():
            m["cost_usd"] = round(m["cost_usd"], 6)

        return UsageSummaryResponse(
            current_month_tokens=current_month_tokens,
            monthly_token_quota=monthly_quota,
            quota_used_percentage=used_pct,
            approximate_cost_usd=round(approx_cost, 6),
            total_requests=len(events),
            by_model=by_model,
        )

