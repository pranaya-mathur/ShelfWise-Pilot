"""OAuth AS + well-known metadata for Claude MCP (SW-056 / CLOSE-003)."""
from __future__ import annotations

import logging
import secrets
import uuid
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, Form, HTTPException, Query, Request, Response
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_async_db
from app.modules.identity.models import Organization
from app.modules.identity.security import decode_access_token
from app.modules.mcp import oauth_service as oauth
from app.modules.mcp.scopes import parse_scopes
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


def _validate_authorize_params(
    *,
    response_type: str,
    client_id: str,
    redirect_uri: str,
    code_challenge: str,
    code_challenge_method: str,
    resource: Optional[str],
) -> None:
    if response_type != "code":
        raise HTTPException(status_code=400, detail="response_type must be code")
    if code_challenge_method != "S256":
        raise HTTPException(status_code=400, detail="code_challenge_method must be S256")
    if not client_id or len(client_id) > 128:
        raise HTTPException(status_code=400, detail="invalid client_id")
    if not code_challenge or len(code_challenge) > 255:
        raise HTTPException(status_code=400, detail="invalid code_challenge")
    if not redirect_uri or not oauth.redirect_uri_allowed(redirect_uri):
        raise HTTPException(status_code=400, detail="redirect_uri not allowed")
    # Reject obvious injection payloads before any HTML rendering.
    for value in (client_id, redirect_uri, code_challenge, resource or ""):
        if any(tok in value.lower() for tok in ("<script", "javascript:", "onerror=")):
            raise HTTPException(status_code=400, detail="invalid authorization parameter")
    if resource:
        expected = mcp_resource_url().rstrip("/")
        if resource.rstrip("/") != expected:
            raise HTTPException(status_code=400, detail="resource audience mismatch")


def _render_authorize_page(
    *,
    client_name: str,
    client_id: str,
    redirect_uri: str,
    scope: str,
    state: Optional[str],
    code_challenge: str,
    resource: str,
    org_options: List[Dict[str, str]],
    selected_org_id: Optional[str],
    csrf_token: str,
) -> str:
    e = oauth.escape_html
    scope_parts = sorted(parse_scopes(scope)) or sorted(parse_scopes(scope) or [])
    if not scope_parts:
        scope_parts = scope.split()
    scope_list = "".join(f"<li><code>{e(s)}</code></li>" for s in scope_parts)
    org_fields = ""
    if len(org_options) > 1:
        opts = "".join(
            (
                f'<option value="{e(o["id"])}"'
                f'{" selected" if selected_org_id == o["id"] else ""}>'
                f'{e(o["name"])}</option>'
            )
            for o in org_options
        )
        org_fields = (
            f"<label>Merchant workspace<br/>"
            f'<select name="org_id" required style="width:100%">{opts}</select>'
            f"</label><br/><br/>"
        )
    elif len(org_options) == 1:
        org_fields = (
            f'<input type="hidden" name="org_id" value="{e(org_options[0]["id"])}"/>'
            f"<p>Workspace: <strong>{e(org_options[0]['name'])}</strong></p>"
        )
    else:
        org_fields = (
            f'<label>Org ID<br/><input name="org_id" value="{e(selected_org_id or "")}" '
            f'style="width:100%" required/></label><br/><br/>'
        )

    return f"""<!DOCTYPE html>
<html lang="en"><head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1"/>
<title>ShelfWise — Authorize Claude</title>
<style>
  :root {{ color-scheme: light dark; }}
  body {{ margin:0; font-family: ui-sans-serif, system-ui, -apple-system, Segoe UI, sans-serif;
    background: #0b1220; color: #e2e8f0; min-height: 100vh; }}
  .wrap {{ max-width: 440px; margin: 0 auto; padding: 2.5rem 1.25rem; }}
  .brand {{ font-size: 0.75rem; letter-spacing: 0.08em; text-transform: uppercase;
    color: #34d399; font-weight: 700; margin-bottom: 0.5rem; }}
  h1 {{ font-size: 1.35rem; margin: 0 0 0.75rem; color: #f8fafc; }}
  .card {{ background: #111827; border: 1px solid #1f2937; border-radius: 12px;
    padding: 1.25rem; box-shadow: 0 10px 30px rgba(0,0,0,0.35); }}
  p, li {{ font-size: 0.875rem; line-height: 1.45; color: #cbd5e1; }}
  code {{ font-size: 0.75rem; background: #0b1220; padding: 0.1rem 0.35rem; border-radius: 4px; }}
  ul {{ padding-left: 1.1rem; margin: 0.5rem 0 1rem; }}
  label {{ display:block; font-size: 0.8rem; color: #94a3b8; margin-bottom: 0.85rem; }}
  input, select {{ width: 100%; margin-top: 0.35rem; box-sizing: border-box;
    background: #0b1220; border: 1px solid #334155; color: #f1f5f9;
    border-radius: 8px; padding: 0.55rem 0.65rem; font-size: 0.875rem; }}
  .actions {{ display:flex; gap: 0.6rem; margin-top: 1rem; }}
  button {{ flex:1; border-radius: 8px; padding: 0.65rem 0.75rem; font-weight: 600;
    font-size: 0.875rem; cursor: pointer; border: 1px solid transparent; }}
  button[value="approve"] {{ background: #059669; color: white; }}
  button[value="deny"] {{ background: transparent; color: #cbd5e1; border-color: #334155; }}
  .note {{ font-size: 0.75rem; color: #64748b; margin-top: 1rem; }}
</style>
</head>
<body>
  <div class="wrap">
    <div class="brand">ShelfWise</div>
    <h1>Authorize Claude connector</h1>
    <div class="card">
      <p>Application: <strong>{e(client_name)}</strong></p>
      <p>Client ID: <code>{e(client_id)}</code></p>
      <p>Requested access scopes:</p>
      <ul>{scope_list}</ul>
      <form method="post" action="/oauth/authorize">
        <input type="hidden" name="response_type" value="code"/>
        <input type="hidden" name="client_id" value="{e(client_id)}"/>
        <input type="hidden" name="redirect_uri" value="{e(redirect_uri)}"/>
        <input type="hidden" name="scope" value="{e(scope)}"/>
        <input type="hidden" name="state" value="{e(state or '')}"/>
        <input type="hidden" name="code_challenge" value="{e(code_challenge)}"/>
        <input type="hidden" name="code_challenge_method" value="S256"/>
        <input type="hidden" name="resource" value="{e(resource)}"/>
        <input type="hidden" name="csrf_token" value="{e(csrf_token)}"/>
        <label>Email<input name="email" type="email" autocomplete="username" required/></label>
        <label>Password<input name="password" type="password" autocomplete="current-password" required/></label>
        {org_fields}
        <div class="actions">
          <button type="submit" name="decision" value="approve">Approve</button>
          <button type="submit" name="decision" value="deny">Deny</button>
        </div>
      </form>
      <p class="note">Publishing and rollback are never granted through this connector. You can revoke access from ShelfWise at any time.</p>
    </div>
  </div>
</body></html>"""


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
    response: Response,
    db: AsyncSession = Depends(get_async_db),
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
    _validate_authorize_params(
        response_type=response_type,
        client_id=client_id,
        redirect_uri=redirect_uri,
        code_challenge=code_challenge,
        code_challenge_method=code_challenge_method,
        resource=resource,
    )
    client = await oauth.get_client(db, client_id)
    if not client:
        raise HTTPException(status_code=400, detail="Unknown client_id")
    if redirect_uri not in list(client.redirect_uris or []):
        raise HTTPException(status_code=400, detail="redirect_uri not registered for client")

    csrf_token = secrets.token_urlsafe(24)
    html = _render_authorize_page(
        client_name=client.client_name,
        client_id=client_id,
        redirect_uri=redirect_uri,
        scope=scope or client.scope,
        state=state,
        code_challenge=code_challenge,
        resource=resource or mcp_resource_url(),
        org_options=[],
        selected_org_id=org_id,
        csrf_token=csrf_token,
    )
    resp = HTMLResponse(html)
    resp.set_cookie(
        "mcp_oauth_csrf",
        csrf_token,
        httponly=True,
        samesite="lax",
        max_age=600,
        path="/oauth",
    )
    return resp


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
    csrf_token: Optional[str] = Form(default=None),
    decision: Optional[str] = Form(default="approve"),
):
    _validate_authorize_params(
        response_type=response_type,
        client_id=client_id,
        redirect_uri=redirect_uri,
        code_challenge=code_challenge,
        code_challenge_method=code_challenge_method,
        resource=resource,
    )

    # CSRF: browser consent posts must present the cookie-bound token.
    # API-driven JWT consent (no cookie) is allowed for automated tests/connectors.
    auth_header = request.headers.get("Authorization") or ""
    cookie_csrf = request.cookies.get("mcp_oauth_csrf")
    if cookie_csrf:
        if not csrf_token or not secrets.compare_digest(cookie_csrf, csrf_token):
            raise HTTPException(status_code=403, detail="CSRF validation failed")

    if (decision or "approve").lower() == "deny":
        sep = "&" if "?" in redirect_uri else "?"
        loc = f"{redirect_uri}{sep}error=access_denied"
        if state:
            loc += f"&state={state}"
        return RedirectResponse(loc, status_code=302)

    client = await oauth.get_client(db, client_id)
    if not client:
        raise HTTPException(status_code=400, detail="Unknown client_id")
    if redirect_uri not in list(client.redirect_uris or []):
        raise HTTPException(status_code=400, detail="redirect_uri not registered for client")

    user = None
    if auth_header.lower().startswith("bearer "):
        try:
            payload = decode_access_token(auth_header[7:].strip())
            from app.modules.identity.models import User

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

    memberships = await oauth.list_active_memberships(db, user.id)
    if len(memberships) > 1 and not org_id:
        # Re-render with explicit workspace selection (escaped).
        orgs = []
        for m in memberships:
            org = (
                await db.execute(select(Organization).where(Organization.id == m.org_id))
            ).scalar_one_or_none()
            if org and org.status == "active":
                orgs.append({"id": str(org.id), "name": org.name})
        csrf = secrets.token_urlsafe(24)
        html = _render_authorize_page(
            client_name=client.client_name,
            client_id=client_id,
            redirect_uri=redirect_uri,
            scope=scope or client.scope,
            state=state,
            code_challenge=code_challenge,
            resource=resource or mcp_resource_url(),
            org_options=orgs,
            selected_org_id=None,
            csrf_token=csrf,
        )
        resp = HTMLResponse(html, status_code=200)
        resp.set_cookie(
            "mcp_oauth_csrf",
            csrf,
            httponly=True,
            samesite="lax",
            max_age=600,
            path="/oauth",
        )
        return resp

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

    resp = RedirectResponse(
        oauth.build_authorize_redirect(redirect_uri, code=code, state=state),
        status_code=302,
    )
    resp.delete_cookie("mcp_oauth_csrf", path="/oauth")
    return resp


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
        # client_secret_basic may carry client_id only in Authorization
        auth_header = request.headers.get("Authorization") or ""
        if auth_header.lower().startswith("basic "):
            import base64

            try:
                decoded = base64.b64decode(auth_header[6:].strip()).decode("utf-8")
                client_id = decoded.split(":", 1)[0]
                data["client_id"] = client_id
            except Exception:
                client_id = None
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
                client_secret=data.get("client_secret"),
                authorization_header=request.headers.get("Authorization"),
            )
        elif grant_type == "refresh_token":
            result = await oauth.refresh_tokens(
                db,
                client_id=client_id,
                refresh_token=data.get("refresh_token") or "",
                client_secret=data.get("client_secret"),
                authorization_header=request.headers.get("Authorization"),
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
