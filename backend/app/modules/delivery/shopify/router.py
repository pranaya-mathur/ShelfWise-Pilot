import uuid
from typing import List, Optional
from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, and_, func

from app.core.config import settings
from app.core.database import get_async_db
from app.modules.identity.dependencies import get_current_org_id
from app.modules.catalog.models import Store, Product
from app.modules.delivery.shopify.crypto import encrypt_token
from app.modules.delivery.shopify.schemas import (
    ShopifyConnectRequest,
    ShopifyConnectResponse,
    ShopifySyncRequest,
    ShopifySyncResponse,
    PublishJobCreateRequest,
    PublishJobResponse,
    ShopifyStoreStatusResponse,
)
from app.modules.delivery.shopify.sync import ShopifySyncEngine
from app.modules.delivery.shopify.writeback import ShopifyWritebackEngine

router = APIRouter(prefix="", tags=["Phase 7: Connected Pilot — Shopify Integration"])


@router.post(
    "/stores/shopify/connect",
    response_model=ShopifyConnectResponse,
    summary="Connect Shopify Store",
    description="Initiates Shopify OAuth 2.0 or configures pilot sandbox store connection.",
)
async def connect_shopify_store(
    payload: ShopifyConnectRequest,
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
) -> ShopifyConnectResponse:
    """
    Connects or provisions a Shopify store for the active tenant workspace.
    """
    shop_domain = payload.shop_domain.strip().lower()

    # Query or create Store record
    store_stmt = select(Store).where(
        and_(Store.org_id == org_id, Store.external_store_id == shop_domain)
    )
    s_res = await db.execute(store_stmt)
    store = s_res.scalars().first()

    is_mock = not bool(settings.SHOPIFY_CLIENT_ID and settings.SHOPIFY_CLIENT_SECRET)
    mock_token = encrypt_token(f"mock_token_{shop_domain}")

    if not store:
        store = Store(
            org_id=org_id,
            platform="shopify",
            external_store_id=shop_domain,
            encrypted_credentials_ref=mock_token,
        )
        db.add(store)
        await db.commit()
        await db.refresh(store)
    else:
        if not store.encrypted_credentials_ref:
            store.encrypted_credentials_ref = mock_token
            await db.commit()

    if is_mock:
        auth_url = f"https://{shop_domain}/admin/apps/pilot-sandbox-connected"
    else:
        auth_url = (
            f"https://{shop_domain}/admin/oauth/authorize?"
            f"client_id={settings.SHOPIFY_CLIENT_ID}&scope={settings.SHOPIFY_SCOPES}&"
            f"redirect_uri=http://127.0.0.1:8000/v1/stores/shopify/callback"
        )

    return ShopifyConnectResponse(
        store_id=store.id,
        shop_domain=shop_domain,
        authorization_url=auth_url,
        mock_mode=is_mock,
        is_connected=True,
    )


@router.get(
    "/stores/shopify/status",
    response_model=ShopifyStoreStatusResponse,
    summary="Get Shopify Store Connection Status",
)
async def get_shopify_store_status(
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
) -> ShopifyStoreStatusResponse:
    """
    Returns active Shopify store connection status, domain, and sync cursor.
    """
    stmt = (
        select(Store)
        .where(and_(Store.org_id == org_id, Store.platform == "shopify"))
        .order_by(Store.created_at.desc())
    )
    res = await db.execute(stmt)
    store = res.scalars().first()
    if not store:
        # Seed default demo store if none exists
        store = Store(
            org_id=org_id,
            platform="shopify",
            external_store_id="demo-acme-pilot.myshopify.com",
            encrypted_credentials_ref=encrypt_token("mock_token_demo-acme-pilot.myshopify.com"),
        )
        db.add(store)
        await db.commit()
        await db.refresh(store)

    count_stmt = select(func.count(Product.id)).where(Product.store_id == store.id)
    count_res = await db.execute(count_stmt)
    total_products = count_res.scalar_one_or_none() or 0

    return ShopifyStoreStatusResponse(
        store_id=store.id,
        platform=store.platform,
        external_store_id=store.external_store_id,
        is_connected=bool(store.encrypted_credentials_ref),
        sync_cursor=store.sync_cursor,
        total_products=total_products,
    )


@router.post(
    "/stores/shopify/sync",
    response_model=ShopifySyncResponse,
    summary="Trigger Shopify Catalog Read-Sync",
    description="Reads catalog from Shopify via GraphQL, normalizes attributes, and creates immutable version snapshots.",
)
async def sync_shopify_catalog(
    payload: ShopifySyncRequest,
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
) -> ShopifySyncResponse:
    """
    Executes catalog read-sync against Shopify.
    """
    if payload.store_id:
        stmt = select(Store).where(and_(Store.id == payload.store_id, Store.org_id == org_id))
    else:
        stmt = (
            select(Store)
            .where(and_(Store.org_id == org_id, Store.platform == "shopify"))
            .order_by(Store.created_at.desc())
        )

    res = await db.execute(stmt)
    store = res.scalars().first()
    if not store:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Shopify store not configured for active tenant. Connect store first.",
        )

    return await ShopifySyncEngine.sync_store_catalog(
        db=db,
        store=store,
        max_products=payload.max_products,
    )


@router.post(
    "/publish-jobs",
    response_model=PublishJobResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Submit Approved Changeset for Controlled Publish",
    description="Executes preflight live concurrency check and field-isolated GraphQL productUpdate.",
)
@router.post(
    "/stores/shopify/publish",
    response_model=PublishJobResponse,
    status_code=status.HTTP_201_CREATED,
    include_in_schema=False,
)
async def create_publish_job(
    payload: PublishJobCreateRequest,
    idempotency_key: Optional[str] = Header(None, alias="Idempotency-Key"),
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
) -> PublishJobResponse:
    """
    Controlled writeback to Shopify with preflight version drift gate.
    """
    return await ShopifyWritebackEngine.execute_controlled_publish(
        db=db,
        org_id=org_id,
        changeset_id=payload.changeset_id,
        store_id=payload.store_id,
        idempotency_key=idempotency_key,
    )


@router.get(
    "/publish-jobs",
    response_model=List[PublishJobResponse],
    summary="List Historical Publish Jobs",
)
@router.get(
    "/stores/shopify/publish-jobs",
    response_model=List[PublishJobResponse],
    include_in_schema=False,
)
async def list_publish_jobs(
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
) -> List[PublishJobResponse]:
    """
    Lists historical publish runs with preflight check and verification evidence.
    """
    return await ShopifyWritebackEngine.list_publish_jobs(
        db=db,
        org_id=org_id,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/publish-jobs/{job_id}",
    response_model=PublishJobResponse,
    summary="Get Publish Job Status",
)
async def get_publish_job(
    job_id: uuid.UUID,
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
) -> PublishJobResponse:
    """
    Queries details and status of a single publish job.
    """
    return await ShopifyWritebackEngine.get_publish_job(
        db=db,
        org_id=org_id,
        job_id=job_id,
    )
