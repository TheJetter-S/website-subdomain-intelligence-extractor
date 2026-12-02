import hashlib
import json
import re
import shutil
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse
import httpx
from app.config import get_settings


def sanitize_segment(name: str, fallback: str = "item") -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9._-]+", "_", (name or "").strip()).strip("._-")
    return cleaned[:90] or fallback


def build_snapshot_filename(normalized_url: str, page_id: int, image_format: str) -> str:
    """Create a sanitized, collision-proof filename for any page URL."""
    parsed = urlparse(normalized_url)
    path = (parsed.path or "/").strip("/")
    if not path:
        slug = "homepage"
    else:
        slug = sanitize_segment(path.replace("/", "_"), fallback="page")
    if parsed.query:
        q_slug = sanitize_segment(parsed.query, fallback="q")[:28]
        slug = f"{slug}_{q_slug}"
    slug = slug[:64]
    url_hash = hashlib.sha256(normalized_url.encode("utf-8")).hexdigest()[:8]
    ext = "jpg" if image_format.lower() in ("jpg", "jpeg") else "png"
    return f"{slug}_p{page_id}_{url_hash}.{ext}"


def build_storage_key(
    scan_id: str,
    subdomain_hostname: str,
    viewport_name: str,
    normalized_url: str,
    page_id: int,
    image_format: str,
) -> str:
    sub_seg = sanitize_segment(subdomain_hostname, fallback="host")
    vp_seg = sanitize_segment(viewport_name, fallback="desktop")
    fname = build_snapshot_filename(normalized_url, page_id, image_format)
    return f"{scan_id}/{sub_seg}/{vp_seg}/{fname}"


class SnapshotStorage:
    """Deployment-compatible storage supporting local disk and configurable persistent object storage."""

    def __init__(self) -> None:
        self.settings = get_settings()
        self.backend = (self.settings.snapshot_storage_backend or "local").strip().lower()
        self.local_root = Path(self.settings.snapshot_local_dir)
        self.local_root.mkdir(parents=True, exist_ok=True)

    def _local_path(self, storage_key: str) -> Path:
        safe_rel = Path(*[p for p in storage_key.split("/") if p and p not in (".", "..")])
        return self.local_root / safe_rel

    def save_bytes(
        self,
        storage_key: str,
        data: bytes,
        content_type: str = "image/png",
    ) -> tuple[str, Optional[str]]:
        """Persist snapshot bytes. Returns (storage_backend_used, optional_remote_url)."""
        # Always write locally first as fast cache/primary
        local_path = self._local_path(storage_key)
        local_path.parent.mkdir(parents=True, exist_ok=True)
        local_path.write_bytes(data)

        if self.backend == "vercel_blob" and self.settings.blob_read_write_token.strip():
            url = f"https://blob.vercel-storage.com/WebIntel_Snapshots/{storage_key}"
            headers = {
                "authorization": f"Bearer {self.settings.blob_read_write_token.strip()}",
                "x-content-type": content_type,
                "x-add-random-suffix": "0",
            }
            with httpx.Client(timeout=30.0) as client:
                resp = client.put(url, content=data, headers=headers)
                resp.raise_for_status()
                payload = resp.json()
                return "vercel_blob", payload.get("url")

        if self.backend == "s3_http" and self.settings.snapshot_s3_base_url.strip():
            base = self.settings.snapshot_s3_base_url.rstrip("/")
            url = f"{base}/{storage_key}"
            headers = {"Content-Type": content_type}
            if self.settings.snapshot_s3_bearer_token.strip():
                headers["Authorization"] = f"Bearer {self.settings.snapshot_s3_bearer_token.strip()}"
            with httpx.Client(timeout=30.0) as client:
                resp = client.put(url, content=data, headers=headers)
                resp.raise_for_status()
                return "s3_http", url

        return "local", None

    def read_bytes(self, storage_key: str, remote_url: Optional[str] = None) -> Optional[bytes]:
        local_path = self._local_path(storage_key)
        if local_path.is_file():
            return local_path.read_bytes()

        if remote_url:
            headers = {}
            if self.settings.blob_read_write_token.strip() and "blob.vercel-storage.com" in remote_url:
                headers["authorization"] = f"Bearer {self.settings.blob_read_write_token.strip()}"
            elif self.settings.snapshot_s3_bearer_token.strip():
                headers["Authorization"] = f"Bearer {self.settings.snapshot_s3_bearer_token.strip()}"
            try:
                with httpx.Client(timeout=30.0) as client:
                    resp = client.get(remote_url, headers=headers, follow_redirects=True)
                    if resp.status_code == 200:
                        local_path.parent.mkdir(parents=True, exist_ok=True)
                        local_path.write_bytes(resp.content)
                        return resp.content
            except Exception:
                pass
        return None

    def write_subdomain_metadata(
        self,
        scan_id: str,
        subdomain_hostname: str,
        metadata: List[Dict[str, Any]],
    ) -> Path:
        sub_seg = sanitize_segment(subdomain_hostname, fallback="host")
        meta_path = self._local_path(f"{scan_id}/{sub_seg}/snapshot_metadata.json")
        meta_path.parent.mkdir(parents=True, exist_ok=True)
        meta_path.write_text(json.dumps(metadata, indent=2, ensure_ascii=False), encoding="utf-8")
        return meta_path

    def delete_scan_snapshots(self, scan_id: str) -> None:
        scan_dir = self._local_path(scan_id)
        if scan_dir.exists() and scan_dir.is_dir():
            shutil.rmtree(scan_dir, ignore_errors=True)
