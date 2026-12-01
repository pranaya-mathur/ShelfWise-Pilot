"""Phase 4 Batch B — MCP Streamable HTTP + OAuth PKCE/DCR (SW-055–056)."""
from __future__ import annotations

from urllib.parse import parse_qs, urlparse

import pytest
from authlib.oauth2.rfc7636 import create_s256_code_challenge

from tests.support_remediation import db_context


@pytest.mark.asyncio
async def test_oauth_metadata_and_dcr_pkce_mcp_flow():
    async with db_context() as (sf, client):
        meta = await client.get("/.well-known/oauth-authorization-server")
        assert meta.status_code == 200, meta.text
        body = meta.json()
        assert "S256" in body["code_challenge_methods_supported"]
        assert "none" in body["token_endpoint_auth_methods_supported"]
        assert body["authorization_endpoint"].endswith("/oauth/authorize")

        prm = await client.get("/.well-known/oauth-protected-resource")
        assert prm.status_code == 200
        assert prm.json()["resource"].endswith("/mcp")

        # Register user via existing auth
        reg = await client.post(
            "/v1/auth/register",
            json={
                "email": "mcp-owner@example.com",
                "password": "Password123!",
                "full_name": "MCP Owner",
                "org_name": "MCP Org",
            },
        )
        assert reg.status_code == 201, reg.text
        user_jwt = reg.json()["access_token"]
        org_id = reg.json()["org_id"]

        redirect = "http://127.0.0.1/callback"
        dcr = await client.post(
            "/oauth/register",
            json={
                "client_name": "Claude Test",
                "redirect_uris": [redirect, "https://claude.ai/api/mcp/auth_callback"],
                "token_endpoint_auth_method": "none",
            },
        )
        assert dcr.status_code == 201, dcr.text
        client_id = dcr.json()["client_id"]

        verifier = "test-verifier-abcdefghijklmnopqrstuvwxyz-0123456789"
        challenge = create_s256_code_challenge(verifier)

        authz = await client.post(
            "/oauth/authorize",
            data={
                "response_type": "code",
                "client_id": client_id,
                "redirect_uri": redirect,
                "scope": "shelfwise:catalog.read shelfwise:intelligence.read",
                "state": "xyz",
                "code_challenge": challenge,
                "code_challenge_method": "S256",
                "resource": "http://127.0.0.1:8000/mcp",
                "org_id": str(org_id),
            },
            headers={"Authorization": f"Bearer {user_jwt}"},
            follow_redirects=False,
        )
        assert authz.status_code == 302, authz.text
        loc = authz.headers["location"]
        qs = parse_qs(urlparse(loc).query)
        assert qs["state"] == ["xyz"]
        code = qs["code"][0]

        # Bad verifier rejected
        bad = await client.post(
            "/oauth/token",
            data={
                "grant_type": "authorization_code",
                "client_id": client_id,
                "code": code,
                "redirect_uri": redirect,
                "code_verifier": "wrong-verifier",
            },
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        # Code may still be unconsumed if exchange failed — re-issue if needed
        assert bad.status_code == 400

        # Re-authorize for a fresh code after failed attempt (code may or may not be consumed)
        authz2 = await client.post(
            "/oauth/authorize",
            data={
                "response_type": "code",
                "client_id": client_id,
                "redirect_uri": redirect,
                "scope": "shelfwise:catalog.read",
                "state": "xyz2",
                "code_challenge": challenge,
                "code_challenge_method": "S256",
                "resource": "http://127.0.0.1:8000/mcp",
                "org_id": str(org_id),
            },
            headers={"Authorization": f"Bearer {user_jwt}"},
            follow_redirects=False,
        )
        code2 = parse_qs(urlparse(authz2.headers["location"]).query)["code"][0]

        tok = await client.post(
            "/oauth/token",
            data={
                "grant_type": "authorization_code",
                "client_id": client_id,
                "code": code2,
                "redirect_uri": redirect,
                "code_verifier": verifier,
                "resource": "http://127.0.0.1:8000/mcp",
            },
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        assert tok.status_code == 200, tok.text
        access = tok.json()["access_token"]
        assert tok.json()["token_type"] == "Bearer"
        refresh = tok.json()["refresh_token"]

        # Reject MCP tools without token
        unauth = await client.post(
            "/mcp",
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
        )
        assert unauth.status_code == 401
        assert "WWW-Authenticate" in unauth.headers

        init = await client.post(
            "/mcp",
            json={
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2025-06-18",
                    "capabilities": {},
                    "clientInfo": {"name": "test", "version": "0"},
                },
            },
            headers={"Authorization": f"Bearer {access}"},
        )
        assert init.status_code == 200, init.text
        assert init.json()["result"]["protocolVersion"] == "2025-06-18"
        assert "Mcp-Session-Id" in init.headers

        tools = await client.post(
            "/mcp",
            json={"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            headers={
                "Authorization": f"Bearer {access}",
                "Mcp-Session-Id": init.headers["Mcp-Session-Id"],
            },
        )
        assert tools.status_code == 200, tools.text
        names = [t["name"] for t in tools.json()["result"]["tools"]]
        assert len(names) == 16
        assert "get_workspace_overview" in names
        assert "get_job_status" in names

        call = await client.post(
            "/mcp",
            json={
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {
                    "name": "get_workspace_overview",
                    "arguments": {"org_id": "00000000-0000-0000-0000-000000000099"},
                },
            },
            headers={"Authorization": f"Bearer {access}"},
        )
        assert call.status_code == 200, call.text
        structured = call.json()["result"]["structuredContent"]
        # Tenant from token — spoofed org_id ignored
        assert structured["org_id"] == str(org_id)
        assert structured["status"] == "ok"
        assert structured["data"]["org_name"] == "MCP Org"

        # Refresh rotation
        refreshed = await client.post(
            "/oauth/token",
            data={
                "grant_type": "refresh_token",
                "client_id": client_id,
                "refresh_token": refresh,
            },
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        assert refreshed.status_code == 200, refreshed.text
        assert refreshed.json()["access_token"]

        health = await client.get("/mcp/health")
        assert health.status_code == 200
        assert health.json()["transport"] == "streamable_http"


def test_pkce_s256_helper():
    # Known Authlib vector for verifier "test"
    assert create_s256_code_challenge("test") == "n4bQgYhMfWWaL-qgxVrQFaO_TxsrC4Is0V1sFbDwCgg"
