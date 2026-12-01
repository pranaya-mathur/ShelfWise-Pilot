import io
import uuid
from datetime import datetime, timezone
from typing import Any, BinaryIO, Dict, List, Optional, Tuple
from fastapi import HTTPException, status
from sqlalchemy import select, func, and_, desc
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

import hashlib
import zipfile

from app.core.storage import storage_service
from app.modules.identity.models import Organization
from app.modules.catalog.models import Product, ProductVersion
from app.modules.review.models import ApprovedChangeset
from app.modules.review.invariants import ChangeSetInvariantEngine
from app.modules.audit.models import AuditRun, AuditResult, Issue
from app.modules.delivery.models import ExportJob, PublishEvent
from app.modules.delivery.schemas import ExportJobCreate, ExportJobResponse, ExportSummaryResponse
from app.modules.delivery.csv_exporter import CorrectedCSVExporter
from app.modules.delivery.pdf_generator import DiagnosticPDFGenerator


class DeliveryService:
    """
    Step 6.3: Export delivery orchestration service per Blueprint Section 05, 08 & 09.
    Coordinates memory-bounded CSV and PDF generation, storage upload, and audit event logging.
    """

    @classmethod
    async def create_export_job(
        cls,
        db: AsyncSession,
        org_id: uuid.UUID,
        request: ExportJobCreate,
        idempotency_key: Optional[str] = None,
    ) -> ExportJobResponse:
        """
        Executes export pipeline:
        1. Checks idempotency.
        2. Merges approved changesets or generates diagnostic PDF.
        3. Persists artifact to storage and records checksum.
        4. Logs append-only publish_event audit ledger.
        """
        # 1. Idempotency Check
        if idempotency_key:
            idem_stmt = select(ExportJob).where(
                and_(
                    ExportJob.org_id == org_id,
                    ExportJob.idempotency_key == idempotency_key,
                )
            )
            idem_res = await db.execute(idem_stmt)
            existing_job = idem_res.scalars().first()
            if existing_job:
                return cls._serialize_job(existing_job)

        # Fetch Organization
        org_res = await db.execute(select(Organization).where(Organization.id == org_id))
        org = org_res.scalars().first()
        org_name = org.name if org else "Acme Commerce Demo"

        job_id = uuid.uuid4()
        now = datetime.now(timezone.utc)

        export_type = request.export_type.upper().strip()
        if export_type not in ("CSV", "PDF", "BUNDLE"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Unsupported export type '{export_type}'. Must be 'CSV', 'PDF', or 'BUNDLE'.",
            )

        # ---------------------------------------------------------------------
        # A. CSV Catalog Export Generation
        # ---------------------------------------------------------------------
        if export_type == "CSV":
            # Fetch products belonging to org with versions
            prod_stmt = (
                select(Product)
                .where(Product.org_id == org_id)
                .options(selectinload(Product.versions))
            )
            prod_res = await db.execute(prod_stmt)
            products = prod_res.scalars().all()

            products_data: List[Dict[str, Any]] = []
            changesets_to_mark: List[ApprovedChangeset] = []
            export_manifest = {"applied": 0, "skipped_stale": 0, "conflicted": 0}

            for prod in products:
                if not prod.versions:
                    continue
                latest_ver = sorted(prod.versions, key=lambda v: v.version_seq, reverse=True)[0]

                cs_stmt = (
                    select(ApprovedChangeset)
                    .where(
                        and_(
                            ApprovedChangeset.product_id == prod.id,
                            ApprovedChangeset.status.in_(["PENDING_EXPORT", "EXPORTED"]),
                        )
                    )
                    .order_by(desc(ApprovedChangeset.updated_at))
                )
                cs_res = await db.execute(cs_stmt)
                changeset = cs_res.scalars().first()

                eligible = False
                patch_status = "ORIGINAL_SNAPSHOT"
                if changeset:
                    # Reject unapproved / rejected statuses (defensive)
                    if changeset.status not in ("PENDING_EXPORT", "EXPORTED"):
                        changeset = None
                    else:
                        inv = ChangeSetInvariantEngine.verify_changeset_invariants(
                            product=prod,
                            current_version=latest_ver,
                            changeset=changeset,
                        )
                        if inv.is_valid:
                            eligible = True
                            if changeset.status == "PENDING_EXPORT":
                                changesets_to_mark.append(changeset)
                            export_manifest["applied"] += 1
                        else:
                            eligible = False
                            patch_status = "SKIPPED_STALE"
                            export_manifest["skipped_stale"] += 1
                            if changeset.status != "STALE_CONFLICT":
                                changeset.status = "STALE_CONFLICT"
                                changeset.updated_at = now
                            export_manifest["conflicted"] += 1

                ar_stmt = (
                    select(AuditResult)
                    .where(AuditResult.product_version_id == latest_ver.id)
                    .order_by(desc(AuditResult.created_at))
                )
                ar_res = await db.execute(ar_stmt)
                audit_res_obj = ar_res.scalars().first()

                products_data.append({
                    "product": prod,
                    "version": latest_ver,
                    "changeset": changeset if eligible else None,
                    "changeset_eligible": eligible,
                    "patch_status": patch_status if not eligible else "ORIGINAL_SNAPSHOT",
                    "audit_result": audit_res_obj,
                })

            csv_bytes, record_count, checksum = CorrectedCSVExporter.export_catalog(
                products_data=products_data,
                include_traceability=request.include_traceability_columns,
            )

            object_key = f"exports/csv/{org_id}/{job_id}.csv"
            storage_service.upload_fileobj(
                file_obj=io.BytesIO(csv_bytes),
                object_key=object_key,
                content_type="text/csv",
            )
            file_size = len(csv_bytes)

            for cs in changesets_to_mark:
                cs.status = "EXPORTED"
                cs.updated_at = now

        # ---------------------------------------------------------------------
        # B. Diagnostic PDF Report Generation
        # ---------------------------------------------------------------------
        elif export_type == "PDF":
            if request.audit_run_id:
                ar_stmt = select(AuditRun).where(
                    and_(AuditRun.id == request.audit_run_id, AuditRun.org_id == org_id)
                )
            else:
                ar_stmt = select(AuditRun).where(AuditRun.org_id == org_id, AuditRun.status == "COMPLETED").order_by(desc(AuditRun.created_at))

            ar_res = await db.execute(ar_stmt)
            audit_run = ar_res.scalars().first()

            # SW-014: never invent diagnostic scores when no audit exists
            if not audit_run:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="No audit run available for PDF export. Run an audit first.",
                )

            summary_scores = audit_run.summary_scores or {}
            dimension_scores = summary_scores.get("dimension_scores", {})
            audit_id_str = str(audit_run.id)
            rule_set_ver = audit_run.rule_set_version or "v1.0.0"

            # Query top issues
            issue_stmt = (
                select(Issue)
                .join(AuditResult, Issue.audit_result_id == AuditResult.id)
                .join(AuditRun, AuditResult.audit_run_id == AuditRun.id)
                .where(AuditRun.org_id == org_id)
                .limit(10)
            )
            issue_res = await db.execute(issue_stmt)
            issues_list = [
                {
                    "rule_id": iss.rule_id,
                    "severity": iss.severity,
                    "field_path": iss.field_path,
                    "message": iss.message,
                }
                for iss in issue_res.scalars().all()
            ]

            # Query approved changesets count
            cs_cnt_stmt = select(func.count(ApprovedChangeset.id)).where(
                and_(
                    ApprovedChangeset.org_id == org_id,
                    ApprovedChangeset.status.in_(["PENDING_EXPORT", "EXPORTED"]),
                )
            )
            cs_cnt_res = await db.execute(cs_cnt_stmt)
            approved_count = int(cs_cnt_res.scalar() or 0)

            pdf_bytes, checksum = DiagnosticPDFGenerator.generate_report(
                org_name=org_name,
                audit_run_id=audit_id_str,
                rule_set_version=rule_set_ver,
                summary_scores=summary_scores,
                dimension_scores=dimension_scores,
                top_issues=issues_list,
                approved_changesets_count=approved_count,
            )

            object_key = f"exports/pdf/{org_id}/{job_id}.pdf"
            storage_service.upload_fileobj(
                file_obj=io.BytesIO(pdf_bytes),
                object_key=object_key,
                content_type="application/pdf",
            )
            record_count = summary_scores.get("items_evaluated", 0)
            file_size = len(pdf_bytes)

        else:
            # SW-014: Real BUNDLE = ZIP(corrected CSV + diagnostic PDF)
            # Reuse CSV path data preparation via nested calls would duplicate work;
            # build both artifacts inline from current org state.
            bundle_req_csv = ExportJobCreate(
                export_type="CSV",
                include_traceability_columns=request.include_traceability_columns,
                audit_run_id=request.audit_run_id,
            )
            # Generate CSV bytes through the same eligibility rules by recursive helper
            csv_job = await cls.create_export_job(
                db=db,
                org_id=org_id,
                request=bundle_req_csv,
                idempotency_key=f"{idempotency_key}:csv" if idempotency_key else None,
            )
            pdf_job = await cls.create_export_job(
                db=db,
                org_id=org_id,
                request=ExportJobCreate(
                    export_type="PDF",
                    include_traceability_columns=False,
                    audit_run_id=request.audit_run_id,
                ),
                idempotency_key=f"{idempotency_key}:pdf" if idempotency_key else None,
            )
            csv_stream = storage_service.get_object_stream(csv_job.object_key)
            pdf_stream = storage_service.get_object_stream(pdf_job.object_key)
            csv_bytes = csv_stream.read() if hasattr(csv_stream, "read") else bytes(csv_stream)
            pdf_bytes = pdf_stream.read() if hasattr(pdf_stream, "read") else bytes(pdf_stream)

            buf = io.BytesIO()
            with zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
                zf.writestr("catalog_corrected.csv", csv_bytes)
                zf.writestr("quality_diagnostic.pdf", pdf_bytes)
                zf.writestr(
                    "manifest.json",
                    (
                        '{"export_type":"BUNDLE","csv_checksum":"%s","pdf_checksum":"%s"}'
                        % (csv_job.checksum or "", pdf_job.checksum or "")
                    ),
                )
            bundle_bytes = buf.getvalue()
            checksum = hashlib.sha256(bundle_bytes).hexdigest()
            object_key = f"exports/bundle/{org_id}/{job_id}.zip"
            storage_service.upload_fileobj(
                file_obj=io.BytesIO(bundle_bytes),
                object_key=object_key,
                content_type="application/zip",
            )
            record_count = (csv_job.record_count or 0) + (pdf_job.record_count or 0)
            file_size = len(bundle_bytes)

        # 2. Record ExportJob in DB
        export_job = ExportJob(
            id=job_id,
            org_id=org_id,
            export_type=export_type,
            status="COMPLETED",
            object_key=object_key,
            checksum=checksum,
            record_count=record_count,
            file_size_bytes=file_size,
            idempotency_key=idempotency_key,
            completed_at=now,
        )
        db.add(export_job)

        # 3. Record Append-Only PublishEvent Audit Log
        publish_event = PublishEvent(
            org_id=org_id,
            actor="system",
            resource_type="EXPORT",
            resource_id=job_id,
            original_hash=checksum,
            submitted_payload={"export_type": export_type, "record_count": record_count},
            response={"status": "COMPLETED", "object_key": object_key, "file_size": file_size},
        )
        db.add(publish_event)

        await db.commit()

        return cls._serialize_job(export_job)

    @classmethod
    async def list_export_jobs(
        cls,
        db: AsyncSession,
        org_id: uuid.UUID,
        export_type: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> List[ExportJobResponse]:
        """Queries historical export jobs for the active tenant."""
        stmt = (
            select(ExportJob)
            .where(ExportJob.org_id == org_id)
            .order_by(desc(ExportJob.created_at))
            .limit(limit)
            .offset(offset)
        )
        if export_type:
            stmt = stmt.where(ExportJob.export_type == export_type.upper().strip())

        res = await db.execute(stmt)
        jobs = res.scalars().all()
        return [cls._serialize_job(j) for j in jobs]

    @classmethod
    async def get_export_job(
        cls,
        db: AsyncSession,
        org_id: uuid.UUID,
        export_id: uuid.UUID,
    ) -> ExportJobResponse:
        """Retrieves single export job detail."""
        stmt = select(ExportJob).where(
            and_(ExportJob.id == export_id, ExportJob.org_id == org_id)
        )
        res = await db.execute(stmt)
        job = res.scalars().first()
        if not job:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Export job '{export_id}' not found.",
            )
        return cls._serialize_job(job)

    @classmethod
    async def get_export_stream(
        cls,
        db: AsyncSession,
        org_id: uuid.UUID,
        export_id: uuid.UUID,
    ) -> Tuple[BinaryIO, str, str, str]:
        """
        Retrieves streaming file handle for direct browser download.
        Returns: (stream_obj, filename, content_type, checksum)
        """
        job_resp = await cls.get_export_job(db, org_id, export_id)
        if not job_resp.object_key:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Export artifact not found in storage")

        date_suffix = job_resp.created_at.strftime("%Y%m%d_%H%M%S")
        if job_resp.export_type == "CSV":
            filename = f"ShelfWise_Corrected_Catalog_{date_suffix}.csv"
            content_type = "text/csv"
        elif job_resp.export_type == "BUNDLE":
            filename = f"ShelfWise_Evidence_Bundle_{date_suffix}.zip"
            content_type = "application/zip"
        else:
            filename = f"ShelfWise_Diagnostic_Report_{date_suffix}.pdf"
            content_type = "application/pdf"

        stream = storage_service.get_object_stream(job_resp.object_key)
        return stream, filename, content_type, job_resp.checksum or ""

    @classmethod
    async def get_export_summary(
        cls,
        db: AsyncSession,
        org_id: uuid.UUID,
    ) -> ExportSummaryResponse:
        """Aggregates total CSV and PDF exports for tenant."""
        stmt = (
            select(ExportJob.export_type, func.count(ExportJob.id))
            .where(ExportJob.org_id == org_id)
            .group_by(ExportJob.export_type)
        )
        res = await db.execute(stmt)
        counts = dict(res.all())

        latest_stmt = (
            select(func.max(ExportJob.created_at))
            .where(ExportJob.org_id == org_id)
        )
        latest_res = await db.execute(latest_stmt)
        latest_at = latest_res.scalar()

        total = sum(counts.values())

        return ExportSummaryResponse(
            total_exports=total,
            csv_exports=counts.get("CSV", 0),
            pdf_exports=counts.get("PDF", 0),
            latest_export_at=latest_at,
        )

    @staticmethod
    def _serialize_job(job: ExportJob) -> ExportJobResponse:
        """Helper to construct download URL and serialized schema."""
        download_url = f"/v1/exports/{job.id}/download" if job.status == "COMPLETED" else None
        return ExportJobResponse(
            id=job.id,
            org_id=job.org_id,
            export_type=job.export_type,
            status=job.status,
            object_key=job.object_key,
            checksum=job.checksum,
            record_count=job.record_count,
            file_size_bytes=job.file_size_bytes,
            download_url=download_url,
            created_at=job.created_at,
            completed_at=job.completed_at,
        )

