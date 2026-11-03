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

    # Determine token and authorization URL
    if payload.access_token and payload.access_token.strip():
        token_to_store = encrypt_token(payload.access_token.strip())
        is_mock = False
        auth_url = f"https://{shop_domain}/admin/apps"
    elif is_mock:
        token_to_store = encrypt_token(f"mock_token_{shop_domain}")
        auth_url = f"https://{shop_domain}/admin/apps/pilot-sandbox-connected"
    else:
        # Standard Shopify OAuth 2.0 flow
        token_to_store = (store.encrypted_credentials_ref if store and store.encrypted_credentials_ref else encrypt_token(f"pending_oauth_{shop_domain}"))
        auth_url = (
            f"https://{shop_domain}/admin/oauth/authorize?"
            f"client_id={settings.SHOPIFY_CLIENT_ID}&scope={settings.SHOPIFY_SCOPES}&"
            f"redirect_uri=http://127.0.0.1:8000/v1/stores/shopify/callback"
        )

    if not store:
        store = Store(
            org_id=org_id,
            platform="shopify",
            external_store_id=shop_domain,
            encrypted_credentials_ref=token_to_store,
        )
        db.add(store)
        await db.commit()
        await db.refresh(store)
    else:
        if payload.access_token or not store.encrypted_credentials_ref:
            store.encrypted_credentials_ref = token_to_store
            await db.commit()

    return ShopifyConnectResponse(
        store_id=store.id,
        shop_domain=shop_domain,
        authorization_url=auth_url,
        mock_mode=is_mock,
        is_connected=True,
    )


@router.get(
    "/stores/shopify/callback",
    summary="Shopify OAuth 2.0 Authorization Callback",
    description="Exchanges temporary authorization code for a permanent Shopify Admin API access token.",
)
async def shopify_oauth_callback(
    code: str = Query(..., description="Authorization code from Shopify"),
    shop: str = Query(..., description="Shopify store domain"),
    state: Optional[str] = Query(None),
    hmac: Optional[str] = Query(None),
    db: AsyncSession = Depends(get_async_db),
):
    """
    Handles Shopify OAuth redirect, performs code-for-token exchange via POST to /admin/oauth/access_token,
    and stores the encrypted token for the store.
    """
    import httpx
    from fastapi.responses import HTMLResponse

    clean_shop = shop.strip().lower()
    token_url = f"https://{clean_shop}/admin/oauth/access_token"

    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            res = await client.post(
                token_url,
                json={
                    "client_id": settings.SHOPIFY_CLIENT_ID,
                    "client_secret": settings.SHOPIFY_CLIENT_SECRET,
                    "code": code,
                },
            )
            data = res.json()
            access_token = data.get("access_token")
            if not access_token:
                err_msg = data.get("error_description") or data.get("error") or res.text
                raise RuntimeError(f"Shopify OAuth Exchange Failed: {err_msg}")
    except Exception as e:
        return HTMLResponse(
            status_code=400,
            content=f"<html><body style='font-family:sans-serif;padding:40px'><h2>Shopify Connection Failed</h2><p>{str(e)}</p></body></html>",
        )

    # Save token in database for this store
    stmt = select(Store).where(Store.external_store_id == clean_shop)
    res = await db.execute(stmt)
    store = res.scalars().first()
    if store:
        store.encrypted_credentials_ref = encrypt_token(access_token)
    else:
        from app.modules.identity.models import Organization
        org_stmt = select(Organization).order_by(Organization.created_at.asc())
        org_res = await db.execute(org_stmt)
        org = org_res.scalars().first()
        org_id = org.id if org else uuid.UUID("00000000-0000-0000-0000-000000000001")
        store = Store(
            org_id=org_id,
            platform="shopify",
            external_store_id=clean_shop,
            encrypted_credentials_ref=encrypt_token(access_token),
        )
        db.add(store)

    await db.commit()

    return HTMLResponse(
        status_code=200,
        content=f"<html><body style='font-family:sans-serif;padding:40px;background:#f0fdf4;color:#166534'><h2>Shopify Store Connected Successfully!</h2><p>Store <strong>{clean_shop}</strong> is now securely authenticated with ShelfWise.</p><p>You can close this tab and return to the ShelfWise dashboard or Swagger UI to sync products.</p></body></html>",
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
    DUMMY_SWAGGER_UUID = "3fa85f64-5717-4562-b3fc-2c963f66afa6"
    if payload.store_id and str(payload.store_id) != DUMMY_SWAGGER_UUID:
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
