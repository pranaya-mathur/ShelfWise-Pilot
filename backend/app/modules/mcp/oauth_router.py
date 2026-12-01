"""OAuth AS + well-known metadata for Claude MCP (SW-056)."""
from __future__ import annotations

import logging
import uuid
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, Form, HTTPException, Query, Request, Response
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_async_db
from app.modules.identity.security import decode_access_token
from app.modules.mcp import oauth_service as oauth
from app.modules.mcp.tokens import mcp_resource_url

logger = logging.getLogger(__name__)

router = APIRouter(tags=["mcp-oauth"])


class DcrRequest(BaseModel):
    client_name: str = "Claude"
    redirect_uris: List[str] = Field(default_factory=list)
    token_endpoint_auth_method: str = "none"
    grant_types: Optional[List[str]] = None
    response_types: Optional[List[str]] = None
    scope: Optional[str] = None


@router.get("/.well-known/oauth-authorization-server")
@router.get("/.well-known/openid-configuration")
async def as_metadata():
    return oauth.authorization_server_metadata()


@router.get("/.well-known/oauth-protected-resource")
@router.get("/.well-known/oauth-protected-resource/mcp")
async def resource_metadata():
    return oauth.protected_resource_metadata()


@router.post("/oauth/register")
async def dynamic_client_registration(
    payload: DcrRequest,
    db: AsyncSession = Depends(get_async_db),
):
    try:
        result = await oauth.register_client(
            db,
            client_name=payload.client_name,
            redirect_uris=payload.redirect_uris,
            token_endpoint_auth_method=payload.token_endpoint_auth_method or "none",
            scope=payload.scope,
        )
        await db.commit()
        return JSONResponse(result, status_code=201)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/oauth/authorize")
async def authorize_get(
    response_type: str = Query(...),
    client_id: str = Query(...),
    redirect_uri: str = Query(...),
    scope: str = Query(default=""),
    state: Optional[str] = Query(default=None),
    code_challenge: str = Query(...),
    code_challenge_method: str = Query(default="S256"),
    resource: Optional[str] = Query(default=None),
    org_id: Optional[str] = Query(default=None),
):
    if response_type != "code":
        raise HTTPException(status_code=400, detail="response_type must be code")
    if code_challenge_method != "S256":
        raise HTTPException(status_code=400, detail="code_challenge_method must be S256")
    html = f"""<!DOCTYPE html>
<html><head><title>ShelfWise MCP Authorize</title></head>
<body style="font-family:system-ui;max-width:420px;margin:2rem auto">
  <h1>Authorize Claude connector</h1>
  <p>Client <code>{client_id}</code> requests access to ShelfWise.</p>
  <form method="post" action="/oauth/authorize">
    <input type="hidden" name="response_type" value="code"/>
    <input type="hidden" name="client_id" value="{client_id}"/>
    <input type="hidden" name="redirect_uri" value="{redirect_uri}"/>
    <input type="hidden" name="scope" value="{scope}"/>
    <input type="hidden" name="state" value="{state or ''}"/>
    <input type="hidden" name="code_challenge" value="{code_challenge}"/>
    <input type="hidden" name="code_challenge_method" value="S256"/>
    <input type="hidden" name="resource" value="{resource or mcp_resource_url()}"/>
    <label>Email<br/><input name="email" type="email" required style="width:100%"/></label><br/><br/>
    <label>Password<br/><input name="password" type="password" required style="width:100%"/></label><br/><br/>
    <label>Org ID (optional)<br/><input name="org_id" value="{org_id or ''}" style="width:100%"/></label><br/><br/>
    <button type="submit">Approve</button>
  </form>
</body></html>"""
    return HTMLResponse(html)


@router.post("/oauth/authorize")
async def authorize_post(
    request: Request,
    db: AsyncSession = Depends(get_async_db),
    response_type: str = Form(default="code"),
    client_id: str = Form(...),
    redirect_uri: str = Form(...),
    scope: str = Form(default=""),
    state: Optional[str] = Form(default=None),
    code_challenge: str = Form(...),
    code_challenge_method: str = Form(default="S256"),
    resource: Optional[str] = Form(default=None),
    email: Optional[str] = Form(default=None),
    password: Optional[str] = Form(default=None),
    org_id: Optional[str] = Form(default=None),
):
    if response_type != "code" or code_challenge_method != "S256":
        raise HTTPException(status_code=400, detail="Only authorization_code + S256 PKCE supported")

    client = await oauth.get_client(db, client_id)
    if not client:
        raise HTTPException(status_code=400, detail="Unknown client_id")

    user = None
    # Prefer ShelfWise session JWT if present (API-driven consent)
    auth_header = request.headers.get("Authorization") or ""
    if auth_header.lower().startswith("bearer "):
        try:
            payload = decode_access_token(auth_header[7:].strip())
            from app.modules.identity.models import User
            from sqlalchemy import select

            user = (
                await db.execute(select(User).where(User.id == uuid.UUID(str(payload["sub"]))))
            ).scalar_one_or_none()
            if user and not org_id:
                org_id = str(payload.get("org_id") or "")
        except Exception:
            user = None
    if user is None:
        if not email or not password:
            raise HTTPException(status_code=401, detail="Login required")
        user = await oauth.authenticate_user(db, email, password)

    try:
        membership = await oauth.resolve_membership(
            db,
            user.id,
            uuid.UUID(org_id) if org_id else None,
        )
        code = await oauth.issue_authorization_code(
            db,
            client=client,
            user=user,
            org_id=membership.org_id,
            role=membership.role,
            redirect_uri=redirect_uri,
            scope=scope or client.scope,
            code_challenge=code_challenge,
            code_challenge_method="S256",
            resource=resource or mcp_resource_url(),
        )
        await db.commit()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return RedirectResponse(
        oauth.build_authorize_redirect(redirect_uri, code=code, state=state),
        status_code=302,
    )


@router.post("/oauth/token")
async def token_endpoint(
    request: Request,
    db: AsyncSession = Depends(get_async_db),
):
    content_type = (request.headers.get("content-type") or "").lower()
    if "application/x-www-form-urlencoded" in content_type:
        form = await request.form()
        data = {k: str(v) for k, v in form.items()}
    else:
        try:
            data = await request.json()
        except Exception:
            data = {}

    grant_type = data.get("grant_type")
    client_id = data.get("client_id")
    if not client_id:
        raise HTTPException(status_code=400, detail="client_id required")

    try:
        if grant_type == "authorization_code":
            result = await oauth.exchange_code_for_tokens(
                db,
                client_id=client_id,
                code=data.get("code") or "",
                redirect_uri=data.get("redirect_uri") or "",
                code_verifier=data.get("code_verifier") or "",
                resource=data.get("resource"),
            )
        elif grant_type == "refresh_token":
            result = await oauth.refresh_tokens(
                db,
                client_id=client_id,
                refresh_token=data.get("refresh_token") or "",
            )
        else:
            raise HTTPException(status_code=400, detail="unsupported_grant_type")
        await db.commit()
        return result
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/oauth/revoke")
async def revoke_endpoint(
    request: Request,
    db: AsyncSession = Depends(get_async_db),
):
    content_type = (request.headers.get("content-type") or "").lower()
    if "application/x-www-form-urlencoded" in content_type:
        form = await request.form()
        token = str(form.get("token") or "")
    else:
        body = await request.json()
        token = str(body.get("token") or "")
    await oauth.revoke_token(db, token)
    await db.commit()
    return Response(status_code=200)
