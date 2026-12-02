import asyncio
import json
import shutil
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import List, Optional

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from sqlalchemy import asc, desc, func, or_
from sqlalchemy.orm import Session
from sse_starlette.sse import EventSourceResponse

from app.config import EXPORTS_DIR, get_settings
from app.database import SessionLocal, get_db, init_db
from app.models import HtmlElement, Page, PageSnapshot, Scan, ScanLog, Subdomain
from app.reports.data_exporter import (
    generate_csv_export,
    generate_html_export,
    generate_json_export,
)
from app.reports.docx_exporter import generate_docx_report
from app.reports.pdf_exporter import generate_pdf_report, query_export_dataset
from app.schemas import (
    ExportPreviewOut,
    GlobalSearchOut,
    HtmlElementOut,
    HtmlIntelligenceOut,
    IntegrationStatusOut,
    PageDetailOut,
    PageSnapshotOut,
    PageSummaryOut,
    PaginatedElementsOut,
    PaginatedPagesOut,
    PaginatedSnapshotsOut,
    RescanSubdomainsRequest,
    ScanCreateRequest,
    ScanLogOut,
    ScanOut,
    SnapshotCompareItemOut,
    SnapshotCompareOut,
    SnapshotStartRequest,
    SnapshotStatsOut,
    SubdomainOut,
    TagCountOut,
)
from app.services.scan_manager import compute_scan_stats, scan_manager
from app.services.snapshot_manager import compute_snapshot_stats, snapshot_manager
from app.snapshots.diff import compute_visual_diff
from app.snapshots.exporter import generate_snapshots_pdf, generate_snapshots_zip
from app.snapshots.storage import SnapshotStorage
from app.utils.security import rate_limiter, validate_url_safety, verify_admin_token

settings = get_settings()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    scan_manager.reconcile_interrupted_scans()
    snapshot_manager.reconcile_interrupted_jobs()
    yield


app = FastAPI(
    title="Website & Subdomain Intelligence Extractor API",
    version="2.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list + ["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def security_and_rate_limit_middleware(request: Request, call_next):
    # 1. Request body size limit
    cl = request.headers.get("content-length")
    if cl and cl.isdigit() and int(cl) > settings.max_request_body_bytes:
        return JSONResponse(
            status_code=413,
            content={"detail": "Request payload exceeds maximum allowed size"},
        )

    # 2. Per-client sliding-window API rate limit (skip SSE & health)
    path = request.url.path
    if path.startswith("/api/") and path != "/api/health" and not path.endswith("/events"):
        client_ip = request.client.host if request.client else "local"
        allowed, retry_after = rate_limiter.check_and_record(
            client_ip, settings.api_rate_limit_rpm
        )
        if not allowed:
            return JSONResponse(
                status_code=429,
                headers={"Retry-After": str(retry_after)},
                content={"detail": "API rate limit exceeded. Please retry shortly."},
            )

    return await call_next(request)


def _scan_to_out(db: Session, scan: Scan) -> ScanOut:
    return ScanOut(
        id=scan.id,
        target_url=scan.target_url,
        root_domain=scan.root_domain,
        status=scan.status,
        current_phase=scan.current_phase,
        current_subdomain=scan.current_subdomain,
        current_page_url=scan.current_page_url,
        config=scan.config or {},
        error_message=scan.error_message,
        created_at=scan.created_at,
        started_at=scan.started_at,
        completed_at=scan.completed_at,
        updated_at=scan.updated_at,
        snapshot_status=scan.snapshot_status,
        snapshot_current_url=scan.snapshot_current_url,
        snapshot_current_viewport=scan.snapshot_current_viewport,
        last_snapshot_at=scan.last_snapshot_at,
        stats=compute_scan_stats(db, scan.id),
    )


def _parse_int_csv(val: Optional[str]) -> Optional[List[int]]:
    if not val or not val.strip():
        return None
    out: List[int] = []
    for part in val.split(","):
        part = part.strip()
        if part.isdigit():
            out.append(int(part))
    return out or None


def _parse_str_csv(val: Optional[str]) -> Optional[List[str]]:
    if not val or not val.strip():
        return None
    out = [p.strip().lower() for p in val.split(",") if p.strip()]
    return out or None


def _element_row_to_out(el: HtmlElement, page_url: str, page_title: Optional[str], hostname: str) -> HtmlElementOut:
    return HtmlElementOut(
        id=el.id,
        scan_id=el.scan_id,
        page_id=el.page_id,
        subdomain_id=el.subdomain_id,
        page_url=page_url,
        page_title=page_title,
        subdomain_hostname=hostname,
        tag_name=el.tag_name,
        text_content=el.text_content or "",
        raw_html=el.raw_html or "",
        attributes_json=el.attributes_json or {},
        html_id=el.html_id,
        css_classes=el.css_classes or [],
        parent_tag=el.parent_tag,
        parent_element_order=el.parent_element_order,
        parent_hierarchy=el.parent_hierarchy or [],
        children_info=el.children_info or [],
        xpath=el.xpath or "",
        dom_depth=el.dom_depth,
        element_order=el.element_order,
        visibility_status=el.visibility_status,
        extracted_at=el.extracted_at,
    )


@app.get("/api/health", response_model=IntegrationStatusOut)
def health_check():
    pw_ok = False
    try:
        import playwright  # noqa: F401
        pw_ok = True
    except Exception:
        pass
    return IntegrationStatusOut(
        securitytrails_configured=bool(settings.securitytrails_api_key.strip()),
        virustotal_configured=bool(settings.virustotal_api_key.strip()),
        amass_available=bool(shutil.which(settings.amass_path)),
        subfinder_available=bool(shutil.which(settings.subfinder_path)),
        playwright_available=pw_ok,
        auth_required=bool(settings.webintel_admin_token.strip()),
        ssrf_protection_enabled=not settings.allow_private_network_scans,
        snapshot_storage_backend=settings.snapshot_storage_backend,
    )


@app.post("/api/scans", response_model=ScanOut, dependencies=[Depends(verify_admin_token)])
def create_scan(payload: ScanCreateRequest, db: Session = Depends(get_db)):
    safe_ok, safe_err, _ = validate_url_safety(payload.target_url)
    if not safe_ok:
        raise HTTPException(status_code=400, detail=safe_err or "Target URL blocked by SSRF policy")

    scan_id = scan_manager.create_and_start_scan(payload.target_url, payload.config)
    scan = db.get(Scan, scan_id)
    if not scan:
        raise HTTPException(status_code=500, detail="Failed to initialize scan")
    return _scan_to_out(db, scan)


@app.get("/api/scans", response_model=List[ScanOut])
def list_scans(db: Session = Depends(get_db)):
    scans = db.query(Scan).order_by(desc(Scan.created_at)).limit(50).all()
    return [_scan_to_out(db, s) for s in scans]


@app.get("/api/scans/{scan_id}", response_model=ScanOut)
def get_scan(scan_id: str, db: Session = Depends(get_db)):
    scan = db.get(Scan, scan_id)
    if not scan:
        raise HTTPException(status_code=404, detail="Scan not found")
    return _scan_to_out(db, scan)


@app.delete("/api/scans/{scan_id}", dependencies=[Depends(verify_admin_token)])
def delete_scan(scan_id: str, db: Session = Depends(get_db)):
    scan_manager.stop_and_wait(scan_id, timeout=5.0)
    snapshot_manager.stop_and_wait(scan_id, timeout=5.0)
    scan = db.get(Scan, scan_id)
    if not scan:
        raise HTTPException(status_code=404, detail="Scan not found")
    db.delete(scan)
    db.commit()
    SnapshotStorage().delete_scan_snapshots(scan_id)
    return {"deleted": True, "scan_id": scan_id}


@app.post("/api/scans/{scan_id}/pause", dependencies=[Depends(verify_admin_token)])
def pause_scan(scan_id: str):
    if not scan_manager.pause_scan(scan_id):
        raise HTTPException(status_code=404, detail="Scan not found")
    return {"ok": True, "status": "paused"}


@app.post("/api/scans/{scan_id}/resume", dependencies=[Depends(verify_admin_token)])
def resume_scan(scan_id: str):
    if not scan_manager.resume_scan(scan_id):
        raise HTTPException(status_code=400, detail="Scan cannot be resumed")
    return {"ok": True, "status": "crawling"}


@app.post("/api/scans/{scan_id}/stop", dependencies=[Depends(verify_admin_token)])
def stop_scan(scan_id: str):
    if not scan_manager.stop_scan(scan_id):
        raise HTTPException(status_code=404, detail="Scan not found")
    return {"ok": True, "status": "stopped"}


@app.post("/api/scans/{scan_id}/retry-failed", dependencies=[Depends(verify_admin_token)])
def retry_failed_pages(scan_id: str):
    count = scan_manager.restart_failed_pages(scan_id)
    return {"ok": True, "requeued_pages": count}


@app.post("/api/scans/{scan_id}/rescan-subdomains", dependencies=[Depends(verify_admin_token)])
def rescan_selected_subdomains(scan_id: str, payload: RescanSubdomainsRequest):
    count = scan_manager.rescan_subdomains(scan_id, payload.subdomain_ids)
    return {"ok": True, "requeued_subdomains": count}


@app.get("/api/scans/{scan_id}/events")
async def scan_events(scan_id: str, request: Request):
    async def event_generator():
        try:
            while True:
                if await request.is_disconnected():
                    break
                with SessionLocal() as db:
                    scan = db.get(Scan, scan_id)
                    if not scan:
                        yield {"event": "error", "data": json.dumps({"detail": "Scan not found"})}
                        break
                    out = _scan_to_out(db, scan)
                    logs = (
                        db.query(ScanLog)
                        .filter(ScanLog.scan_id == scan_id)
                        .order_by(desc(ScanLog.id))
                        .limit(20)
                        .all()
                    )
                    payload = {
                        "scan": json.loads(out.model_dump_json()),
                        "logs": [
                            {
                                "id": l.id,
                                "level": l.level,
                                "phase": l.phase,
                                "message": l.message,
                                "created_at": l.created_at.isoformat(),
                            }
                            for l in reversed(logs)
                        ],
                    }
                    yield {"event": "progress", "data": json.dumps(payload)}
                    scan_done = scan.status in ("completed", "stopped", "failed", "paused")
                    snap_done = scan.snapshot_status not in ("queued", "capturing")
                    if scan_done and snap_done:
                        break
                await asyncio.sleep(1.0)
        except asyncio.CancelledError:
            return

    return EventSourceResponse(event_generator())


@app.get("/api/scans/{scan_id}/subdomains", response_model=List[SubdomainOut])
def list_subdomains(
    scan_id: str,
    status: Optional[str] = Query(default=None),
    search: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
):
    q = db.query(Subdomain).filter(Subdomain.scan_id == scan_id)
    if status and status != "all":
        q = q.filter(Subdomain.status == status)
    if search and search.strip():
        term = f"%{search.strip()}%"
        q = q.filter(Subdomain.hostname.ilike(term))
    subs = q.order_by(Subdomain.pages_crawled.desc(), Subdomain.hostname.asc()).all()
    return [SubdomainOut.model_validate(s) for s in subs]


@app.get("/api/scans/{scan_id}/pages", response_model=PaginatedPagesOut)
def list_pages(
    scan_id: str,
    subdomain_id: Optional[int] = Query(default=None),
    status: Optional[str] = Query(default=None),
    search: Optional[str] = Query(default=None),
    sort_by: str = Query(default="id"),
    sort_dir: str = Query(default="asc"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=200),
    db: Session = Depends(get_db),
):
    q = (
        db.query(Page, Subdomain.hostname)
        .join(Subdomain, Page.subdomain_id == Subdomain.id)
        .filter(Page.scan_id == scan_id)
    )

    if subdomain_id is not None:
        q = q.filter(Page.subdomain_id == subdomain_id)
    if status and status != "all":
        q = q.filter(Page.status == status)
    if search and search.strip():
        term = f"%{search.strip()}%"
        q = q.filter(
            or_(
                Page.title.ilike(term),
                Page.url.ilike(term),
                Page.raw_text.ilike(term),
            )
        )

    sort_col_map = {
        "id": Page.id,
        "title": Page.title,
        "url": Page.url,
        "http_status_code": Page.http_status_code,
        "word_count": Page.word_count,
        "char_count": Page.char_count,
        "html_elements_count": Page.html_elements_count,
        "status": Page.status,
    }
    sort_col = sort_col_map.get(sort_by, Page.id)
    order_expr = desc(sort_col) if sort_dir.lower() == "desc" else asc(sort_col)

    total = q.count()
    rows = q.order_by(order_expr).offset((page - 1) * page_size).limit(page_size).all()
    total_pages = max(1, (total + page_size - 1) // page_size)

    items = [
        PageSummaryOut(
            id=p.id,
            scan_id=p.scan_id,
            subdomain_id=p.subdomain_id,
            subdomain_hostname=hostname,
            url=p.url,
            normalized_url=p.normalized_url,
            canonical_url=p.canonical_url,
            final_url=p.final_url,
            status=p.status,
            http_status_code=p.http_status_code,
            title=p.title,
            word_count=p.word_count,
            char_count=p.char_count,
            html_elements_count=p.html_elements_count,
            hidden_elements_count=p.hidden_elements_count,
            internal_links_count=p.internal_links_count,
            external_links_count=p.external_links_count,
            depth=p.depth,
            discovery_source=p.discovery_source,
            render_method=p.render_method,
            error_message=p.error_message,
            extracted_at=p.extracted_at,
        )
        for p, hostname in rows
    ]

    return PaginatedPagesOut(
        items=items,
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
    )


@app.get("/api/scans/{scan_id}/pages/{page_id}", response_model=PageDetailOut)
def get_page_detail(scan_id: str, page_id: int, db: Session = Depends(get_db)):
    row = (
        db.query(Page, Subdomain.hostname)
        .join(Subdomain, Page.subdomain_id == Subdomain.id)
        .filter(Page.scan_id == scan_id, Page.id == page_id)
        .first()
    )
    if not row:
        raise HTTPException(status_code=404, detail="Page not found")
    p, hostname = row
    return PageDetailOut(
        id=p.id,
        scan_id=p.scan_id,
        subdomain_id=p.subdomain_id,
        subdomain_hostname=hostname,
        url=p.url,
        normalized_url=p.normalized_url,
        canonical_url=p.canonical_url,
        final_url=p.final_url,
        status=p.status,
        http_status_code=p.http_status_code,
        content_type=p.content_type,
        title=p.title,
        meta_title=p.meta_title,
        meta_description=p.meta_description,
        meta_keywords=p.meta_keywords,
        og_metadata=p.og_metadata or {},
        structured_data_jsonld=p.structured_data_jsonld or [],
        breadcrumbs=p.breadcrumbs or [],
        structured_content=p.structured_content or {},
        raw_text=p.raw_text or "",
        raw_text_with_chrome=p.raw_text_with_chrome or "",
        raw_html_snapshot=p.raw_html_snapshot or "",
        iframe_contents=p.iframe_contents or [],
        internal_links=p.internal_links or [],
        external_links=p.external_links or [],
        image_urls=p.image_urls or [],
        document_links=p.document_links or [],
        word_count=p.word_count,
        char_count=p.char_count,
        html_elements_count=p.html_elements_count,
        hidden_elements_count=p.hidden_elements_count,
        internal_links_count=p.internal_links_count,
        external_links_count=p.external_links_count,
        depth=p.depth,
        discovery_source=p.discovery_source,
        render_method=p.render_method,
        error_message=p.error_message,
        extracted_at=p.extracted_at,
    )


@app.get("/api/scans/{scan_id}/pages/{page_id}/html")
def download_page_html_snapshot(scan_id: str, page_id: int, db: Session = Depends(get_db)):
    page = db.query(Page).filter(Page.scan_id == scan_id, Page.id == page_id).first()
    if not page:
        raise HTTPException(status_code=404, detail="Page not found")
    snap = page.raw_html_snapshot or f"<!-- No raw HTML snapshot stored for {page.url} -->"
    return Response(
        content=snap,
        media_type="text/html; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="page_{page.id}_snapshot.html"',
            "X-Content-Type-Options": "nosniff",
        },
    )


@app.get("/api/scans/{scan_id}/html-intelligence", response_model=HtmlIntelligenceOut)
def get_html_intelligence(
    scan_id: str,
    subdomain_id: Optional[int] = Query(default=None),
    page_id: Optional[int] = Query(default=None),
    db: Session = Depends(get_db),
):
    scan = db.get(Scan, scan_id)
    if not scan:
        raise HTTPException(status_code=404, detail="Scan not found")

    el_q = db.query(HtmlElement).filter(HtmlElement.scan_id == scan_id)
    page_q = db.query(Page).filter(Page.scan_id == scan_id, Page.status == "crawled")
    if subdomain_id is not None:
        el_q = el_q.filter(HtmlElement.subdomain_id == subdomain_id)
        page_q = page_q.filter(Page.subdomain_id == subdomain_id)
    if page_id is not None:
        el_q = el_q.filter(HtmlElement.page_id == page_id)
        page_q = page_q.filter(Page.id == page_id)

    tag_rows = (
        el_q.with_entities(HtmlElement.tag_name, func.count(HtmlElement.id))
        .group_by(HtmlElement.tag_name)
        .order_by(desc(func.count(HtmlElement.id)))
        .all()
    )
    tag_map = {tag: int(cnt) for tag, cnt in tag_rows}

    vis_rows = (
        el_q.with_entities(HtmlElement.visibility_status, func.count(HtmlElement.id))
        .group_by(HtmlElement.visibility_status)
        .all()
    )
    vis_map = {vis: int(cnt) for vis, cnt in vis_rows}

    pages_processed = page_q.count()
    total_words = int(page_q.with_entities(func.coalesce(func.sum(Page.word_count), 0)).scalar() or 0)

    total_elements = sum(tag_map.values())
    total_headings = sum(tag_map.get(h, 0) for h in ("h1", "h2", "h3", "h4", "h5", "h6"))

    return HtmlIntelligenceOut(
        scan_id=scan_id,
        total_elements=total_elements,
        total_paragraphs=tag_map.get("p", 0),
        total_headings=total_headings,
        total_links=tag_map.get("a", 0),
        total_divs=tag_map.get("div", 0),
        total_spans=tag_map.get("span", 0),
        total_buttons=tag_map.get("button", 0),
        total_images=tag_map.get("img", 0),
        total_tables=tag_map.get("table", 0),
        total_visible_words=total_words,
        total_hidden_elements=vis_map.get("hidden", 0),
        total_visible_elements=vis_map.get("visible", 0),
        total_metadata_elements=vis_map.get("metadata", 0),
        total_structured_data_elements=vis_map.get("structured_data", 0),
        total_iframe_elements=vis_map.get("iframe", 0),
        total_pages_processed=pages_processed,
        tag_distribution=[TagCountOut(tag=tag, count=int(cnt)) for tag, cnt in tag_rows],
    )


@app.get("/api/scans/{scan_id}/elements", response_model=PaginatedElementsOut)
def list_html_elements(
    scan_id: str,
    subdomain_id: Optional[int] = Query(default=None),
    page_id: Optional[int] = Query(default=None),
    tag_name: Optional[str] = Query(default=None),
    visibility_status: Optional[str] = Query(default=None),
    html_id: Optional[str] = Query(default=None),
    css_class: Optional[str] = Query(default=None),
    search: Optional[str] = Query(default=None),
    sort_by: str = Query(default="element_order"),
    sort_dir: str = Query(default="asc"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
):
    q = (
        db.query(HtmlElement, Page.url, Page.title, Subdomain.hostname)
        .join(Page, HtmlElement.page_id == Page.id)
        .join(Subdomain, HtmlElement.subdomain_id == Subdomain.id)
        .filter(HtmlElement.scan_id == scan_id)
    )

    if subdomain_id is not None:
        q = q.filter(HtmlElement.subdomain_id == subdomain_id)
    if page_id is not None:
        q = q.filter(HtmlElement.page_id == page_id)
    if tag_name and tag_name.strip() and tag_name.strip().lower() != "all":
        q = q.filter(HtmlElement.tag_name == tag_name.strip().lower())
    if visibility_status and visibility_status.strip() and visibility_status.strip().lower() != "all":
        q = q.filter(HtmlElement.visibility_status == visibility_status.strip().lower())
    if html_id and html_id.strip():
        q = q.filter(HtmlElement.html_id.ilike(f"%{html_id.strip()}%"))
    if css_class and css_class.strip():
        q = q.filter(HtmlElement.css_classes_text.ilike(f"%{css_class.strip()}%"))
    if search and search.strip():
        term = f"%{search.strip()}%"
        q = q.filter(
            or_(
                HtmlElement.text_content.ilike(term),
                HtmlElement.html_id.ilike(term),
                HtmlElement.css_classes_text.ilike(term),
                HtmlElement.xpath.ilike(term),
                HtmlElement.tag_name.ilike(term),
            )
        )

    sort_col_map = {
        "element_order": (HtmlElement.page_id, HtmlElement.element_order),
        "dom_depth": (HtmlElement.dom_depth, HtmlElement.element_order),
        "tag_name": (HtmlElement.tag_name, HtmlElement.element_order),
        "id": (HtmlElement.id, HtmlElement.element_order),
    }
    primary_col, secondary_col = sort_col_map.get(sort_by, (HtmlElement.page_id, HtmlElement.element_order))
    if sort_dir.lower() == "desc":
        order_exprs = (desc(primary_col), desc(secondary_col))
    else:
        order_exprs = (asc(primary_col), asc(secondary_col))

    total = q.count()
    rows = q.order_by(*order_exprs).offset((page - 1) * page_size).limit(page_size).all()
    total_pages = max(1, (total + page_size - 1) // page_size)

    items = [
        _element_row_to_out(el, p_url, p_title, host)
        for el, p_url, p_title, host in rows
    ]

    return PaginatedElementsOut(
        items=items,
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
    )


@app.get("/api/scans/{scan_id}/search", response_model=GlobalSearchOut)
def global_search(
    scan_id: str,
    q_text: str = Query(..., alias="q", min_length=1, max_length=500),
    tag_name: Optional[str] = Query(default=None),
    subdomain_id: Optional[int] = Query(default=None),
    visibility_status: Optional[str] = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=40, ge=1, le=200),
    db: Session = Depends(get_db),
):
    scan = db.get(Scan, scan_id)
    if not scan:
        raise HTTPException(status_code=404, detail="Scan not found")

    term = f"%{q_text.strip()}%"
    query = (
        db.query(HtmlElement, Page.url, Page.title, Subdomain.hostname)
        .join(Page, HtmlElement.page_id == Page.id)
        .join(Subdomain, HtmlElement.subdomain_id == Subdomain.id)
        .filter(
            HtmlElement.scan_id == scan_id,
            # Exclude top-level document wrappers unless user specifically filters for html/body
            ~HtmlElement.tag_name.in_(["html", "body"]) if not tag_name else True,
            or_(
                HtmlElement.text_content.ilike(term),
                HtmlElement.tag_name.ilike(term),
                HtmlElement.html_id.ilike(term),
                HtmlElement.css_classes_text.ilike(term),
                Page.url.ilike(term),
                Subdomain.hostname.ilike(term),
            ),
        )
    )

    if tag_name and tag_name.strip() and tag_name.strip().lower() != "all":
        query = query.filter(HtmlElement.tag_name == tag_name.strip().lower())
    if subdomain_id is not None:
        query = query.filter(HtmlElement.subdomain_id == subdomain_id)
    if visibility_status and visibility_status.strip() and visibility_status.strip().lower() != "all":
        query = query.filter(HtmlElement.visibility_status == visibility_status.strip().lower())

    total = query.count()
    rows = (
        query.order_by(HtmlElement.dom_depth.desc(), HtmlElement.page_id.asc(), HtmlElement.element_order.asc())
        .offset((page - 1) * page_size)
        .limit(page_size)
        .all()
    )
    total_pages = max(1, (total + page_size - 1) // page_size)

    return GlobalSearchOut(
        query=q_text,
        total_matches=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
        items=[_element_row_to_out(el, p_url, p_title, host) for el, p_url, p_title, host in rows],
    )


@app.get("/api/scans/{scan_id}/logs", response_model=List[ScanLogOut])
def get_scan_logs(scan_id: str, limit: int = Query(default=100, ge=1, le=500), db: Session = Depends(get_db)):
    logs = (
        db.query(ScanLog)
        .filter(ScanLog.scan_id == scan_id)
        .order_by(desc(ScanLog.id))
        .limit(limit)
        .all()
    )
    return [ScanLogOut.model_validate(l) for l in reversed(logs)]


@app.get("/api/scans/{scan_id}/export/preview", response_model=ExportPreviewOut)
def preview_export(
    scan_id: str,
    subdomain_ids: Optional[str] = Query(default=None),
    page_ids: Optional[str] = Query(default=None),
    tag_names: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
):
    sub_list = _parse_int_csv(subdomain_ids)
    page_list = _parse_int_csv(page_ids)
    tag_list = _parse_str_csv(tag_names)
    try:
        scan, subdomains, pages = query_export_dataset(db, scan_id, sub_list, page_list)
    except ValueError:
        raise HTTPException(status_code=404, detail="Scan not found")

    elements_count = 0
    if pages:
        el_q = db.query(func.count(HtmlElement.id)).filter(
            HtmlElement.scan_id == scan_id,
            HtmlElement.page_id.in_([p.id for p in pages]),
        )
        if tag_list:
            el_q = el_q.filter(HtmlElement.tag_name.in_(tag_list))
        elements_count = int(el_q.scalar() or 0)

    return ExportPreviewOut(
        scan_id=scan.id,
        root_domain=scan.root_domain,
        subdomains_count=len(subdomains),
        accessible_subdomains_count=sum(1 for s in subdomains if s.status == "accessible"),
        pages_count=len(pages),
        elements_count=elements_count,
        total_words=sum(p.word_count for p in pages),
        total_chars=sum(p.char_count for p in pages),
    )


@app.get("/api/scans/{scan_id}/export/{fmt}")
async def export_report(
    scan_id: str,
    fmt: str,
    subdomain_ids: Optional[str] = Query(default=None),
    page_ids: Optional[str] = Query(default=None),
    tag_names: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
):
    fmt = fmt.lower()
    if fmt not in ("pdf", "docx", "json", "csv", "html"):
        raise HTTPException(status_code=400, detail="Supported formats: pdf, docx, json, csv, html")

    scan = db.get(Scan, scan_id)
    if not scan:
        raise HTTPException(status_code=404, detail="Scan not found")

    sub_list = _parse_int_csv(subdomain_ids)
    page_list = _parse_int_csv(page_ids)
    tag_list = _parse_str_csv(tag_names)
    safe_domain = scan.root_domain.replace(".", "_").replace(":", "_")
    out_file = EXPORTS_DIR / f"webintel_{safe_domain}_{scan_id[:8]}_{uuid.uuid4().hex[:6]}.{fmt}"

    def _build() -> tuple[str, str]:
        with SessionLocal() as export_db:
            if fmt == "pdf":
                generate_pdf_report(export_db, scan_id, out_file, sub_list, page_list, tag_list)
                return str(out_file), "application/pdf"
            if fmt == "docx":
                generate_docx_report(export_db, scan_id, out_file, sub_list, page_list, tag_list)
                return str(out_file), "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
            if fmt == "json":
                generate_json_export(export_db, scan_id, out_file, sub_list, page_list, tag_list)
                return str(out_file), "application/json"
            if fmt == "csv":
                generate_csv_export(export_db, scan_id, out_file, sub_list, page_list, tag_list)
                return str(out_file), "text/csv"
            actual_path, mime = generate_html_export(export_db, scan_id, out_file, sub_list, page_list)
            return str(actual_path), mime

    final_path, media_type = await run_in_threadpool(_build)
    ext = Path(final_path).suffix.lstrip(".")
    download_name = f"WebIntel_Report_{scan.root_domain}.{ext}"
    return FileResponse(
        path=final_path,
        media_type=media_type,
        filename=download_name,
    )


def _snapshot_row_to_out(snap: PageSnapshot, hostname: str, page_title: Optional[str]) -> PageSnapshotOut:
    return PageSnapshotOut(
        id=snap.id,
        scan_id=snap.scan_id,
        subdomain_id=snap.subdomain_id,
        subdomain_hostname=hostname,
        page_id=snap.page_id,
        page_title=page_title,
        page_url=snap.page_url,
        normalized_url=snap.normalized_url,
        viewport_name=snap.viewport_name,
        viewport_width=snap.viewport_width,
        viewport_height=snap.viewport_height,
        full_page_width=snap.full_page_width,
        full_page_height=snap.full_page_height,
        image_format=snap.image_format,
        status=snap.status,
        storage_backend=snap.storage_backend,
        storage_key=snap.storage_key,
        file_size_bytes=snap.file_size_bytes,
        content_hash=snap.content_hash,
        http_status_code=snap.http_status_code,
        error_message=snap.error_message,
        retry_count=snap.retry_count,
        captured_at=snap.captured_at,
        image_url=f"/api/scans/{snap.scan_id}/snapshots/{snap.id}/image",
    )


@app.get("/api/scans/{scan_id}/snapshots/stats", response_model=SnapshotStatsOut)
def get_snapshot_stats(scan_id: str, db: Session = Depends(get_db)):
    scan = db.get(Scan, scan_id)
    if not scan:
        raise HTTPException(status_code=404, detail="Scan not found")
    return compute_snapshot_stats(db, scan_id)


@app.get("/api/scans/{scan_id}/snapshots", response_model=PaginatedSnapshotsOut)
def list_snapshots(
    scan_id: str,
    subdomain_id: Optional[int] = Query(default=None),
    page_id: Optional[int] = Query(default=None),
    viewport_name: Optional[str] = Query(default=None),
    status: Optional[str] = Query(default=None),
    search: Optional[str] = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=30, ge=1, le=200),
    db: Session = Depends(get_db),
):
    q = (
        db.query(PageSnapshot, Subdomain.hostname, Page.title)
        .join(Subdomain, PageSnapshot.subdomain_id == Subdomain.id)
        .join(Page, PageSnapshot.page_id == Page.id)
        .filter(PageSnapshot.scan_id == scan_id)
    )
    if subdomain_id is not None:
        q = q.filter(PageSnapshot.subdomain_id == subdomain_id)
    if page_id is not None:
        q = q.filter(PageSnapshot.page_id == page_id)
    if viewport_name and viewport_name != "all":
        q = q.filter(PageSnapshot.viewport_name == viewport_name.lower())
    if status and status != "all":
        q = q.filter(PageSnapshot.status == status.lower())
    if search and search.strip():
        term = f"%{search.strip()}%"
        q = q.filter(or_(PageSnapshot.page_url.ilike(term), Page.title.ilike(term)))

    total = q.count()
    rows = (
        q.order_by(PageSnapshot.page_id.asc(), PageSnapshot.viewport_name.asc())
        .offset((page - 1) * page_size)
        .limit(page_size)
        .all()
    )
    total_pages = max(1, (total + page_size - 1) // page_size)
    return PaginatedSnapshotsOut(
        items=[_snapshot_row_to_out(s, host, p_title) for s, host, p_title in rows],
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
    )


@app.get("/api/scans/{scan_id}/snapshots/{snapshot_id}/image")
def get_snapshot_image(
    scan_id: str,
    snapshot_id: int,
    download: bool = Query(default=False),
    db: Session = Depends(get_db),
):
    snap = (
        db.query(PageSnapshot)
        .filter(PageSnapshot.scan_id == scan_id, PageSnapshot.id == snapshot_id)
        .first()
    )
    if not snap or snap.status != "captured":
        raise HTTPException(status_code=404, detail="Snapshot image not found")

    img_bytes = SnapshotStorage().read_bytes(snap.storage_key, snap.remote_url)
    if img_bytes is None:
        raise HTTPException(status_code=404, detail="Snapshot image missing from storage")

    media_type = "image/jpeg" if snap.image_format.lower() in ("jpg", "jpeg") else "image/png"
    fname = Path(snap.storage_key).name or f"snapshot_{snap.id}.{snap.image_format}"
    disp = "attachment" if download else "inline"
    return Response(
        content=img_bytes,
        media_type=media_type,
        headers={
            "Content-Disposition": f'{disp}; filename="{fname}"',
            "Cache-Control": "public, max-age=3600",
        },
    )


@app.post("/api/scans/{scan_id}/snapshots/start", dependencies=[Depends(verify_admin_token)])
def start_scan_snapshots(scan_id: str, payload: SnapshotStartRequest):
    try:
        queued = snapshot_manager.start_snapshots(scan_id, payload)
    except ValueError:
        raise HTTPException(status_code=404, detail="Scan not found")
    return {"ok": True, "queued_snapshots": queued}


@app.post("/api/scans/{scan_id}/snapshots/pause", dependencies=[Depends(verify_admin_token)])
def pause_scan_snapshots(scan_id: str):
    if not snapshot_manager.pause_snapshots(scan_id):
        raise HTTPException(status_code=404, detail="Scan not found")
    return {"ok": True, "snapshot_status": "paused"}


@app.post("/api/scans/{scan_id}/snapshots/resume", dependencies=[Depends(verify_admin_token)])
def resume_scan_snapshots(scan_id: str):
    if not snapshot_manager.resume_snapshots(scan_id):
        raise HTTPException(status_code=400, detail="Snapshot capture cannot be resumed")
    return {"ok": True, "snapshot_status": "capturing"}


@app.post("/api/scans/{scan_id}/snapshots/stop", dependencies=[Depends(verify_admin_token)])
def stop_scan_snapshots(scan_id: str):
    if not snapshot_manager.stop_snapshots(scan_id):
        raise HTTPException(status_code=404, detail="Scan not found")
    return {"ok": True, "snapshot_status": "stopped"}


@app.post("/api/scans/{scan_id}/snapshots/retry-failed", dependencies=[Depends(verify_admin_token)])
def retry_failed_scan_snapshots(scan_id: str):
    count = snapshot_manager.retry_failed_snapshots(scan_id)
    return {"ok": True, "requeued_snapshots": count}


@app.get("/api/snapshots/compare", response_model=SnapshotCompareOut)
def compare_scans_snapshots(
    left_scan_id: str = Query(...),
    right_scan_id: str = Query(...),
    viewport_name: str = Query(default="desktop"),
    search: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
):
    vp = viewport_name.lower()
    left_rows = (
        db.query(PageSnapshot, Subdomain.hostname, Page.title)
        .join(Subdomain, PageSnapshot.subdomain_id == Subdomain.id)
        .join(Page, PageSnapshot.page_id == Page.id)
        .filter(
            PageSnapshot.scan_id == left_scan_id,
            PageSnapshot.viewport_name == vp,
            PageSnapshot.status == "captured",
        )
        .all()
    )
    right_rows = (
        db.query(PageSnapshot, Subdomain.hostname, Page.title)
        .join(Subdomain, PageSnapshot.subdomain_id == Subdomain.id)
        .join(Page, PageSnapshot.page_id == Page.id)
        .filter(
            PageSnapshot.scan_id == right_scan_id,
            PageSnapshot.viewport_name == vp,
            PageSnapshot.status == "captured",
        )
        .all()
    )

    left_map = {s.normalized_url: (s, host, title) for s, host, title in left_rows}
    storage = SnapshotStorage()
    items: List[SnapshotCompareItemOut] = []

    for r_snap, r_host, r_title in right_rows:
        if r_snap.normalized_url not in left_map:
            continue
        if search and search.strip():
            q = search.strip().lower()
            if q not in r_snap.page_url.lower() and q not in (r_title or "").lower():
                continue
        l_snap, _, _ = left_map[r_snap.normalized_url]

        diff_pct = 0.0
        size_changed = False
        if l_snap.content_hash and r_snap.content_hash and l_snap.content_hash == r_snap.content_hash:
            diff_pct = 0.0
        else:
            l_bytes = storage.read_bytes(l_snap.storage_key, l_snap.remote_url)
            r_bytes = storage.read_bytes(r_snap.storage_key, r_snap.remote_url)
            if l_bytes and r_bytes:
                d_res = compute_visual_diff(l_bytes, r_bytes, generate_image=False)
                diff_pct = d_res.diff_percentage
                size_changed = d_res.size_changed

        items.append(
            SnapshotCompareItemOut(
                normalized_url=r_snap.normalized_url,
                page_url=r_snap.page_url,
                page_title=r_title,
                subdomain_hostname=r_host,
                viewport_name=vp,
                left_snapshot_id=l_snap.id,
                right_snapshot_id=r_snap.id,
                left_captured_at=l_snap.captured_at,
                right_captured_at=r_snap.captured_at,
                left_dimensions=f"{l_snap.full_page_width or l_snap.viewport_width}×{l_snap.full_page_height or l_snap.viewport_height}",
                right_dimensions=f"{r_snap.full_page_width or r_snap.viewport_width}×{r_snap.full_page_height or r_snap.viewport_height}",
                diff_percentage=diff_pct,
                size_changed=size_changed,
                left_image_url=f"/api/scans/{left_scan_id}/snapshots/{l_snap.id}/image",
                right_image_url=f"/api/scans/{right_scan_id}/snapshots/{r_snap.id}/image",
                diff_image_url=f"/api/snapshots/diff-image?left_snapshot_id={l_snap.id}&right_snapshot_id={r_snap.id}",
            )
        )

    items.sort(key=lambda x: (-x.diff_percentage, x.page_url))
    return SnapshotCompareOut(
        left_scan_id=left_scan_id,
        right_scan_id=right_scan_id,
        viewport_name=vp,
        total_compared=len(items),
        items=items,
    )


@app.get("/api/snapshots/diff-image")
def get_snapshot_diff_image(
    left_snapshot_id: int = Query(...),
    right_snapshot_id: int = Query(...),
    db: Session = Depends(get_db),
):
    left = db.get(PageSnapshot, left_snapshot_id)
    right = db.get(PageSnapshot, right_snapshot_id)
    if not left or not right or left.status != "captured" or right.status != "captured":
        raise HTTPException(status_code=404, detail="Snapshots not found for comparison")

    storage = SnapshotStorage()
    l_bytes = storage.read_bytes(left.storage_key, left.remote_url)
    r_bytes = storage.read_bytes(right.storage_key, right.remote_url)
    if not l_bytes or not r_bytes:
        raise HTTPException(status_code=404, detail="Snapshot image files unavailable")

    d_res = compute_visual_diff(l_bytes, r_bytes, generate_image=True)
    return Response(
        content=d_res.diff_png_bytes or b"",
        media_type="image/png",
        headers={"Cache-Control": "public, max-age=3600"},
    )


@app.get("/api/scans/{scan_id}/snapshots/export/{fmt}")
async def export_snapshots_bundle(
    scan_id: str,
    fmt: str,
    subdomain_id: Optional[int] = Query(default=None),
    page_id: Optional[int] = Query(default=None),
    viewport_name: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
):
    fmt = fmt.lower()
    if fmt not in ("zip", "pdf"):
        raise HTTPException(status_code=400, detail="Snapshot export formats: zip, pdf")

    scan = db.get(Scan, scan_id)
    if not scan:
        raise HTTPException(status_code=404, detail="Scan not found")

    safe_domain = scan.root_domain.replace(".", "_").replace(":", "_")
    out_file = EXPORTS_DIR / f"webintel_snapshots_{safe_domain}_{scan_id[:8]}_{uuid.uuid4().hex[:6]}.{fmt}"

    def _build() -> str:
        with SessionLocal() as export_db:
            if fmt == "zip":
                generate_snapshots_zip(export_db, scan_id, out_file, subdomain_id, page_id, viewport_name)
            else:
                generate_snapshots_pdf(export_db, scan_id, out_file, subdomain_id, page_id, viewport_name)
        return str(out_file)

    final_path = await run_in_threadpool(_build)
    media_type = "application/zip" if fmt == "zip" else "application/pdf"
    download_name = f"WebIntel_Snapshots_{scan.root_domain}.{fmt}"
    return FileResponse(path=final_path, media_type=media_type, filename=download_name)


FRONTEND_DIST = Path(__file__).resolve().parent.parent.parent / "frontend" / "dist"
if FRONTEND_DIST.exists() and (FRONTEND_DIST / "index.html").exists():
    assets_dir = FRONTEND_DIST / "assets"
    if assets_dir.exists():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="frontend-assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    def serve_spa(full_path: str):
        if full_path.startswith("api/"):
            raise HTTPException(status_code=404, detail="Not found")
        candidate = FRONTEND_DIST / full_path
        if full_path and candidate.is_file():
            return FileResponse(str(candidate))
        return FileResponse(str(FRONTEND_DIST / "index.html"))
