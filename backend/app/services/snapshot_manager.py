import asyncio
import sys
import threading
from datetime import datetime, timezone
from typing import Dict, List, Optional, Set
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import session_scope
from app.models import Page, PageSnapshot, Scan, ScanLog, Subdomain
from app.schemas import (
    SnapshotStartRequest,
    SnapshotStatsOut,
    SubdomainSnapshotBreakdownOut,
)
from app.snapshots.engine import SnapshotBrowserEngine, VIEWPORT_PRESETS
from app.snapshots.storage import SnapshotStorage


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class SnapshotControlState:
    def __init__(self) -> None:
        self.pause_requested = False
        self.stop_requested = False
        self.thread: Optional[threading.Thread] = None


class SnapshotManager:
    """Manages full-page multi-viewport visual snapshot jobs with pause/resume/stop/retry."""

    def __init__(self) -> None:
        self._controls: Dict[str, SnapshotControlState] = {}
        self._lock = threading.RLock()

    def _get_control(self, scan_id: str) -> SnapshotControlState:
        with self._lock:
            ctrl = self._controls.get(scan_id)
            if ctrl is None:
                ctrl = SnapshotControlState()
                self._controls[scan_id] = ctrl
            return ctrl

    def _add_log(self, db: Session, scan_id: str, level: str, message: str) -> None:
        if db.query(Scan.id).filter(Scan.id == scan_id).first() is None:
            return
        db.add(ScanLog(scan_id=scan_id, level=level, phase="snapshots", message=message))

    def _launch_thread(
        self,
        scan_id: str,
        image_format: str,
        quality: int,
        optimize_png: bool,
        concurrency: int,
        timeout_seconds: int,
    ) -> None:
        ctrl = self._get_control(scan_id)
        ctrl.pause_requested = False
        ctrl.stop_requested = False

        def runner() -> None:
            coro = self.capture_pending_snapshots(
                scan_id=scan_id,
                image_format=image_format,
                quality=quality,
                optimize_png=optimize_png,
                concurrency=concurrency,
                timeout_seconds=timeout_seconds,
            )
            if sys.platform.startswith("win"):
                asyncio.run(coro, loop_factory=asyncio.ProactorEventLoop)
            else:
                asyncio.run(coro)

        t = threading.Thread(target=runner, name=f"snap-{scan_id[:8]}", daemon=True)
        ctrl.thread = t
        t.start()

    def enqueue_snapshots(
        self,
        db: Session,
        scan_id: str,
        viewports: List[str],
        image_format: str = "png",
        quality: int = 85,
        subdomain_ids: Optional[List[int]] = None,
        page_ids: Optional[List[int]] = None,
    ) -> int:
        valid_vps = [vp.lower() for vp in viewports if vp.lower() in VIEWPORT_PRESETS]
        if not valid_vps:
            valid_vps = ["desktop"]

        fmt = "jpeg" if image_format.lower() in ("jpg", "jpeg") else "png"

        # Include crawled pages as pending capture jobs and record crawl-failed pages explicitly
        # so failed pages are never silently omitted (robots.txt skipped pages stay excluded).
        q = db.query(Page).filter(Page.scan_id == scan_id, Page.status.in_(["crawled", "failed"]))
        if subdomain_ids:
            q = q.filter(Page.subdomain_id.in_(subdomain_ids))
        if page_ids:
            q = q.filter(Page.id.in_(page_ids))
        pages = q.order_by(Page.subdomain_id.asc(), Page.id.asc()).all()

        existing_pairs: Set[tuple[int, str]] = {
            (pid, vp)
            for pid, vp in db.query(PageSnapshot.page_id, PageSnapshot.viewport_name)
            .filter(PageSnapshot.scan_id == scan_id)
            .all()
        }

        created = 0
        for p in pages:
            is_failed_page = p.status == "failed"
            for vp in valid_vps:
                if (p.id, vp) in existing_pairs:
                    continue
                vp_w, vp_h, _ = VIEWPORT_PRESETS[vp]
                db.add(
                    PageSnapshot(
                        scan_id=scan_id,
                        subdomain_id=p.subdomain_id,
                        page_id=p.id,
                        page_url=p.final_url or p.url,
                        normalized_url=p.normalized_url,
                        viewport_name=vp,
                        viewport_width=vp_w,
                        viewport_height=vp_h,
                        image_format=fmt,
                        quality=quality if fmt == "jpeg" else None,
                        status="failed" if is_failed_page else "pending",
                        http_status_code=p.http_status_code,
                        error_message=(
                            p.error_message or f"Crawl failed (HTTP {p.http_status_code or '?'})"
                            if is_failed_page
                            else None
                        ),
                    )
                )
                existing_pairs.add((p.id, vp))
                created += 1

        # Ensure newly added rows are flushed immediately because SessionLocal uses autoflush=False
        db.flush()
        return created

    def reconcile_interrupted_jobs(self) -> int:
        """Pause any snapshot jobs left in-flight when the server process restarted."""
        with session_scope() as db:
            interrupted = (
                db.query(Scan)
                .filter(Scan.snapshot_status.in_(["queued", "capturing"]))
                .all()
            )
            for scan in interrupted:
                db.query(PageSnapshot).filter(
                    PageSnapshot.scan_id == scan.id,
                    PageSnapshot.status == "capturing",
                ).update({"status": "pending"}, synchronize_session=False)
                scan.snapshot_status = "paused"
                scan.snapshot_current_url = None
                scan.snapshot_current_viewport = None
                self._add_log(
                    db,
                    scan.id,
                    "WARNING",
                    "Snapshot capture paused after server restart; click Resume to continue.",
                )
            return len(interrupted)

    def start_snapshots(self, scan_id: str, req: SnapshotStartRequest) -> int:
        if req.force_recapture:
            self.stop_and_wait(scan_id, timeout=5.0)

        with self._lock:
            ctrl = self._controls.get(scan_id)
            if ctrl is None:
                ctrl = SnapshotControlState()
                self._controls[scan_id] = ctrl

            with session_scope() as db:
                scan = db.get(Scan, scan_id)
                if not scan:
                    raise ValueError("Scan not found")

                if req.force_recapture:
                    del_q = db.query(PageSnapshot).filter(PageSnapshot.scan_id == scan_id)
                    if req.subdomain_ids:
                        del_q = del_q.filter(PageSnapshot.subdomain_id.in_(req.subdomain_ids))
                    if req.page_ids:
                        del_q = del_q.filter(PageSnapshot.page_id.in_(req.page_ids))
                    existing_rows = del_q.all()
                    if existing_rows:
                        storage = SnapshotStorage()
                        if not req.subdomain_ids and not req.page_ids:
                            storage.delete_scan_snapshots(scan_id)
                        del_q.delete(synchronize_session=False)
                        db.flush()
                        db.expire_all()

                self.enqueue_snapshots(
                    db=db,
                    scan_id=scan_id,
                    viewports=req.viewports,
                    image_format=req.image_format,
                    quality=req.quality,
                    subdomain_ids=req.subdomain_ids,
                    page_ids=req.page_ids,
                )
                pending_count = (
                    db.query(func.count(PageSnapshot.id))
                    .filter(PageSnapshot.scan_id == scan_id, PageSnapshot.status == "pending")
                    .scalar()
                    or 0
                )
                capturing_count = (
                    db.query(func.count(PageSnapshot.id))
                    .filter(PageSnapshot.scan_id == scan_id, PageSnapshot.status == "capturing")
                    .scalar()
                    or 0
                )
                total_snaps = (
                    db.query(func.count(PageSnapshot.id))
                    .filter(PageSnapshot.scan_id == scan_id)
                    .scalar()
                    or 0
                )
                if pending_count == 0 and capturing_count == 0:
                    scan.snapshot_status = "completed" if total_snaps > 0 else "idle"
                    return 0

                scan.snapshot_status = "capturing"
                self._add_log(
                    db,
                    scan_id,
                    "INFO",
                    f"Queued {pending_count + capturing_count} snapshot capture job(s) across viewports: {', '.join(req.viewports)}",
                )

            if ctrl.thread and ctrl.thread.is_alive():
                ctrl.pause_requested = False
                ctrl.stop_requested = False
                return int(pending_count + capturing_count)

            self._launch_thread(
                scan_id=scan_id,
                image_format=req.image_format,
                quality=req.quality,
                optimize_png=req.optimize_png,
                concurrency=req.concurrency,
                timeout_seconds=req.timeout_seconds,
            )
            return int(pending_count + capturing_count)

    def pause_snapshots(self, scan_id: str) -> bool:
        ctrl = self._get_control(scan_id)
        ctrl.pause_requested = True
        with session_scope() as db:
            scan = db.get(Scan, scan_id)
            if not scan:
                return False
            if scan.snapshot_status in ("queued", "capturing"):
                scan.snapshot_status = "paused"
                self._add_log(db, scan_id, "INFO", "Snapshot capture pause requested")
        return True

    def resume_snapshots(self, scan_id: str) -> bool:
        with session_scope() as db:
            scan = db.get(Scan, scan_id)
            if not scan:
                return False
            if scan.snapshot_status not in ("paused", "stopped"):
                return False
            cfg = scan.config or {}
            # Reset any in-flight 'capturing' rows back to 'pending'
            db.query(PageSnapshot).filter(
                PageSnapshot.scan_id == scan_id, PageSnapshot.status == "capturing"
            ).update({"status": "pending"}, synchronize_session=False)
            scan.snapshot_status = "capturing"
            self._add_log(db, scan_id, "INFO", "Resuming snapshot capture job")

        ctrl = self._get_control(scan_id)
        if ctrl.thread and ctrl.thread.is_alive():
            ctrl.pause_requested = False
            return True

        self._launch_thread(
            scan_id=scan_id,
            image_format=cfg.get("snapshot_image_format", "png"),
            quality=int(cfg.get("snapshot_quality", 85)),
            optimize_png=bool(cfg.get("snapshot_optimize_png", True)),
            concurrency=int(cfg.get("snapshot_concurrency", 2)),
            timeout_seconds=int(cfg.get("timeout_seconds", 25)),
        )
        return True

    def stop_snapshots(self, scan_id: str) -> bool:
        ctrl = self._get_control(scan_id)
        ctrl.stop_requested = True
        ctrl.pause_requested = False
        with session_scope() as db:
            scan = db.get(Scan, scan_id)
            if not scan:
                return False
            if scan.snapshot_status in ("queued", "capturing", "paused"):
                scan.snapshot_status = "stopped"
                scan.snapshot_current_url = None
                scan.snapshot_current_viewport = None
                self._add_log(db, scan_id, "WARNING", "Snapshot capture stopped by user")
        return True

    def stop_and_wait(self, scan_id: str, timeout: float = 5.0) -> None:
        ctrl = self._get_control(scan_id)
        ctrl.stop_requested = True
        ctrl.pause_requested = False
        if ctrl.thread and ctrl.thread.is_alive():
            ctrl.thread.join(timeout=timeout)

    def retry_failed_snapshots(self, scan_id: str) -> int:
        with session_scope() as db:
            scan = db.get(Scan, scan_id)
            if not scan:
                return 0
            cfg = scan.config or {}
            count = (
                db.query(PageSnapshot)
                .filter(PageSnapshot.scan_id == scan_id, PageSnapshot.status == "failed")
                .update({"status": "pending", "error_message": None}, synchronize_session=False)
            )
            if count == 0:
                return 0
            scan.snapshot_status = "capturing"
            self._add_log(db, scan_id, "INFO", f"Requeued {count} failed snapshot(s) for retry")

        self._launch_thread(
            scan_id=scan_id,
            image_format=cfg.get("snapshot_image_format", "png"),
            quality=int(cfg.get("snapshot_quality", 85)),
            optimize_png=bool(cfg.get("snapshot_optimize_png", True)),
            concurrency=int(cfg.get("snapshot_concurrency", 2)),
            timeout_seconds=int(cfg.get("timeout_seconds", 25)),
        )
        return int(count)

    def _should_abort(self, scan_id: str) -> bool:
        ctrl = self._get_control(scan_id)
        return ctrl.stop_requested or ctrl.pause_requested

    def _finalize_if_aborted(self, scan_id: str) -> bool:
        ctrl = self._get_control(scan_id)
        if ctrl.stop_requested:
            with session_scope() as db:
                scan = db.get(Scan, scan_id)
                if scan:
                    scan.snapshot_status = "stopped"
                    scan.snapshot_current_url = None
                    scan.snapshot_current_viewport = None
            return True
        if ctrl.pause_requested:
            with session_scope() as db:
                scan = db.get(Scan, scan_id)
                if scan:
                    scan.snapshot_status = "paused"
            return True
        return False

    async def capture_pending_snapshots(
        self,
        scan_id: str,
        image_format: str = "png",
        quality: int = 85,
        optimize_png: bool = True,
        concurrency: int = 2,
        timeout_seconds: int = 25,
        external_abort_fn=None,
    ) -> None:
        settings = get_settings()
        engine = SnapshotBrowserEngine(
            user_agent=settings.default_user_agent,
            timeout_seconds=timeout_seconds,
            image_format=image_format,
            quality=quality,
            optimize_png=optimize_png,
        )
        storage = SnapshotStorage()
        touched_subdomains: Set[int] = set()

        try:
            with session_scope() as db:
                scan = db.get(Scan, scan_id)
                if not scan:
                    return
                scan.snapshot_status = "capturing"

            while True:
                if self._finalize_if_aborted(scan_id):
                    return
                if external_abort_fn and external_abort_fn():
                    return

                with session_scope() as db:
                    batch = (
                        db.query(PageSnapshot, Subdomain.hostname)
                        .join(Subdomain, PageSnapshot.subdomain_id == Subdomain.id)
                        .filter(
                            PageSnapshot.scan_id == scan_id,
                            PageSnapshot.status == "pending",
                        )
                        .order_by(PageSnapshot.page_id.asc(), PageSnapshot.id.asc())
                        .limit(max(1, concurrency))
                        .all()
                    )
                    if not batch:
                        break
                    items = [
                        (s.id, s.subdomain_id, host, s.page_id, s.page_url, s.normalized_url, s.viewport_name)
                        for s, host in batch
                    ]
                    for s, _ in batch:
                        s.status = "capturing"

                async def _capture_one(
                    snap_id: int,
                    sub_id: int,
                    sub_host: str,
                    page_id: int,
                    page_url: str,
                    norm_url: str,
                    vp_name: str,
                ) -> None:
                    if self._should_abort(scan_id) or (external_abort_fn and external_abort_fn()):
                        with session_scope() as db:
                            row = db.get(PageSnapshot, snap_id)
                            if row and row.status == "capturing":
                                row.status = "pending"
                        return

                    with session_scope() as db:
                        scan = db.get(Scan, scan_id)
                        if scan:
                            scan.snapshot_current_url = page_url
                            scan.snapshot_current_viewport = vp_name

                    outcome = await engine.capture_page(
                        scan_id=scan_id,
                        subdomain_hostname=sub_host,
                        page_id=page_id,
                        page_url=page_url,
                        normalized_url=norm_url,
                        viewport_name=vp_name,
                    )

                    now_ts = _utcnow()
                    with session_scope() as db:
                        row = db.get(PageSnapshot, snap_id)
                        if not row:
                            return
                        touched_subdomains.add(sub_id)
                        row.http_status_code = outcome.http_status_code or row.http_status_code
                        if outcome.success:
                            row.status = "captured"
                            row.full_page_width = outcome.full_page_width
                            row.full_page_height = outcome.full_page_height
                            row.image_format = outcome.image_format
                            row.quality = outcome.quality
                            row.storage_backend = outcome.storage_backend
                            row.storage_key = outcome.storage_key
                            row.remote_url = outcome.remote_url
                            row.file_size_bytes = outcome.file_size_bytes
                            row.content_hash = outcome.content_hash
                            row.error_message = None
                            row.captured_at = now_ts
                            scan = db.get(Scan, scan_id)
                            if scan:
                                scan.last_snapshot_at = now_ts
                        else:
                            row.status = "failed"
                            row.error_message = outcome.error_message or "Snapshot capture failed"
                            row.retry_count += 1
                            row.captured_at = now_ts
                            self._add_log(
                                db,
                                scan_id,
                                "WARNING",
                                f"Snapshot failed ({vp_name}) {page_url}: {row.error_message}",
                            )

                await asyncio.gather(*(_capture_one(*item) for item in items))

            # Persist per-subdomain snapshot_metadata.json manifests incrementally
            with session_scope() as db:
                for sub_id in touched_subdomains:
                    sub = db.get(Subdomain, sub_id)
                    if not sub:
                        continue
                    snaps = (
                        db.query(PageSnapshot, Page.title)
                        .join(Page, PageSnapshot.page_id == Page.id)
                        .filter(PageSnapshot.scan_id == scan_id, PageSnapshot.subdomain_id == sub_id)
                        .order_by(PageSnapshot.page_id.asc(), PageSnapshot.viewport_name.asc())
                        .all()
                    )
                    meta_records = [
                        {
                            "snapshot_id": s.id,
                            "page_id": s.page_id,
                            "page_title": p_title,
                            "page_url": s.page_url,
                            "viewport": s.viewport_name,
                            "viewport_dimensions": f"{s.viewport_width}x{s.viewport_height}",
                            "full_page_dimensions": (
                                f"{s.full_page_width}x{s.full_page_height}"
                                if s.full_page_width and s.full_page_height
                                else None
                            ),
                            "status": s.status,
                            "http_status_code": s.http_status_code,
                            "storage_key": s.storage_key,
                            "file_size_bytes": s.file_size_bytes,
                            "error_message": s.error_message,
                            "captured_at": s.captured_at.isoformat() if s.captured_at else None,
                        }
                        for s, p_title in snaps
                    ]
                    storage.write_subdomain_metadata(scan_id, sub.hostname, meta_records)

                scan = db.get(Scan, scan_id)
                if scan and scan.snapshot_status == "capturing":
                    scan.snapshot_status = "completed"
                    scan.snapshot_current_url = None
                    scan.snapshot_current_viewport = None
                    scan.last_snapshot_at = _utcnow()
                self._add_log(db, scan_id, "INFO", "Visual snapshot capture completed")
        except Exception as exc:
            with session_scope() as db:
                scan = db.get(Scan, scan_id)
                if scan:
                    scan.snapshot_status = "failed"
                self._add_log(db, scan_id, "ERROR", f"Snapshot job error: {exc}")
        finally:
            await engine.close()


def compute_snapshot_stats(db: Session, scan_id: str) -> SnapshotStatsOut:
    scan = db.get(Scan, scan_id)
    subs = db.query(Subdomain).filter(Subdomain.scan_id == scan_id).order_by(Subdomain.hostname.asc()).all()
    total_pages = db.query(func.count(Page.id)).filter(Page.scan_id == scan_id).scalar() or 0

    snaps = db.query(PageSnapshot).filter(PageSnapshot.scan_id == scan_id).all()

    captured_pages_global: Set[int] = set()
    captured_count = 0
    failed_count = 0
    pending_count = 0
    total_bytes = 0
    last_ts = scan.last_snapshot_at if scan else None

    per_sub: Dict[int, dict] = {}
    for s in snaps:
        b = per_sub.setdefault(
            s.subdomain_id,
            {
                "pages_captured": set(),
                "screenshots": 0,
                "failed": 0,
                "pending": 0,
                "bytes": 0,
            },
        )
        if s.status == "captured":
            captured_count += 1
            captured_pages_global.add(s.page_id)
            total_bytes += s.file_size_bytes or 0
            b["pages_captured"].add(s.page_id)
            b["screenshots"] += 1
            b["bytes"] += s.file_size_bytes or 0
            if s.captured_at and (last_ts is None or s.captured_at > last_ts):
                last_ts = s.captured_at
        elif s.status == "failed":
            failed_count += 1
            b["failed"] += 1
        elif s.status in ("pending", "capturing"):
            pending_count += 1
            b["pending"] += 1

    total_jobs = captured_count + failed_count + pending_count
    pct = round(((captured_count + failed_count) / total_jobs) * 100.0, 1) if total_jobs > 0 else 0.0

    breakdown = [
        SubdomainSnapshotBreakdownOut(
            subdomain_id=sub.id,
            hostname=sub.hostname,
            status=sub.status,
            pages_discovered=sub.pages_discovered,
            pages_captured=len(per_sub.get(sub.id, {}).get("pages_captured", set())),
            screenshots_captured=per_sub.get(sub.id, {}).get("screenshots", 0),
            failed_snapshots=per_sub.get(sub.id, {}).get("failed", 0),
            pending_snapshots=per_sub.get(sub.id, {}).get("pending", 0),
            storage_bytes=per_sub.get(sub.id, {}).get("bytes", 0),
        )
        for sub in subs
    ]

    return SnapshotStatsOut(
        scan_id=scan_id,
        snapshot_status=scan.snapshot_status if scan else "idle",
        current_url=scan.snapshot_current_url if scan else None,
        current_viewport=scan.snapshot_current_viewport if scan else None,
        total_subdomains=len(subs),
        accessible_subdomains=sum(1 for s in subs if s.status == "accessible"),
        total_discovered_pages=int(total_pages),
        pages_captured=len(captured_pages_global),
        failed_snapshots=failed_count,
        pending_snapshots=pending_count,
        total_screenshots=captured_count,
        capture_progress_percentage=pct,
        total_storage_bytes=total_bytes,
        last_snapshot_at=last_ts,
        subdomain_breakdown=breakdown,
    )


snapshot_manager = SnapshotManager()
