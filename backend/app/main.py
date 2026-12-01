import asyncio
import json
import shutil
import uuid
from contextlib import asynccontextmanager
from typing import List, Optional

from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pathlib import Path
from sqlalchemy import asc, desc, or_
from sqlalchemy.orm import Session
from sse_starlette.sse import EventSourceResponse

from app.config import EXPORTS_DIR, get_settings
from app.database import SessionLocal, get_db, init_db
from app.models import Page, Scan, ScanLog, Subdomain
from app.reports.data_exporter import generate_csv_export, generate_json_export
from app.reports.docx_exporter import generate_docx_report
from app.reports.pdf_exporter import generate_pdf_report, query_export_dataset
from app.schemas import (
    ExportPreviewOut,
    IntegrationStatusOut,
    PageDetailOut,
    PageSummaryOut,
    PaginatedPagesOut,
    RescanSubdomainsRequest,
    ScanCreateRequest,
    ScanLogOut,
    ScanOut,
    SubdomainOut,
)
from app.services.scan_manager import compute_scan_stats, scan_manager

settings = get_settings()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    yield


app = FastAPI(
    title="Website & Subdomain Intelligence Extractor API",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list + ["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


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
    )


@app.post("/api/scans", response_model=ScanOut)
def create_scan(payload: ScanCreateRequest, db: Session = Depends(get_db)):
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


@app.delete("/api/scans/{scan_id}")
def delete_scan(scan_id: str, db: Session = Depends(get_db)):
    scan_manager.stop_and_wait(scan_id, timeout=5.0)
    scan = db.get(Scan, scan_id)
    if not scan:
        raise HTTPException(status_code=404, detail="Scan not found")
    db.delete(scan)
    db.commit()
    return {"deleted": True, "scan_id": scan_id}


@app.post("/api/scans/{scan_id}/pause")
def pause_scan(scan_id: str):
    if not scan_manager.pause_scan(scan_id):
        raise HTTPException(status_code=404, detail="Scan not found")
    return {"ok": True, "status": "paused"}


@app.post("/api/scans/{scan_id}/resume")
def resume_scan(scan_id: str):
    if not scan_manager.resume_scan(scan_id):
        raise HTTPException(status_code=400, detail="Scan cannot be resumed")
    return {"ok": True, "status": "crawling"}


@app.post("/api/scans/{scan_id}/stop")
def stop_scan(scan_id: str):
    if not scan_manager.stop_scan(scan_id):
        raise HTTPException(status_code=404, detail="Scan not found")
    return {"ok": True, "status": "stopped"}


@app.post("/api/scans/{scan_id}/retry-failed")
def retry_failed_pages(scan_id: str):
    count = scan_manager.restart_failed_pages(scan_id)
    return {"ok": True, "requeued_pages": count}


@app.post("/api/scans/{scan_id}/rescan-subdomains")
def rescan_selected_subdomains(scan_id: str, payload: RescanSubdomainsRequest):
    count = scan_manager.rescan_subdomains(scan_id, payload.subdomain_ids)
    return {"ok": True, "requeued_subdomains": count}


@app.get("/api/scans/{scan_id}/events")
async def scan_events(scan_id: str):
    async def event_generator():
        while True:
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
                if scan.status in ("completed", "stopped", "failed", "paused"):
                    # Emit one final snapshot then close stream cleanly
                    break
            await asyncio.sleep(1.0)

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
    q = db.query(Page, Subdomain.hostname).join(Subdomain, Page.subdomain_id == Subdomain.id).filter(Page.scan_id == scan_id)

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
        internal_links=p.internal_links or [],
        external_links=p.external_links or [],
        image_urls=p.image_urls or [],
        document_links=p.document_links or [],
        word_count=p.word_count,
        char_count=p.char_count,
        internal_links_count=p.internal_links_count,
        external_links_count=p.external_links_count,
        depth=p.depth,
        discovery_source=p.discovery_source,
        render_method=p.render_method,
        error_message=p.error_message,
        extracted_at=p.extracted_at,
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
    db: Session = Depends(get_db),
):
    sub_list = _parse_int_csv(subdomain_ids)
    page_list = _parse_int_csv(page_ids)
    try:
        scan, subdomains, pages = query_export_dataset(db, scan_id, sub_list, page_list)
    except ValueError:
        raise HTTPException(status_code=404, detail="Scan not found")

    return ExportPreviewOut(
        scan_id=scan.id,
        root_domain=scan.root_domain,
        subdomains_count=len(subdomains),
        accessible_subdomains_count=sum(1 for s in subdomains if s.status == "accessible"),
        pages_count=len(pages),
        total_words=sum(p.word_count for p in pages),
        total_chars=sum(p.char_count for p in pages),
    )


@app.get("/api/scans/{scan_id}/export/{fmt}")
async def export_report(
    scan_id: str,
    fmt: str,
    subdomain_ids: Optional[str] = Query(default=None),
    page_ids: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
):
    fmt = fmt.lower()
    if fmt not in ("pdf", "docx", "json", "csv"):
        raise HTTPException(status_code=400, detail="Supported formats: pdf, docx, json, csv")

    scan = db.get(Scan, scan_id)
    if not scan:
        raise HTTPException(status_code=404, detail="Scan not found")

    sub_list = _parse_int_csv(subdomain_ids)
    page_list = _parse_int_csv(page_ids)
    safe_domain = scan.root_domain.replace(".", "_").replace(":", "_")
    out_file = EXPORTS_DIR / f"webintel_{safe_domain}_{scan_id[:8]}_{uuid.uuid4().hex[:6]}.{fmt}"

    def _build() -> str:
        with SessionLocal() as export_db:
            if fmt == "pdf":
                generate_pdf_report(export_db, scan_id, out_file, sub_list, page_list)
            elif fmt == "docx":
                generate_docx_report(export_db, scan_id, out_file, sub_list, page_list)
            elif fmt == "json":
                generate_json_export(export_db, scan_id, out_file, sub_list, page_list)
            else:
                generate_csv_export(export_db, scan_id, out_file, sub_list, page_list)
        return str(out_file)

    await run_in_threadpool(_build)

    media_types = {
        "pdf": "application/pdf",
        "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "json": "application/json",
        "csv": "text/csv",
    }
    download_name = f"WebIntel_Report_{scan.root_domain}.{fmt}"
    return FileResponse(
        path=str(out_file),
        media_type=media_types[fmt],
        filename=download_name,
    )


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

