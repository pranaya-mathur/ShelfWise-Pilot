"""CLOSE-005 — all sixteen MCP tools execute authorized representative workflows."""
from __future__ import annotations

import uuid
from urllib.parse import parse_qs, urlparse

import pytest
from authlib.oauth2.rfc7636 import create_s256_code_challenge

from app.modules.mcp.tools import list_tools
from tests.support_remediation import db_context, make_product, make_store


async def _access(client, email="sixteen@example.com"):
    reg = await client.post(
        "/v1/auth/register",
        json={
            "email": email,
            "password": "Password123!",
            "full_name": "Sixteen",
            "org_name": "Sixteen Org",
        },
    )
    assert reg.status_code == 201
    user_jwt, org_id = reg.json()["access_token"], reg.json()["org_id"]
    redirect = "http://127.0.0.1/callback"
    dcr = await client.post(
        "/oauth/register",
        json={"client_name": "Claude", "redirect_uris": [redirect], "token_endpoint_auth_method": "none"},
    )
    client_id = dcr.json()["client_id"]
    verifier = "verifier-abcdefghijklmnopqrstuvwxyz0123456789"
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
    return tok.json()["access_token"], uuid.UUID(str(org_id))


async def _call(client, access, name, arguments=None):
    resp = await client.post(
        "/mcp",
        json={"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": arguments or {}}},
        headers={"Authorization": f"Bearer {access}"},
    )
    assert resp.status_code == 200, resp.text
    return resp.json()["result"]["structuredContent"]


@pytest.mark.asyncio
async def test_all_sixteen_tools_execute():
    assert len(list_tools()) == 16
    async with db_context() as (sf, client):
        access, org_id = await _access(client)
        store = await make_store(sf, org_id)
        product = await make_product(sf, org_id, store, sku="T16-1")
        pid = str(product["product_id"])

        overview = await _call(client, access, "get_workspace_overview")
        assert overview["status"] == "ok"
        assert overview["data"]["product_count"] >= 1
        assert "quotas" in overview["data"]

        listed = await _call(client, access, "list_catalog_products", {"limit": 5})
        assert listed["status"] == "ok"
        assert listed["data"]["products"][0]["product_id"]
        assert "product_title" in listed["data"]["products"][0]

        intel = await _call(client, access, "get_product_intelligence", {"product_id": pid})
        assert intel["status"] in ("ok", "unavailable", "error")

        audit = await _call(client, access, "run_catalog_audit", {"product_ids": [pid]})
        assert audit["status"] == "accepted"

        audit_results = await _call(client, access, "get_catalog_audit_results", {})
        assert audit_results["status"] in ("ok", "unavailable")

        seo = await _call(client, access, "get_seo_recommendations", {"product_id": pid})
        assert seo["status"] == "ok"

        bench = await _call(client, access, "get_competitor_benchmark", {"product_id": pid})
        assert bench["status"] in ("ok", "unavailable")

        visual = await _call(client, access, "get_visual_intelligence", {"product_id": pid})
        assert visual["status"] in ("ok", "unavailable")

        commercial = await _call(client, access, "get_commercial_performance", {"days": 7})
        assert commercial["status"] in ("ok", "unavailable")

        opps = await _call(client, access, "get_optimization_opportunities", {"limit": 10})
        assert opps["status"] == "ok"

        drafts = await _call(client, access, "generate_optimization_drafts", {"product_id": pid})
        assert drafts["status"] == "accepted"

        pending = await _call(client, access, "get_pending_reviews", {"limit": 10})
        assert pending["status"] == "ok"

        impact = await _call(client, access, "get_optimization_impact", {"product_id": pid})
        assert impact["status"] == "ok"

        report = await _call(client, access, "generate_catalog_report", {"format": "csv"})
        assert report["status"] == "accepted"

        discovery = await _call(
            client, access, "discover_website_catalog", {"url": "https://example.com/catalog"}
        )
        assert discovery["status"] == "accepted"
        assert discovery["data"]["discovery_session_id"]

        job = await _call(client, access, "get_job_status", {"job_id": audit["job_id"]})
        assert job["status"] == "ok"
        assert "result_summary" in job["data"]
