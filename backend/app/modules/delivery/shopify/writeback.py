import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from fastapi import HTTPException, status
from sqlalchemy import select, and_, update
from sqlalchemy.orm import selectinload
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import idempotency
from app.modules.catalog.models import Store, Product, ProductVersion
from app.modules.identity.tenancy import require_store_for_org
from app.modules.review.models import ApprovedChangeset
from app.modules.review.invariants import ChangeSetInvariantEngine
from app.modules.delivery.models import PublishEvent
from app.modules.delivery.shopify.models import PublishJob
from app.modules.delivery.shopify.client import ShopifyClient
from app.modules.delivery.shopify.crypto import decrypt_token
from app.modules.delivery.shopify.sync import ShopifySyncEngine
from app.modules.delivery.shopify.schemas import PublishJobResponse


class ShopifyWritebackEngine:
    """
    Step 7.3 & 7.4: Controlled Writeback & Preflight Verification Engine per Blueprint Section 05 & 09.
    Implements preflight live concurrency check, field-isolated mutation, and post-write audit logging.
    """

    # Job states that mean "a publisher may have mutated (or is mutating) this product".
    BLOCKING_JOB_STATUSES = ("APPLYING", "VERIFYING", "UNCERTAIN")
    # Pre-mutation in-flight states: block parallel publishers unless the job is stale.
    PRE_MUTATION_JOB_STATUSES = ("QUEUED", "VERSION_CHECK")
    PRE_MUTATION_STALE_SECONDS = 15 * 60
    PUBLISHABLE_CHANGESET_STATUSES = ("PENDING_EXPORT", "EXPORTED")

    @staticmethod
    def _aware(dt: Optional[datetime]) -> Optional[datetime]:
        if dt is None:
            return None
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)

    @classmethod
    async def _assert_no_parallel_publish(
        cls, db: AsyncSession, org_id: uuid.UUID, changeset_id: uuid.UUID
    ) -> None:
        """AUD-006/009: reject if another job for this changeset is in-flight or UNCERTAIN."""
        res = await db.execute(
            select(PublishJob).where(
                and_(
                    PublishJob.org_id == org_id,
                    PublishJob.approved_changeset_id == changeset_id,
                    PublishJob.status.in_(
                        list(cls.BLOCKING_JOB_STATUSES + cls.PRE_MUTATION_JOB_STATUSES)
                    ),
                )
            )
        )
        now = datetime.now(timezone.utc)
        for other in res.scalars().all():
            if other.status in cls.PRE_MUTATION_JOB_STATUSES:
                created = cls._aware(other.created_at) or now
                if (now - created).total_seconds() > cls.PRE_MUTATION_STALE_SECONDS:
                    continue  # abandoned before any external mutation
            detail = (
                f"Publish job '{other.id}' for this changeset is {other.status}. "
                "Parallel publish rejected."
            )
            if other.status == "UNCERTAIN":
                detail = (
                    f"Publish job '{other.id}' ended UNCERTAIN (mutation may have been applied). "
                    "Reconcile the live Shopify product manually before publishing again."
                )
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=detail)

    @classmethod
    async def execute_controlled_publish(
        cls,
        db: AsyncSession,
        org_id: uuid.UUID,
        changeset_id: uuid.UUID,
        store_id: Optional[uuid.UUID] = None,
        idempotency_key: Optional[str] = None,
        actor_id: Optional[str] = None,
    ) -> PublishJobResponse:
        """
        Executes safe publishing lifecycle:
        QUEUED -> VERSION_CHECK -> APPLYING -> VERIFYING -> SUCCEEDED / FAILED / UNCERTAIN

        Hardening (AUD-006 / AUD-007 / AUD-009):
        * Destination is ALWAYS ``product.store_id`` (must be a same-org Shopify store). A
          request ``store_id`` that differs is rejected (400); it can never redirect a write.
        * Durable idempotency (unique org+operation+key, 72h) with a fingerprint over the
          changeset, patch, pinned source hash and requested store.
        * The changeset is claimed with a compare-and-set (PENDING_EXPORT/EXPORTED ->
          PUBLISHING) and parallel in-flight/UNCERTAIN jobs reject a second publisher.
        * ``before_state`` + ``mutation_intent`` are committed BEFORE ``update_product``.
        * A transport/API RuntimeError during the mutation is UNCERTAIN (not FAILED); the
          changeset moves to PUBLISH_UNCERTAIN, which no publisher may pick up. Only
          explicit Shopify ``userErrors`` (a definite rejection) are FAILED.
        """
        # 1. Fetch ApprovedChangeset and Master Product (tenant scoped)
        cs_stmt = (
            select(ApprovedChangeset, Product)
            .join(Product, ApprovedChangeset.product_id == Product.id)
            .where(
                and_(
                    ApprovedChangeset.id == changeset_id,
                    ApprovedChangeset.org_id == org_id,
                    Product.org_id == org_id,
                )
            )
        )
        cs_res = await db.execute(cs_stmt)
        cs_row = cs_res.first()
        if not cs_row:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Approved changeset '{changeset_id}' not found for active tenant.",
            )
        changeset, product = cs_row

        # SW-024: Shopify writeback stays restricted to mapped fields. Expanded fields (seo_title,
        # tags, ...) may be approved/exported but are NOT silently dropped or half-published.
        from app.modules.generation.field_registry import get_capability

        unmapped = sorted(
            f for f in (changeset.applied_patch or {})
            if not (get_capability(f) and get_capability(f).shopify_writable)
        )
        if unmapped:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=(
                    f"Changeset contains fields that cannot be written to Shopify: {unmapped}. "
                    "Export them via CSV or approve a separate title/description changeset."
                ),
            )

        # 2. Durable idempotency
        idem_decision = None
        if idempotency_key:
            request_fingerprint = idempotency.fingerprint_request(
                {
                    "changeset_id": str(changeset.id),
                    "requested_store_id": str(store_id) if store_id else None,
                    "product_store_id": str(product.store_id) if product.store_id else None,
                    "applied_patch": changeset.applied_patch,
                    "source_version_hash": changeset.source_version_hash,
                }
            )
            idem_decision = await idempotency.begin(
                db,
                org_id=org_id,
                operation=idempotency.OP_SHOPIFY_PUBLISH,
                key=idempotency_key,
                request_fingerprint=request_fingerprint,
            )
            if idem_decision.replay:
                ref_job_id = (idem_decision.response_ref or {}).get("job_id")
                if ref_job_id:
                    ref_res = await db.execute(
                        select(PublishJob).where(
                            and_(
                                PublishJob.id == uuid.UUID(str(ref_job_id)),
                                PublishJob.org_id == org_id,
                            )
                        )
                    )
                    ref_job = ref_res.scalars().first()
                    if ref_job is not None:
                        return cls._serialize_job(ref_job, changeset=changeset)
                await idempotency.release(db, idem_decision.record)
                idem_decision = await idempotency.begin(
                    db,
                    org_id=org_id,
                    operation=idempotency.OP_SHOPIFY_PUBLISH,
                    key=idempotency_key,
                    request_fingerprint=request_fingerprint,
                )

            # Legacy rows (pre-IdempotencyRecord) carried the key directly on the job.
            legacy_res = await db.execute(
                select(PublishJob).where(
                    and_(
                        PublishJob.org_id == org_id,
                        PublishJob.idempotency_key == idempotency_key,
                    )
                )
            )
            legacy = legacy_res.scalars().first()
            if legacy is not None:
                if legacy.approved_changeset_id != changeset.id:
                    await idempotency.release(db, idem_decision.record)
                    raise idempotency.IdempotencyConflict()
                await idempotency.complete(
                    db, idem_decision.record, {"job_id": str(legacy.id)}
                )
                return cls._serialize_job(legacy, changeset=changeset)

        # 3. Pre-flight guards (any rejection here releases the idempotency reservation)
        try:
            prior_status = changeset.status
            if prior_status == "PUBLISH_UNCERTAIN":
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=(
                        "A previous publish for this changeset ended UNCERTAIN. "
                        "Reconcile the live Shopify product manually before publishing again."
                    ),
                )
            if prior_status not in cls.PUBLISHABLE_CHANGESET_STATUSES:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Cannot publish changeset in '{prior_status}' status. Must be PENDING_EXPORT.",
                )

            # AUD-006: product.store_id is the single authoritative destination.
            if not product.store_id:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Product '{product.sku}' is not bound to a store; cannot determine publish destination.",
                )
            if store_id is not None and store_id != product.store_id:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Requested store_id does not match the product's store. Publish destination mismatch rejected.",
                )
            store = await require_store_for_org(
                db, org_id, product.store_id, platform="shopify"
            )

            external_id = product.external_product_id
            if not external_id:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Product '{product.sku}' has no external Shopify ID. Run catalog sync first.",
                )

            await cls._assert_no_parallel_publish(db, org_id, changeset.id)

            # Compare-and-set claim: closes the check-then-act race between publishers.
            claim = await db.execute(
                update(ApprovedChangeset)
                .where(
                    and_(
                        ApprovedChangeset.id == changeset.id,
                        ApprovedChangeset.org_id == org_id,
                        ApprovedChangeset.status.in_(list(cls.PUBLISHABLE_CHANGESET_STATUSES)),
                    )
                )
                .values(status="PUBLISHING", updated_at=datetime.now(timezone.utc))
                .execution_options(synchronize_session=False)
            )
            if claim.rowcount != 1:
                await db.rollback()
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Changeset is already being published by another request.",
                )

            job = PublishJob(
                id=uuid.uuid4(),
                org_id=org_id,
                store_id=store.id,
                approved_changeset_id=changeset.id,
                status="QUEUED",
                preflight_passed=False,
                idempotency_key=idempotency_key,
                actor_id=actor_id,
            )
            db.add(job)
            if idem_decision is not None:
                await idempotency.complete(
                    db, idem_decision.record, {"job_id": str(job.id)}, commit=False
                )
            await db.commit()
        except HTTPException:
            if idem_decision is not None and idem_decision.record.status != idempotency.STATUS_COMPLETED:
                await idempotency.release(db, idem_decision.record)
            raise
        await db.refresh(changeset)

        try:
            resp = await cls._run_publish(
                db=db,
                org_id=org_id,
                job=job,
                changeset=changeset,
                store=store,
                external_id=external_id,
                prior_status=prior_status,
                actor_id=actor_id,
            )
            if resp.status != "SUCCEEDED":
                await cls._record_outcome_event(db, org_id=org_id, changeset=changeset, job=job, product=product)
            return resp
        except Exception as exc:  # unexpected: never leave a PUBLISHING lock behind
            await db.rollback()
            await db.refresh(job)
            await db.refresh(changeset)
            if job.status in ("APPLYING", "VERIFYING", "UNCERTAIN"):
                job.status = "UNCERTAIN"
                job.error_message = f"Unexpected error after mutation started: {exc}"[:500]
                changeset.status = "PUBLISH_UNCERTAIN"
            else:
                job.status = "FAILED"
                job.error_message = f"Unexpected publish error: {exc}"[:500]
                changeset.status = prior_status
            changeset.updated_at = datetime.now(timezone.utc)
            await db.commit()
            raise

    @staticmethod
    async def _record_outcome_event(db: AsyncSession, *, org_id, changeset, job, product) -> None:
        """SW-027: surface failed / stale / uncertain publishes as monitoring events (best effort)."""
        try:
            from app.modules.monitoring.service import emit_publish_outcome

            await emit_publish_outcome(
                db, org_id=org_id, changeset_id=changeset.id, job_id=job.id, job_status=job.status,
                error_message=job.error_message, product_id=product.id, store_id=job.store_id,
                changeset_status=changeset.status,
            )
        except Exception:  # noqa: BLE001 - monitoring must never alter the publish result
            await db.rollback()

    @classmethod
    async def _run_publish(
        cls,
        db: AsyncSession,
        org_id: uuid.UUID,
        job: PublishJob,
        changeset: ApprovedChangeset,
        store: Store,
        external_id: str,
        prior_status: str,
        actor_id: Optional[str],
    ) -> PublishJobResponse:
        now = datetime.now(timezone.utc)

        async def _fail_and_release(message: str, item_errors: Optional[list] = None) -> PublishJobResponse:
            """Definite failure with no (or rejected) mutation: unlock changeset for retry."""
            job.status = "FAILED"
            job.error_message = message[:500]
            if item_errors is not None:
                job.item_errors = item_errors
            changeset.status = prior_status
            changeset.updated_at = datetime.now(timezone.utc)
            await db.commit()
            return cls._serialize_job(job, changeset=changeset)

        try:
            raw_token = decrypt_token(store.encrypted_credentials_ref or "")
            client = ShopifyClient(
                shop_domain=store.external_store_id,
                access_token=raw_token,
            )
        except RuntimeError as exc:
            return await _fail_and_release(str(exc))

        # =====================================================================
        # 4. State: VERSION_CHECK (Preflight Concurrency Gate)
        # =====================================================================
        job.status = "VERSION_CHECK"
        try:
            live_product = await client.fetch_single_product(external_id)
        except RuntimeError as exc:
            return await _fail_and_release(f"Shopify preflight failed: {exc}")

        if not live_product:
            return await _fail_and_release(f"Live product '{external_id}' not found on Shopify.")

        live_snapshot = ShopifySyncEngine.normalize_shopify_product(live_product)
        live_hash = ChangeSetInvariantEngine.compute_canonical_hash(live_snapshot)

        # Check if live merchant data has drifted from approved snapshot
        if live_hash != changeset.source_version_hash:
            # Preflight Conflict Detected!
            job.status = "FAILED"
            job.preflight_passed = False
            job.error_message = (
                "CONCURRENCY_CONFLICT: Live Shopify product was modified since review. "
                "Publishing aborted to prevent overwriting live merchant changes. Re-audit required."
            )
            changeset.status = "STALE_CONFLICT"
            changeset.updated_at = now
            await db.commit()
            return cls._serialize_job(job, changeset=changeset)

        job.preflight_passed = True

        # =====================================================================
        # 5. State: APPLYING (Field-Isolated Mutation)
        # before_state + mutation_intent are made durable BEFORE the external call.
        # =====================================================================
        before_state = {
            "title": live_product.get("title"),
            "descriptionHtml": live_product.get("descriptionHtml"),
        }
        job.status = "APPLYING"
        job.before_state = before_state
        job.mutation_intent = {
            "external_product_id": external_id,
            "store_id": str(store.id),
            "patch": dict(changeset.applied_patch or {}),
            "source_version_hash": changeset.source_version_hash,
            "live_hash_at_preflight": live_hash,
            "actor_id": actor_id,
            "recorded_at": datetime.now(timezone.utc).isoformat(),
        }
        await db.commit()

        try:
            updated_prod, user_errors = await client.update_product(
                external_id=external_id,
                patch=changeset.applied_patch,
            )
        except RuntimeError as exc:
            # The request may have reached Shopify (timeout / dropped connection / 5xx).
            # We cannot claim FAILED: mark UNCERTAIN and lock the changeset.
            job.status = "UNCERTAIN"
            job.error_message = (
                f"Shopify writeback outcome unknown (mutation may have been applied): {exc}"
            )[:500]
            job.item_errors = [{"phase": "APPLYING", "error": str(exc)}]
            changeset.status = "PUBLISH_UNCERTAIN"
            changeset.updated_at = datetime.now(timezone.utc)
            await db.commit()
            return cls._serialize_job(job, changeset=changeset)

        if user_errors:
            # Explicit API rejection: the mutation was NOT applied.
            job.item_errors = user_errors
            return await _fail_and_release(
                f"Shopify API rejected update: {user_errors[0].get('message', 'Validation error')}",
                item_errors=user_errors,
            )

        # =====================================================================
        # 6. State: VERIFYING (independent re-fetch of every approved field)
        # =====================================================================
        job.status = "VERIFYING"
        await db.commit()

        try:
            refetched = await client.fetch_single_product(external_id)
        except RuntimeError as exc:
            job.status = "UNCERTAIN"
            job.error_message = (
                "Mutation may have succeeded but post-write re-fetch failed. "
                f"Manual reconciliation required: {exc}"
            )[:500]
            job.item_errors = [{"phase": "VERIFYING", "error": str(exc)}]
            changeset.status = "PUBLISH_UNCERTAIN"
            changeset.updated_at = datetime.now(timezone.utc)
            await db.commit()
            return cls._serialize_job(job, changeset=changeset)

        if not refetched:
            job.status = "UNCERTAIN"
            job.error_message = (
                "Mutation response received but independent re-fetch returned no product."
            )
            changeset.status = "PUBLISH_UNCERTAIN"
            changeset.updated_at = datetime.now(timezone.utc)
            await db.commit()
            return cls._serialize_job(job, changeset=changeset)

        def _norm_text(value: Any) -> str:
            import re
            import html as html_lib

            text = html_lib.unescape(str(value or ""))
            text = re.sub(r"<[^>]+>", " ", text)
            return " ".join(text.split()).strip().lower()

        field_results: Dict[str, Any] = {}
        verified_live = True
        for field, expected in (changeset.applied_patch or {}).items():
            if field == "title":
                actual = refetched.get("title")
                ok = _norm_text(actual) == _norm_text(expected)
            elif field == "description":
                actual = refetched.get("descriptionHtml")
                ok = _norm_text(actual) == _norm_text(expected)
            else:
                actual = refetched.get(field)
                ok = _norm_text(actual) == _norm_text(expected)
            field_results[field] = {
                "expected": expected,
                "actual": actual,
                "matched": ok,
            }
            if not ok:
                verified_live = False

        after_state = {
            "title": refetched.get("title"),
            "descriptionHtml": refetched.get("descriptionHtml"),
            "field_results": field_results,
        }

        if not verified_live:
            # Mutation was applied but not as approved: keep evidence; a retry's preflight
            # will detect the drift and mark the changeset STALE_CONFLICT.
            return await _fail_and_release(
                "Post-write verification failed: one or more approved fields "
                "did not match the independently re-fetched Shopify product.",
                item_errors=[{"field_results": field_results}],
            )

        job.status = "SUCCEEDED"
        job.completed_at = datetime.now(timezone.utc)
        changeset.status = "PUBLISHED"
        changeset.updated_at = now

        publish_event = PublishEvent(
            id=uuid.uuid4(),
            org_id=org_id,
            actor=actor_id or "reviewer-system",
            resource_type="SHOPIFY_PUBLISH",
            resource_id=changeset.id,
            original_hash=changeset.source_version_hash,
            submitted_payload=changeset.applied_patch,
            response={
                "status": "SUCCEEDED",
                "job_id": str(job.id),
                "external_product_id": external_id,
                "verified_live": True,
                "before_state": before_state,
                "after_state": after_state,
                "mutation_response_title": (updated_prod or {}).get("title"),
            },
        )
        db.add(publish_event)

        await db.commit()
        response = cls._serialize_job(job, changeset=changeset)

        # SW-028: re-fetch -> new ProductVersion -> re-audit, linked to this PublishEvent. Never changes
        # the already-committed publish outcome (failures are recorded as a monitoring event).
        from app.modules.monitoring.post_publish import run_post_publish_safe

        await run_post_publish_safe(
            db,
            org_id=org_id,
            job_id=job.id,
            changeset=changeset,
            live_product=refetched,
            publish_event_id=publish_event.id,
            store_id=store.id,
        )
        return response

    @classmethod
    async def get_publish_job(
        cls,
        db: AsyncSession,
        org_id: uuid.UUID,
        job_id: uuid.UUID,
    ) -> PublishJobResponse:
        """Queries single publish job detail."""
        stmt = (
            select(PublishJob)
            .options(selectinload(PublishJob.approved_changeset))
            .where(and_(PublishJob.id == job_id, PublishJob.org_id == org_id))
        )
        res = await db.execute(stmt)
        job = res.scalars().first()
        if not job:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Publish job '{job_id}' not found")
        return cls._serialize_job(job)

    @classmethod
    async def list_publish_jobs(
        cls,
        db: AsyncSession,
        org_id: uuid.UUID,
        limit: int = 50,
        offset: int = 0,
    ) -> List[PublishJobResponse]:
        """Queries historical publish runs."""
        stmt = (
            select(PublishJob)
            .options(selectinload(PublishJob.approved_changeset))
            .where(PublishJob.org_id == org_id)
            .order_by(PublishJob.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
        res = await db.execute(stmt)
        jobs = res.scalars().all()
        return [cls._serialize_job(j) for j in jobs]

    @staticmethod
    def _serialize_job(
        job: PublishJob,
        changeset: Optional[ApprovedChangeset] = None,
    ) -> PublishJobResponse:
        """Serializes PublishJob model to Pydantic schema."""
        published_fields: List[str] = []
        if changeset and changeset.applied_patch:
            published_fields = list(changeset.applied_patch.keys())
        elif "approved_changeset" in job.__dict__ and job.approved_changeset:
            if hasattr(job.approved_changeset, "applied_patch") and job.approved_changeset.applied_patch:
                published_fields = list(job.approved_changeset.applied_patch.keys())

        return PublishJobResponse(
            id=job.id,
            org_id=job.org_id,
            store_id=job.store_id,
            approved_changeset_id=job.approved_changeset_id,
            status=job.status,
            preflight_passed=job.preflight_passed,
            published_fields=published_fields,
            verified_live=(job.status == "SUCCEEDED"),
            error_message=job.error_message,
            created_at=job.created_at,
            completed_at=job.completed_at,
        )
