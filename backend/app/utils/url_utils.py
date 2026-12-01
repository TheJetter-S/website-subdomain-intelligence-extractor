import ipaddress
import re
from typing import Optional, Tuple
from urllib.parse import parse_qsl, urlencode, urljoin, urlparse, urlunparse
import tldextract

# Offline-safe tldextract instance (uses bundled snapshot without making network requests)
_EXTRACTOR = tldextract.TLDExtract(suffix_list_urls=())

TRACKING_PARAMS = {
    "utm_source",
    "utm_medium",
    "utm_campaign",
    "utm_term",
    "utm_content",
    "utm_id",
    "fbclid",
    "gclid",
    "msclkid",
    "mc_cid",
    "mc_eid",
    "_ga",
    "_gl",
}

DOCUMENT_EXTENSIONS = {
    ".pdf",
    ".doc",
    ".docx",
    ".xls",
    ".xlsx",
    ".csv",
    ".ppt",
    ".pptx",
    ".odt",
    ".ods",
    ".rtf",
}

IMAGE_EXTENSIONS = {
    ".jpg",
    ".jpeg",
    ".png",
    ".gif",
    ".webp",
    ".svg",
    ".ico",
    ".bmp",
    ".tiff",
    ".avif",
}

NON_HTML_EXTENSIONS = DOCUMENT_EXTENSIONS | IMAGE_EXTENSIONS | {
    ".css",
    ".js",
    ".mjs",
    ".map",
    ".json",
    ".xml",
    ".rss",
    ".atom",
    ".woff",
    ".woff2",
    ".ttf",
    ".otf",
    ".eot",
    ".mp3",
    ".mp4",
    ".wav",
    ".ogg",
    ".webm",
    ".avi",
    ".mov",
    ".mkv",
    ".zip",
    ".tar",
    ".gz",
    ".bz2",
    ".rar",
    ".7z",
    ".exe",
    ".dmg",
    ".pkg",
    ".deb",
    ".rpm",
    ".iso",
    ".bin",
    ".wasm",
}

HOSTNAME_RE = re.compile(
    r"^(?=.{1,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$"
)


def is_ip_address(host: str) -> bool:
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        return False


def is_valid_hostname(host: str) -> bool:
    host = host.strip().lower().rstrip(".")
    if host == "localhost" or is_ip_address(host):
        return True
    return bool(HOSTNAME_RE.match(host))


def parse_target_url(target_url: str) -> Tuple[str, str, Optional[int], str]:
    """Return (normalized_target_url, hostname, port, root_domain)."""
    raw = target_url.strip()
    if not raw.startswith(("http://", "https://")):
        raw = f"https://{raw}"
    parsed = urlparse(raw)
    scheme = parsed.scheme.lower() or "https"
    hostname = (parsed.hostname or "").lower().rstrip(".")
    port = parsed.port
    if (scheme == "http" and port == 80) or (scheme == "https" and port == 443):
        port = None

    netloc = hostname if port is None else f"{hostname}:{port}"
    path = parsed.path or "/"
    normalized_target = urlunparse((scheme, netloc, path, "", parsed.query, ""))
    root_domain = extract_root_domain(hostname)
    return normalized_target, hostname, port, root_domain


def extract_root_domain(host_or_url: str) -> str:
    host = host_or_url.strip()
    if "://" in host:
        host = urlparse(host).hostname or host
    host = host.split(":")[0].lower().rstrip(".")
    if not host or host == "localhost" or is_ip_address(host):
        return host
    ext = _EXTRACTOR(host)
    if ext.domain and ext.suffix:
        return f"{ext.domain}.{ext.suffix}".lower()
    return host


def belongs_to_root_domain(hostname: str, root_domain: str) -> bool:
    h = hostname.strip().lower().rstrip(".")
    r = root_domain.strip().lower().rstrip(".")
    if not h or not r:
        return False
    return h == r or h.endswith(f".{r}")


def normalize_url(url: str, base_url: Optional[str] = None) -> Optional[str]:
    """Resolve relative URLs, strip fragments & tracking params, normalize scheme/host/path."""
    if not url:
        return None
    raw = url.strip()
    if raw.startswith(("mailto:", "tel:", "javascript:", "data:", "blob:", "#")):
        return None
    try:
        resolved = urljoin(base_url, raw) if base_url else raw
        parsed = urlparse(resolved)
    except Exception:
        return None

    scheme = parsed.scheme.lower()
    if scheme not in ("http", "https"):
        return None
    hostname = (parsed.hostname or "").lower().rstrip(".")
    if not hostname:
        return None

    port = parsed.port
    if (scheme == "http" and port == 80) or (scheme == "https" and port == 443):
        port = None
    netloc = hostname if port is None else f"{hostname}:{port}"

    path = re.sub(r"/{2,}", "/", parsed.path or "/")
    if len(path) > 1 and path.endswith("/"):
        path = path.rstrip("/")

    query_pairs = [
        (k, v)
        for k, v in parse_qsl(parsed.query, keep_blank_values=True)
        if k.lower() not in TRACKING_PARAMS
    ]
    query_pairs.sort(key=lambda item: (item[0], item[1]))
    query = urlencode(query_pairs, doseq=True)

    return urlunparse((scheme, netloc, path, "", query, ""))


def get_url_extension(url: str) -> str:
    try:
        path = urlparse(url).path.lower()
    except Exception:
        return ""
    if "." not in path.rsplit("/", 1)[-1]:
        return ""
    return "." + path.rsplit(".", 1)[-1]


def is_document_url(url: str) -> bool:
    return get_url_extension(url) in DOCUMENT_EXTENSIONS


def is_non_html_asset(url: str) -> bool:
    return get_url_extension(url) in NON_HTML_EXTENSIONS
