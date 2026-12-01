import asyncio
import json
import logging
import signal
import sys
import time
import uuid
from typing import Any, Dict
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import sync_engine
from app.core.queue import queue_service
from app.core.storage import storage_service
from app.modules.catalog.models import CatalogImport
from app.modules.catalog.lease import (
    TERMINAL_IMPORT_STATUSES,
    LeaseLostError,
    claim_import_lease,
    commit_fenced,
)
from app.modules.catalog.service import FILE_IMPORT_LEASE_SECONDS, process_ingestion_stream
from app.core.database import async_engine
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

# Ensure relationship mappers resolve in the worker process (no FastAPI import graph).
import app.modules.generation.models  # noqa: F401
import app.modules.review.models  # noqa: F401
import app.modules.delivery.models  # noqa: F401
import app.modules.jobs.models  # noqa: F401
import app.modules.acquisition.models  # noqa: F401
import app.modules.commercial.models  # noqa: F401
import app.modules.mcp.models  # noqa: F401

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] (Worker) %(message)s",
)
logger = logging.getLogger("worker")

RUNNING = True

# File imports are claimable while still in progress; a live (unexpired) lease blocks claims.
_FILE_IMPORT_CLAIMABLE = ("CREATED", "UPLOADED", "VALIDATING", "NORMALIZING")


def handle_shutdown(signum, frame):
    global RUNNING
    logger.info(f"Received termination signal ({signum}). Initiating graceful shutdown...")
    RUNNING = False


signal.signal(signal.SIGINT, handle_shutdown)
signal.signal(signal.SIGTERM, handle_shutdown)


async def process_sqs_job(message: Dict[str, Any], session_factory) -> bool:
    """
    Process a single SQS import job envelope with state transitions and error recovery.
    """
    body = message.get("Body", "{}")
    receipt_handle = message.get("ReceiptHandle", "")

    try:
        envelope = json.loads(body)
    except json.JSONDecodeError:
        logger.error(f"Malformed JSON in SQS message: {body}")
        queue_service.send_to_dlq({"raw_body": body}, "MALFORMED_JSON")
        queue_service.delete_message(receipt_handle)
        return False

    # SW-030: durable job dispatcher
    durable_job_id = envelope.get("durable_job_id")
    if durable_job_id:
        return await process_durable_job(envelope, receipt_handle, session_factory)

    import_id_str = envelope.get("import_id")
    object_key = envelope.get("object_key")
    retry_count = envelope.get("retry_count", 0)

    if not import_id_str or not object_key:
        logger.error(f"Missing required envelope keys in message: {envelope}")
        queue_service.send_to_dlq(envelope, "INVALID_ENVELOPE")
        queue_service.delete_message(receipt_handle)
        return False

    import_uuid = uuid.UUID(str(import_id_str))
    # AUD-002: unique ownership id per delivery attempt (never reused across workers/retries)
    owner = f"worker-{uuid.uuid4().hex[:12]}"

    async with session_factory() as db:
        stmt = select(CatalogImport).where(CatalogImport.id == import_uuid)
        res = await db.execute(stmt)
        catalog_import = res.scalar_one_or_none()

        if not catalog_import:
            logger.warning(f"CatalogImport '{import_uuid}' not found in database.")
            queue_service.delete_message(receipt_handle)
            return False

        # Already finished (duplicate delivery): ack and stop.
        if catalog_import.status in TERMINAL_IMPORT_STATUSES:
            logger.info(f"Import '{import_uuid}' already {catalog_import.status}; dropping duplicate message.")
            queue_service.delete_message(receipt_handle)
            return True

        # Atomic claim: only a job without an unexpired lease may be processed.
        lease = await claim_import_lease(
            db,
            import_id=import_uuid,
            org_id=catalog_import.org_id,
            owner=owner,
            claimable_statuses=_FILE_IMPORT_CLAIMABLE,
            duration_seconds=FILE_IMPORT_LEASE_SECONDS,
        )
        if lease is None:
            # Another worker holds a live lease. Leave the message for redelivery
            # (visibility timeout) rather than double-processing.
            logger.info(f"Import '{import_uuid}' is leased by another worker; skipping.")
            return False

        await db.refresh(catalog_import)

        try:
            # 1. Fetch streaming file object from S3 / storage
            file_stream = storage_service.get_object_stream(object_key)

            # 2. Execute streaming parsing and snapshot engine (fenced by the lease)
            await process_ingestion_stream(
                db=db,
                catalog_import=catalog_import,
                file_stream=file_stream,
                lease=lease,
            )

            # 3. Delete message from queue upon successful processing
            queue_service.delete_message(receipt_handle)
            logger.info(f"Successfully processed and finalized import '{import_uuid}'.")
            return True

        except LeaseLostError:
            # Superseded or lease expired: results were rolled back, never committed.
            logger.warning(f"Lease lost for import '{import_uuid}'; aborting without committing results.")
            return False

        except Exception as e:
            logger.error(f"Error processing import '{import_uuid}': {e}", exc_info=True)
            await db.rollback()
            retry_count = int(envelope.get("retry_count", 0) or 0) + 1
            envelope["retry_count"] = retry_count
            # Persist attempt on the import row so retries survive process restarts (SW-012)
            await db.refresh(catalog_import)
            err_ledger = list(catalog_import.error_summary or [])
            err_ledger.append(
                {
                    "error_code": "TRANSIENT_WORKER_ERROR",
                    "error_message": str(e),
                    "retry_count": retry_count,
                }
            )
            catalog_import.error_summary = err_ledger[-50:]
            fatal = retry_count >= 3
            if fatal:
                catalog_import.status = "FAILED"
                catalog_import.error_summary = err_ledger[-50:] + [
                    {"error_code": "FATAL_WORKER_ERROR", "error_message": str(e)}
                ]
            try:
                # Fenced + releases the lease so a retry can claim immediately.
                await commit_fenced(db, lease, release=True)
            except LeaseLostError:
                logger.warning(f"Lease lost for import '{import_uuid}' while recording failure; not touching state.")
                return False

            if fatal:
                logger.error(f"Job '{import_uuid}' exceeded max retries (3). Moving to DLQ.")
                queue_service.send_to_dlq(envelope, str(e))
                queue_service.delete_message(receipt_handle)
            else:
                # Re-enqueue with durable retry_count, then delete the original receipt
                logger.info(f"Re-enqueueing job '{import_uuid}' (attempt {retry_count}/3)...")
                queue_service.enqueue_import_job(envelope)
                queue_service.delete_message(receipt_handle)
            return False


async def process_durable_job(envelope: Dict[str, Any], receipt_handle: str, session_factory) -> bool:
    """SW-030: claim and execute a DurableJob by job_type."""
    from app.modules.jobs import service as job_service
    from app.modules.jobs.handlers import get_handler
    from app.modules.jobs.service import LeaseLostError as JobLeaseLost

    job_id = uuid.UUID(str(envelope["durable_job_id"]))
    org_id = uuid.UUID(str(envelope["org_id"]))
    owner = f"worker-{uuid.uuid4().hex[:12]}"

    async with session_factory() as db:
        job, token, _gen = await job_service.claim_job(
            db, job_id=job_id, org_id=org_id, owner=owner
        )
        if not job or not token:
            logger.info(f"Durable job '{job_id}' not claimable; skipping.")
            return False

        try:
            if job.cancel_requested:
                await job_service.complete_job(
                    db, job=job, owner=owner, token=token, status_value="CANCELLED"
                )
                queue_service.delete_message(receipt_handle)
                return True

            job_type = job.job_type
            # Capture scalars before the handler — nested commits expire the ORM
            # instance and lazy refresh under asyncpg raises MissingGreenlet.
            progress_total = max(int(job.progress_total or 0), 1)
            handler = get_handler(job_type)
            if handler is None:
                # Unregistered job types must NOT be marked COMPLETED without work.
                await job_service.complete_job(
                    db,
                    job=job,
                    owner=owner,
                    token=token,
                    status_value="FAILED",
                    error_code="UNSUPPORTED_HANDLER",
                    error_message=(
                        f"Job type '{job_type}' has no registered executable handler"
                    ),
                    result_summary={"handler": "none", "job_type": job_type},
                )
                queue_service.delete_message(receipt_handle)
                return True

            outcome = await handler(db, job)
            # Nested handler commits expire the claim instance; re-load by PK.
            job = await job_service.get_job(db, org_id=org_id, job_id=job_id) or job
            progress_total = max(int(getattr(job, "progress_total", 0) or 0), progress_total, 1)
            await job_service.update_progress(
                db,
                job=job,
                owner=owner,
                token=token,
                current=progress_total,
                total=progress_total,
            )
            await job_service.complete_job(
                db,
                job=job,
                owner=owner,
                token=token,
                status_value=outcome.status,
                result_summary=outcome.summary,
                error_code=outcome.error_code,
                error_message=outcome.error_message,
            )

            queue_service.delete_message(receipt_handle)
            return True
        except JobLeaseLost as exc:
            logger.warning(f"Durable job '{job_id}' lease lost: {exc}")
            return False
        except Exception as e:
            logger.exception(f"Durable job '{job_id}' failed: {e}")
            try:
                fresh = await job_service.get_job(db, org_id=org_id, job_id=job_id)
                if fresh is not None:
                    job = fresh
                await job_service.complete_job(
                    db,
                    job=job,
                    owner=owner,
                    token=token,
                    status_value="FAILED",
                    error_code="WORKER_ERROR",
                    error_message=str(e)[:2000],
                )
            except JobLeaseLost:
                pass
            queue_service.send_to_dlq(envelope, str(e))
            queue_service.delete_message(receipt_handle)
            return False


async def worker_loop():
    """
    Long-polling worker consumer loop.
    """
    logger.info("ShelfWise Asynchronous SQS Worker started.")
    logger.info(f"Polling Queue: {settings.SQS_IMPORT_QUEUE_URL} (Wait: {settings.SQS_WAIT_TIME_SECONDS}s)")

    session_factory = async_sessionmaker(
        bind=async_engine,
        class_=AsyncSession,
        expire_on_commit=False,
    )

    last_schedule_tick = 0.0
    while RUNNING:
        try:
            # SW-020: due scheduled syncs are claimed atomically per slot, so multiple workers are safe.
            if time.monotonic() - last_schedule_tick >= 60:
                last_schedule_tick = time.monotonic()
                try:
                    from app.modules.acquisition.sync import run_due_schedules

                    async with session_factory() as sched_db:
                        queued = await run_due_schedules(sched_db)
                        if queued:
                            logger.info(f"Scheduler queued {len(queued)} sync run(s).")
                except Exception as sched_err:  # scheduler failure must never stop job processing
                    logger.error(f"Scheduler tick failed: {sched_err}")

            messages = queue_service.poll_import_messages(
                max_messages=settings.SQS_MAX_MESSAGES,
                wait_time_seconds=settings.SQS_WAIT_TIME_SECONDS,
            )

            if not messages:
                await asyncio.sleep(1)
                continue

            for msg in messages:
                if not RUNNING:
                    break
                await process_sqs_job(msg, session_factory)

        except Exception as e:
            logger.error(f"Unhandled worker loop exception: {e}")
            await asyncio.sleep(5)  # Backoff on error

    logger.info("Worker shutdown complete.")


def main():
    asyncio.run(worker_loop())


if __name__ == "__main__":
    main()
