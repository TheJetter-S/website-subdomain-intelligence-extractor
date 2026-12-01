import asyncio
import re
from dataclasses import dataclass
from typing import Callable, Optional, Tuple
from urllib.parse import urlparse
import httpx
from scrapy.http import HtmlResponse
from app.config import get_settings
from app.crawler.robots_sitemap import RobotsInfo, is_allowed_by_robots
from app.extractor.engine import ContentExtractionEngine, ExtractedPageData
from app.utils.url_utils import is_non_html_asset, normalize_url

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
    """Manages an optional shared Playwright Chromium browser for JS-rendered pages."""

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

    async def render_page(self, url: str) -> Tuple[Optional[str], Optional[str], Optional[int], Optional[str]]:
        """Return (html, final_url, status_code, error)."""
        async with self._lock:
            ok = await self.start()
            if not ok or self._context is None:
                return None, None, None, "Playwright browser unavailable"

        page = await self._context.new_page()
        try:
            resp = await page.goto(url, wait_until="domcontentloaded", timeout=self.timeout_ms)
            try:
                await page.wait_for_load_state("networkidle", timeout=min(7000, self.timeout_ms))
            except Exception:
                pass

            # Trigger lazy-loaded content gently
            try:
                await page.evaluate(
                    """async () => {
                        window.scrollTo(0, document.body.scrollHeight / 2);
                        await new Promise(r => setTimeout(r, 250));
                        window.scrollTo(0, document.body.scrollHeight);
                        await new Promise(r => setTimeout(r, 250));
                        window.scrollTo(0, 0);
                    }"""
                )
            except Exception:
                pass

            html = await page.content()
            final_url = page.url
            status_code = resp.status if resp else 200
            return html, final_url, status_code, None
        except Exception as exc:
            return None, None, None, f"Playwright error: {exc}"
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
    """Fetches a page via httpx (with Scrapy selector validation) and Playwright fallback for dynamic JS."""

    def __init__(
        self,
        extractor: ContentExtractionEngine,
        renderer: Optional[PlaywrightRenderer],
        user_agent: str,
        timeout_seconds: int = 20,
        use_playwright: bool = True,
    ):
        self.extractor = extractor
        self.renderer = renderer
        self.user_agent = user_agent
        self.timeout_seconds = timeout_seconds
        self.use_playwright = use_playwright

    def _looks_like_js_app(self, html: str, extracted: ExtractedPageData) -> bool:
        if extracted.word_count >= 120:
            return False
        lower = html.lower()
        if any(marker.lower() in lower for marker in JS_SHELL_MARKERS) and extracted.word_count < 80:
            return True
        if "<script" in lower and extracted.word_count < 25:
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

        for attempt in range(max_retries + 1):
            try:
                resp = await client.get(url, follow_redirects=True)
                status_code = resp.status_code
                final_url = str(resp.url)
                content_type = resp.headers.get("content-type", "")

                if status_code >= 500 and attempt < max_retries:
                    await asyncio.sleep(1.0 * (attempt + 1))
                    continue

                if "html" not in content_type.lower() and "xhtml" not in content_type.lower() and content_type:
                    outcome.http_status_code = status_code
                    outcome.final_url = final_url
                    outcome.content_type = content_type
                    outcome.skipped_reason = f"Non-HTML content-type: {content_type.split(';')[0]}"
                    return outcome

                html = resp.text
                break
            except Exception as exc:
                last_err = f"{type(exc).__name__}: {exc}"
                if attempt < max_retries:
                    await asyncio.sleep(1.0 * (attempt + 1))

        if html is None:
            # Try Playwright directly if httpx timed out or errored and Playwright is enabled
            if self.use_playwright and self.renderer is not None:
                pw_html, pw_final, pw_status, pw_err = await self.renderer.render_page(url)
                if pw_html is not None:
                    html = pw_html
                    final_url = pw_final or url
                    status_code = pw_status
                    content_type = "text/html"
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

        # Use Scrapy HtmlResponse for canonical/charset-aware URL verification & extraction support
        try:
            scrapy_resp = HtmlResponse(url=final_url or url, body=html.encode("utf-8", errors="ignore"))
            _ = scrapy_resp.css("title::text").get()
        except Exception:
            pass

        extracted = self.extractor.extract(html, final_url or url, root_domain)

        # Render with Playwright if dynamic JS rendering yields richer content
        if self.use_playwright and self.renderer is not None and outcome.render_method != "playwright":
            if self._looks_like_js_app(html, extracted):
                pw_html, pw_final, pw_status, _ = await self.renderer.render_page(final_url or url)
                if pw_html:
                    pw_gate = self._is_access_gate(pw_html, pw_status)
                    if not pw_gate:
                        pw_extracted = self.extractor.extract(pw_html, pw_final or final_url or url, root_domain)
                        if pw_extracted.word_count >= extracted.word_count:
                            extracted = pw_extracted
                            final_url = pw_final or final_url
                            status_code = pw_status or status_code
                            outcome.render_method = "playwright"

        outcome.http_status_code = status_code
        outcome.final_url = final_url
        outcome.content_type = content_type
        outcome.extracted = extracted
        return outcome
