import uuid
from typing import List, Optional
from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_async_db
from app.modules.identity.dependencies import get_current_org_id
from app.modules.identity.permissions import Permission, require_permission
from app.modules.delivery.schemas import ExportJobCreate, ExportJobResponse, ExportSummaryResponse
from app.modules.delivery.service import DeliveryService

router = APIRouter(prefix="", tags=["Phase 6: Delivery & Diagnostic Export Engine"])


@router.post(
    "/exports",
    response_model=ExportJobResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Trigger Catalog or Diagnostic Export",
    description="Initiates generation of a corrected CSV catalog feed or an executive-ready diagnostic PDF evidence bundle.",
)
async def create_export_job(
    request: ExportJobCreate,
    idempotency_key: Optional[str] = Header(None, alias="Idempotency-Key"),
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    _auth=Depends(require_permission(Permission.EXPORT_CREATE)),
) -> ExportJobResponse:
    """
    Generates and stores catalog export artifact (CSV or PDF).
    """
    return await DeliveryService.create_export_job(
        db=db,
        org_id=org_id,
        request=request,
        idempotency_key=idempotency_key,
    )


@router.get(
    "/exports",
    response_model=List[ExportJobResponse],
    summary="List Historical Exports",
    description="Queries historical export artifacts with timestamps, record counts, and download links.",
)
async def list_export_jobs(
    export_type: Optional[str] = Query(None, description="Filter by export type: 'CSV' or 'PDF'"),
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    _auth=Depends(require_permission(Permission.CATALOG_READ)),
) -> List[ExportJobResponse]:
    """
    Returns list of tenant export jobs.
    """
    return await DeliveryService.list_export_jobs(
        db=db,
        org_id=org_id,
        export_type=export_type,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/exports/summary",
    response_model=ExportSummaryResponse,
    summary="Get Tenant Export Statistics",
)
async def get_export_summary(
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    _auth=Depends(require_permission(Permission.CATALOG_READ)),
) -> ExportSummaryResponse:
    """
    Aggregates export counts for the active tenant.
    """
    return await DeliveryService.get_export_summary(
        db=db,
        org_id=org_id,
    )


@router.get(
    "/exports/{export_id}",
    response_model=ExportJobResponse,
    summary="Get Export Job Status",
)
async def get_export_job(
    export_id: uuid.UUID,
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    _auth=Depends(require_permission(Permission.CATALOG_READ)),
) -> ExportJobResponse:
    """
    Retrieves metadata and status for a single export job.
    """
    return await DeliveryService.get_export_job(
        db=db,
        org_id=org_id,
        export_id=export_id,
    )


@router.get(
    "/exports/{export_id}/download",
    summary="Stream Download Export Artifact",
    description="Streams the generated CSV or PDF artifact directly to the client browser with verifiable SHA-256 header.",
)
async def download_export_file(
    export_id: uuid.UUID,
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    _auth=Depends(require_permission(Permission.CATALOG_READ)),
) -> StreamingResponse:
    """
    Direct streaming download endpoint for CSV and PDF artifacts.
    """
    stream, filename, content_type, checksum = await DeliveryService.get_export_stream(
        db=db,
        org_id=org_id,
        export_id=export_id,
    )

    headers = {
        "Content-Disposition": f'attachment; filename="{filename}"',
        "X-Checksum-SHA256": checksum,
    }

    return StreamingResponse(
        stream,
        media_type=content_type,
        headers=headers,
    )

