"""Website / sitemap / collection discovery service (SW-016, SW-017).

Flow: validate seed (SSRF + domain policy) -> discover (sitemap/robots/HTML/collection pagination, all through the
pinned bounded fetcher with a domain allowlist) -> classify -> persist preview -> user confirms -> URL import jobs.
Nothing is imported or mutated until ``confirm_discovery``.
"""
from __future__ import annotations

import logging
import re
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Sequence
from urllib.parse import urlsplit

from fastapi import HTTPException, status
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.acquisition.domain import (
    DomainPolicyError,
    RobotsRules,
    build_allowlist,
    classify_url,
    extract_same_domain_links,
    find_next_page_link,
    normalize_discovered_url,
    url_fingerprint,
    url_in_allowlist,
)
from app.modules.acquisition.models import DiscoveredUrl, DiscoverySession
from app.modules.acquisition.sitemap import collect_sitemap_urls
from app.modules.catalog.url_ingestion.fetcher import FetchError, SafeHttpFetcher
from app.modules.catalog.url_ingestion.ssrf import SSRFSecurityError, SSRFValidator
from app.modules.identity.tenancy import is_unset_store_id, require_optional_store_for_org
from app.modules.jobs import service as job_service

logger = logging.getLogger("acquisition.discovery")

DEFAULT_MAX_URLS = 2000
HARD_MAX_URLS = 10_000
DEFAULT_COLLECTION_MAX_PAGES = 20
HARD_COLLECTION_MAX_PAGES = 50
HTML_FALLBACK_PAGES = 10
CONFIRM_MAX_URLS = 1000
IMPORT_BATCH_SIZE = 20

_JOB_TYPE_BY_KIND = {
    "website": "WEBSITE_DISCOVERY",
    "sitemap": "SITEMAP_INGESTION",
    "collection": "COLLECTION_INGESTION",
}
HTML_TYPES = ("text/html", "application/xhtml+xml")


async def _fetch_html(url: str, allowed_hosts: List[str]) -> str:
    res = await SafeHttpFetcher.fetch_resource(
        url,
        allowed_content_types=HTML_TYPES,
        max_bytes=SafeHttpFetcher.MAX_BYTES,
        allowed_hosts=allowed_hosts,
        accept="text/html,application/xhtml+xml;q=0.9,*/*;q=0.5",
    )
    return res.content.decode("utf-8", errors="replace")


async def _fetch_robots(origin: str, allowed_hosts: List[str]) -> Optional[str]:
    try:
        res = await SafeHttpFetcher.fetch_resource(
            f"{origin}/robots.txt",
            allowed_content_types=("text/plain", "text/html", "octet-stream"),
            max_bytes=512 * 1024,
            allowed_hosts=allowed_hosts,
        )
        return res.content.decode("utf-8", errors="replace")
    except Exception as exc:  # robots is advisory: absence/failure never blocks discovery
        logger.info("robots.txt unavailable: %s", exc)
        return None


async def collect_collection_urls(
    collection_url: str,
    allowed_hosts: List[str],
    *,
    max_pages: int = DEFAULT_COLLECTION_MAX_PAGES,
    max_urls: int = DEFAULT_MAX_URLS,
    html_fetcher=None,
) -> Dict[str, Any]:
    """Paginate a collection/category page (``rel=next`` or ``?page=N``). Bounded; reports completeness."""
    fetch = html_fetcher or (lambda u: _fetch_html(u, allowed_hosts))
    max_pages = max(1, min(int(max_pages), HARD_COLLECTION_MAX_PAGES))
    found: Dict[str, str] = {}  # url -> source page
    errors: List[Dict[str, str]] = []
    pages = 0
    complete = False
    truncated = False
    visited = set()
    next_url: Optional[str] = collection_url
    page_no = 1
    while next_url and pages < max_pages:
        if next_url in visited:
            complete = True
            break
        visited.add(next_url)
        if not url_in_allowlist(next_url, allowed_hosts):
            errors.append({"url": next_url, "error_code": "DOMAIN_ESCAPE", "message": "Pagination link outside allowed domains"})
            break
        try:
            html = await fetch(next_url)
        except FetchError as exc:
            if exc.code == "HTTP_404_NOT_FOUND" and pages > 0:
                complete = True  # walked past the last page
            else:
                errors.append({"url": next_url, "error_code": exc.code, "message": exc.message})
            break
        except Exception as exc:
            errors.append({"url": next_url, "error_code": str(getattr(exc, "code", "FETCH_FAILED")), "message": str(exc)[:300]})
            break
        pages += 1
        links = extract_same_domain_links(html, next_url, allowed_hosts)
        new_links = [l for l in links if l not in found]
        # Only product-ish links drive the "did this page add anything" test
        probe = set()
        new_product_links = []
        for l in new_links:
            cls, _r, _n = classify_url(l, seen_normalized=probe)
            if cls == "product":
                new_product_links.append(l)
        for l in new_links:
            found[l] = next_url
            if len(found) >= max_urls:
                truncated = True
                break
        if truncated:
            break
        if page_no > 1 and not new_product_links:
            complete = True
            break
        hinted = find_next_page_link(html, next_url, allowed_hosts)
        page_no += 1
        if hinted:
            next_url = hinted
        else:
            base = collection_url.split("#", 1)[0]
            base_no_page = re.sub(r"([?&])page=\d+&?", r"\1", base).rstrip("?&")
            sep = "&" if "?" in base_no_page else "?"
            next_url = f"{base_no_page}{sep}page={page_no}"
    else:
        if next_url and pages >= max_pages:
            truncated = True
    return {
        "urls": list(found.items()),
        "pages_fetched": pages,
        "pagination_complete": complete and not truncated,
        "truncated": truncated,
        "errors": errors,
    }


async def create_discovery(
    db: AsyncSession,
    *,
    org_id: uuid.UUID,
    seed_url: str,
    source_kind: str = "website",
    store_id: Optional[uuid.UUID] = None,
    options: Optional[Dict[str, Any]] = None,
    created_by: Optional[str] = None,
    data_source_id: Optional[uuid.UUID] = None,
    enqueue: bool = True,
    idempotency_key: Optional[str] = None,
) -> DiscoverySession:
    if source_kind not in _JOB_TYPE_BY_KIND:
        raise HTTPException(status_code=400, detail=f"source_kind must be one of {sorted(_JOB_TYPE_BY_KIND)}")
    try:
        allowed = build_allowlist(seed_url)
        normalized_seed, _ip = SSRFValidator.validate_url(seed_url)
    except DomainPolicyError as exc:
        raise HTTPException(status_code=400, detail={"error_code": exc.code, "message": exc.message}) from exc
    except SSRFSecurityError as exc:
        raise HTTPException(status_code=400, detail={"error_code": exc.code, "message": exc.message}) from exc

    await require_optional_store_for_org(db, org_id, store_id)
    if is_unset_store_id(store_id):
        store_id = None

    opts = dict(options or {})
    opts["max_urls"] = max(1, min(int(opts.get("max_urls") or DEFAULT_MAX_URLS), HARD_MAX_URLS))
    seed_host = (urlsplit(normalized_seed).hostname or "").lower()

    session = DiscoverySession(
        id=uuid.uuid4(),
        org_id=org_id,
        store_id=store_id,
        data_source_id=data_source_id,
        source_kind=source_kind,
        seed_url=normalized_seed,
        seed_host=seed_host,
        allowed_hosts=allowed,
        options=opts,
        status="QUEUED",
        stats={},
        created_by=created_by,
        import_ids=[],
    )
    db.add(session)
    await db.commit()
    await db.refresh(session)

    if enqueue:
        job = await job_service.create_job(
            db,
            org_id=org_id,
            job_type=_JOB_TYPE_BY_KIND[source_kind],
            payload={"discovery_id": str(session.id), "seed_url": normalized_seed},
            store_id=store_id,
            progress_total=1,
            created_by=created_by,
            idempotency_key=idempotency_key,
            enqueue=True,
        )
        session.durable_job_id = job.id
        await db.commit()
        await db.refresh(session)
    return session


async def get_discovery(db: AsyncSession, *, org_id: uuid.UUID, discovery_id: uuid.UUID) -> DiscoverySession:
    res = await db.execute(
        select(DiscoverySession).where(DiscoverySession.id == discovery_id, DiscoverySession.org_id == org_id)
    )
    row = res.scalar_one_or_none()
    if not row:
        raise HTTPException(status_code=404, detail="Discovery session not found")
    return row


async def run_discovery(db: AsyncSession, *, org_id: uuid.UUID, discovery_id: uuid.UUID) -> DiscoverySession:
    """Execute discovery for a QUEUED/FAILED session (atomic claim => safe against double delivery)."""
    claim = await db.execute(
        update(DiscoverySession)
        .where(
            DiscoverySession.id == discovery_id,
            DiscoverySession.org_id == org_id,
            DiscoverySession.status.in_(("QUEUED", "FAILED")),
        )
        .values(status="DISCOVERING", error_code=None, error_message=None)
    )
    await db.commit()
    session = await get_discovery(db, org_id=org_id, discovery_id=discovery_id)
    if claim.rowcount == 0:
        return session  # someone else is running / already finished

    opts = session.options or {}
    max_urls = int(opts.get("max_urls") or DEFAULT_MAX_URLS)
    exclude = list(opts.get("exclude_patterns") or [])
    allowed = list(session.allowed_hosts or [])
    parts = urlsplit(session.seed_url)
    origin = f"{parts.scheme}://{parts.netloc}"

    raw: List[Dict[str, Any]] = []  # {url, lastmod, source}
    stats: Dict[str, Any] = {"errors": [], "sitemaps_fetched": [], "rejected_offdomain": 0, "truncated": False}
    robots: Optional[RobotsRules] = None

    try:
        if session.source_kind == "collection":
            coll = await collect_collection_urls(
                session.seed_url,
                allowed,
                max_pages=int(opts.get("max_pages") or DEFAULT_COLLECTION_MAX_PAGES),
                max_urls=max_urls,
            )
            for url, _page in coll["urls"]:
                raw.append({"url": url, "lastmod": None, "source": "collection"})
            stats.update(
                pages_fetched=coll["pages_fetched"],
                pagination_complete=coll["pagination_complete"],
                truncated=coll["truncated"],
            )
            stats["errors"].extend(coll["errors"])
        else:
            robots_text = await _fetch_robots(origin, allowed)
            robots_sitemaps: List[str] = []
            if robots_text is not None:
                robots = RobotsRules.parse(robots_text)
                robots_sitemaps = [s for s in robots.sitemaps if url_in_allowlist(s, allowed)]
                stats["robots_found"] = True
                stats["robots_sitemaps_offdomain"] = len(robots.sitemaps) - len(robots_sitemaps)
            else:
                stats["robots_found"] = False
            sm = await collect_sitemap_urls(
                session.seed_url,
                allowed,
                explicit_sitemap_url=session.seed_url if session.source_kind == "sitemap" else None,
                robots_sitemaps=robots_sitemaps,
                max_urls=max_urls,
            )
            stats["sitemaps_fetched"] = sm.sitemaps_fetched
            stats["rejected_offdomain"] = sm.rejected_offdomain
            stats["truncated"] = bool(sm.truncated)
            stats["errors"].extend(sm.errors)
            for e in sm.entries:
                raw.append({"url": e.loc, "lastmod": e.lastmod, "source": "sitemap"})

            if not raw and session.source_kind == "website":
                # HTML fallback: seed page + a bounded number of category pages
                html_urls = await _html_fallback(session.seed_url, allowed, max_urls, stats)
                for u in html_urls:
                    raw.append({"url": u, "lastmod": None, "source": "html"})
    except Exception as exc:
        logger.exception("Discovery %s failed", discovery_id)
        return await _fail(db, session, str(getattr(exc, "code", "DISCOVERY_FAILED")), str(exc)[:1900], stats)

    # classify
    seen: set = set()
    rows: List[DiscoveredUrl] = []
    counts: Dict[str, int] = {c: 0 for c in ("product", "category", "non_product", "duplicate", "excluded", "uncertain")}
    for item in raw[:max_urls]:
        url = item["url"]
        if not url_in_allowlist(url, allowed):
            stats["rejected_offdomain"] += 1
            continue
        cls, reason, normalized = classify_url(url, seen_normalized=seen, robots=robots, exclude_patterns=exclude, source=item["source"])
        counts[cls] += 1
        rows.append(
            DiscoveredUrl(
                id=uuid.uuid4(),
                org_id=org_id,
                discovery_id=session.id,
                data_source_id=session.data_source_id,
                url=url[:2048],
                normalized_url=normalized[:2048],
                classification=cls,
                reason=reason[:255],
                source=item["source"],
                lastmod=item.get("lastmod"),
                fingerprint=url_fingerprint(normalized, item.get("lastmod")),
                selected=(cls == "product"),
            )
        )
    # unique (discovery_id, url): exact repeated <loc> entries collapse; canonical duplicates stay visible
    unique_rows: Dict[str, DiscoveredUrl] = {}
    dup_extra = 0
    for r in rows:
        key = r.url
        if key in unique_rows:
            dup_extra += 1
            continue
        unique_rows[key] = r
    for r in unique_rows.values():
        db.add(r)

    stats["counts"] = counts
    stats["total_discovered"] = len(unique_rows)
    stats["duplicates_collapsed"] = dup_extra
    stats["errors"] = stats["errors"][:50]

    if not unique_rows:
        code = (stats["errors"][0]["error_code"] if stats["errors"] else "NO_URLS_FOUND")
        msg = (stats["errors"][0]["message"] if stats["errors"] else "No URLs were discovered for this seed.")
        return await _fail(db, session, code, msg, stats)

    session.stats = stats
    session.status = "PREVIEW_READY"
    session.completed_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(session)
    return session


async def _html_fallback(seed_url: str, allowed: List[str], max_urls: int, stats: Dict[str, Any]) -> List[str]:
    urls: List[str] = []
    seen: set = set()
    try:
        html = await _fetch_html(seed_url, allowed)
    except Exception as exc:
        stats["errors"].append({"url": seed_url, "error_code": str(getattr(exc, "code", "FETCH_FAILED")), "message": str(exc)[:300]})
        return urls
    links = extract_same_domain_links(html, seed_url, allowed)
    for l in links:
        if l not in seen:
            seen.add(l)
            urls.append(l)
    pages = 1
    probe: set = set()
    categories = []
    for l in links:
        cls, _r, _n = classify_url(l, seen_normalized=probe)
        if cls == "category":
            categories.append(l)
    for cat in categories[: HTML_FALLBACK_PAGES - 1]:
        coll = await collect_collection_urls(cat, allowed, max_pages=3, max_urls=max_urls)
        pages += coll["pages_fetched"]
        stats["errors"].extend(coll["errors"])
        for u, _p in coll["urls"]:
            if u not in seen:
                seen.add(u)
                urls.append(u)
        if len(urls) >= max_urls:
            stats["truncated"] = True
            break
    stats["html_fallback_pages"] = pages
    return urls[:max_urls]


async def _fail(db: AsyncSession, session: DiscoverySession, code: str, message: str, stats: Dict[str, Any]) -> DiscoverySession:
    org_id, discovery_id = session.org_id, session.id  # read before rollback expires the instance
    await db.rollback()
    session = await get_discovery(db, org_id=org_id, discovery_id=discovery_id)
    session.status = "FAILED"
    session.error_code = (code or "DISCOVERY_FAILED")[:100]
    session.error_message = message[:2000]
    session.stats = stats
    session.completed_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(session)
    return session


async def list_discovery_urls(
    db: AsyncSession,
    *,
    org_id: uuid.UUID,
    discovery_id: uuid.UUID,
    classification: Optional[str] = None,
    limit: int = 100,
    offset: int = 0,
):
    await get_discovery(db, org_id=org_id, discovery_id=discovery_id)
    base = select(DiscoveredUrl).where(DiscoveredUrl.org_id == org_id, DiscoveredUrl.discovery_id == discovery_id)
    if classification:
        base = base.where(DiscoveredUrl.classification == classification)
    total = (await db.execute(select(func.count()).select_from(base.subquery()))).scalar_one()
    res = await db.execute(base.order_by(DiscoveredUrl.classification, DiscoveredUrl.normalized_url).limit(limit).offset(offset))
    return list(res.scalars().all()), int(total)


async def update_selection(
    db: AsyncSession,
    *,
    org_id: uuid.UUID,
    discovery_id: uuid.UUID,
    select_ids: Sequence[uuid.UUID] = (),
    deselect_ids: Sequence[uuid.UUID] = (),
    select_classification: Optional[str] = None,
) -> Dict[str, int]:
    session = await get_discovery(db, org_id=org_id, discovery_id=discovery_id)
    if session.status != "PREVIEW_READY":
        raise HTTPException(status_code=409, detail=f"Discovery is {session.status}; selection can only change in PREVIEW_READY")
    selectable = ("product", "uncertain")
    changed = 0
    if select_ids:
        r = await db.execute(
            update(DiscoveredUrl)
            .where(
                DiscoveredUrl.org_id == org_id,
                DiscoveredUrl.discovery_id == discovery_id,
                DiscoveredUrl.id.in_(list(select_ids)),
                DiscoveredUrl.classification.in_(selectable),
                DiscoveredUrl.import_id.is_(None),
            )
            .values(selected=True)
        )
        changed += r.rowcount or 0
    if deselect_ids:
        r = await db.execute(
            update(DiscoveredUrl)
            .where(
                DiscoveredUrl.org_id == org_id,
                DiscoveredUrl.discovery_id == discovery_id,
                DiscoveredUrl.id.in_(list(deselect_ids)),
            )
            .values(selected=False)
        )
        changed += r.rowcount or 0
    if select_classification:
        if select_classification not in selectable:
            raise HTTPException(status_code=400, detail=f"Only {selectable} URLs can be selected for import")
        r = await db.execute(
            update(DiscoveredUrl)
            .where(
                DiscoveredUrl.org_id == org_id,
                DiscoveredUrl.discovery_id == discovery_id,
                DiscoveredUrl.classification == select_classification,
                DiscoveredUrl.import_id.is_(None),
            )
            .values(selected=True)
        )
        changed += r.rowcount or 0
    await db.commit()
    sel = (
        await db.execute(
            select(func.count())
            .select_from(DiscoveredUrl)
            .where(DiscoveredUrl.org_id == org_id, DiscoveredUrl.discovery_id == discovery_id, DiscoveredUrl.selected.is_(True))
        )
    ).scalar_one()
    return {"changed": changed, "selected_total": int(sel)}


async def confirm_discovery(
    db: AsyncSession,
    *,
    org_id: uuid.UUID,
    discovery_id: uuid.UUID,
    run_audit: bool = True,
    created_by: Optional[str] = None,
) -> Dict[str, Any]:
    """Turn the selected preview rows into bounded URL-import batches (existing hardened URL ingestion path)."""
    from app.modules.catalog.service import create_url_import_job

    session = await get_discovery(db, org_id=org_id, discovery_id=discovery_id)
    if session.status not in ("PREVIEW_READY", "CONFIRMED"):
        raise HTTPException(status_code=409, detail=f"Discovery is {session.status}; cannot confirm")

    res = await db.execute(
        select(DiscoveredUrl)
        .where(
            DiscoveredUrl.org_id == org_id,
            DiscoveredUrl.discovery_id == discovery_id,
            DiscoveredUrl.selected.is_(True),
            DiscoveredUrl.import_id.is_(None),
            DiscoveredUrl.classification.in_(("product", "uncertain")),
        )
        .order_by(DiscoveredUrl.normalized_url)
        .limit(CONFIRM_MAX_URLS + 1)
    )
    rows = list(res.scalars().all())
    capped = len(rows) > CONFIRM_MAX_URLS
    rows = rows[:CONFIRM_MAX_URLS]
    allowed = list(session.allowed_hosts or [])

    skipped_offdomain = 0
    eligible: List[DiscoveredUrl] = []
    for r in rows:
        if not url_in_allowlist(r.url, allowed):  # defence in depth at the import boundary
            skipped_offdomain += 1
            r.selected = False
            continue
        eligible.append(r)

    import_ids: List[str] = list(session.import_ids or [])
    new_import_ids: List[uuid.UUID] = []
    for i in range(0, len(eligible), IMPORT_BATCH_SIZE):
        chunk = eligible[i : i + IMPORT_BATCH_SIZE]
        catalog_import, _items = await create_url_import_job(
            db=db,
            org_id=org_id,
            urls=[c.url for c in chunk],
            run_audit_after_import=run_audit,
            source_label=f"discovery:{session.id}",
            store_id=session.store_id,
        )
        for c in chunk:
            c.import_id = catalog_import.id
        new_import_ids.append(catalog_import.id)
        import_ids.append(str(catalog_import.id))

    session.import_ids = import_ids
    session.status = "CONFIRMED"
    session.confirmed_at = datetime.now(timezone.utc)
    await db.commit()
    return {
        "discovery_id": session.id,
        "import_ids": [str(x) for x in new_import_ids],
        "queued_urls": len(eligible),
        "skipped_offdomain": skipped_offdomain,
        "capped": capped,
        "status": session.status,
    }
