import asyncio
import ipaddress
import socket
import threading
import time
from collections import defaultdict, deque
from typing import Deque, Dict, List, Optional, Tuple
from urllib.parse import urlparse
from fastapi import Header, HTTPException, Request
from app.config import get_settings

BLOCKED_LOCAL_HOSTNAMES = {
    "localhost",
    "localhost.localdomain",
    "ip6-localhost",
    "ip6-loopback",
    "metadata.google.internal",
    "metadata",
}


def is_private_or_restricted_ip(ip_str: str) -> bool:
    """Return True if an IP address is loopback, private, link-local, metadata, or reserved."""
    try:
        ip_obj = ipaddress.ip_address(ip_str.strip())
    except ValueError:
        return True

    if isinstance(ip_obj, ipaddress.IPv6Address) and ip_obj.ipv4_mapped is not None:
        ip_obj = ip_obj.ipv4_mapped

    return bool(
        ip_obj.is_private
        or ip_obj.is_loopback
        or ip_obj.is_link_local
        or ip_obj.is_multicast
        or ip_obj.is_reserved
        or ip_obj.is_unspecified
    )


def _check_hostname_string(hostname: str, allow_private: bool) -> Optional[str]:
    h = (hostname or "").strip().lower().rstrip(".")
    if not h:
        return "Target URL must include a valid hostname"
    if not allow_private:
        if h in BLOCKED_LOCAL_HOSTNAMES or h.endswith(".local") or h.endswith(".internal"):
            return f"Blocked restricted/internal hostname: {h}"
        try:
            ipaddress.ip_address(h)
            if is_private_or_restricted_ip(h):
                return f"Blocked private or restricted IP address: {h}"
        except ValueError:
            pass
    return None


def validate_url_safety(
    url: str,
    allow_private: Optional[bool] = None,
) -> Tuple[bool, Optional[str], List[str]]:
    """Synchronous SSRF & DNS-rebinding check. Returns (ok, error_reason, resolved_ips)."""
    settings = get_settings()
    if allow_private is None:
        allow_private = settings.allow_private_network_scans

    try:
        parsed = urlparse(url)
    except Exception:
        return False, "Malformed URL", []

    if parsed.scheme.lower() not in ("http", "https"):
        return False, f"Unsupported URL scheme: {parsed.scheme}", []

    hostname = (parsed.hostname or "").strip().lower().rstrip(".")
    host_err = _check_hostname_string(hostname, allow_private)
    if host_err:
        return False, host_err, []

    if allow_private:
        return True, None, []

    # Resolve all IPs and verify none point to private/loopback/metadata space (DNS rebinding protection)
    resolved_ips: List[str] = []
    try:
        infos = socket.getaddrinfo(hostname, None, type=socket.SOCK_STREAM)
        for info in infos:
            ip = str(info[4][0])
            if ip and ip not in resolved_ips:
                resolved_ips.append(ip)
    except socket.gaierror:
        # Unresolved domain will be handled as unresolved during validation;
        # still block if it's an IP literal or local name (already checked above).
        return True, None, []

    for ip in resolved_ips:
        if is_private_or_restricted_ip(ip):
            return False, f"SSRF protection blocked private/restricted resolved IP ({ip}) for {hostname}", resolved_ips

    return True, None, resolved_ips


async def async_validate_url_safety(
    url: str,
    allow_private: Optional[bool] = None,
) -> Tuple[bool, Optional[str], List[str]]:
    """Asynchronous SSRF & redirect-destination validation."""
    settings = get_settings()
    if allow_private is None:
        allow_private = settings.allow_private_network_scans

    try:
        parsed = urlparse(url)
    except Exception:
        return False, "Malformed URL", []

    if parsed.scheme.lower() not in ("http", "https"):
        return False, f"Unsupported URL scheme: {parsed.scheme}", []

    hostname = (parsed.hostname or "").strip().lower().rstrip(".")
    host_err = _check_hostname_string(hostname, allow_private)
    if host_err:
        return False, host_err, []

    if allow_private:
        return True, None, []

    resolved_ips: List[str] = []
    try:
        loop = asyncio.get_running_loop()
        infos = await asyncio.wait_for(
            loop.getaddrinfo(hostname, None, type=socket.SOCK_STREAM),
            timeout=3.0,
        )
        for info in infos:
            ip = str(info[4][0])
            if ip and ip not in resolved_ips:
                resolved_ips.append(ip)
    except Exception:
        return True, None, []

    for ip in resolved_ips:
        if is_private_or_restricted_ip(ip):
            return False, f"SSRF protection blocked private/restricted IP ({ip}) for {hostname}", resolved_ips

    return True, None, resolved_ips


class InMemoryRateLimiter:
    """Thread-safe sliding-window per-client API rate limiter."""

    def __init__(self) -> None:
        self._hits: Dict[str, Deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def check_and_record(self, client_key: str, max_per_minute: int) -> Tuple[bool, int]:
        if max_per_minute <= 0:
            return True, 0
        now = time.monotonic()
        cutoff = now - 60.0
        with self._lock:
            q = self._hits[client_key]
            while q and q[0] < cutoff:
                q.popleft()
            if len(q) >= max_per_minute:
                retry_after = max(1, int(60 - (now - q[0])))
                return False, retry_after
            q.append(now)
        return True, 0


rate_limiter = InMemoryRateLimiter()


def verify_admin_token(
    request: Request,
    authorization: Optional[str] = Header(default=None),
    x_api_key: Optional[str] = Header(default=None),
) -> None:
    """Enforce optional Bearer / X-API-Key auth on scan management endpoints when configured."""
    settings = get_settings()
    expected = settings.webintel_admin_token.strip()
    if not expected:
        return

    token = ""
    if authorization and authorization.lower().startswith("bearer "):
        token = authorization[7:].strip()
    elif x_api_key:
        token = x_api_key.strip()

    if not token or token != expected:
        raise HTTPException(
            status_code=401,
            detail="Unauthorized: valid Bearer token or X-API-Key required for scan management",
        )
