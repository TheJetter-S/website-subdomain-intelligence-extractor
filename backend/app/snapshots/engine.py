import asyncio
import hashlib
from dataclasses import dataclass
from io import BytesIO
from typing import Dict, List, Optional, Tuple
from PIL import Image
from app.config import get_settings
from app.crawler.engine import CAPTCHA_MARKERS
from app.snapshots.storage import SnapshotStorage, build_storage_key
from app.utils.security import async_validate_url_safety

VIEWPORT_PRESETS: Dict[str, Tuple[int, int, bool]] = {
    # name: (width, height, is_mobile)
    "desktop": (1920, 1080, False),
    "laptop": (1366, 768, False),
    "tablet": (768, 1024, True),
    "mobile": (390, 844, True),
}


@dataclass
class SnapshotCaptureResult:
    success: bool
    viewport_name: str
    viewport_width: int
    viewport_height: int
    full_page_width: Optional[int] = None
    full_page_height: Optional[int] = None
    image_format: str = "png"
    quality: Optional[int] = None
    storage_backend: str = "local"
    storage_key: str = ""
    remote_url: Optional[str] = None
    file_size_bytes: int = 0
    content_hash: Optional[str] = None
    http_status_code: Optional[int] = None
    error_message: Optional[str] = None


class SnapshotBrowserEngine:
    """Reuses Playwright Chromium with dedicated per-viewport contexts to capture full-page screenshots."""

    def __init__(
        self,
        user_agent: str,
        timeout_seconds: int = 25,
        image_format: str = "png",
        quality: int = 85,
        optimize_png: bool = True,
    ):
        self.settings = get_settings()
        self.user_agent = user_agent
        self.timeout_ms = timeout_seconds * 1000
        self.image_format = "jpeg" if image_format.lower() in ("jpg", "jpeg") else "png"
        self.quality = max(10, min(100, quality))
        self.optimize_png = optimize_png
        self.storage = SnapshotStorage()

        self._pw = None
        self._browser = None
        self._contexts: Dict[str, object] = {}
        self._lock = asyncio.Lock()
        self._unavailable_reason: Optional[str] = None

    async def _ensure_browser(self) -> bool:
        if self._unavailable_reason is not None:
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
            return True
        except Exception as exc:
            self._unavailable_reason = f"Playwright browser unavailable: {exc}"
            return False

    async def _get_context(self, viewport_name: str):
        async with self._lock:
            ok = await self._ensure_browser()
            if not ok or self._browser is None:
                return None
            if viewport_name in self._contexts:
                return self._contexts[viewport_name]

            width, height, is_mobile = VIEWPORT_PRESETS.get(viewport_name, (1920, 1080, False))
            scale = max(1, min(3, int(self.settings.snapshot_device_scale_factor))) if not is_mobile else 1
            ua = self.settings.snapshot_browser_user_agent or self.user_agent
            ctx = await self._browser.new_context(
                user_agent=ua,
                viewport={"width": width, "height": height},
                device_scale_factor=scale,
                is_mobile=is_mobile,
                has_touch=is_mobile,
                ignore_https_errors=True,
            )
            self._contexts[viewport_name] = ctx
            return ctx

    def _optimize_image(self, raw_bytes: bytes) -> tuple[bytes, int, int]:
        img = Image.open(BytesIO(raw_bytes))
        w, h = img.size
        if self.image_format == "png" and self.optimize_png:
            buf = BytesIO()
            img.save(buf, format="PNG", optimize=True)
            opt_bytes = buf.getvalue()
            if len(opt_bytes) < len(raw_bytes):
                return opt_bytes, w, h
        return raw_bytes, w, h

    async def capture_page(
        self,
        scan_id: str,
        subdomain_hostname: str,
        page_id: int,
        page_url: str,
        normalized_url: str,
        viewport_name: str,
        max_retries: int = 1,
    ) -> SnapshotCaptureResult:
        vp_w, vp_h, _ = VIEWPORT_PRESETS.get(viewport_name, (1920, 1080, False))
        res = SnapshotCaptureResult(
            success=False,
            viewport_name=viewport_name,
            viewport_width=vp_w,
            viewport_height=vp_h,
            image_format=self.image_format,
            quality=self.quality if self.image_format == "jpeg" else None,
        )

        # SSRF validation prior to browser navigation
        safe_ok, safe_err, _ = await async_validate_url_safety(page_url)
        if not safe_ok:
            res.error_message = safe_err or "Blocked by SSRF policy"
            return res

        ctx = await self._get_context(viewport_name)
        if ctx is None:
            res.error_message = self._unavailable_reason or "Playwright unavailable"
            return res

        last_error: Optional[str] = None
        for attempt in range(max_retries + 1):
            page = await ctx.new_page()
            try:
                resp = await page.goto(page_url, wait_until="domcontentloaded", timeout=self.timeout_ms)
                status_code = resp.status if resp else None
                res.http_status_code = status_code

                # Redirect destination SSRF validation
                redir_ok, redir_err, _ = await async_validate_url_safety(page.url)
                if not redir_ok:
                    res.error_message = redir_err or "Redirect blocked by SSRF policy"
                    return res

                if status_code is not None and status_code >= 400:
                    if status_code >= 500 and attempt < max_retries:
                        await asyncio.sleep(1.0)
                        continue
                    res.error_message = f"Page returned HTTP {status_code}"
                    return res

                try:
                    await page.wait_for_load_state("networkidle", timeout=min(6000, self.timeout_ms))
                except Exception:
                    pass

                html_lower = (await page.content()).lower()
                if any(m in html_lower for m in CAPTCHA_MARKERS) and len(html_lower) < 60000:
                    res.error_message = "Blocked by anti-bot/CAPTCHA verification gate"
                    return res

                # Scroll progressively in viewport steps to trigger lazy images & scroll-reveal sections cleanly
                await page.evaluate(
                    """async () => {
                        const vh = Math.max(window.innerHeight || 900, 400);
                        const step = Math.max(300, Math.floor(vh * 0.75));
                        const docH = () => Math.max(
                            document.body ? document.body.scrollHeight : 0,
                            document.documentElement ? document.documentElement.scrollHeight : 0
                        );
                        let y = 0;
                        let hops = 0;
                        while (y < docH() && hops < 25) {
                            y = Math.min(docH(), y + step);
                            window.scrollTo({ top: y, left: 0, behavior: 'instant' });
                            await new Promise(r => setTimeout(r, 240));
                            hops++;
                        }
                        window.scrollTo({ top: 0, left: 0, behavior: 'instant' });
                        if (document.fonts && document.fonts.ready) {
                            await Promise.race([document.fonts.ready, new Promise(r => setTimeout(r, 2000))]);
                        }
                        const imgs = Array.from(document.images || []);
                        await Promise.all(imgs.map(im => {
                            if (im.complete) {
                                return im.decode ? im.decode().catch(() => {}) : Promise.resolve();
                            }
                            return new Promise(resolve => {
                                im.addEventListener('load', () => {
                                    if (im.decode) im.decode().catch(() => {}).finally(resolve);
                                    else resolve();
                                }, { once: true });
                                im.addEventListener('error', resolve, { once: true });
                                setTimeout(resolve, 2000);
                            });
                        }));
                        await new Promise(r => setTimeout(r, 450));
                    }"""
                )

                shot_kwargs = {
                    "full_page": True,
                    "type": self.image_format,
                    "animations": "allow",
                }
                if self.image_format == "jpeg":
                    shot_kwargs["quality"] = self.quality

                raw_bytes = await page.screenshot(**shot_kwargs)
                final_bytes, img_w, img_h = self._optimize_image(raw_bytes)
                digest = hashlib.sha256(final_bytes).hexdigest()

                storage_key = build_storage_key(
                    scan_id=scan_id,
                    subdomain_hostname=subdomain_hostname,
                    viewport_name=viewport_name,
                    normalized_url=normalized_url,
                    page_id=page_id,
                    image_format=self.image_format,
                )
                mime = "image/jpeg" if self.image_format == "jpeg" else "image/png"
                backend_used, remote_url = await asyncio.to_thread(
                    self.storage.save_bytes, storage_key, final_bytes, mime
                )

                res.success = True
                res.full_page_width = img_w
                res.full_page_height = img_h
                res.storage_backend = backend_used
                res.storage_key = storage_key
                res.remote_url = remote_url
                res.file_size_bytes = len(final_bytes)
                res.content_hash = digest
                res.error_message = None
                return res
            except Exception as exc:
                last_error = f"{type(exc).__name__}: {exc}"
                if attempt < max_retries:
                    await asyncio.sleep(1.0)
            finally:
                try:
                    await page.close()
                except Exception:
                    pass

        res.error_message = last_error or "Screenshot capture failed"
        return res

    async def close(self) -> None:
        for ctx in list(self._contexts.values()):
            try:
                await ctx.close()
            except Exception:
                pass
        self._contexts.clear()
        try:
            if self._browser:
                await self._browser.close()
            if self._pw:
                await self._pw.stop()
        except Exception:
            pass
        finally:
            self._browser = None
            self._pw = None
