"""CLOSE-001/002 — MCP async tools must dispatch, execute, and persist real results."""
from __future__ import annotations

import json
import uuid
from urllib.parse import parse_qs, urlparse

import pytest
from authlib.oauth2.rfc7636 import create_s256_code_challenge

from app.core.queue import queue_service
from app.modules.jobs.handlers import get_handler
from app.modules.jobs.models import DurableJob
from app.worker import process_durable_job
from tests.support_remediation import db_context, make_product, make_store


async def _mcp_access(client, *, email: str = "closure-jobs@example.com"):
    reg = await client.post(
        "/v1/auth/register",
        json={
            "email": email,
            "password": "Password123!",
            "full_name": "Closure User",
            "org_name": "Closure Org",
        },
    )
    assert reg.status_code == 201, reg.text
    user_jwt = reg.json()["access_token"]
    org_id = reg.json()["org_id"]
    redirect = "http://127.0.0.1/callback"
    dcr = await client.post(
        "/oauth/register",
        json={
            "client_name": "Claude",
            "redirect_uris": [redirect],
            "token_endpoint_auth_method": "none",
        },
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
    assert tok.status_code == 200, tok.text
    return tok.json()["access_token"], uuid.UUID(str(org_id))


async def _call(client, access, name, arguments=None):
    resp = await client.post(
        "/mcp",
        json={
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": name, "arguments": arguments or {}},
        },
        headers={"Authorization": f"Bearer {access}"},
    )
    assert resp.status_code == 200, resp.text
    return resp.json()["result"]["structuredContent"]


async def _drain_durable_jobs(session_factory, *, limit: int = 20) -> int:
    """Process locally queued durable job envelopes through the real worker path."""
    processed = 0
    for _ in range(limit):
        messages = queue_service.poll_import_messages(max_messages=1, wait_time_seconds=0)
        if not messages:
            break
        msg = messages[0]
        body = json.loads(msg.get("Body") or "{}")
        if not body.get("durable_job_id"):
            continue
        ok = await process_durable_job(body, msg.get("ReceiptHandle", ""), session_factory)
        if ok:
            processed += 1
    return processed


@pytest.mark.asyncio
async def test_catalog_audit_mcp_dispatch_worker_persists_result():
    async with db_context() as (sf, client):
        access, org_id = await _mcp_access(client, email="audit-exec@example.com")
        store = await make_store(sf, org_id)
        product = await make_product(sf, org_id, store, sku="AUDIT-EXEC-1")

        accepted = await _call(
            client,
            access,
            "run_catalog_audit",
            {"product_ids": [str(product["product_id"])], "store_id": str(store)},
        )
        assert accepted["status"] == "accepted"
        job_id = accepted["job_id"]
        assert job_id
        assert accepted["data"]["dispatch_failed"] is False

        processed = await _drain_durable_jobs(sf)
        assert processed >= 1

        status = await _call(client, access, "get_job_status", {"job_id": job_id})
        assert status["status"] == "ok"
        assert status["data"]["status"] == "COMPLETED"
        assert status["data"]["audit_run_id"]
        assert status["data"]["result_summary"]["evaluated_products"] >= 1

        results = await _call(
            client,
            access,
            "get_catalog_audit_results",
            {"audit_run_id": status["data"]["audit_run_id"]},
        )
        assert results["status"] == "ok"
        assert results["data"]["audit_run_id"] == status["data"]["audit_run_id"]


@pytest.mark.asyncio
async def test_audit_rejects_invalid_product_ids_without_expanding():
    async with db_context() as (sf, client):
        access, _ = await _mcp_access(client, email="audit-reject@example.com")
        bad = await _call(
            client,
            access,
            "run_catalog_audit",
            {"product_ids": ["not-a-uuid"]},
        )
        assert bad["status"] == "error"
        assert bad["error"] == "invalid_product_ids"

        missing = await _call(
            client,
            access,
            "run_catalog_audit",
            {"product_ids": ["00000000-0000-0000-0000-000000000099"]},
        )
        assert missing["status"] == "error"
        assert missing["error"] == "products_not_found"

        unbounded = await _call(client, access, "run_catalog_audit", {})
        assert unbounded["status"] == "error"
        assert unbounded["error"] == "bounded_scope_required"


@pytest.mark.asyncio
async def test_ai_generation_and_export_handlers_execute(monkeypatch):
    from app.modules.generation.adapters import factory as adapter_factory
    from app.modules.generation.adapters.mock_adapter import MockLLMAdapter

    monkeypatch.setattr(adapter_factory, "get_llm_adapter", lambda **kwargs: MockLLMAdapter())

    async with db_context() as (sf, client):
        access, org_id = await _mcp_access(client, email="gen-export@example.com")
        store = await make_store(sf, org_id)
        product = await make_product(
            sf,
            org_id,
            store,
            sku="GEN-EXEC-1",
            snapshot={
                "sku": "GEN-EXEC-1",
                "title": "basic item",
                "description": "short",
                "brand": "Acme",
                "model": "X1",
            },
        )

        # Audit first so generation has issue context (optional; unaudited still eligible)
        audit_accepted = await _call(
            client,
            access,
            "run_catalog_audit",
            {"product_ids": [str(product["product_id"])]},
        )
        await _drain_durable_jobs(sf)
        audit_status = await _call(
            client, access, "get_job_status", {"job_id": audit_accepted["job_id"]}
        )
        assert audit_status["data"]["status"] == "COMPLETED"
        audit_run_id = audit_status["data"]["audit_run_id"]

        gen = await _call(
            client,
            access,
            "generate_optimization_drafts",
            {"product_id": str(product["product_id"]), "force_regenerate": True},
        )
        assert gen["status"] == "accepted"
        assert await _drain_durable_jobs(sf) >= 1
        gen_status = await _call(client, access, "get_job_status", {"job_id": gen["job_id"]})
        assert gen_status["data"]["status"] in ("COMPLETED", "PARTIAL_SUCCESS")
        summary = gen_status["data"]["result_summary"]
        assert "suggestion_ids" in summary
        assert summary.get("human_approval_required") is True

        export = await _call(
            client,
            access,
            "generate_catalog_report",
            {"format": "pdf", "audit_run_id": audit_run_id},
        )
        assert export["status"] == "accepted"
        assert await _drain_durable_jobs(sf) >= 1
        export_status = await _call(
            client, access, "get_job_status", {"job_id": export["job_id"]}
        )
        assert export_status["data"]["status"] == "COMPLETED"
        assert export_status["data"]["result_summary"]["export_id"]
        assert export_status["data"]["secure_report_access"] is True
        assert export_status["data"]["report_download_path"].startswith("/v1/exports/")


@pytest.mark.asyncio
async def test_discovery_creates_session_and_dispatches_job(monkeypatch):
    from app.modules.acquisition import discovery as discovery_mod

    async def _fake_run(db, *, org_id, discovery_id):
        from app.modules.acquisition.models import DiscoverySession
        from sqlalchemy import select

        session = (
            await db.execute(
                select(DiscoverySession).where(
                    DiscoverySession.id == discovery_id, DiscoverySession.org_id == org_id
                )
            )
        ).scalar_one()
        session.status = "PREVIEW_READY"
        session.stats = {"counts": {"product": 2, "other": 1}}
        await db.commit()
        await db.refresh(session)
        return session

    monkeypatch.setattr(discovery_mod, "run_discovery", _fake_run)

    async with db_context() as (sf, client):
        access, _ = await _mcp_access(client, email="discovery-exec@example.com")
        accepted = await _call(
            client,
            access,
            "discover_website_catalog",
            {"url": "https://example.com/shop"},
        )
        assert accepted["status"] == "accepted"
        assert accepted["data"]["discovery_session_id"]
        assert accepted["job_id"]
        assert accepted["data"]["auto_import"] is False

        assert await _drain_durable_jobs(sf) >= 1
        status = await _call(client, access, "get_job_status", {"job_id": accepted["job_id"]})
        assert status["data"]["status"] == "COMPLETED"
        assert status["data"]["result_summary"]["discovery_session_id"]
        assert status["data"]["result_summary"]["candidate_counts"]["product"] == 2


@pytest.mark.asyncio
async def test_unregistered_job_type_fails_not_fake_completed():
    async with db_context() as (sf, client):
        access, org_id = await _mcp_access(client, email="unsupported@example.com")
        from app.modules.jobs import service as jobs

        # MONITORING is listed in JOB_TYPES but has no registered handler.
        async with sf() as db:
            job = await jobs.create_job(
                db,
                org_id=org_id,
                job_type="MONITORING",
                payload={"source": "test"},
                created_by="test",
                enqueue=True,
            )
            job_id = job.id

        assert get_handler("MONITORING") is None
        assert await _drain_durable_jobs(sf) >= 1

        status = await _call(client, access, "get_job_status", {"job_id": str(job_id)})
        assert status["data"]["status"] == "FAILED"
        assert status["data"]["error_code"] == "UNSUPPORTED_HANDLER"


@pytest.mark.asyncio
async def test_handlers_registered_for_four_mcp_ops():
    assert get_handler("WEBSITE_DISCOVERY") is not None
    assert get_handler("CATALOG_AUDIT") is not None
    assert get_handler("AI_GENERATION") is not None
    assert get_handler("EXPORT") is not None
