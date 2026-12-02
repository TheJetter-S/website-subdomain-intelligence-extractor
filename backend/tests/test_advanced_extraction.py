import json
import sys
import threading
import time
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
from pathlib import Path

import pandas as pd
from bs4 import BeautifulSoup, Tag
from docx import Document
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.config import get_settings  # noqa: E402
from app.extractor.engine import ContentExtractionEngine  # noqa: E402
from app.main import app  # noqa: E402
from app.utils.security import validate_url_safety  # noqa: E402


EXPECTED_TAGS = [
    "html", "head", "title", "meta", "body", "header", "nav", "main",
    "section", "article", "aside", "footer", "div", "span", "p",
    "h1", "h2", "h3", "h4", "h5", "h6", "a", "button", "label",
    "input", "textarea", "select", "option", "li", "ul", "ol",
    "table", "tr", "th", "td", "blockquote", "pre", "code",
    "strong", "b", "em", "i", "small", "mark", "figure", "figcaption",
    "img", "iframe",
]


def _build_comprehensive_html() -> str:
    repeated_paragraphs = "\n".join(
        f'<p id="para-{i}" class="description item-copy">Repeated paragraph number {i}: cybersecurity telemetry.</p>'
        for i in range(1, 21)
    )
    repeated_spans = "\n".join(
        f'<span class="badge-span">Span label {i}</span>'
        for i in range(1, 13)
    )
    return f"""<!doctype html>
<html lang="en">
  <head>
    <meta charset="utf-8" />
    <meta name="description" content="Comprehensive tag extraction verification page." />
    <title>Advanced Tag Matrix</title>
    <script type="application/ld+json">{{"@context":"https://schema.org","@type":"Article","name":"Tag Matrix"}}</script>
    <style>.hidden-box {{ display: none; }}</style>
  </head>
  <body>
    <header id="top-header" class="site-header">
      <nav id="main-nav" class="primary-nav">
        <ul>
          <li><a href="/subpage">Subpage Link</a></li>
          <li><a href="/dynamic">Dynamic Page</a></li>
        </ul>
      </nav>
    </header>
    <main id="content-root" class="main-shell">
      <section class="hero-section">
        <article class="lead-article">
          <h1>Heading One</h1>
          <h2>Heading Two</h2>
          <h3>Heading Three</h3>
          <h4>Heading Four</h4>
          <h5>Heading Five</h5>
          <h6>Heading Six</h6>
          <div class="nested-outer">
            Direct outer div text
            <div class="nested-inner">
              {repeated_paragraphs}
            </div>
          </div>
          <div class="span-rack">{repeated_spans}</div>
          <blockquote cite="https://example.com"><p>Quoted intelligence statement.</p></blockquote>
          <pre><code>SELECT * FROM html_elements;</code></pre>
          <p>Inline formatting: <strong>Strong</strong> <b>Bold</b> <em>Emphasis</em> <i>Italic</i> <small>Small</small> <mark>Highlighted</mark>.</p>
          <ol><li>Ordered Step 1</li><li>Ordered Step 2</li></ol>
          <table id="data-grid">
            <thead><tr><th>Tag</th><th>Status</th></tr></thead>
            <tbody><tr><td>p</td><td>Verified</td></tr></tbody>
          </table>
          <figure>
            <img src="/diagram.png" alt="Architecture diagram" />
            <figcaption>Figure 1: Architecture layout</figcaption>
          </figure>
          <form>
            <label for="u-name">Analyst Name</label>
            <input id="u-name" type="text" placeholder="Jane Doe" />
            <textarea placeholder="Notes"></textarea>
            <select><option value="high">High Priority</option></select>
            <button type="button" class="cta-btn">Inspect</button>
          </form>
          <div id="secret-hidden" style="display:none" class="hidden-panel">
            <p>HIDDEN_DOM_MARKER: This paragraph is hidden in DOM.</p>
          </div>
          <div aria-hidden="true"><p>ARIA_HIDDEN_MARKER: Screen-reader hidden copy.</p></div>
          <iframe title="Embedded Intel Frame" src="/frame.html"></iframe>
        </article>
        <aside class="sidebar-notes"><p>Sidebar intelligence note.</p></aside>
      </section>
    </main>
    <footer id="site-footer" class="footer-bar">
      <p>Footer legal notice.</p>
    </footer>
  </body>
</html>"""


def test_comprehensive_40plus_tags_repeated_and_hidden():
    html = _build_comprehensive_html()
    ext = ContentExtractionEngine().extract(
        html,
        "https://docs.example.com/matrix",
        "example.com",
        iframe_contents=[{"src": "/frame.html", "title": "Embedded Intel Frame", "text": "IFRAME_FRAME_TEXT"}],
    )

    # 1. Verify exact DOM element count parity against independent BeautifulSoup traversal
    soup = BeautifulSoup(html, "lxml")
    expected_tags = [
        t for t in soup.find_all(True)
        if isinstance(t, Tag)
        and t.name.lower() != "style"
        and not (t.name.lower() == "script" and "ld+json" not in (t.get("type") or "").lower())
    ]
    assert len(ext.html_elements) == len(expected_tags)
    assert ext.source_dom_element_count == len(expected_tags)

    # 2. Verify all 48 specified HTML tags are extracted
    extracted_tag_set = {el.tag_name for el in ext.html_elements}
    for tag in EXPECTED_TAGS:
        assert tag in extracted_tag_set, f"Missing tag <{tag}>"

    # 3. Verify repeated elements are NEVER merged or dropped (20 repeated <p> + blockquote/inline/hidden/aside/footer)
    p_elements = [el for el in ext.html_elements if el.tag_name == "p"]
    repeated_p = [el for el in p_elements if "item-copy" in el.css_classes]
    assert len(repeated_p) == 20
    for i, pel in enumerate(repeated_p, start=1):
        assert pel.html_id == f"para-{i}"
        assert pel.attributes_json["class"] == ["description", "item-copy"]
        assert pel.parent_tag == "div"
        assert "/html/body/main/section/article/div[1]/div/p" in pel.xpath
        assert f"Repeated paragraph number {i}: cybersecurity telemetry." == pel.text_content

    span_elements = [el for el in ext.html_elements if el.tag_name == "span" and "badge-span" in el.css_classes]
    assert len(span_elements) == 12

    # 4. Verify visibility classifications are kept strictly separate
    hidden_ps = [el for el in ext.html_elements if "HIDDEN_DOM_MARKER" in el.text_content and el.tag_name == "p"]
    assert len(hidden_ps) == 1
    assert hidden_ps[0].visibility_status == "hidden"

    aria_hidden_ps = [el for el in ext.html_elements if "ARIA_HIDDEN_MARKER" in el.text_content and el.tag_name == "p"]
    assert len(aria_hidden_ps) == 1
    assert aria_hidden_ps[0].visibility_status == "hidden"

    # Hidden marker must NOT bleed into clean visible raw_text
    assert "HIDDEN_DOM_MARKER" not in ext.raw_text
    assert "ARIA_HIDDEN_MARKER" not in ext.raw_text

    meta_els = [el for el in ext.html_elements if el.tag_name == "meta"]
    assert all(el.visibility_status == "metadata" for el in meta_els)

    ld_els = [el for el in ext.html_elements if el.tag_name == "script"]
    assert len(ld_els) == 1 and ld_els[0].visibility_status == "structured_data"

    iframe_els = [el for el in ext.html_elements if el.tag_name == "iframe"]
    assert len(iframe_els) == 1 and iframe_els[0].visibility_status == "iframe"
    assert "IFRAME_FRAME_TEXT" in iframe_els[0].text_content


def test_ssrf_protection_blocks_private_and_local_targets(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "allow_private_network_scans", False)

    for bad_url in (
        "http://127.0.0.1:8000/",
        "http://localhost/admin",
        "http://169.254.169.254/latest/meta-data/",
        "http://10.0.0.1/",
        "http://192.168.1.10/",
    ):
        ok, err, _ = validate_url_safety(bad_url)
        assert ok is False, f"Expected SSRF block for {bad_url}"
        assert err is not None

    with TestClient(app) as client:
        resp = client.post("/api/scans", json={"target_url": "http://127.0.0.1:8000/"})
        assert resp.status_code == 400


def test_admin_auth_guard_when_configured(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "webintel_admin_token", "secret-token-123")

    with TestClient(app) as client:
        unauth = client.post("/api/scans", json={"target_url": "https://example.com"})
        assert unauth.status_code == 401

        bad = client.post(
            "/api/scans",
            headers={"X-API-Key": "wrong"},
            json={"target_url": "https://example.com"},
        )
        assert bad.status_code == 401


def test_dynamic_playwright_search_elements_and_exports(tmp_path, monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "allow_private_network_scans", True)

    matrix_html = _build_comprehensive_html()
    dynamic_html = """<!doctype html>
    <html>
      <head><title>React Dynamic Page</title></head>
      <body>
        <div id="root"></div>
        <button id="acc-btn" type="button" aria-expanded="false" onclick="document.getElementById('acc-body').style.display='block'">Expand Accordion</button>
        <div id="acc-body" style="display:none"><p>ACCORDION_REVEALED_TEXT: Loaded after safe interaction.</p></div>
        <script>
          document.getElementById('root').innerHTML =
            '<main><h1>React Rendered Heading</h1><p class="react-copy">REACT_DYNAMIC_SENTENCE: Exact dynamic paragraph content.</p></main>';
        </script>
      </body>
    </html>"""

    class AdvHandler(BaseHTTPRequestHandler):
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
            if path == "/subpage":
                body = "<!doctype html><html><head><title>Subpage</title></head><body><p>SUBPAGE_COPY</p></body></html>"
            elif path == "/dynamic":
                body = dynamic_html
            elif path == "/frame.html":
                body = "<!doctype html><html><body><p>IFRAME_INNER_BODY</p></body></html>"
            elif path == "/":
                body = matrix_html
            else:
                self.send_response(404)
                self.end_headers()
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(body.encode("utf-8"))

    server = ThreadingHTTPServer(("127.0.0.1", 0), AdvHandler)
    port = server.server_address[1]
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()

    try:
        with TestClient(app) as client:
            c_resp = client.post(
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
                        "capture_snapshots": False,
                    },
                },
            )
            assert c_resp.status_code == 200
            scan_id = c_resp.json()["id"]

            deadline = time.time() + 45
            final_scan = None
            while time.time() < deadline:
                s = client.get(f"/api/scans/{scan_id}").json()
                final_scan = s
                if s["status"] in ("completed", "failed", "stopped"):
                    break
                time.sleep(0.4)

            assert final_scan is not None and final_scan["status"] == "completed"

            # 1. HTML Intelligence Endpoint
            intel = client.get(f"/api/scans/{scan_id}/html-intelligence").json()
            assert intel["total_paragraphs"] >= 23
            assert intel["total_headings"] >= 7
            assert intel["total_hidden_elements"] >= 1
            assert intel["total_pages_processed"] >= 3
            assert any(row["tag"] == "p" for row in intel["tag_distribution"])

            # 2. Element Explorer Filtering (by tag + class + ID)
            p_elems = client.get(f"/api/scans/{scan_id}/elements?tag_name=p&css_class=item-copy&page_size=50").json()
            assert p_elems["total"] == 20

            id_elems = client.get(f"/api/scans/{scan_id}/elements?html_id=para-15").json()
            assert id_elems["total"] == 1
            assert "Repeated paragraph number 15" in id_elems["items"][0]["text_content"]

            # 3. Global Search across dynamic JS & accordion content
            g_react = client.get(f"/api/scans/{scan_id}/search?q=REACT_DYNAMIC_SENTENCE").json()
            assert g_react["total_matches"] >= 1
            assert any(m["tag_name"] == "p" for m in g_react["items"])

            g_acc = client.get(f"/api/scans/{scan_id}/search?q=ACCORDION_REVEALED_TEXT").json()
            assert g_acc["total_matches"] >= 1

            # 4. Retry/rescan must NOT duplicate elements
            initial_total_elements = intel["total_elements"]
            sub_id = client.get(f"/api/scans/{scan_id}/subdomains").json()[0]["id"]
            rescan_r = client.post(
                f"/api/scans/{scan_id}/rescan-subdomains",
                json={"subdomain_ids": [sub_id]},
            )
            assert rescan_r.status_code == 200
            deadline2 = time.time() + 45
            while time.time() < deadline2:
                s2 = client.get(f"/api/scans/{scan_id}").json()
                if s2["status"] in ("completed", "failed", "stopped"):
                    break
                time.sleep(0.4)
            intel_after = client.get(f"/api/scans/{scan_id}/html-intelligence").json()
            assert intel_after["total_elements"] == initial_total_elements

            # 5. Filtered Exports (PDF, DOCX, JSON, CSV, HTML)
            preview_p = client.get(f"/api/scans/{scan_id}/export/preview?tag_names=p").json()
            assert preview_p["elements_count"] == intel_after["total_paragraphs"]

            csv_p = client.get(f"/api/scans/{scan_id}/export/csv?tag_names=p")
            assert csv_p.status_code == 200
            csv_file = tmp_path / "p_only.csv"
            csv_file.write_bytes(csv_p.content)
            df = pd.read_csv(csv_file)
            assert len(df) == intel_after["total_paragraphs"]
            assert set(df["tag_name"].unique()) == {"p"}

            json_p = client.get(f"/api/scans/{scan_id}/export/json?tag_names=p").json()
            assert sum(len(pg["elements"]) for pg in json_p["pages"]) == intel_after["total_paragraphs"]

            pdf_r = client.get(f"/api/scans/{scan_id}/export/pdf?tag_names=p")
            assert pdf_r.status_code == 200
            assert pdf_r.content.startswith(b"%PDF-")

            docx_r = client.get(f"/api/scans/{scan_id}/export/docx?tag_names=p")
            assert docx_r.status_code == 200
            docx_file = tmp_path / "tag_filtered.docx"
            docx_file.write_bytes(docx_r.content)
            doc_txt = "\n".join(p.text for p in Document(str(docx_file)).paragraphs)
            assert "[P]" in doc_txt
            assert "Repeated paragraph number 20" in doc_txt

            html_zip = client.get(f"/api/scans/{scan_id}/export/html")
            assert html_zip.status_code == 200
            with zipfile.ZipFile(BytesIO(html_zip.content), "r") as zf:
                names = zf.namelist()
                assert "index.html" in names
                assert any(n.endswith(".html") and n.startswith("pages/") for n in names)

            assert client.delete(f"/api/scans/{scan_id}").status_code == 200
    finally:
        server.shutdown()
