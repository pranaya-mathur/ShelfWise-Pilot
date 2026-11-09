import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from fastapi import HTTPException, status
from sqlalchemy import select, and_
from sqlalchemy.orm import selectinload
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.catalog.models import Store, Product, ProductVersion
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

    @classmethod
    async def execute_controlled_publish(
        cls,
        db: AsyncSession,
        org_id: uuid.UUID,
        changeset_id: uuid.UUID,
        store_id: Optional[uuid.UUID] = None,
        idempotency_key: Optional[str] = None,
    ) -> PublishJobResponse:
        """
        Executes safe publishing lifecycle:
        QUEUED -> VERSION_CHECK -> APPLYING -> VERIFYING -> SUCCEEDED / FAILED
        """
        # 1. Idempotency Check
        if idempotency_key:
            idem_stmt = select(PublishJob).where(
                and_(
                    PublishJob.org_id == org_id,
                    PublishJob.idempotency_key == idempotency_key,
                )
            )
            idem_res = await db.execute(idem_stmt)
            existing = idem_res.scalars().first()
            if existing:
                return cls._serialize_job(existing)

        # 2. Fetch ApprovedChangeset and Master Product
        cs_stmt = (
            select(ApprovedChangeset, Product)
            .join(Product, ApprovedChangeset.product_id == Product.id)
            .where(
                and_(
                    ApprovedChangeset.id == changeset_id,
                    ApprovedChangeset.org_id == org_id,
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

        # Guard: Check changeset status
        if changeset.status not in ("PENDING_EXPORT", "EXPORTED"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Cannot publish changeset in '{changeset.status}' status. Must be PENDING_EXPORT.",
            )

        # 3. Resolve Target Shopify Store
        if store_id:
            store_stmt = select(Store).where(and_(Store.id == store_id, Store.org_id == org_id))
        else:
            store_stmt = (
                select(Store)
                .where(and_(Store.org_id == org_id, Store.platform == "shopify"))
                .order_by(Store.created_at.desc())
            )

        s_res = await db.execute(store_stmt)
        store = s_res.scalars().first()
        if not store:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="No connected Shopify store found for this tenant workspace.",
            )

        external_id = product.external_product_id
        if not external_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Product '{product.sku}' has no external Shopify ID. Run catalog sync first.",
            )

        now = datetime.now(timezone.utc)
        job = PublishJob(
            org_id=org_id,
            store_id=store.id,
            approved_changeset_id=changeset.id,
            status="QUEUED",
            preflight_passed=False,
            idempotency_key=idempotency_key,
        )
        db.add(job)
        await db.flush()

        try:
            raw_token = decrypt_token(store.encrypted_credentials_ref or "")
            client = ShopifyClient(
                shop_domain=store.external_store_id,
                access_token=raw_token,
            )
        except RuntimeError as exc:
            job.status = "FAILED"
            job.error_message = str(exc)
            await db.commit()
            return cls._serialize_job(job, changeset=changeset)

        # =====================================================================
        # 4. State: VERSION_CHECK (Preflight Concurrency Gate)
        # =====================================================================
        job.status = "VERSION_CHECK"
        try:
            live_product = await client.fetch_single_product(external_id)
        except RuntimeError as exc:
            job.status = "FAILED"
            job.error_message = f"Shopify preflight failed: {exc}"
            await db.commit()
            return cls._serialize_job(job, changeset=changeset)

        if not live_product:
            job.status = "FAILED"
            job.error_message = f"Live product '{external_id}' not found on Shopify."
            await db.commit()
            return cls._serialize_job(job, changeset=changeset)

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
        # =====================================================================
        job.status = "APPLYING"
        try:
            updated_prod, user_errors = await client.update_product(
                external_id=external_id,
                patch=changeset.applied_patch,
            )
        except RuntimeError as exc:
            job.status = "FAILED"
            job.error_message = f"Shopify writeback failed: {exc}"
            await db.commit()
            return cls._serialize_job(job, changeset=changeset)

        if user_errors:
            job.status = "FAILED"
            job.item_errors = user_errors
            job.error_message = f"Shopify API rejected update: {user_errors[0].get('message', 'Validation error')}"
            await db.commit()
            return cls._serialize_job(job, changeset=changeset)

        # =====================================================================
        # 6. State: VERIFYING (Post-Write Live Verification)
        # =====================================================================
        job.status = "VERIFYING"
        verified_live = True

        if "title" in changeset.applied_patch:
            if updated_prod.get("title") != changeset.applied_patch["title"]:
                verified_live = False

        if not verified_live:
            job.status = "FAILED"
            job.error_message = "Post-write verification failed: Live Shopify state did not reflect approved patch."
            await db.commit()
            return cls._serialize_job(job, changeset=changeset)

        # SUCCESS!
        job.status = "SUCCEEDED"
        job.completed_at = datetime.now(timezone.utc)
        changeset.status = "PUBLISHED"
        changeset.updated_at = now

        # =====================================================================
        # 7. Step 7.4: Immutable Audit Logging (publish_events)
        # =====================================================================
        publish_event = PublishEvent(
            org_id=org_id,
            actor="reviewer-system",
            resource_type="SHOPIFY_PUBLISH",
            resource_id=changeset.id,
            original_hash=changeset.source_version_hash,
            submitted_payload=changeset.applied_patch,
            response={
                "status": "SUCCEEDED",
                "job_id": str(job.id),
                "external_product_id": external_id,
                "verified_live": True,
            },
        )
        db.add(publish_event)

        await db.commit()
        return cls._serialize_job(job, changeset=changeset)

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
