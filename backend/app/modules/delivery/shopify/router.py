import uuid
from typing import List, Optional
from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, status
from fastapi.responses import HTMLResponse
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, and_, func
import httpx

from app.core.config import settings
from app.core.database import get_async_db
from app.modules.identity.dependencies import get_current_org_id
from app.modules.identity.permissions import Permission, require_permission
from app.modules.identity.tenancy import is_unset_store_id, require_store_for_org
from app.modules.catalog.models import Store, Product
from app.modules.delivery.shopify.crypto import encrypt_token, decrypt_token
from app.modules.delivery.shopify.oauth import (
    build_authorize_url,
    build_oauth_state,
    is_placeholder_token,
    validate_shop_domain,
    verify_oauth_state,
    verify_shopify_callback_hmac,
)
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


def _html_error(message: str, code: int = 400) -> HTMLResponse:
    return HTMLResponse(
        status_code=code,
        content=(
            "<html><body style='font-family:sans-serif;padding:40px'>"
            f"<h2>Shopify Connection Failed</h2><p>{message}</p>"
            "</body></html>"
        ),
    )


@router.post(
    "/stores/shopify/connect",
    response_model=ShopifyConnectResponse,
    summary="Connect Shopify Store",
    description="Initiates Shopify OAuth 2.0 or configures pilot sandbox / direct Admin API token.",
)
async def connect_shopify_store(
    payload: ShopifyConnectRequest,
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    _auth=Depends(require_permission(Permission.STORE_CONNECT)),
) -> ShopifyConnectResponse:
    try:
        shop_domain = validate_shop_domain(payload.shop_domain)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    store_stmt = select(Store).where(
        and_(Store.org_id == org_id, Store.external_store_id == shop_domain)
    )
    s_res = await db.execute(store_stmt)
    store = s_res.scalars().first()

    oauth_configured = bool(settings.SHOPIFY_CLIENT_ID and settings.SHOPIFY_CLIENT_SECRET)
    is_connected = False
    is_mock = False
    auth_url = f"https://{shop_domain}/admin"

    if payload.access_token and payload.access_token.strip():
        token_to_store = encrypt_token(payload.access_token.strip())
        is_mock = False
        is_connected = True
        auth_url = f"https://{shop_domain}/admin/apps"
    elif oauth_configured:
        state = build_oauth_state(org_id=org_id, shop_domain=shop_domain)
        # Keep existing real token if already connected; otherwise mark pending
        if store and store.encrypted_credentials_ref:
            raw = decrypt_token(store.encrypted_credentials_ref)
            if not is_placeholder_token(raw):
                token_to_store = store.encrypted_credentials_ref
                is_connected = True
            else:
                token_to_store = encrypt_token(f"pending_oauth_{shop_domain}")
                is_connected = False
        else:
            token_to_store = encrypt_token(f"pending_oauth_{shop_domain}")
            is_connected = False
        is_mock = False
        auth_url = build_authorize_url(shop_domain=shop_domain, state=state)
    elif settings.allow_shopify_mock:
        token_to_store = encrypt_token(f"mock_token_{shop_domain}")
        is_mock = True
        is_connected = True
        auth_url = f"https://{shop_domain}/admin/apps/pilot-sandbox-connected"
    else:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                "Shopify mock mode is disabled. Provide an Admin API access_token, "
                "or configure SHOPIFY_CLIENT_ID / SHOPIFY_CLIENT_SECRET for OAuth."
            ),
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
        # Always refresh credentials for direct token / mock; for OAuth only if pending
        if payload.access_token or settings.allow_shopify_mock or not is_connected:
            store.encrypted_credentials_ref = token_to_store
            await db.commit()

    return ShopifyConnectResponse(
        store_id=store.id,
        shop_domain=shop_domain,
        authorization_url=auth_url,
        mock_mode=is_mock,
        is_connected=is_connected,
    )


@router.get(
    "/stores/shopify/callback",
    summary="Shopify OAuth 2.0 Authorization Callback",
    description="Verifies HMAC + state, exchanges code for Admin API token, stores encrypted credentials.",
)
async def shopify_oauth_callback(
    request: Request,
    code: str = Query(..., description="Authorization code from Shopify"),
    shop: str = Query(..., description="Shopify store domain"),
    state: Optional[str] = Query(None),
    hmac: Optional[str] = Query(None),
    db: AsyncSession = Depends(get_async_db),
):
    if not settings.SHOPIFY_CLIENT_ID or not settings.SHOPIFY_CLIENT_SECRET:
        return _html_error("Shopify OAuth is not configured on this server.")

    # 1. HMAC verification (required outside local mock)
    query_map = {k: v for k, v in request.query_params.multi_items()}
    if not verify_shopify_callback_hmac(query_map):
        # In local with mock allowed, still reject bad/missing HMAC when secret is set —
        # OAuth path always requires HMAC when client secret exists.
        return _html_error("Invalid Shopify HMAC signature.", code=401)

    # 2. State verification (binds callback to org + shop)
    try:
        org_id, state_shop = verify_oauth_state(state or "")
        clean_shop = validate_shop_domain(shop)
    except ValueError as exc:
        return _html_error(str(exc), code=400)

    if clean_shop != state_shop:
        return _html_error("Shop domain does not match OAuth state.", code=400)

    # 3. Code → token exchange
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
                raise RuntimeError(f"Shopify OAuth exchange failed: {err_msg}")
    except Exception as e:
        return _html_error(str(e))

    # 4. Persist token on the org-bound store (never fall back to "first org")
    stmt = select(Store).where(
        and_(
            Store.org_id == org_id,
            Store.platform == "shopify",
            Store.external_store_id == clean_shop,
        )
    )
    res = await db.execute(stmt)
    store = res.scalars().first()
    if store:
        store.encrypted_credentials_ref = encrypt_token(access_token)
    else:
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
        content=(
            "<html><body style='font-family:sans-serif;padding:40px;background:#f0fdf4;color:#166534'>"
            "<h2>Shopify Store Connected Successfully!</h2>"
            f"<p>Store <strong>{clean_shop}</strong> is authenticated with ShelfWise.</p>"
            "<p>You can close this tab and return to the ShelfWise dashboard to sync products.</p>"
            "</body></html>"
        ),
    )


@router.get(
    "/stores/shopify/status",
    response_model=ShopifyStoreStatusResponse,
    summary="Get Shopify Store Connection Status",
)
async def get_shopify_store_status(
    org_id: uuid.UUID = Depends(get_current_org_id),
    db: AsyncSession = Depends(get_async_db),
    _auth=Depends(require_permission(Permission.CATALOG_READ)),
) -> ShopifyStoreStatusResponse:
    stmt = (
        select(Store)
        .where(and_(Store.org_id == org_id, Store.platform == "shopify"))
        .order_by(Store.created_at.desc())
    )
    res = await db.execute(stmt)
    store = res.scalars().first()
    if not store:
        # SW-009: Never auto-create demo Shopify stores on status GET.
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No Shopify store connected for this tenant. Connect a store first.",
        )

    count_stmt = select(func.count(Product.id)).where(Product.store_id == store.id)
    count_res = await db.execute(count_stmt)
    total_products = count_res.scalar_one_or_none() or 0

    raw = decrypt_token(store.encrypted_credentials_ref or "")
    # Real Admin/OAuth tokens count as connected.
    # Local mock_* tokens count as connected only when mock mode is allowed.
    # pending_oauth_* is never connected until the OAuth callback completes.
    if not raw or raw.startswith("pending_oauth_"):
        connected = False
    elif raw.startswith("mock_"):
        connected = settings.allow_shopify_mock
    else:
        connected = not is_placeholder_token(raw)

    return ShopifyStoreStatusResponse(
        store_id=store.id,
        platform=store.platform,
        external_store_id=store.external_store_id,
        is_connected=connected,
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
    _auth=Depends(require_permission(Permission.STORE_CONNECT)),
) -> ShopifySyncResponse:
    if not is_unset_store_id(payload.store_id):
        # AUD-003: explicit store must be a same-org Shopify store (404 / 400 otherwise)
        store = await require_store_for_org(
            db, org_id, payload.store_id, platform="shopify"
        )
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

    try:
        return await ShopifySyncEngine.sync_store_catalog(
            db=db,
            store=store,
            max_products=payload.max_products,
        )
    except RuntimeError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        ) from exc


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
    _auth=Depends(require_permission(Permission.PUBLISH_SHOPIFY)),
) -> PublishJobResponse:
    return await ShopifyWritebackEngine.execute_controlled_publish(
        db=db,
        org_id=org_id,
        changeset_id=payload.changeset_id,
        store_id=payload.store_id,
        idempotency_key=idempotency_key,
        actor_id=str(_auth.user.id) if _auth else None,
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
    _auth=Depends(require_permission(Permission.CATALOG_READ)),
) -> List[PublishJobResponse]:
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
    _auth=Depends(require_permission(Permission.CATALOG_READ)),
) -> PublishJobResponse:
    return await ShopifyWritebackEngine.get_publish_job(
        db=db,
        org_id=org_id,
        job_id=job_id,
    )
