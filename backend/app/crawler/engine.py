import asyncio
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple
import httpx
from scrapy.http import HtmlResponse
from app.config import get_settings
from app.crawler.robots_sitemap import RobotsInfo, is_allowed_by_robots
from app.extractor.engine import ContentExtractionEngine, ExtractedPageData, INTERNAL_PW_HIDDEN_ATTR
from app.utils.security import async_validate_url_safety
from app.utils.url_utils import is_non_html_asset

JS_SHELL_MARKERS = (
    'id="root"',
    "id='root'",
    'id="app"',
    "id='app'",
    'id="__next"',
    "__NEXT_DATA__",
    "__NUXT__",
    "ng-version",
    "data-reactroot",
)

DYNAMIC_INTERACTION_MARKERS = (
    'aria-expanded="false"',
    'role="tab"',
    'loading="lazy"',
    "data-src=",
)

CAPTCHA_MARKERS = (
    "cf-turnstile",
    "g-recaptcha",
    "h-captcha",
    "verify you are human",
    "just a moment...",
    "attention required! | cloudflare",
)


@dataclass
class CrawlFetchOutcome:
    url: str
    final_url: Optional[str] = None
    http_status_code: Optional[int] = None
    content_type: Optional[str] = None
    render_method: str = "httpx"
    extracted: Optional[ExtractedPageData] = None
    error_message: Optional[str] = None
    skipped_reason: Optional[str] = None


class PlaywrightRenderer:
    """Manages a controlled Playwright Chromium browser for JS, lazy-loaded, accordion/tab, and hidden DOM inspection."""

    def __init__(self, user_agent: str, timeout_seconds: int = 20):
        self.user_agent = user_agent
        self.timeout_ms = timeout_seconds * 1000
        self._pw = None
        self._browser = None
        self._context = None
        self._lock = asyncio.Lock()
        self._unavailable = False

    async def start(self) -> bool:
        if self._unavailable:
            return False
        if self._browser is not None:
            return True
        try:
            from playwright.async_api import async_playwright

            self._pw = await async_playwright().start()
            self._browser = await self._pw.chromium.launch(
                headless=True,
                args=["--disable-dev-shm-usage", "--no-sandbox"],
            )
            self._context = await self._browser.new_context(
                user_agent=self.user_agent,
                viewport={"width": 1366, "height": 900},
                ignore_https_errors=True,
            )
            return True
        except Exception:
            self._unavailable = True
            return False

    async def render_page(
        self, url: str
    ) -> Tuple[Optional[str], Optional[str], Optional[int], List[Dict[str, str]], Optional[str]]:
        """Return (html, final_url, status_code, iframe_contents, error)."""
        safe_ok, safe_err, _ = await async_validate_url_safety(url)
        if not safe_ok:
            return None, None, None, [], safe_err

        async with self._lock:
            ok = await self.start()
            if not ok or self._context is None:
                return None, None, None, [], "Playwright browser unavailable"

        page = await self._context.new_page()
        try:
            resp = await page.goto(url, wait_until="domcontentloaded", timeout=self.timeout_ms)
            try:
                await page.wait_for_load_state("networkidle", timeout=min(6000, self.timeout_ms))
            except Exception:
                pass

            # Validate final redirected URL against SSRF policy
            final_check_ok, final_check_err, _ = await async_validate_url_safety(page.url)
            if not final_check_ok:
                return None, None, None, [], final_check_err

            # 1. Progressive scroll for lazy-loaded and infinite-scroll content
            try:
                await page.evaluate(
                    """async () => {
                        let prevH = 0;
                        for (let step = 0; step < 4; step++) {
                            const h = document.body ? document.body.scrollHeight : 0;
                            window.scrollTo(0, Math.floor(h * ((step + 1) / 4)));
                            await new Promise(r => setTimeout(r, 180));
                            if (h === prevH && step >= 2) break;
                            prevH = h;
                        }
                        window.scrollTo(0, 0);
                    }"""
                )
            except Exception:
                pass

            # 2. Safely expand non-destructive accordions / details / tabs to reveal lazy interactive content
            try:
                await page.evaluate(
                    """async () => {
                        const candidates = Array.from(document.querySelectorAll(
                            'details:not([open]) > summary, button[aria-expanded="false"]:not([type="submit"]), [role="tab"][aria-selected="false"]'
                        )).slice(0, 12);
                        for (const el of candidates) {
                            try {
                                if (el.closest('form')) continue;
                                el.click();
                                await new Promise(r => setTimeout(r, 80));
                            } catch (_) {}
                        }
                    }"""
                )
            except Exception:
                pass

            # 3. Tag CSS-computed hidden elements cleanly before reading DOM HTML
            try:
                await page.evaluate(
                    f"""() => {{
                        const all = document.querySelectorAll('body *');
                        for (const el of all) {{
                            try {{
                                const st = window.getComputedStyle(el);
                                if (st.display === 'none' || st.visibility === 'hidden' || st.opacity === '0') {{
                                    el.setAttribute('{INTERNAL_PW_HIDDEN_ATTR}', 'true');
                                }}
                            }} catch (_) {{}}
                        }}
                    }}"""
                )
            except Exception:
                pass

            # 4. Extract accessible iframe text content safely
            iframe_contents: List[Dict[str, str]] = []
            try:
                for frame in page.frames:
                    if frame == page.main_frame:
                        continue
                    try:
                        txt = await frame.evaluate(
                            "() => (document.body ? document.body.innerText : '').trim()"
                        )
                        title = await frame.title()
                        if txt or frame.url:
                            iframe_contents.append(
                                {
                                    "src": frame.url or "",
                                    "title": (title or "").strip(),
                                    "text": (txt or "")[:20000],
                                }
                            )
                    except Exception:
                        if frame.url:
                            iframe_contents.append({"src": frame.url, "title": "", "text": ""})
            except Exception:
                pass

            html = await page.content()
            final_url = page.url
            status_code = resp.status if resp else 200
            return html, final_url, status_code, iframe_contents, None
        except Exception as exc:
            return None, None, None, [], f"Playwright error: {exc}"
        finally:
            try:
                await page.close()
            except Exception:
                pass

    async def close(self) -> None:
        try:
            if self._context:
                await self._context.close()
            if self._browser:
                await self._browser.close()
            if self._pw:
                await self._pw.stop()
        except Exception:
            pass
        finally:
            self._context = None
            self._browser = None
            self._pw = None


class PageCrawler:
    """Fetches a page via httpx (with Scrapy validation & SSRF checks) and Playwright fallback for dynamic JS."""

    def __init__(
        self,
        extractor: ContentExtractionEngine,
        renderer: Optional[PlaywrightRenderer],
        user_agent: str,
        timeout_seconds: int = 20,
        use_playwright: bool = True,
    ):
        self.settings = get_settings()
        self.extractor = extractor
        self.renderer = renderer
        self.user_agent = user_agent
        self.timeout_seconds = timeout_seconds
        self.use_playwright = use_playwright

    def _looks_like_js_app(self, html: str, extracted: ExtractedPageData) -> bool:
        if extracted.word_count < 120:
            lower = html.lower()
            if any(marker.lower() in lower for marker in JS_SHELL_MARKERS) and extracted.word_count < 80:
                return True
            if "<script" in lower and extracted.word_count < 25:
                return True
        lower = html.lower()
        if any(m in lower for m in DYNAMIC_INTERACTION_MARKERS):
            return True
        return False

    def _is_access_gate(self, html: str, status_code: Optional[int]) -> Optional[str]:
        lower = html.lower()
        if status_code in (401, 403):
            if any(m in lower for m in CAPTCHA_MARKERS):
                return f"Blocked by anti-bot/CAPTCHA gate (HTTP {status_code})"
        if any(m in lower for m in ("verify you are human", "cf-turnstile", "g-recaptcha")) and len(lower) < 50000:
            return "Blocked by CAPTCHA or human verification gate"
        return None

    async def crawl_url(
        self,
        url: str,
        root_domain: str,
        robots: RobotsInfo,
        respect_robots: bool,
        client: httpx.AsyncClient,
        max_retries: int = 2,
    ) -> CrawlFetchOutcome:
        outcome = CrawlFetchOutcome(url=url)

        safe_ok, safe_err, _ = await async_validate_url_safety(url)
        if not safe_ok:
            outcome.skipped_reason = safe_err or "Blocked by SSRF policy"
            return outcome

        if is_non_html_asset(url):
            outcome.skipped_reason = "Non-HTML asset"
            return outcome

        if not is_allowed_by_robots(robots, url, self.user_agent, respect_robots):
            outcome.skipped_reason = "Disallowed by robots.txt"
            return outcome

        last_err: Optional[str] = None
        html: Optional[str] = None
        final_url: Optional[str] = None
        status_code: Optional[int] = None
        content_type: Optional[str] = None
        iframe_contents: List[Dict[str, str]] = []

        for attempt in range(max_retries + 1):
            try:
                resp = await client.get(url, follow_redirects=True)
                status_code = resp.status_code
                final_url = str(resp.url)
                content_type = resp.headers.get("content-type", "")

                # Redirect destination SSRF validation
                redir_ok, redir_err, _ = await async_validate_url_safety(final_url)
                if not redir_ok:
                    outcome.skipped_reason = redir_err or "Redirect destination blocked by SSRF policy"
                    return outcome

                if status_code >= 500 and attempt < max_retries:
                    await asyncio.sleep(1.0 * (attempt + 1))
                    continue

                if "html" not in content_type.lower() and "xhtml" not in content_type.lower() and content_type:
                    outcome.http_status_code = status_code
                    outcome.final_url = final_url
                    outcome.content_type = content_type
                    outcome.skipped_reason = f"Non-HTML content-type: {content_type.split(';')[0]}"
                    return outcome

                if len(resp.content) > self.settings.max_page_bytes:
                    outcome.http_status_code = status_code
                    outcome.final_url = final_url
                    outcome.skipped_reason = f"Page exceeds max size limit ({len(resp.content)} bytes)"
                    return outcome

                html = resp.text
                break
            except Exception as exc:
                last_err = f"{type(exc).__name__}: {exc}"
                if attempt < max_retries:
                    await asyncio.sleep(1.0 * (attempt + 1))

        if html is None:
            if self.use_playwright and self.renderer is not None:
                pw_html, pw_final, pw_status, pw_iframes, pw_err = await self.renderer.render_page(url)
                if pw_html is not None:
                    html = pw_html
                    final_url = pw_final or url
                    status_code = pw_status
                    content_type = "text/html"
                    iframe_contents = pw_iframes
                    outcome.render_method = "playwright"
                else:
                    outcome.error_message = f"{last_err or 'Request failed'} | {pw_err}"
                    return outcome
            else:
                outcome.error_message = last_err or "Failed to fetch URL"
                return outcome

        gate_reason = self._is_access_gate(html, status_code)
        if gate_reason:
            outcome.http_status_code = status_code
            outcome.final_url = final_url
            outcome.skipped_reason = gate_reason
            return outcome

        try:
            scrapy_resp = HtmlResponse(url=final_url or url, body=html.encode("utf-8", errors="ignore"))
            _ = scrapy_resp.css("title::text").get()
        except Exception:
            pass

        extracted = self.extractor.extract(
            html, final_url or url, root_domain, iframe_contents=iframe_contents
        )

        # Render with Playwright when page appears JS-rendered or contains dynamic/lazy/tab controls
        if self.use_playwright and self.renderer is not None and outcome.render_method != "playwright":
            if self._looks_like_js_app(html, extracted):
                pw_html, pw_final, pw_status, pw_iframes, _ = await self.renderer.render_page(final_url or url)
                if pw_html:
                    pw_gate = self._is_access_gate(pw_html, pw_status)
                    if not pw_gate:
                        pw_extracted = self.extractor.extract(
                            pw_html,
                            pw_final or final_url or url,
                            root_domain,
                            iframe_contents=pw_iframes,
                        )
                        if (
                            pw_extracted.word_count >= extracted.word_count
                            or len(pw_extracted.html_elements) > len(extracted.html_elements)
                        ):
                            extracted = pw_extracted
                            final_url = pw_final or final_url
                            status_code = pw_status or status_code
                            outcome.render_method = "playwright"

        outcome.http_status_code = status_code
        outcome.final_url = final_url
        outcome.content_type = content_type
        outcome.extracted = extracted
        return outcome
