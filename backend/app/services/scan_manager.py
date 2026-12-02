import asyncio
import sys
import threading
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Set
from urllib.parse import urlparse
import httpx
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.config import get_settings
from app.crawler.engine import PageCrawler, PlaywrightRenderer
from app.crawler.robots_sitemap import discover_sitemap_urls, fetch_robots_txt
from app.database import session_scope
from app.discovery.engine import SubdomainDiscoveryEngine
from app.extractor.engine import ContentExtractionEngine
from app.models import HtmlElement, Page, PageSnapshot, Scan, ScanLog, Subdomain
from app.schemas import ScanConfig, ScanStats
from app.services.snapshot_manager import snapshot_manager
from app.utils.url_utils import (
    belongs_to_root_domain,
    is_non_html_asset,
    normalize_url,
    parse_target_url,
)
from app.validation.engine import SubdomainValidationEngine


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class ScanControlState:
    def __init__(self) -> None:
        self.pause_requested = False
        self.stop_requested = False
        self.thread: Optional[threading.Thread] = None


class ScanManager:
    """Manages asynchronous background scans with pause/resume/stop/retry and incremental persistence."""

    def __init__(self) -> None:
        self._controls: Dict[str, ScanControlState] = {}
        self._lock = threading.RLock()

    def _get_control(self, scan_id: str) -> ScanControlState:
        with self._lock:
            ctrl = self._controls.get(scan_id)
            if ctrl is None:
                ctrl = ScanControlState()
                self._controls[scan_id] = ctrl
            return ctrl

    def _add_log(self, db: Session, scan_id: str, level: str, phase: str, message: str) -> None:
        if db.query(Scan.id).filter(Scan.id == scan_id).first() is None:
            return
        db.add(ScanLog(scan_id=scan_id, level=level, phase=phase, message=message))

    def stop_and_wait(self, scan_id: str, timeout: float = 5.0) -> None:
        ctrl = self._get_control(scan_id)
        ctrl.stop_requested = True
        ctrl.pause_requested = False
        if ctrl.thread and ctrl.thread.is_alive():
            ctrl.thread.join(timeout=timeout)

    def _launch_thread(self, scan_id: str, coro_fn, *args) -> None:
        ctrl = self._get_control(scan_id)
        ctrl.pause_requested = False
        ctrl.stop_requested = False

        def runner() -> None:
            if sys.platform.startswith("win"):
                asyncio.run(coro_fn(scan_id, *args), loop_factory=asyncio.ProactorEventLoop)
            else:
                asyncio.run(coro_fn(scan_id, *args))

        t = threading.Thread(target=runner, name=f"scan-{scan_id[:8]}", daemon=True)
        ctrl.thread = t
        t.start()

    def reconcile_interrupted_scans(self) -> int:
        """Mark scans left active across a server restart as paused so they can be resumed."""
        with session_scope() as db:
            interrupted = (
                db.query(Scan)
                .filter(Scan.status.in_(["queued", "discovering", "validating", "crawling"]))
                .all()
            )
            for scan in interrupted:
                db.query(Page).filter(
                    Page.scan_id == scan.id,
                    Page.status == "crawling",
                ).update({"status": "pending"}, synchronize_session=False)
                scan.status = "paused"
                scan.current_phase = "paused"
                scan.current_page_url = None
                self._add_log(
                    db,
                    scan.id,
                    "WARNING",
                    "control",
                    "Scan paused after server restart; click Resume to continue.",
                )
            return len(interrupted)

    def create_and_start_scan(self, target_url: str, config: ScanConfig) -> str:
        norm_target, _, _, root_domain = parse_target_url(target_url)
        with session_scope() as db:
            scan = Scan(
                target_url=norm_target,
                root_domain=root_domain,
                status="queued",
                current_phase="queued",
                config=config.model_dump(),
                started_at=_utcnow(),
            )
            db.add(scan)
            db.flush()
            scan_id = scan.id
            self._add_log(db, scan_id, "INFO", "init", f"Scan created for {norm_target} (root domain: {root_domain})")

        self._launch_thread(scan_id, self._run_full_scan)
        return scan_id

    def pause_scan(self, scan_id: str) -> bool:
        ctrl = self._get_control(scan_id)
        ctrl.pause_requested = True
        with session_scope() as db:
            scan = db.get(Scan, scan_id)
            if not scan:
                return False
            if scan.status in ("queued", "discovering", "validating", "crawling"):
                scan.status = "paused"
                scan.current_phase = "paused"
                self._add_log(db, scan_id, "INFO", "control", "Pause requested by user")
        return True

    def resume_scan(self, scan_id: str) -> bool:
        with session_scope() as db:
            scan = db.get(Scan, scan_id)
            if not scan:
                return False
            if scan.status not in ("paused", "stopped"):
                return False
            scan.status = "crawling"
            scan.current_phase = "resuming"
            self._add_log(db, scan_id, "INFO", "control", "Resuming scan from saved checkpoint")

        ctrl = self._get_control(scan_id)
        if ctrl.thread and ctrl.thread.is_alive():
            ctrl.pause_requested = False
            return True

        self._launch_thread(scan_id, self._resume_crawl_pipeline)
        return True

    def stop_scan(self, scan_id: str) -> bool:
        ctrl = self._get_control(scan_id)
        ctrl.stop_requested = True
        ctrl.pause_requested = False
        with session_scope() as db:
            scan = db.get(Scan, scan_id)
            if not scan:
                return False
            if scan.status in ("queued", "discovering", "validating", "crawling", "paused"):
                scan.status = "stopped"
                scan.current_phase = "stopped"
                scan.current_page_url = None
                self._add_log(db, scan_id, "WARNING", "control", "Scan stopped by user")
        return True

    def restart_failed_pages(self, scan_id: str) -> int:
        with session_scope() as db:
            scan = db.get(Scan, scan_id)
            if not scan:
                return 0
            failed_pages = (
                db.query(Page)
                .filter(Page.scan_id == scan_id, Page.status == "failed")
                .all()
            )
            count = len(failed_pages)
            if count == 0:
                return 0
            for p in failed_pages:
                p.status = "pending"
                p.error_message = None
            scan.status = "crawling"
            scan.current_phase = "retrying_failed_pages"
            self._add_log(db, scan_id, "INFO", "control", f"Queued {count} failed pages for retry")

        self._launch_thread(scan_id, self._crawl_pending_only)
        return count

    def rescan_subdomains(self, scan_id: str, subdomain_ids: List[int]) -> int:
        with session_scope() as db:
            scan = db.get(Scan, scan_id)
            if not scan:
                return 0
            subs = (
                db.query(Subdomain)
                .filter(Subdomain.scan_id == scan_id, Subdomain.id.in_(subdomain_ids))
                .all()
            )
            if not subs:
                return 0
            for sub in subs:
                sub.status = "pending"
                # Reset pages for selected subdomains to re-crawl
                db.query(Page).filter(Page.subdomain_id == sub.id).update(
                    {"status": "pending", "error_message": None},
                    synchronize_session=False,
                )
            scan.status = "validating"
            scan.current_phase = "rescanning_subdomains"
            self._add_log(db, scan_id, "INFO", "control", f"Queued {len(subs)} subdomains for rescan")

        self._launch_thread(scan_id, self._rescan_subdomains_pipeline, subdomain_ids)
        return len(subs)

    def _should_abort(self, scan_id: str) -> bool:
        ctrl = self._get_control(scan_id)
        return ctrl.stop_requested or ctrl.pause_requested

    def _finalize_if_paused_or_stopped(self, scan_id: str) -> bool:
        ctrl = self._get_control(scan_id)
        if ctrl.stop_requested:
            with session_scope() as db:
                scan = db.get(Scan, scan_id)
                if scan:
                    scan.status = "stopped"
                    scan.current_phase = "stopped"
                    scan.current_page_url = None
            return True
        if ctrl.pause_requested:
            with session_scope() as db:
                scan = db.get(Scan, scan_id)
                if scan:
                    scan.status = "paused"
                    scan.current_phase = "paused"
            return True
        return False

    async def _run_full_scan(self, scan_id: str) -> None:
        try:
            with session_scope() as db:
                scan = db.get(Scan, scan_id)
                if not scan:
                    return
                target_url = scan.target_url
                root_domain = scan.root_domain
                cfg = ScanConfig(**(scan.config or {}))
                scan.status = "discovering"
                scan.current_phase = "subdomain_discovery"

            _, target_host, target_port, _ = parse_target_url(target_url)
            target_scheme = urlparse(target_url).scheme

            def log_cb(level: str, msg: str) -> None:
                with session_scope() as db:
                    self._add_log(db, scan_id, level, "discovery", msg)

            # Phase 1: Subdomain Discovery
            discovery_engine = SubdomainDiscoveryEngine(log_fn=log_cb)
            discovered = await discovery_engine.discover(
                root_domain=root_domain,
                target_hostname=target_host,
                enable_crtsh=cfg.enable_crtsh,
                enable_dns_bruteforce=cfg.enable_dns_bruteforce,
                enable_search_discovery=cfg.enable_search_discovery,
                enable_api_sources=cfg.enable_api_sources,
                enable_cli_tools=cfg.enable_cli_tools,
            )

            with session_scope() as db:
                for hostname, sources in discovered.items():
                    existing = (
                        db.query(Subdomain)
                        .filter(Subdomain.scan_id == scan_id, Subdomain.hostname == hostname)
                        .first()
                    )
                    if not existing:
                        db.add(
                            Subdomain(
                                scan_id=scan_id,
                                hostname=hostname,
                                discovery_sources=sources,
                                status="pending",
                            )
                        )
                self._add_log(
                    db,
                    scan_id,
                    "INFO",
                    "discovery",
                    f"Subdomain discovery finished: {len(discovered)} unique candidate hostnames",
                )

            if self._finalize_if_paused_or_stopped(scan_id):
                return

            # Phase 2: Validation
            await self._validate_pending_subdomains(
                scan_id,
                cfg,
                target_host=target_host,
                target_port=target_port,
                target_scheme=target_scheme,
            )
            if self._finalize_if_paused_or_stopped(scan_id):
                return

            # Phase 3: Crawling & Content Extraction (plus validating any newly link-discovered subdomains)
            for _pass in range(2):
                await self._crawl_accessible_subdomains(
                    scan_id, cfg, seed_url=target_url, mark_completed=False
                )
                if self._finalize_if_paused_or_stopped(scan_id):
                    return
                with session_scope() as db:
                    has_new_pending = (
                        db.query(Subdomain.id)
                        .filter(Subdomain.scan_id == scan_id, Subdomain.status == "pending")
                        .first()
                        is not None
                    )
                if not has_new_pending:
                    break
                await self._validate_pending_subdomains(
                    scan_id,
                    cfg,
                    target_host=target_host,
                    target_port=target_port,
                    target_scheme=target_scheme,
                )
                if self._finalize_if_paused_or_stopped(scan_id):
                    return

            # Phase 4: Visual Snapshot Capture (if enabled)
            if cfg.capture_snapshots:
                with session_scope() as db:
                    scan = db.get(Scan, scan_id)
                    if scan:
                        scan.current_phase = "capturing_snapshots"
                        scan.current_subdomain = None
                        scan.current_page_url = None
                    queued_snaps = snapshot_manager.enqueue_snapshots(
                        db=db,
                        scan_id=scan_id,
                        viewports=cfg.snapshot_viewports,
                        image_format=cfg.snapshot_image_format,
                        quality=cfg.snapshot_quality,
                    )
                    if queued_snaps > 0:
                        self._add_log(
                            db,
                            scan_id,
                            "INFO",
                            "snapshots",
                            f"Capturing {queued_snaps} full-page snapshot(s) across {', '.join(cfg.snapshot_viewports)}",
                        )
                await snapshot_manager.capture_pending_snapshots(
                    scan_id=scan_id,
                    image_format=cfg.snapshot_image_format,
                    quality=cfg.snapshot_quality,
                    optimize_png=cfg.snapshot_optimize_png,
                    concurrency=cfg.snapshot_concurrency,
                    timeout_seconds=max(cfg.timeout_seconds, 20),
                    external_abort_fn=lambda: self._should_abort(scan_id),
                )
                if self._finalize_if_paused_or_stopped(scan_id):
                    return

            with session_scope() as db:
                scan = db.get(Scan, scan_id)
                if scan:
                    scan.status = "completed"
                    scan.current_phase = "completed"
                    scan.current_subdomain = None
                    scan.current_page_url = None
                    scan.completed_at = _utcnow()
                self._add_log(db, scan_id, "INFO", "complete", "Scan completed successfully")
        except Exception as exc:
            with session_scope() as db:
                scan = db.get(Scan, scan_id)
                if scan:
                    scan.status = "failed"
                    scan.current_phase = "failed"
                    scan.error_message = str(exc)
                self._add_log(db, scan_id, "ERROR", "fatal", f"Scan failed: {exc}")

    async def _resume_crawl_pipeline(self, scan_id: str) -> None:
        try:
            with session_scope() as db:
                scan = db.get(Scan, scan_id)
                if not scan:
                    return
                target_url = scan.target_url
                cfg = ScanConfig(**(scan.config or {}))

            _, target_host, target_port, _ = parse_target_url(target_url)
            target_scheme = urlparse(target_url).scheme

            await self._validate_pending_subdomains(
                scan_id,
                cfg,
                target_host=target_host,
                target_port=target_port,
                target_scheme=target_scheme,
            )
            if self._finalize_if_paused_or_stopped(scan_id):
                return

            await self._crawl_accessible_subdomains(scan_id, cfg, seed_url=target_url)
        except Exception as exc:
            with session_scope() as db:
                scan = db.get(Scan, scan_id)
                if scan:
                    scan.status = "failed"
                    scan.error_message = str(exc)
                self._add_log(db, scan_id, "ERROR", "fatal", f"Resume failed: {exc}")

    async def _rescan_subdomains_pipeline(self, scan_id: str, subdomain_ids: List[int]) -> None:
        try:
            with session_scope() as db:
                scan = db.get(Scan, scan_id)
                if not scan:
                    return
                target_url = scan.target_url
                cfg = ScanConfig(**(scan.config or {}))

            _, target_host, target_port, _ = parse_target_url(target_url)
            target_scheme = urlparse(target_url).scheme

            await self._validate_pending_subdomains(
                scan_id,
                cfg,
                target_host=target_host,
                target_port=target_port,
                target_scheme=target_scheme,
                only_ids=subdomain_ids,
            )
            if self._finalize_if_paused_or_stopped(scan_id):
                return

            await self._crawl_accessible_subdomains(scan_id, cfg, seed_url=target_url, only_subdomain_ids=subdomain_ids)
        except Exception as exc:
            with session_scope() as db:
                scan = db.get(Scan, scan_id)
                if scan:
                    scan.status = "failed"
                    scan.error_message = str(exc)
                self._add_log(db, scan_id, "ERROR", "fatal", f"Subdomain rescan failed: {exc}")

    async def _crawl_pending_only(self, scan_id: str) -> None:
        try:
            with session_scope() as db:
                scan = db.get(Scan, scan_id)
                if not scan:
                    return
                target_url = scan.target_url
                cfg = ScanConfig(**(scan.config or {}))
            await self._crawl_accessible_subdomains(scan_id, cfg, seed_url=target_url, seed_new_subdomains=False)
        except Exception as exc:
            with session_scope() as db:
                scan = db.get(Scan, scan_id)
                if scan:
                    scan.status = "failed"
                    scan.error_message = str(exc)
                self._add_log(db, scan_id, "ERROR", "fatal", f"Retry failed pages error: {exc}")

    async def _validate_pending_subdomains(
        self,
        scan_id: str,
        cfg: ScanConfig,
        target_host: str,
        target_port: Optional[int],
        target_scheme: str,
        only_ids: Optional[List[int]] = None,
    ) -> None:
        with session_scope() as db:
            scan = db.get(Scan, scan_id)
            if scan:
                scan.status = "validating"
                scan.current_phase = "dns_http_validation"
            query = db.query(Subdomain).filter(Subdomain.scan_id == scan_id, Subdomain.status == "pending")
            if only_ids:
                query = query.filter(Subdomain.id.in_(only_ids))
            pending_subs = [(s.id, s.hostname) for s in query.all()]

        if not pending_subs:
            return

        validator = SubdomainValidationEngine(timeout_seconds=min(cfg.timeout_seconds, 15))
        sem = asyncio.Semaphore(max(cfg.concurrency, 4))

        async def _check_one(sub_id: int, hostname: str) -> None:
            if self._should_abort(scan_id):
                return
            async with sem:
                if self._should_abort(scan_id):
                    return
                with session_scope() as db:
                    scan = db.get(Scan, scan_id)
                    if scan:
                        scan.current_subdomain = hostname
                port = target_port if hostname == target_host else None
                scheme = target_scheme if (hostname == target_host and target_port) else None
                res = await validator.validate(hostname, preferred_port=port, preferred_scheme=scheme)
                with session_scope() as db:
                    sub = db.get(Subdomain, sub_id)
                    if sub:
                        sub.dns_resolved = res.dns_resolved
                        sub.ip_addresses = res.ip_addresses
                        sub.cname_records = res.cname_records
                        sub.http_available = res.http_available
                        sub.https_available = res.https_available
                        sub.http_status_code = res.http_status_code
                        sub.final_url = res.final_url
                        sub.redirect_chain = res.redirect_chain
                        sub.status = res.status
                        sub.error_message = res.error_message
                        sub.last_scanned_at = _utcnow()
                    self._add_log(
                        db,
                        scan_id,
                        "INFO" if res.status == "accessible" else "WARNING",
                        "validation",
                        f"{hostname} -> {res.status} (HTTP={res.http_status_code}, IPs={','.join(res.ip_addresses) or 'none'})",
                    )

        await asyncio.gather(*(_check_one(sid, host) for sid, host in pending_subs))

    async def _crawl_accessible_subdomains(
        self,
        scan_id: str,
        cfg: ScanConfig,
        seed_url: str,
        only_subdomain_ids: Optional[List[int]] = None,
        seed_new_subdomains: bool = True,
        mark_completed: bool = True,
    ) -> None:
        settings = get_settings()
        user_agent = settings.default_user_agent
        extractor = ContentExtractionEngine()
        renderer = PlaywrightRenderer(user_agent=user_agent, timeout_seconds=cfg.timeout_seconds) if cfg.use_playwright else None
        crawler = PageCrawler(
            extractor=extractor,
            renderer=renderer,
            user_agent=user_agent,
            timeout_seconds=cfg.timeout_seconds,
            use_playwright=cfg.use_playwright,
        )

        with session_scope() as db:
            scan = db.get(Scan, scan_id)
            if not scan:
                return
            root_domain = scan.root_domain
            scan.status = "crawling"
            scan.current_phase = "crawling_pages"

            q = db.query(Subdomain).filter(Subdomain.scan_id == scan_id, Subdomain.status == "accessible")
            if only_subdomain_ids:
                q = q.filter(Subdomain.id.in_(only_subdomain_ids))
            accessible_subs = [(s.id, s.hostname, s.final_url, s.https_available) for s in q.order_by(Subdomain.id).all()]

        headers = {"User-Agent": user_agent, "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"}

        try:
            async with httpx.AsyncClient(
                timeout=float(cfg.timeout_seconds),
                headers=headers,
                verify=False,
                follow_redirects=True,
                limits=httpx.Limits(max_connections=cfg.concurrency * 4, max_keepalive_connections=cfg.concurrency * 2),
            ) as client:
                for sub_id, hostname, sub_final_url, https_avail in accessible_subs:
                    if self._finalize_if_paused_or_stopped(scan_id):
                        return

                    # Check global page cap
                    with session_scope() as db:
                        crawled_total = (
                            db.query(func.count(Page.id))
                            .filter(Page.scan_id == scan_id, Page.status == "crawled")
                            .scalar()
                            or 0
                        )
                    if crawled_total >= cfg.max_total_pages:
                        with session_scope() as db:
                            self._add_log(db, scan_id, "INFO", "crawl", f"Reached global page limit ({cfg.max_total_pages})")
                        break

                    with session_scope() as db:
                        scan = db.get(Scan, scan_id)
                        if scan:
                            scan.current_subdomain = hostname

                    base_url = sub_final_url or (f"https://{hostname}/" if https_avail else f"http://{hostname}/")
                    # Preserve explicit target URL (and port) for the entered host
                    parsed_seed = urlparse(seed_url)
                    if (parsed_seed.hostname or "").lower() == hostname:
                        base_url = seed_url

                    # Fetch robots.txt and sitemaps if seeding
                    robots_info = await fetch_robots_txt(base_url, user_agent, client)
                    if seed_new_subdomains:
                        sitemap_files, sitemap_pages = await discover_sitemap_urls(
                            base_url=base_url,
                            target_hostname=hostname,
                            robots_sitemaps=robots_info.sitemaps,
                            client=client,
                            max_urls=cfg.max_pages_per_subdomain,
                        )
                        with session_scope() as db:
                            sub = db.get(Subdomain, sub_id)
                            if sub:
                                sub.robots_txt_status = robots_info.status if cfg.respect_robots else "ignored"
                                sub.sitemap_urls = sitemap_files
                            self._enqueue_pages(
                                db=db,
                                scan_id=scan_id,
                                subdomain_id=sub_id,
                                urls=[(base_url, 0, "seed")] + [(u, 1, "sitemap") for u in sitemap_pages],
                                max_pages_for_sub=cfg.max_pages_per_subdomain,
                            )
                            self._refresh_subdomain_counts(db, sub_id)

                        if sitemap_pages:
                            with session_scope() as db:
                                self._add_log(
                                    db,
                                    scan_id,
                                    "INFO",
                                    "crawl",
                                    f"{hostname}: discovered {len(sitemap_pages)} URLs from {len(sitemap_files)} sitemap(s)",
                                )

                    # Crawl pending pages for this subdomain concurrently with rate limit
                    effective_delay = 1.0 / max(cfg.rate_limit_rps, 0.1)
                    if cfg.respect_robots and robots_info.crawl_delay:
                        effective_delay = max(effective_delay, min(robots_info.crawl_delay, 10.0))

                    rate_lock = asyncio.Lock()
                    last_req_ts = [0.0]

                    async def _rate_wait() -> None:
                        async with rate_lock:
                            now = time.monotonic()
                            wait_for = effective_delay - (now - last_req_ts[0])
                            if wait_for > 0:
                                await asyncio.sleep(wait_for)
                            last_req_ts[0] = time.monotonic()

                    while True:
                        if self._finalize_if_paused_or_stopped(scan_id):
                            return

                        with session_scope() as db:
                            crawled_total = (
                                db.query(func.count(Page.id))
                                .filter(Page.scan_id == scan_id, Page.status == "crawled")
                                .scalar()
                                or 0
                            )
                            if crawled_total >= cfg.max_total_pages:
                                break
                            sub_crawled = (
                                db.query(func.count(Page.id))
                                .filter(Page.subdomain_id == sub_id, Page.status == "crawled")
                                .scalar()
                                or 0
                            )
                            if sub_crawled >= cfg.max_pages_per_subdomain:
                                break

                            batch = (
                                db.query(Page)
                                .filter(Page.subdomain_id == sub_id, Page.status == "pending")
                                .order_by(Page.depth.asc(), Page.id.asc())
                                .limit(cfg.concurrency)
                                .all()
                            )
                            if not batch:
                                break
                            batch_items = [(p.id, p.url, p.depth) for p in batch]
                            for p in batch:
                                p.status = "crawling"

                        async def _process_page(page_id: int, page_url: str, depth: int) -> None:
                            if self._should_abort(scan_id):
                                with session_scope() as db:
                                    p = db.get(Page, page_id)
                                    if p and p.status == "crawling":
                                        p.status = "pending"
                                return

                            await _rate_wait()
                            with session_scope() as db:
                                scan = db.get(Scan, scan_id)
                                if scan:
                                    scan.current_page_url = page_url

                            outcome = await crawler.crawl_url(
                                url=page_url,
                                root_domain=root_domain,
                                robots=robots_info,
                                respect_robots=cfg.respect_robots,
                                client=client,
                            )

                            with session_scope() as db:
                                p = db.get(Page, page_id)
                                if not p:
                                    return

                                if outcome.skipped_reason:
                                    p.status = "skipped"
                                    p.http_status_code = outcome.http_status_code
                                    p.final_url = outcome.final_url
                                    p.content_type = outcome.content_type
                                    p.error_message = outcome.skipped_reason
                                    p.extracted_at = _utcnow()
                                elif outcome.error_message or outcome.extracted is None:
                                    p.status = "failed"
                                    p.http_status_code = outcome.http_status_code
                                    p.final_url = outcome.final_url
                                    p.error_message = outcome.error_message or "Unknown extraction error"
                                    p.retry_count += 1
                                    self._add_log(db, scan_id, "WARNING", "crawl", f"Failed {page_url}: {p.error_message}")
                                else:
                                    ext = outcome.extracted
                                    now_ts = _utcnow()
                                    p.status = "crawled"
                                    p.http_status_code = outcome.http_status_code
                                    p.final_url = outcome.final_url
                                    p.canonical_url = ext.canonical_url
                                    p.content_type = outcome.content_type
                                    p.render_method = outcome.render_method
                                    p.title = ext.title
                                    p.meta_title = ext.meta_title
                                    p.meta_description = ext.meta_description
                                    p.meta_keywords = ext.meta_keywords
                                    p.og_metadata = ext.og_metadata
                                    p.structured_data_jsonld = ext.structured_data_jsonld
                                    p.breadcrumbs = ext.breadcrumbs
                                    p.structured_content = ext.structured_content
                                    p.raw_text = ext.raw_text
                                    p.raw_text_with_chrome = ext.raw_text_with_chrome
                                    p.raw_html_snapshot = ext.raw_html_snapshot
                                    p.iframe_contents = ext.iframe_contents
                                    p.internal_links = ext.internal_links
                                    p.external_links = ext.external_links
                                    p.image_urls = ext.image_urls
                                    p.document_links = ext.document_links
                                    p.word_count = ext.word_count
                                    p.char_count = ext.char_count
                                    p.html_elements_count = len(ext.html_elements)
                                    p.hidden_elements_count = ext.hidden_elements_count
                                    p.internal_links_count = len(ext.internal_links)
                                    p.external_links_count = len(ext.external_links)
                                    p.extracted_at = now_ts

                                    # Replace any prior HtmlElement rows for this page to prevent duplicates on retry/rescan
                                    db.query(HtmlElement).filter(HtmlElement.page_id == p.id).delete(
                                        synchronize_session=False
                                    )
                                    db.flush()
                                    if ext.html_elements:
                                        el_rows = [
                                            HtmlElement(
                                                scan_id=scan_id,
                                                page_id=p.id,
                                                subdomain_id=sub_id,
                                                tag_name=el.tag_name,
                                                text_content=el.text_content,
                                                raw_html=el.raw_html,
                                                attributes_json=el.attributes_json,
                                                html_id=el.html_id,
                                                css_classes=el.css_classes,
                                                css_classes_text=el.css_classes_text,
                                                parent_tag=el.parent_tag,
                                                parent_element_order=el.parent_element_order,
                                                parent_hierarchy=el.parent_hierarchy,
                                                children_info=el.children_info,
                                                xpath=el.xpath,
                                                dom_depth=el.dom_depth,
                                                element_order=el.element_order,
                                                visibility_status=el.visibility_status,
                                                extracted_at=now_ts,
                                            )
                                            for el in ext.html_elements
                                        ]
                                        db.bulk_save_objects(el_rows)

                                    # Enqueue newly discovered internal links if within depth
                                    if depth < cfg.max_depth:
                                        new_urls: List[tuple[str, int, str]] = []
                                        nav_set = set(ext.nav_links)
                                        footer_set = set(ext.footer_links)
                                        pag_set = set(ext.pagination_links)
                                        for link in ext.internal_links:
                                            if is_non_html_asset(link):
                                                continue
                                            src = "link"
                                            if link in pag_set:
                                                src = "pagination"
                                            elif link in nav_set:
                                                src = "nav"
                                            elif link in footer_set:
                                                src = "footer"
                                            new_urls.append((link, depth + 1, src))
                                        self._enqueue_pages(
                                            db=db,
                                            scan_id=scan_id,
                                            subdomain_id=sub_id,
                                            urls=new_urls,
                                            max_pages_for_sub=cfg.max_pages_per_subdomain,
                                        )

                                    # Record any newly discovered subdomains of root_domain found in links
                                    for found_sub in ext.discovered_subdomains:
                                        if belongs_to_root_domain(found_sub, root_domain):
                                            exists_sub = (
                                                db.query(Subdomain.id)
                                                .filter(Subdomain.scan_id == scan_id, Subdomain.hostname == found_sub)
                                                .first()
                                            )
                                            if not exists_sub:
                                                db.add(
                                                    Subdomain(
                                                        scan_id=scan_id,
                                                        hostname=found_sub,
                                                        discovery_sources=["link_discovery"],
                                                        status="pending",
                                                    )
                                                )

                                self._refresh_subdomain_counts(db, sub_id)

                        await asyncio.gather(*(_process_page(pid, purl, d) for pid, purl, d in batch_items))

                    with session_scope() as db:
                        sub = db.get(Subdomain, sub_id)
                        if sub:
                            sub.last_scanned_at = _utcnow()
                            self._refresh_subdomain_counts(db, sub_id)

            if self._finalize_if_paused_or_stopped(scan_id):
                return

            if mark_completed:
                with session_scope() as db:
                    scan = db.get(Scan, scan_id)
                    if scan:
                        scan.status = "completed"
                        scan.current_phase = "completed"
                        scan.current_subdomain = None
                        scan.current_page_url = None
                        scan.completed_at = _utcnow()
                    self._add_log(db, scan_id, "INFO", "complete", "Scan completed successfully")
        finally:
            if renderer is not None:
                await renderer.close()

    def _enqueue_pages(
        self,
        db: Session,
        scan_id: str,
        subdomain_id: int,
        urls: List[tuple[str, int, str]],
        max_pages_for_sub: int,
    ) -> None:
        current_count = (
            db.query(func.count(Page.id))
            .filter(Page.subdomain_id == subdomain_id)
            .scalar()
            or 0
        )
        if current_count >= max_pages_for_sub:
            return

        seen_in_batch: Set[str] = set()
        for raw_url, depth, source in urls:
            if current_count >= max_pages_for_sub:
                break
            norm = normalize_url(raw_url)
            if not norm or norm in seen_in_batch or is_non_html_asset(norm):
                continue
            seen_in_batch.add(norm)
            exists = (
                db.query(Page.id)
                .filter(Page.scan_id == scan_id, Page.normalized_url == norm)
                .first()
            )
            if exists:
                continue
            db.add(
                Page(
                    scan_id=scan_id,
                    subdomain_id=subdomain_id,
                    url=raw_url,
                    normalized_url=norm,
                    status="pending",
                    depth=depth,
                    discovery_source=source,
                )
            )
            current_count += 1

    def _refresh_subdomain_counts(self, db: Session, subdomain_id: int) -> None:
        sub = db.get(Subdomain, subdomain_id)
        if not sub:
            return
        sub.pages_discovered = (
            db.query(func.count(Page.id)).filter(Page.subdomain_id == subdomain_id).scalar() or 0
        )
        sub.pages_crawled = (
            db.query(func.count(Page.id)).filter(Page.subdomain_id == subdomain_id, Page.status == "crawled").scalar() or 0
        )
        sub.pages_failed = (
            db.query(func.count(Page.id)).filter(Page.subdomain_id == subdomain_id, Page.status == "failed").scalar() or 0
        )
        sub.words_extracted = (
            db.query(func.coalesce(func.sum(Page.word_count), 0))
            .filter(Page.subdomain_id == subdomain_id, Page.status == "crawled")
            .scalar()
            or 0
        )
        sub.chars_extracted = (
            db.query(func.coalesce(func.sum(Page.char_count), 0))
            .filter(Page.subdomain_id == subdomain_id, Page.status == "crawled")
            .scalar()
            or 0
        )


def compute_scan_stats(db: Session, scan_id: str) -> ScanStats:
    sub_rows = db.query(Subdomain.status, func.count(Subdomain.id)).filter(Subdomain.scan_id == scan_id).group_by(Subdomain.status).all()
    sub_counts = {status: cnt for status, cnt in sub_rows}

    total_subs = sum(sub_counts.values())
    accessible_subs = sub_counts.get("accessible", 0)
    inaccessible_subs = sub_counts.get("inaccessible", 0)
    unresolved_subs = sub_counts.get("unresolved", 0)
    pending_subs = sub_counts.get("pending", 0)

    page_rows = db.query(Page.status, func.count(Page.id)).filter(Page.scan_id == scan_id).group_by(Page.status).all()
    page_counts = {status: cnt for status, cnt in page_rows}

    total_discovered = sum(page_counts.values())
    crawled = page_counts.get("crawled", 0)
    failed = page_counts.get("failed", 0)
    skipped = page_counts.get("skipped", 0)
    pending_pages = page_counts.get("pending", 0) + page_counts.get("crawling", 0)

    agg = (
        db.query(
            func.coalesce(func.sum(Page.word_count), 0),
            func.coalesce(func.sum(Page.char_count), 0),
            func.coalesce(func.sum(Page.internal_links_count + Page.external_links_count), 0),
        )
        .filter(Page.scan_id == scan_id, Page.status == "crawled")
        .one()
    )

    done_pages = crawled + failed + skipped
    pct = round((done_pages / total_discovered) * 100.0, 1) if total_discovered > 0 else 0.0

    el_rows = (
        db.query(HtmlElement.visibility_status, func.count(HtmlElement.id))
        .filter(HtmlElement.scan_id == scan_id)
        .group_by(HtmlElement.visibility_status)
        .all()
    )
    el_counts = {vis: cnt for vis, cnt in el_rows}
    total_el = sum(el_counts.values())

    snap_rows = (
        db.query(PageSnapshot.status, func.count(PageSnapshot.id))
        .filter(PageSnapshot.scan_id == scan_id)
        .group_by(PageSnapshot.status)
        .all()
    )
    snap_counts = {st: cnt for st, cnt in snap_rows}

    return ScanStats(
        total_subdomains=total_subs,
        accessible_subdomains=accessible_subs,
        inaccessible_subdomains=inaccessible_subs,
        unresolved_subdomains=unresolved_subs,
        pending_subdomains=pending_subs,
        total_pages_discovered=total_discovered,
        total_pages_crawled=crawled,
        total_pages_pending=pending_pages,
        total_pages_failed=failed,
        total_words_extracted=int(agg[0] or 0),
        total_chars_extracted=int(agg[1] or 0),
        total_links_extracted=int(agg[2] or 0),
        total_html_elements=total_el,
        total_hidden_elements=el_counts.get("hidden", 0),
        total_visible_elements=el_counts.get("visible", 0),
        total_snapshots_captured=snap_counts.get("captured", 0),
        total_snapshots_failed=snap_counts.get("failed", 0),
        total_snapshots_pending=snap_counts.get("pending", 0) + snap_counts.get("capturing", 0),
        completion_percentage=pct,
    )


scan_manager = ScanManager()
