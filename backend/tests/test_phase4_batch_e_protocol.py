"""Phase 4 Batch E — MCP protocol isolation / rate-ish checks (SW-062)."""
from __future__ import annotations

import uuid
from urllib.parse import parse_qs, urlparse

import pytest
from authlib.oauth2.rfc7636 import create_s256_code_challenge

from tests.support_remediation import db_context


async def _token_for(client, email: str, org_name: str):
    reg = await client.post(
        "/v1/auth/register",
        json={
            "email": email,
            "password": "Password123!",
            "org_name": org_name,
        },
    )
    assert reg.status_code == 201, reg.text
    user_jwt = reg.json()["access_token"]
    org_id = uuid.UUID(str(reg.json()["org_id"]))
    redirect = "http://127.0.0.1/callback"
    dcr = await client.post(
        "/oauth/register",
        json={"client_name": "Claude", "redirect_uris": [redirect], "token_endpoint_auth_method": "none"},
    )
    client_id = dcr.json()["client_id"]
    verifier = f"verifier-{email}-abcdefghijklmnopqrstuvwxyz01"
    challenge = create_s256_code_challenge(verifier)
    authz = await client.post(
        "/oauth/authorize",
        data={
            "response_type": "code",
            "client_id": client_id,
            "redirect_uri": redirect,
            "scope": "shelfwise:catalog.read shelfwise:monitoring.read",
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "resource": "http://127.0.0.1:8000/mcp",
            "org_id": str(org_id),
        },
        headers={"Authorization": f"Bearer {user_jwt}"},
        follow_redirects=False,
    )
    code = parse_qs(urlparse(authz.headers["location"]).query)["code"][0]
    tok = await client.post(
        "/oauth/token",
        data={
            "grant_type": "authorization_code",
            "client_id": client_id,
            "code": code,
            "redirect_uri": redirect,
            "code_verifier": verifier,
        },
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    assert tok.status_code == 200, tok.text
    return tok.json()["access_token"], org_id


@pytest.mark.asyncio
async def test_protocol_init_tools_token_rejection_tenant_isolation():
    async with db_context() as (sf, client):
        meta = await client.get("/.well-known/oauth-authorization-server")
        assert "S256" in meta.json()["code_challenge_methods_supported"]

        # Reject bad token
        bad = await client.post(
            "/mcp",
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
            headers={"Authorization": "Bearer not-a-token"},
        )
        assert bad.status_code == 401

        a_token, a_org = await _token_for(client, "a@example.com", "OrgA")
        b_token, b_org = await _token_for(client, "b@example.com", "OrgB")
        assert a_org != b_org

        init = await client.post(
            "/mcp",
            json={
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2025-06-18",
                    "capabilities": {},
                    "clientInfo": {"name": "protocol-test", "version": "1"},
                },
            },
            headers={"Authorization": f"Bearer {a_token}"},
        )
        assert init.status_code == 200
        assert init.json()["result"]["capabilities"]["tools"] is not None

        notified = await client.post(
            "/mcp",
            json={"jsonrpc": "2.0", "method": "notifications/initialized"},
            headers={"Authorization": f"Bearer {a_token}"},
        )
        assert notified.status_code == 202

        tools = await client.post(
            "/mcp",
            json={"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            headers={"Authorization": f"Bearer {a_token}"},
        )
        assert len(tools.json()["result"]["tools"]) == 16

        # Tenant isolation: A cannot see B's job
        create_b = await client.post(
            "/mcp",
            json={
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {
                    "name": "discover_website_catalog",
                    "arguments": {"url": "https://example.com/shop"},
                },
            },
            headers={"Authorization": f"Bearer {b_token}"},
        )
        # B may lack catalog scope if only monitoring — grant includes catalog.read
        assert create_b.status_code == 200
        job_id = create_b.json()["result"]["structuredContent"].get("job_id")
        assert job_id

        cross = await client.post(
            "/mcp",
            json={
                "jsonrpc": "2.0",
                "id": 4,
                "method": "tools/call",
                "params": {"name": "get_job_status", "arguments": {"job_id": job_id}},
            },
            headers={"Authorization": f"Bearer {a_token}"},
        )
        assert cross.json()["result"]["structuredContent"]["status"] == "error"
        assert cross.json()["result"]["structuredContent"]["error"] == "job_not_found"

        # Scope isolation: export tool without export scope
        report = await client.post(
            "/mcp",
            json={
                "jsonrpc": "2.0",
                "id": 5,
                "method": "tools/call",
                "params": {"name": "generate_optimization_drafts", "arguments": {"product_id": str(uuid.uuid4())}},
            },
            headers={"Authorization": f"Bearer {a_token}"},
        )
        assert report.json()["result"]["structuredContent"]["status"] == "forbidden"


@pytest.mark.asyncio
async def test_plain_initialize_without_auth_still_works():
    async with db_context() as (sf, client):
        init = await client.post(
            "/mcp",
            json={
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "x", "version": "0"}},
            },
        )
        assert init.status_code == 200
        assert "Mcp-Session-Id" in init.headers
