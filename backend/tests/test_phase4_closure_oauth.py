"""CLOSE-003 — OAuth membership, concurrency, origin, and authorize-page safety."""
from __future__ import annotations

import asyncio
import uuid
from urllib.parse import parse_qs, urlparse

import pytest
from authlib.oauth2.rfc7636 import create_s256_code_challenge
from sqlalchemy import select

from app.modules.identity.models import Membership, Organization, User
from app.modules.mcp.oauth_service import exchange_code_for_tokens, refresh_tokens
from app.modules.mcp.router import _origin_allowed
from tests.support_remediation import db_context


async def _register(client, email: str):
    reg = await client.post(
        "/v1/auth/register",
        json={
            "email": email,
            "password": "Password123!",
            "full_name": "OAuth User",
            "org_name": f"Org {email}",
        },
    )
    assert reg.status_code == 201, reg.text
    return reg.json()


async def _dcr(client, redirect="http://127.0.0.1/callback", auth_method="none"):
    dcr = await client.post(
        "/oauth/register",
        json={
            "client_name": "Claude",
            "redirect_uris": [redirect],
            "token_endpoint_auth_method": auth_method,
        },
    )
    assert dcr.status_code == 201, dcr.text
    return dcr.json()


async def _authorize_code(client, *, user_jwt, org_id, client_id, redirect, verifier, scope=None):
    challenge = create_s256_code_challenge(verifier)
    authz = await client.post(
        "/oauth/authorize",
        data={
            "response_type": "code",
            "client_id": client_id,
            "redirect_uri": redirect,
            "scope": scope
            or (
                "shelfwise:catalog.read shelfwise:intelligence.read "
                "shelfwise:optimization.draft shelfwise:export shelfwise:monitoring.read"
            ),
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "resource": "http://127.0.0.1:8000/mcp",
            "org_id": str(org_id),
        },
        headers={"Authorization": f"Bearer {user_jwt}"},
        follow_redirects=False,
    )
    assert authz.status_code == 302, authz.text
    return parse_qs(urlparse(authz.headers["location"]).query)["code"][0]


async def _token(client, *, client_id, code, redirect, verifier, client_secret=None):
    data = {
        "grant_type": "authorization_code",
        "client_id": client_id,
        "code": code,
        "redirect_uri": redirect,
        "code_verifier": verifier,
    }
    if client_secret:
        data["client_secret"] = client_secret
    tok = await client.post(
        "/oauth/token",
        data=data,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    return tok


def test_origin_validation_exact_match_only():
    assert _origin_allowed(None) is True
    assert _origin_allowed("https://claude.ai") is True
    assert _origin_allowed("https://claude.ai.evil.com") is False
    assert _origin_allowed("https://evilclaude.ai") is False
    assert _origin_allowed("https://claude.ai/path") is False
    assert _origin_allowed("http://127.0.0.1:3210") is True


@pytest.mark.asyncio
async def test_authorize_page_escapes_injection():
    async with db_context() as (sf, client):
        dcr = await _dcr(client)
        # Malicious query values must be rejected before HTML render.
        bad = await client.get(
            "/oauth/authorize",
            params={
                "response_type": "code",
                "client_id": dcr["client_id"] + "<script>alert(1)</script>",
                "redirect_uri": "http://127.0.0.1/callback",
                "scope": "shelfwise:catalog.read",
                "code_challenge": "abc",
                "code_challenge_method": "S256",
                "resource": "http://127.0.0.1:8000/mcp",
            },
        )
        assert bad.status_code == 400

        ok = await client.get(
            "/oauth/authorize",
            params={
                "response_type": "code",
                "client_id": dcr["client_id"],
                "redirect_uri": "http://127.0.0.1/callback",
                "scope": "shelfwise:catalog.read",
                "code_challenge": "challenge-abcdefghijklmnopqrstuvwxyz012345",
                "code_challenge_method": "S256",
                "resource": "http://127.0.0.1:8000/mcp",
            },
        )
        assert ok.status_code == 200
        assert "<script>" not in ok.text
        assert "Approve" in ok.text and "Deny" in ok.text
        assert "Requested access scopes" in ok.text


@pytest.mark.asyncio
async def test_membership_revocation_blocks_tools_and_refresh():
    async with db_context() as (sf, client):
        reg = await _register(client, "revoke@example.com")
        user_jwt, org_id = reg["access_token"], reg["org_id"]
        dcr = await _dcr(client)
        redirect = "http://127.0.0.1/callback"
        verifier = "verifier-abcdefghijklmnopqrstuvwxyz0123456789"
        code = await _authorize_code(
            client,
            user_jwt=user_jwt,
            org_id=org_id,
            client_id=dcr["client_id"],
            redirect=redirect,
            verifier=verifier,
        )
        tok = await _token(
            client, client_id=dcr["client_id"], code=code, redirect=redirect, verifier=verifier
        )
        assert tok.status_code == 200, tok.text
        access = tok.json()["access_token"]
        refresh = tok.json()["refresh_token"]

        # Revoke membership
        async with sf() as db:
            m = (
                await db.execute(
                    select(Membership).where(Membership.org_id == uuid.UUID(str(org_id)))
                )
            ).scalar_one()
            m.status = "revoked"
            await db.commit()

        mcp = await client.post(
            "/mcp",
            json={
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": "get_workspace_overview", "arguments": {}},
            },
            headers={"Authorization": f"Bearer {access}"},
        )
        assert mcp.status_code == 401

        refreshed = await client.post(
            "/oauth/token",
            data={
                "grant_type": "refresh_token",
                "client_id": dcr["client_id"],
                "refresh_token": refresh,
            },
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        assert refreshed.status_code == 400


@pytest.mark.asyncio
async def test_role_downgrade_shrinks_scopes_on_refresh():
    async with db_context() as (sf, client):
        reg = await _register(client, "downgrade@example.com")
        user_jwt, org_id = reg["access_token"], reg["org_id"]
        dcr = await _dcr(client)
        redirect = "http://127.0.0.1/callback"
        verifier = "verifier-abcdefghijklmnopqrstuvwxyz0123456789"
        code = await _authorize_code(
            client,
            user_jwt=user_jwt,
            org_id=org_id,
            client_id=dcr["client_id"],
            redirect=redirect,
            verifier=verifier,
        )
        tok = await _token(
            client, client_id=dcr["client_id"], code=code, redirect=redirect, verifier=verifier
        )
        refresh = tok.json()["refresh_token"]

        async with sf() as db:
            m = (
                await db.execute(
                    select(Membership).where(Membership.org_id == uuid.UUID(str(org_id)))
                )
            ).scalar_one()
            m.role = "viewer"
            await db.commit()

        refreshed = await client.post(
            "/oauth/token",
            data={
                "grant_type": "refresh_token",
                "client_id": dcr["client_id"],
                "refresh_token": refresh,
            },
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        assert refreshed.status_code == 200, refreshed.text
        scopes = set((refreshed.json().get("scope") or "").split())
        assert "shelfwise:export" not in scopes
        assert "shelfwise:optimization.draft" not in scopes
        assert "shelfwise:catalog.read" in scopes


@pytest.mark.asyncio
async def test_concurrent_authorization_code_reuse():
    async with db_context() as (sf, client):
        reg = await _register(client, "race-code@example.com")
        user_jwt, org_id = reg["access_token"], reg["org_id"]
        dcr = await _dcr(client)
        redirect = "http://127.0.0.1/callback"
        verifier = "verifier-abcdefghijklmnopqrstuvwxyz0123456789"
        code = await _authorize_code(
            client,
            user_jwt=user_jwt,
            org_id=org_id,
            client_id=dcr["client_id"],
            redirect=redirect,
            verifier=verifier,
        )

        async def _exchange(session_factory):
            async with session_factory() as db:
                try:
                    result = await exchange_code_for_tokens(
                        db,
                        client_id=dcr["client_id"],
                        code=code,
                        redirect_uri=redirect,
                        code_verifier=verifier,
                    )
                    await db.commit()
                    return ("ok", result)
                except ValueError as exc:
                    await db.rollback()
                    return ("err", str(exc))

        first, second = await asyncio.gather(_exchange(sf), _exchange(sf))
        outcomes = sorted([first[0], second[0]])
        assert outcomes == ["err", "ok"]


@pytest.mark.asyncio
async def test_concurrent_refresh_token_reuse():
    async with db_context() as (sf, client):
        reg = await _register(client, "race-refresh@example.com")
        user_jwt, org_id = reg["access_token"], reg["org_id"]
        dcr = await _dcr(client)
        redirect = "http://127.0.0.1/callback"
        verifier = "verifier-abcdefghijklmnopqrstuvwxyz0123456789"
        code = await _authorize_code(
            client,
            user_jwt=user_jwt,
            org_id=org_id,
            client_id=dcr["client_id"],
            redirect=redirect,
            verifier=verifier,
        )
        tok = await _token(
            client, client_id=dcr["client_id"], code=code, redirect=redirect, verifier=verifier
        )
        refresh = tok.json()["refresh_token"]

        async def _refresh(session_factory):
            async with session_factory() as db:
                try:
                    result = await refresh_tokens(
                        db, client_id=dcr["client_id"], refresh_token=refresh
                    )
                    await db.commit()
                    return ("ok", result)
                except ValueError as exc:
                    await db.rollback()
                    return ("err", str(exc))

        first, second = await asyncio.gather(_refresh(sf), _refresh(sf))
        outcomes = sorted([first[0], second[0]])
        assert outcomes == ["err", "ok"]


@pytest.mark.asyncio
async def test_confidential_client_requires_secret():
    async with db_context() as (sf, client):
        reg = await _register(client, "confidential@example.com")
        user_jwt, org_id = reg["access_token"], reg["org_id"]
        dcr = await _dcr(client, auth_method="client_secret_post")
        assert dcr.get("client_secret")
        redirect = "http://127.0.0.1/callback"
        verifier = "verifier-abcdefghijklmnopqrstuvwxyz0123456789"
        code = await _authorize_code(
            client,
            user_jwt=user_jwt,
            org_id=org_id,
            client_id=dcr["client_id"],
            redirect=redirect,
            verifier=verifier,
            scope="shelfwise:catalog.read",
        )
        bad = await _token(
            client, client_id=dcr["client_id"], code=code, redirect=redirect, verifier=verifier
        )
        assert bad.status_code == 400

        # Re-issue code after failed exchange (code not consumed on client auth failure
        # if auth runs first — authenticate_oauth_client runs before consume)
        code2 = await _authorize_code(
            client,
            user_jwt=user_jwt,
            org_id=org_id,
            client_id=dcr["client_id"],
            redirect=redirect,
            verifier=verifier,
            scope="shelfwise:catalog.read",
        )
        good = await _token(
            client,
            client_id=dcr["client_id"],
            code=code2,
            redirect=redirect,
            verifier=verifier,
            client_secret=dcr["client_secret"],
        )
        assert good.status_code == 200, good.text


@pytest.mark.asyncio
async def test_untrusted_origin_rejected_on_mcp():
    async with db_context() as (sf, client):
        reg = await _register(client, "origin@example.com")
        dcr = await _dcr(client)
        redirect = "http://127.0.0.1/callback"
        verifier = "verifier-abcdefghijklmnopqrstuvwxyz0123456789"
        code = await _authorize_code(
            client,
            user_jwt=reg["access_token"],
            org_id=reg["org_id"],
            client_id=dcr["client_id"],
            redirect=redirect,
            verifier=verifier,
            scope="shelfwise:catalog.read",
        )
        tok = await _token(
            client, client_id=dcr["client_id"], code=code, redirect=redirect, verifier=verifier
        )
        access = tok.json()["access_token"]
        resp = await client.post(
            "/mcp",
            json={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
            headers={
                "Authorization": f"Bearer {access}",
                "Origin": "https://claude.ai.attacker.example",
            },
        )
        assert resp.status_code == 403
