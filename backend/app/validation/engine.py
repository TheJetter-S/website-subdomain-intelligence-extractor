import asyncio
import socket
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional
import dns.asyncresolver
import dns.resolver
import httpx
from app.config import get_settings
from app.utils.security import async_validate_url_safety, is_private_or_restricted_ip
from app.utils.url_utils import is_ip_address


@dataclass
class ValidationResult:
    hostname: str
    dns_resolved: bool = False
    ip_addresses: List[str] = field(default_factory=list)
    cname_records: List[str] = field(default_factory=list)
    http_available: bool = False
    https_available: bool = False
    http_status_code: Optional[int] = None
    final_url: Optional[str] = None
    redirect_chain: List[Dict[str, Any]] = field(default_factory=list)
    status: str = "unresolved"  # accessible | inaccessible | unresolved
    error_message: Optional[str] = None


class SubdomainValidationEngine:
    """Validates DNS resolution, HTTP/HTTPS availability, status codes, and redirects."""

    def __init__(self, timeout_seconds: int = 12):
        self.settings = get_settings()
        self.timeout_seconds = timeout_seconds

    async def _resolve_dns_records(self, hostname: str) -> tuple[List[str], List[str]]:
        ips: List[str] = []
        cnames: List[str] = []

        # Try public reliable resolvers first alongside system resolver fallback,
        # because stale/unreachable adapter DNS servers on Windows can stall dnspython.
        public_resolver = dns.asyncresolver.Resolver(configure=False)
        public_resolver.nameservers = ["8.8.8.8", "1.1.1.1", "9.9.9.9"]
        public_resolver.lifetime = 3.0
        public_resolver.timeout = 1.5

        sys_resolver = dns.asyncresolver.Resolver()
        sys_resolver.lifetime = 2.0
        sys_resolver.timeout = 1.0

        for resolver in (public_resolver, sys_resolver):
            for rtype in ("A", "AAAA"):
                try:
                    ans = await resolver.resolve(hostname, rtype)
                    for r in ans:
                        ip = str(r)
                        if ip not in ips:
                            ips.append(ip)
                except dns.resolver.NXDOMAIN:
                    # Don't bail immediately on public if it's an internal domain; sys_resolver may know it
                    break
                except Exception:
                    pass

            try:
                ans = await resolver.resolve(hostname, "CNAME")
                for r in ans:
                    c = str(r.target).rstrip(".")
                    if c not in cnames:
                        cnames.append(c)
            except Exception:
                pass

            if ips or cnames:
                break

        # Final fallback: OS-level resolver (socket.getaddrinfo via asyncio loop)
        if not ips:
            try:
                loop = asyncio.get_running_loop()
                infos = await asyncio.wait_for(
                    loop.getaddrinfo(hostname, None, type=socket.SOCK_STREAM),
                    timeout=3.0,
                )
                for info in infos:
                    ip = str(info[4][0])
                    if ip and ip not in ips:
                        ips.append(ip)
            except Exception:
                pass

        return ips, cnames

    async def validate(
        self,
        hostname: str,
        preferred_port: Optional[int] = None,
        preferred_scheme: Optional[str] = None,
    ) -> ValidationResult:
        result = ValidationResult(hostname=hostname)

        # 1. DNS Resolution
        if hostname == "localhost":
            result.dns_resolved = True
            result.ip_addresses = ["127.0.0.1"]
        elif is_ip_address(hostname):
            result.dns_resolved = True
            result.ip_addresses = [hostname]
        else:
            ips, cnames = await self._resolve_dns_records(hostname)
            result.ip_addresses = ips
            result.cname_records = cnames
            result.dns_resolved = bool(ips or cnames)

        if not result.dns_resolved:
            result.status = "unresolved"
            result.error_message = "DNS resolution failed (NXDOMAIN or no A/AAAA/CNAME records)"
            return result

        # SSRF / Private IP protection on resolved IPs unless explicitly allowed
        if not self.settings.allow_private_network_scans:
            blocked_ips = [ip for ip in result.ip_addresses if is_private_or_restricted_ip(ip)]
            if blocked_ips:
                result.status = "inaccessible"
                result.error_message = f"Blocked by SSRF policy (private/restricted IP: {', '.join(blocked_ips)})"
                return result

        # 2. HTTP / HTTPS Availability Probing
        headers = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
            ),
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        }
        probe_urls: List[tuple[str, str]] = []
        if preferred_port and preferred_scheme:
            probe_urls.append((preferred_scheme, f"{preferred_scheme}://{hostname}:{preferred_port}/"))
        elif preferred_port:
            probe_urls.append(("http", f"http://{hostname}:{preferred_port}/"))
            probe_urls.append(("https", f"https://{hostname}:{preferred_port}/"))
        else:
            probe_urls.append(("https", f"https://{hostname}/"))
            probe_urls.append(("http", f"http://{hostname}/"))

        best_chain: List[Dict[str, Any]] = []
        best_final_url: Optional[str] = None
        best_status_code: Optional[int] = None
        errors: List[str] = []

        async with httpx.AsyncClient(
            timeout=float(self.timeout_seconds),
            headers=headers,
            follow_redirects=False,
            verify=True,
        ) as client:
            for scheme, start_url in probe_urls:
                chain, final_url, status_code, err = await self._probe_with_redirects(client, start_url)
                if status_code is not None:
                    if scheme == "https":
                        result.https_available = True
                    else:
                        result.http_available = True

                    # Prefer HTTPS result, or first successful response
                    if best_status_code is None or (scheme == "https" and status_code < 500):
                        best_chain = chain
                        best_final_url = final_url
                        best_status_code = status_code
                elif err:
                    errors.append(f"{scheme.upper()}: {err}")

        # Fallback retry with verify=False only to detect self-signed HTTPS hosts if HTTPS failed TLS verify
        if not result.https_available and not preferred_port:
            try:
                async with httpx.AsyncClient(
                    timeout=float(self.timeout_seconds),
                    headers=headers,
                    follow_redirects=False,
                    verify=False,
                ) as insecure_client:
                    chain, final_url, status_code, _ = await self._probe_with_redirects(
                        insecure_client, f"https://{hostname}/"
                    )
                    if status_code is not None:
                        result.https_available = True
                        if best_status_code is None:
                            best_chain = chain
                            best_final_url = final_url
                            best_status_code = status_code
            except Exception:
                pass

        result.redirect_chain = best_chain
        result.final_url = best_final_url
        result.http_status_code = best_status_code

        if best_status_code is not None and best_status_code < 500:
            result.status = "accessible"
        else:
            result.status = "inaccessible"
            if best_status_code is not None:
                result.error_message = f"HTTP server returned {best_status_code}"
            elif errors:
                result.error_message = "; ".join(errors[:2])
            else:
                result.error_message = "HTTP/HTTPS endpoints unreachable"

        return result

    async def _probe_with_redirects(
        self,
        client: httpx.AsyncClient,
        start_url: str,
        max_redirects: int = 10,
    ) -> tuple[List[Dict[str, Any]], Optional[str], Optional[int], Optional[str]]:
        chain: List[Dict[str, Any]] = []
        current_url = start_url
        try:
            for _ in range(max_redirects):
                safe_ok, safe_err, _ = await async_validate_url_safety(current_url)
                if not safe_ok:
                    return chain, None, None, safe_err
                resp = await client.get(current_url)
                chain.append({"url": str(resp.url), "status_code": resp.status_code})
                if resp.status_code in (301, 302, 303, 307, 308):
                    location = resp.headers.get("location")
                    if not location:
                        return chain, str(resp.url), resp.status_code, None
                    next_url = str(resp.url.join(location))
                    next_ok, next_err, _ = await async_validate_url_safety(next_url)
                    if not next_ok:
                        return chain, None, None, next_err
                    current_url = next_url
                    continue
                return chain, str(resp.url), resp.status_code, None
            return chain, current_url, chain[-1]["status_code"] if chain else None, None
        except Exception as exc:
            return chain, None, None, f"{type(exc).__name__}: {exc}"
