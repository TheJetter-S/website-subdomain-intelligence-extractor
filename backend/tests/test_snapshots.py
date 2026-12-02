import json
import sys
import threading
import time
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
from pathlib import Path

from fastapi.testclient import TestClient
from PIL import Image

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.config import get_settings  # noqa: E402
from app.main import app  # noqa: E402


# Minimal 1x1 PNG bytes for lazy image endpoint
TINY_PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x10\x00\x00\x00\x10\x08\x02\x00\x00\x00"
    b"\x90\x91h6\x00\x00\x00\x16IDATx\x9cc`\x18\x05\xa3`\x14\x8c\x82Q0\nF\xc1(\x00\x00\x95\xe0"
    b"\x01\x01\xa4\xa7\xf5\xb2\x00\x00\x00\x00IEND\xaeB`\x82"
)


def test_visual_snapshots_full_suite(tmp_path, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "allow_private_network_scans", True)

    version_flag = {"v": 1}

    class SnapshotTestHandler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            return

        def do_GET(self):
            path = self.path.split("?")[0]
            if path == "/robots.txt":
                self.send_response(200)
                self.send_header("Content-Type", "text/plain")
                self.end_headers()
                self.wfile.write(b"User-agent: *\nAllow: /\n")
                return

            if path == "/lazy-img.png":
                self.send_response(200)
                self.send_header("Content-Type", "image/png")
                self.end_headers()
                self.wfile.write(TINY_PNG)
                return

            if path == "/redirect-about":
                self.send_response(302)
                self.send_header("Location", "/about")
                self.end_headers()
                return

            if path == "/broken-500":
                self.send_response(500)
                self.send_header("Content-Type", "text/html")
                self.end_headers()
                self.wfile.write(b"<h1>Internal Server Error</h1>")
                return

            if path == "/":
                bg = "#0f172a" if version_flag["v"] == 1 else "#7c2d12"
                heading = "Version One Home" if version_flag["v"] == 1 else "Version Two Updated Home"
                html = f"""<!doctype html>
                <html>
                  <head>
                    <meta name="viewport" content="width=device-width, initial-scale=1" />
                    <title>Snapshot Home</title>
                    <style>
                      body {{ margin:0; font-family: sans-serif; background: {bg}; color: #fff; }}
                      .box {{ padding: 40px; }}
                      @media (max-width: 600px) {{ .box {{ background: #0284c7; }} }}
                    </style>
                  </head>
                  <body>
                    <div class="box">
                      <h1>{heading}</h1>
                      <nav>
                        <a href="/about">About</a>
                        <a href="/about">About Again</a>
                        <a href="/long">Long Page</a>
                        <a href="/lazy">Lazy Images</a>
                        <a href="/js-app">JS App</a>
                        <a href="/redirect-about">Redirect</a>
                        <a href="/broken-500">Broken Page</a>
                      </nav>
                    </div>
                  </body>
                </html>"""
            elif path == "/about":
                html = "<!doctype html><html><head><title>About</title></head><body><h1>Static About</h1><p>About page body.</p></body></html>"
            elif path == "/long":
                html = (
                    "<!doctype html><html><head><meta name='viewport' content='width=device-width, initial-scale=1' />"
                    "<title>Long Page</title></head>"
                    "<body><h1>Tall Document</h1>"
                    "<div style='height:4200px;background:linear-gradient(#06b6d4,#1e3a8a);'>Tall Content</div>"
                    "<p>Bottom anchor text</p></body></html>"
                )
            elif path == "/lazy":
                html = """<!doctype html><html><head><title>Lazy Page</title></head><body>
                  <div style="height:1800px;background:#1e293b;color:#fff;padding:24px;">Scroll down</div>
                  <img id="lazy" src="/lazy-img.png" loading="lazy" width="64" height="64" alt="Lazy asset" />
                </body></html>"""
            elif path == "/js-app":
                html = """<!doctype html><html><head><title>JS Rendered</title></head><body>
                  <div id="app"></div>
                  <script>
                    document.getElementById('app').innerHTML =
                      '<div style="padding:40px;background:#14532d;color:#fff;"><h1>Dynamic JS Snapshot</h1></div>';
                  </script>
                </body></html>"""
            else:
                self.send_response(404)
                self.end_headers()
                return

            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(html.encode("utf-8"))

    server = ThreadingHTTPServer(("127.0.0.1", 0), SnapshotTestHandler)
    port = server.server_address[1]
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()

    try:
        with TestClient(app) as client:
            # 1. Run Scan 1 with desktop + tablet + mobile full-page snapshots
            r1 = client.post(
                "/api/scans",
                json={
                    "target_url": f"http://127.0.0.1:{port}/",
                    "config": {
                        "max_depth": 2,
                        "max_pages_per_subdomain": 20,
                        "max_total_pages": 20,
                        "rate_limit_rps": 15.0,
                        "concurrency": 2,
                        "timeout_seconds": 15,
                        "use_playwright": True,
                        "respect_robots": True,
                        "enable_crtsh": False,
                        "enable_dns_bruteforce": False,
                        "enable_search_discovery": False,
                        "enable_api_sources": False,
                        "enable_cli_tools": False,
                        "capture_snapshots": True,
                        "snapshot_viewports": ["desktop", "laptop", "tablet", "mobile"],
                        "snapshot_image_format": "png",
                        "snapshot_concurrency": 2,
                    },
                },
            )
            assert r1.status_code == 200
            scan1_id = r1.json()["id"]

            deadline = time.time() + 60
            s1 = None
            while time.time() < deadline:
                s1 = client.get(f"/api/scans/{scan1_id}").json()
                if s1["status"] == "completed" and s1["snapshot_status"] in ("completed", "failed"):
                    break
                time.sleep(0.5)

            assert s1 is not None
            assert s1["status"] == "completed"
            assert s1["snapshot_status"] == "completed"

            # Verify Snapshot Stats (including failed crawl page recorded explicitly)
            st1 = client.get(f"/api/scans/{scan1_id}/snapshots/stats").json()
            assert st1["pages_captured"] >= 5
            assert st1["failed_snapshots"] >= 1
            assert st1["total_screenshots"] >= 20  # 5+ crawled pages * 4 viewports
            assert st1["total_storage_bytes"] > 0
            assert st1["last_snapshot_at"] is not None

            # Verify per-page and per-subdomain ZIP export scopes
            first_sub_id = st1["subdomain_breakdown"][0]["subdomain_id"]
            first_page_id = client.get(f"/api/scans/{scan1_id}/snapshots").json()["items"][0]["page_id"]
            page_zip = client.get(f"/api/scans/{scan1_id}/snapshots/export/zip?page_id={first_page_id}")
            assert page_zip.status_code == 200
            with zipfile.ZipFile(BytesIO(page_zip.content), "r") as pzf:
                img_entries = [n for n in pzf.namelist() if n.endswith(".png")]
                assert len(img_entries) >= 1
            sub_pdf = client.get(f"/api/scans/{scan1_id}/snapshots/export/pdf?subdomain_id={first_sub_id}")
            assert sub_pdf.status_code == 200
            assert sub_pdf.content.startswith(b"%PDF-")

            # Verify Viewport dimensions & Full-page tall screenshot height (> 4000px on /long)
            long_snaps = client.get(f"/api/scans/{scan1_id}/snapshots?search=Long").json()["items"]
            assert len(long_snaps) == 4
            dpr = max(1, int(settings.snapshot_device_scale_factor))
            for ls in long_snaps:
                assert ls["status"] == "captured"
                assert ls["full_page_height"] > 4000
                if ls["viewport_name"] == "desktop":
                    assert ls["full_page_width"] == 1920 * dpr
                elif ls["viewport_name"] == "laptop":
                    assert ls["full_page_width"] == 1366 * dpr
                elif ls["viewport_name"] == "tablet":
                    assert ls["full_page_width"] == 768
                elif ls["viewport_name"] == "mobile":
                    assert ls["full_page_width"] == 390

            # Verify image serving endpoint returns valid PNG bytes
            first_snap = long_snaps[0]
            img_resp = client.get(first_snap["image_url"])
            assert img_resp.status_code == 200
            assert img_resp.headers["content-type"] == "image/png"
            pil_img = Image.open(BytesIO(img_resp.content))
            assert pil_img.size[1] > 4000

            # Verify ZIP archive folder structure & metadata
            zip_resp = client.get(f"/api/scans/{scan1_id}/snapshots/export/zip")
            assert zip_resp.status_code == 200
            with zipfile.ZipFile(BytesIO(zip_resp.content), "r") as zf:
                names = zf.namelist()
                assert "WebIntel_Snapshots/summary.json" in names
                assert any("snapshot_metadata.json" in n for n in names)
                assert any("/desktop/" in n and n.endswith(".png") for n in names)
                assert any("/mobile/" in n and n.endswith(".png") for n in names)

            # Verify PDF Snapshot Report (including sliced tall full-page screenshot)
            pdf_resp = client.get(f"/api/scans/{scan1_id}/snapshots/export/pdf")
            assert pdf_resp.status_code == 200
            assert pdf_resp.content.startswith(b"%PDF-")
            assert len(pdf_resp.content) > 10_000

            # 2. Mutate homepage visual state and run Scan 2 for Before-and-After comparison
            version_flag["v"] = 2
            r2 = client.post(
                "/api/scans",
                json={
                    "target_url": f"http://127.0.0.1:{port}/",
                    "config": {
                        "max_depth": 1,
                        "max_pages_per_subdomain": 10,
                        "max_total_pages": 10,
                        "rate_limit_rps": 15.0,
                        "concurrency": 2,
                        "timeout_seconds": 15,
                        "use_playwright": True,
                        "respect_robots": True,
                        "enable_crtsh": False,
                        "enable_dns_bruteforce": False,
                        "enable_search_discovery": False,
                        "enable_api_sources": False,
                        "enable_cli_tools": False,
                        "capture_snapshots": True,
                        "snapshot_viewports": ["desktop"],
                        "snapshot_image_format": "png",
                    },
                },
            )
            assert r2.status_code == 200
            scan2_id = r2.json()["id"]

            deadline2 = time.time() + 45
            while time.time() < deadline2:
                s2 = client.get(f"/api/scans/{scan2_id}").json()
                if s2["status"] == "completed" and s2["snapshot_status"] in ("completed", "failed"):
                    break
                time.sleep(0.5)

            # Historical Scan 1 snapshots must still exist and be readable
            assert client.get(first_snap["image_url"]).status_code == 200

            # Compare Scan 1 vs Scan 2 (desktop) -> homepage should show visual difference > 0%
            cmp_res = client.get(
                f"/api/snapshots/compare?left_scan_id={scan1_id}&right_scan_id={scan2_id}&viewport_name=desktop"
            ).json()
            assert cmp_res["total_compared"] >= 1
            home_cmp = [item for item in cmp_res["items"] if item["page_url"].endswith("/")]
            assert len(home_cmp) == 1
            assert home_cmp[0]["diff_percentage"] > 5.0

            diff_img_resp = client.get(home_cmp[0]["diff_image_url"])
            assert diff_img_resp.status_code == 200
            assert diff_img_resp.headers["content-type"] == "image/png"

            # Verify Failed capture recording on /broken-500 using SnapshotBrowserEngine directly
            from app.snapshots.engine import SnapshotBrowserEngine
            import asyncio

            eng = SnapshotBrowserEngine("WebIntelTest/1.0", timeout_seconds=5)
            fail_res = asyncio.run(
                eng.capture_page(
                    scan_id=scan2_id,
                    subdomain_hostname="127.0.0.1",
                    page_id=9999,
                    page_url=f"http://127.0.0.1:{port}/broken-500",
                    normalized_url=f"http://127.0.0.1:{port}/broken-500",
                    viewport_name="desktop",
                    max_retries=0,
                ),
                loop_factory=asyncio.ProactorEventLoop,
            )
            asyncio.run(eng.close(), loop_factory=asyncio.ProactorEventLoop)
            assert fail_res.success is False
            assert fail_res.http_status_code == 500
            assert "500" in (fail_res.error_message or "")

            # Verify Snapshot Pause / Stop / Auth guard
            monkeypatch.setattr(settings, "webintel_admin_token", "snap-secret")
            assert (
                client.post(
                    f"/api/scans/{scan2_id}/snapshots/start",
                    json={"viewports": ["desktop"]},
                ).status_code
                == 401
            )
            monkeypatch.setattr(settings, "webintel_admin_token", "")

            assert client.delete(f"/api/scans/{scan1_id}").status_code == 200
            assert client.delete(f"/api/scans/{scan2_id}").status_code == 200

            # Regression test: single-click POST /snapshots/start with capture_snapshots=False must flush
            # immediately (not return 0 / mark completed with pending rows!) and capture all snapshots.
            resp3 = client.post(
                "/api/scans",
                json={
                    "target_url": f"http://127.0.0.1:{port}/",
                    "config": {
                        "max_depth": 1,
                        "max_pages_per_subdomain": 10,
                        "max_total_pages": 10,
                        "use_playwright": False,
                        "respect_robots": False,
                        "enable_crtsh": False,
                        "enable_dns_bruteforce": False,
                        "enable_search_discovery": False,
                        "enable_api_sources": False,
                        "enable_cli_tools": False,
                        "capture_snapshots": False,
                    },
                },
            )
            assert resp3.status_code == 200
            scan3_id = resp3.json()["id"]

            deadline3 = time.time() + 30
            while time.time() < deadline3:
                s3 = client.get(f"/api/scans/{scan3_id}").json()
                if s3["status"] == "completed":
                    break
                time.sleep(0.3)
            assert s3["status"] == "completed"
            assert s3["snapshot_status"] == "idle"

            # Clicking start with a non-matching subdomain keeps status idle (not completed with 0 shots)
            empty_start = client.post(
                f"/api/scans/{scan3_id}/snapshots/start",
                json={"viewports": ["desktop"], "subdomain_ids": [999999]},
            )
            assert empty_start.status_code == 200
            assert empty_start.json()["queued_snapshots"] == 0
            assert client.get(f"/api/scans/{scan3_id}/snapshots/stats").json()["snapshot_status"] == "idle"

            # Single-click POST /snapshots/start must queue & capture all crawled pages
            start3 = client.post(
                f"/api/scans/{scan3_id}/snapshots/start",
                json={"viewports": ["desktop"], "image_format": "png"},
            )
            assert start3.status_code == 200
            assert start3.json()["queued_snapshots"] >= 2

            deadline4 = time.time() + 45
            while time.time() < deadline4:
                st3 = client.get(f"/api/scans/{scan3_id}/snapshots/stats").json()
                if st3["snapshot_status"] == "completed" and st3["pending_snapshots"] == 0:
                    break
                time.sleep(0.4)
            assert st3["snapshot_status"] == "completed"
            assert st3["pending_snapshots"] == 0
            assert st3["total_screenshots"] >= 2

            # Verify force_recapture cleanly replaces existing snapshots with Desktop HD captures
            recap3 = client.post(
                f"/api/scans/{scan3_id}/snapshots/start",
                json={"viewports": ["desktop"], "image_format": "png", "force_recapture": True},
            )
            assert recap3.status_code == 200
            assert recap3.json()["queued_snapshots"] >= 2
            deadline5 = time.time() + 45
            while time.time() < deadline5:
                st4 = client.get(f"/api/scans/{scan3_id}/snapshots/stats").json()
                if st4["snapshot_status"] == "completed" and st4["pending_snapshots"] == 0:
                    break
                time.sleep(0.4)
            assert st4["snapshot_status"] == "completed"
            assert st4["total_screenshots"] >= 2

            # Verify multi-subdomain folder & metadata organization across 2+ subdomains
            from app.database import session_scope
            from app.models import Page, PageSnapshot, Subdomain
            from app.snapshots.storage import SnapshotStorage, build_storage_key

            with session_scope() as db:
                sub2 = Subdomain(scan_id=scan3_id, hostname="blog.example.com", status="accessible", pages_discovered=1, pages_crawled=1)
                db.add(sub2)
                db.flush()
                pg2 = Page(
                    scan_id=scan3_id,
                    subdomain_id=sub2.id,
                    url="http://blog.example.com/",
                    normalized_url="http://blog.example.com/",
                    final_url="http://blog.example.com/",
                    status="crawled",
                    http_status_code=200,
                    title="Blog Subdomain Home",
                )
                db.add(pg2)
                db.flush()
                key2 = build_storage_key(scan3_id, "blog.example.com", "desktop", "http://blog.example.com/", pg2.id, "png")
                SnapshotStorage().save_bytes(key2, TINY_PNG, "image/png")
                db.add(
                    PageSnapshot(
                        scan_id=scan3_id,
                        subdomain_id=sub2.id,
                        page_id=pg2.id,
                        page_url="http://blog.example.com/",
                        normalized_url="http://blog.example.com/",
                        viewport_name="desktop",
                        viewport_width=1920,
                        viewport_height=1080,
                        full_page_width=1920,
                        full_page_height=1080,
                        image_format="png",
                        status="captured",
                        storage_backend="local",
                        storage_key=key2,
                        file_size_bytes=len(TINY_PNG),
                    )
                )

            st_multi = client.get(f"/api/scans/{scan3_id}/snapshots/stats").json()
            assert st_multi["total_subdomains"] == 2
            hosts = {b["hostname"] for b in st_multi["subdomain_breakdown"]}
            assert "blog.example.com" in hosts
            multi_zip = client.get(f"/api/scans/{scan3_id}/snapshots/export/zip")
            assert multi_zip.status_code == 200
            with zipfile.ZipFile(BytesIO(multi_zip.content), "r") as mzf:
                mnames = mzf.namelist()
                assert "WebIntel_Snapshots/blog.example.com/snapshot_metadata.json" in mnames
                assert any(n.startswith("WebIntel_Snapshots/blog.example.com/desktop/") and n.endswith(".png") for n in mnames)
                assert any(n.startswith("WebIntel_Snapshots/127.0.0.1/desktop/") and n.endswith(".png") for n in mnames)
            multi_pdf = client.get(f"/api/scans/{scan3_id}/snapshots/export/pdf")
            assert multi_pdf.status_code == 200
            assert multi_pdf.content.startswith(b"%PDF-")

            assert client.delete(f"/api/scans/{scan3_id}").status_code == 200
    finally:
        server.shutdown()
