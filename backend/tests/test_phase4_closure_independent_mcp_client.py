"""CLOSE-006 — independent MCP Streamable HTTP client (no app.modules.mcp.protocol imports).

This client implements the public JSON-RPC + OAuth discovery sequence against the
running ASGI app using only httpx + authlib, mirroring MCP Inspector / official docs:
https://modelcontextprotocol.io/specification/2025-06-18/basic/transports
"""
from __future__ import annotations

import uuid
from urllib.parse import parse_qs, urlparse

import pytest
from authlib.oauth2.rfc7636 import create_s256_code_challenge

from tests.support_remediation import db_context, make_product, make_store

PROTOCOL = "2025-06-18"
MCP_HEADERS = {
    "Accept": "application/json, text/event-stream",
    "Content-Type": "application/json",
    "MCP-Protocol-Version": PROTOCOL,
}


class IndependentMcpClient:
    """Minimal independent Streamable HTTP MCP client."""

    def __init__(self, http, access_token: str):
        self.http = http
        self.access_token = access_token
        self.session_id = None

    def _headers(self):
        h = {
            **MCP_HEADERS,
            "Authorization": f"Bearer {self.access_token}",
        }
        if self.session_id:
            h["Mcp-Session-Id"] = self.session_id
        return h

    async def request(self, method: str, params=None, *, req_id=1, notification: bool = False):
        body = {"jsonrpc": "2.0", "method": method}
        if not notification:
            body["id"] = req_id
        if params is not None:
            body["params"] = params
        resp = await self.http.post("/mcp", json=body, headers=self._headers())
        sid = resp.headers.get("mcp-session-id") or resp.headers.get("Mcp-Session-Id")
        if sid:
            self.session_id = sid
        return resp


async def _oauth_access(client):
    reg = await client.post(
        "/v1/auth/register",
        json={
            "email": "independent-mcp@example.com",
            "password": "Password123!",
            "full_name": "Independent",
            "org_name": "Independent Org",
        },
    )
    assert reg.status_code == 201, reg.text
    user_jwt = reg.json()["access_token"]
    org_id = reg.json()["org_id"]
    redirect = "http://127.0.0.1/callback"
    dcr = await client.post(
        "/oauth/register",
        json={"client_name": "Inspector-like", "redirect_uris": [redirect], "token_endpoint_auth_method": "none"},
    )
    client_id = dcr.json()["client_id"]
    verifier = "verifier-independent-abcdefghijklmnopqrstuvwxyz"
    challenge = create_s256_code_challenge(verifier)
    authz = await client.post(
        "/oauth/authorize",
        data={
            "response_type": "code",
            "client_id": client_id,
            "redirect_uri": redirect,
            "scope": (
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
    return tok.json()["access_token"], uuid.UUID(str(org_id))


@pytest.mark.asyncio
async def test_independent_mcp_client_full_sequence():
    async with db_context() as (sf, client):
        # OAuth resource discovery
        as_meta = await client.get("/.well-known/oauth-authorization-server")
        assert as_meta.status_code == 200
        assert as_meta.json()["authorization_endpoint"].endswith("/oauth/authorize")
        prm = await client.get("/.well-known/oauth-protected-resource")
        assert prm.status_code == 200
        assert prm.json()["resource"].endswith("/mcp")

        access, org_id = await _oauth_access(client)
        store = await make_store(sf, org_id)
        await make_product(sf, org_id, store, sku="IND-1")
        mcp = IndependentMcpClient(client, access)

        # Authentication challenge without token
        unauth = await client.post(
            "/mcp",
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
            headers={**MCP_HEADERS},
        )
        assert unauth.status_code == 401
        assert "WWW-Authenticate" in unauth.headers

        # Initialization + version negotiation
        init = await mcp.request(
            "initialize",
            {
                "protocolVersion": PROTOCOL,
                "capabilities": {},
                "clientInfo": {"name": "independent-shelfwise-client", "version": "1.0.0"},
            },
            req_id=1,
        )
        assert init.status_code == 200, init.text
        assert init.headers.get("content-type", "").startswith("application/json")
        body = init.json()
        assert body["result"]["protocolVersion"] == PROTOCOL
        assert body["result"]["capabilities"]["tools"] is not None
        assert mcp.session_id

        # initialized notification → 202
        notified = await mcp.request("notifications/initialized", notification=True)
        assert notified.status_code == 202

        # Tool listing
        listed = await mcp.request("tools/list", {}, req_id=2)
        assert listed.status_code == 200
        tools = listed.json()["result"]["tools"]
        assert len(tools) == 16
        assert all("inputSchema" in t and "annotations" in t for t in tools)

        # Structured tool invocation
        overview = await mcp.request(
            "tools/call",
            {"name": "get_workspace_overview", "arguments": {}},
            req_id=3,
        )
        assert overview.status_code == 200
        result = overview.json()["result"]
        assert "content" in result and result["content"][0]["type"] == "text"
        assert "structuredContent" in result
        assert result["structuredContent"]["status"] == "ok"
        assert result["structuredContent"]["data"]["product_count"] >= 1

        # Long-running job acknowledgement
        audit = await mcp.request(
            "tools/call",
            {
                "name": "run_catalog_audit",
                "arguments": {
                    "product_ids": [
                        # use listed product via another tool
                    ]
                },
            },
            req_id=4,
        )
        # Empty product_ids should error (bounded scope) — verify invalid input handling
        assert audit.status_code == 200
        assert audit.json()["result"]["structuredContent"]["status"] == "error"

        listed_products = await mcp.request(
            "tools/call",
            {"name": "list_catalog_products", "arguments": {"limit": 1}},
            req_id=5,
        )
        pid = listed_products.json()["result"]["structuredContent"]["data"]["products"][0]["product_id"]
        queued = await mcp.request(
            "tools/call",
            {"name": "run_catalog_audit", "arguments": {"product_ids": [pid]}},
            req_id=6,
        )
        sc = queued.json()["result"]["structuredContent"]
        assert sc["status"] == "accepted"
        assert sc["job_id"]

        status = await mcp.request(
            "tools/call",
            {"name": "get_job_status", "arguments": {"job_id": sc["job_id"]}},
            req_id=7,
        )
        assert status.json()["result"]["structuredContent"]["status"] == "ok"

        # Unsupported method
        bad_method = await mcp.request("resources/list", {}, req_id=8)
        assert bad_method.status_code == 404
        assert bad_method.json()["error"]["code"] == -32601

        # Lookalike origin rejected
        evil = await client.post(
            "/mcp",
            json={"jsonrpc": "2.0", "id": 9, "method": "ping"},
            headers={**mcp._headers(), "Origin": "https://claude.ai.attacker.test"},
        )
        assert evil.status_code == 403
