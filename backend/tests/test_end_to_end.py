import json
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pandas as pd
from docx import Document
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.config import get_settings  # noqa: E402
from app.extractor.engine import ContentExtractionEngine  # noqa: E402
from app.main import app  # noqa: E402
from app.utils.url_utils import extract_root_domain, normalize_url  # noqa: E402


def _make_site_handler():
    class SiteHandler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            return

        def do_GET(self):
            path = self.path.split("?")[0]
            full_path = self.path
            host = self.headers.get("Host", "127.0.0.1")

            if path == "/robots.txt":
                body = (
                    "User-agent: *\n"
                    "Disallow: /disallowed\n"
                    f"Sitemap: http://{host}/sitemap.xml\n"
                ).encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/plain")
                self.end_headers()
                self.wfile.write(body)
                return

            if path == "/sitemap.xml":
                body = (
                    '<?xml version="1.0" encoding="UTF-8"?>'
                    '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
                    f"<url><loc>http://{host}/sitemap-only</loc></url>"
                    "</urlset>"
                ).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/xml")
                self.end_headers()
                self.wfile.write(body)
                return

            if path == "/docs/guide.pdf":
                self.send_response(200)
                self.send_header("Content-Type", "application/pdf")
                self.end_headers()
                self.wfile.write(b"%PDF-1.4\n%Mock PDF document\n")
                return

            if path == "/redirect-me":
                self.send_response(302)
                self.send_header("Location", "/about")
                self.end_headers()
                return

            pages = {
                "/": """<!doctype html>
                <html>
                <head>
                  <title>Home — Acme Intelligence Corp</title>
                  <meta name="description" content="Acme root homepage description.">
                  <meta name="keywords" content="acme, intelligence, crawler">
                  <meta property="og:title" content="Acme OG Title">
                  <link rel="canonical" href="http://{host}/">
                  <script type="application/ld+json">{{"@context":"https://schema.org","@type":"Organization","name":"Acme"}}</script>
                </head>
                <body>
                  <nav aria-label="Main navigation">
                    <a href="/about">About Us</a>
                    <a href="/catalog?page=1">Catalog</a>
                    <a href="/spa">Dynamic SPA</a>
                    <a href="/contact">Contact</a>
                    <a href="/disallowed">Private Area</a>
                  </nav>
                  <main>
                    <h1>Welcome to Acme Intelligence</h1>
                    <p>Preserving exact spelling, punctuation, and structure — including em-dashes &amp; quotes!</p>
                    <p>Second paragraph with <a href="/redirect-me">redirect link</a> and <a href="/docs/guide.pdf">User Guide PDF</a>.</p>
                    <a href="https://external.example.org/partner">External Partner</a>
                    <img src="/logo.png" alt="Acme Brand Mark" />
                  </main>
                  <footer><p>Copyright 2026 Acme Corp.</p></footer>
                </body>
                </html>""",
                "/about": """<!doctype html><html><head><title>About Acme</title></head><body>
                  <nav aria-label="breadcrumb"><ol><li>Home</li><li>About</li></ol></nav>
                  <h1>About Our Platform</h1>
                  <h2>Engineering Standards</h2>
                  <p>UNIQUE_ABOUT_MARKER: Built for complete content fidelity across every accessible page.</p>
                  <table><thead><tr><th>Module</th><th>Engine</th></tr></thead><tbody><tr><td>Crawler</td><td>Playwright + httpx</td></tr></tbody></table>
                </body></html>""",
                "/catalog?page=1": """<!doctype html><html><head><title>Catalog Page 1</title></head><body>
                  <h1>Product Catalog — Page 1</h1>
                  <ul><li>Item Alpha</li><li>Item Beta</li></ul>
                  <a rel="next" href="/catalog?page=2">Next Page</a>
                </body></html>""",
                "/catalog?page=2": """<!doctype html><html><head><title>Catalog Page 2</title></head><body>
                  <h1>Product Catalog — Page 2</h1>
                  <p>UNIQUE_PAGINATION_MARKER: Page two items Gamma and Delta.</p>
                </body></html>""",
                "/sitemap-only": """<!doctype html><html><head><title>Sitemap Discovered Page</title></head><body>
                  <h1>Sitemap Hidden Entry</h1>
                  <p>UNIQUE_SITEMAP_MARKER: Discovered exclusively via sitemap.xml.</p>
                </body></html>""",
                "/contact": """<!doctype html><html><head><title>Contact Us</title></head><body>
                  <h1>Contact Support</h1>
                  <form>
                    <label for="email">Work Email Address</label>
                    <input id="email" type="email" placeholder="you@company.com" />
                    <button type="submit" aria-label="Submit inquiry form">Send Inquiry</button>
                  </form>
                </body></html>""",
                "/spa": """<!doctype html><html><head><title>SPA App</title></head><body>
                  <div id="root"></div>
                  <script>
                    document.getElementById('root').innerHTML =
                      '<h1>Dynamic Client Rendered Page</h1><p>UNIQUE_SPA_MARKER: Rendered via Playwright JavaScript execution.</p>';
                  </script>
                </body></html>""",
                "/disallowed": """<!doctype html><html><head><title>Disallowed</title></head><body>
                  <p>SHOULD_NOT_BE_CRAWLED_ROBOTS</p>
                </body></html>""",
            }

            # Add 6 extra linked pages from /about or /sitemap-only? Let's serve /extra/1..6 linked from /catalog?page=2
            if full_path == "/catalog?page=2":
                links_html = "".join(f'<a href="/extra/{i}">Extra Page {i}</a>' for i in range(1, 7))
                html = f"""<!doctype html><html><head><title>Catalog Page 2</title></head><body>
                  <h1>Product Catalog — Page 2</h1>
                  <p>UNIQUE_PAGINATION_MARKER: Page two items Gamma and Delta.</p>
                  {links_html}
                </body></html>"""
            elif path.startswith("/extra/"):
                idx = path.split("/")[-1]
                html = f"""<!doctype html><html><head><title>Extra Detail {idx}</title></head><body>
                  <h1>Extra Section {idx}</h1>
                  <p>UNIQUE_EXTRA_MARKER_{idx}: Full content preservation verification paragraph number {idx}.</p>
                </body></html>"""
            elif full_path in pages:
                html = pages[full_path].format(host=host)
            else:
                self.send_response(404)
                self.end_headers()
                return

            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(html.encode("utf-8"))

    return SiteHandler


def test_url_utils_and_extraction():
    assert extract_root_domain("https://docs.sub.example.co.uk:8443/path") == "example.co.uk"
    assert extract_root_domain("https://api.example.com/v1") == "example.com"
    assert normalize_url("/about/?utm_source=test&b=2&a=1#sec", "https://example.com/") == "https://example.com/about?a=1&b=2"

    html = """<!doctype html>
    <html>
      <head>
        <title>Test Title</title>
        <meta name="description" content="Exact meta desc." />
        <meta name="keywords" content="k1, k2" />
        <meta property="og:title" content="OG Test" />
        <script type="application/ld+json">{"@type": "WebPage", "name": "Test"}</script>
      </head>
      <body>
        <nav><a href="/home">Home</a></nav>
        <main>
          <h1>Heading One</h1>
          <h3>Heading Three</h3>
          <p>Original spelling, punctuation: can't, won't — exact text.</p>
          <div>Standalone meaningful div text</div>
          <span>Standalone span text</span>
          <ul><li>Bullet item A</li></ul>
          <table><thead><tr><th>Col1</th></tr></thead><tbody><tr><td>Val1</td></tr></tbody></table>
          <form><label for="n">Your Name</label><input id="n" placeholder="Enter name" /><button>Save</button></form>
          <img src="/a.png" alt="Diagram alt text" />
          <a href="/report.pdf">Download PDF</a>
        </main>
        <footer><p>Footer copyright</p></footer>
        <script>var tracking = 123;</script>
      </body>
    </html>"""

    ext = ContentExtractionEngine().extract(html, "https://sub.example.com/page", "example.com")
    assert ext.title == "Test Title"
    assert ext.meta_description == "Exact meta desc."
    assert ext.og_metadata["og:title"] == "OG Test"
    assert len(ext.structured_data_jsonld) == 1
    assert any(h["level"] == "H1" and h["text"] == "Heading One" for h in ext.structured_content["headings"])
    assert any(h["level"] == "H3" and h["text"] == "Heading Three" for h in ext.structured_content["headings"])
    assert "Original spelling, punctuation: can't, won't — exact text." in ext.raw_text
    assert "Standalone meaningful div text" in ext.raw_text
    assert "Footer copyright" in ext.raw_text_with_chrome
    assert "var tracking" not in ext.raw_text_with_chrome
    assert "https://sub.example.com/report.pdf" in ext.document_links
    assert ext.structured_content["form_fields"][0]["text"] == "Your Name"
    assert ext.structured_content["buttons"] == ["Save"]
    assert ext.structured_content["image_alts"][0]["alt"] == "Diagram alt text"


def test_full_scan_and_reports_end_to_end(tmp_path, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "allow_private_network_scans", True)

    server = ThreadingHTTPServer(("127.0.0.1", 0), _make_site_handler())
    port = server.server_address[1]
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()

    try:
        with TestClient(app) as client:
            health = client.get("/api/health")
            assert health.status_code == 200

            create_resp = client.post(
                "/api/scans",
                json={
                    "target_url": f"http://127.0.0.1:{port}/",
                    "config": {
                        "max_depth": 4,
                        "max_pages_per_subdomain": 50,
                        "max_total_pages": 100,
                        "rate_limit_rps": 15.0,
                        "concurrency": 4,
                        "timeout_seconds": 15,
                        "use_playwright": True,
                        "respect_robots": True,
                        "enable_crtsh": False,
                        "enable_dns_bruteforce": False,
                        "enable_search_discovery": False,
                        "enable_api_sources": False,
                        "enable_cli_tools": False,
                        "capture_snapshots": False,
                    },
                },
            )
            assert create_resp.status_code == 200
            scan_id = create_resp.json()["id"]

            # Poll until completed (timeout 45s)
            deadline = time.time() + 45
            final_scan = None
            while time.time() < deadline:
                r = client.get(f"/api/scans/{scan_id}")
                assert r.status_code == 200
                final_scan = r.json()
                if final_scan["status"] in ("completed", "failed", "stopped"):
                    break
                time.sleep(0.4)

            assert final_scan is not None
            assert final_scan["status"] == "completed", f"Scan did not complete: {final_scan}"

            subs = client.get(f"/api/scans/{scan_id}/subdomains").json()
            assert len(subs) == 1
            assert subs[0]["status"] == "accessible"
            assert subs[0]["http_status_code"] == 200

            pages_res = client.get(f"/api/scans/{scan_id}/pages?page_size=100").json()
            crawled_pages = [p for p in pages_res["items"] if p["status"] == "crawled"]
            crawled_urls = {p["url"] for p in crawled_pages}

            # Verify full coverage: root + about + catalog 1 & 2 + sitemap-only + contact + spa + 6 extra pages = 13 pages!
            assert len(crawled_pages) >= 13, f"Expected >=13 crawled pages, got {len(crawled_pages)}: {crawled_urls}"
            assert not any("/disallowed" in u and p["status"] == "crawled" for p in pages_res["items"] for u in [p["url"]])

            # Verify content search across pages (including SPA JS-rendered content & sitemap & pagination & extras)
            spa_search = client.get(f"/api/scans/{scan_id}/pages?search=UNIQUE_SPA_MARKER").json()
            assert spa_search["total"] == 1
            spa_detail = client.get(f"/api/scans/{scan_id}/pages/{spa_search['items'][0]['id']}").json()
            assert "UNIQUE_SPA_MARKER: Rendered via Playwright JavaScript execution." in spa_detail["raw_text"]

            # Verify Export Preview matches exact crawled page count
            preview = client.get(f"/api/scans/{scan_id}/export/preview").json()
            assert preview["pages_count"] == len(crawled_pages)

            # Verify PDF export
            pdf_resp = client.get(f"/api/scans/{scan_id}/export/pdf")
            assert pdf_resp.status_code == 200
            assert pdf_resp.content.startswith(b"%PDF-")
            assert len(pdf_resp.content) > 5000

            # Verify DOCX export contains ALL crawled pages without truncation!
            docx_resp = client.get(f"/api/scans/{scan_id}/export/docx")
            assert docx_resp.status_code == 200
            docx_file = tmp_path / "report.docx"
            docx_file.write_bytes(docx_resp.content)
            doc = Document(str(docx_file))
            full_doc_text = "\n".join(p.text for p in doc.paragraphs)
            for tbl in doc.tables:
                for row in tbl.rows:
                    full_doc_text += "\n" + " ".join(c.text for c in row.cells)

            assert "UNIQUE_ABOUT_MARKER" in full_doc_text
            assert "UNIQUE_PAGINATION_MARKER" in full_doc_text
            assert "UNIQUE_SITEMAP_MARKER" in full_doc_text
            assert "UNIQUE_SPA_MARKER" in full_doc_text
            for i in range(1, 7):
                assert f"UNIQUE_EXTRA_MARKER_{i}" in full_doc_text

            # Verify JSON export
            json_resp = client.get(f"/api/scans/{scan_id}/export/json")
            assert json_resp.status_code == 200
            exported_json = json.loads(json_resp.text)
            assert len(exported_json["pages"]) == len(crawled_pages)

            # Verify CSV export (element-level rows; verify crawled pages are represented)
            csv_resp = client.get(f"/api/scans/{scan_id}/export/csv")
            assert csv_resp.status_code == 200
            csv_file = tmp_path / "inventory.csv"
            csv_file.write_bytes(csv_resp.content)
            df = pd.read_csv(csv_file)
            assert len(df) >= len(crawled_pages)
            assert set(["element_id", "tag_name", "xpath", "page_url", "subdomain"]).issubset(df.columns)
            assert df["page_url"].nunique() == len(crawled_pages)

            # Verify scoped export (selected 2 pages)
            two_ids = f"{crawled_pages[0]['id']},{crawled_pages[1]['id']}"
            scoped_preview = client.get(f"/api/scans/{scan_id}/export/preview?page_ids={two_ids}").json()
            assert scoped_preview["pages_count"] == 2
            scoped_json = json.loads(client.get(f"/api/scans/{scan_id}/export/json?page_ids={two_ids}").text)
            assert len(scoped_json["pages"]) == 2

            # Verify scan history listing & delete
            history = client.get("/api/scans").json()
            assert any(s["id"] == scan_id for s in history)

            # Verify pause/stop controls on a new scan
            p_resp = client.post(
                "/api/scans",
                json={"target_url": f"http://127.0.0.1:{port}/", "config": {"rate_limit_rps": 1.0}},
            )
            p_id = p_resp.json()["id"]
            assert client.post(f"/api/scans/{p_id}/pause").status_code == 200
            assert client.post(f"/api/scans/{p_id}/stop").status_code == 200
            assert client.delete(f"/api/scans/{p_id}").status_code == 200
            assert client.delete(f"/api/scans/{scan_id}").status_code == 200
    finally:
        server.shutdown()


def test_validation_classifications(monkeypatch):
    import asyncio
    from app.validation.engine import SubdomainValidationEngine

    settings = get_settings()
    monkeypatch.setattr(settings, "allow_private_network_scans", True)

    validator = SubdomainValidationEngine(timeout_seconds=3)
    unresolved = asyncio.run(validator.validate("nonexistent-host-99887766.invalid"))
    assert unresolved.dns_resolved is False
    assert unresolved.status == "unresolved"

    # Closed local port -> DNS resolves (127.0.0.1) but HTTP unreachable -> inaccessible
    inaccessible = asyncio.run(validator.validate("127.0.0.1", preferred_port=59998, preferred_scheme="http"))
    assert inaccessible.dns_resolved is True
    assert inaccessible.status == "inaccessible"

