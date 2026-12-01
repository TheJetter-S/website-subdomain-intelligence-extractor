import asyncio
import json
import os
import re
import secrets
import shutil
from typing import Callable, Dict, List, Optional, Set, Tuple
from urllib.parse import unquote
import dns.asyncresolver
import dns.exception
import httpx
from app.config import get_settings
from app.utils.url_utils import belongs_to_root_domain, is_ip_address, is_valid_hostname

COMMON_SUBDOMAINS = [
    "www", "api", "app", "dev", "staging", "stage", "test", "qa", "uat",
    "admin", "portal", "dashboard", "auth", "login", "sso", "oauth", "accounts",
    "account", "mail", "webmail", "smtp", "imap", "pop", "blog", "news",
    "docs", "doc", "help", "support", "kb", "wiki", "status", "health",
    "monitor", "metrics", "cdn", "static", "assets", "media", "img", "images",
    "files", "download", "downloads", "shop", "store", "cart", "checkout",
    "pay", "billing", "crm", "erp", "hr", "jobs", "careers", "about",
    "contact", "investors", "press", "partners", "community", "forum", "forums",
    "events", "learn", "academy", "training", "sandbox", "demo", "beta",
    "alpha", "preview", "v1", "v2", "v3", "graphql", "rest", "ws", "socket",
    "gateway", "proxy", "edge", "internal", "intranet", "vpn", "remote",
    "git", "gitlab", "ci", "cd", "jenkins", "registry", "cloud", "storage",
    "backup", "db", "search", "analytics", "marketing", "go", "links", "m",
    "mobile", "client", "customer", "vendor", "partner", "developer",
    "developers", "devportal", "console", "panel", "ftp", "sftp", "ns1", "ns2",
    "dns", "mx", "mx1", "mx2", "autodiscover", "autoconfig", "calendar",
    "meet", "video", "chat", "trust", "security", "legal", "privacy", "en",
    "us", "uk", "eu", "de", "fr", "jp", "in", "au", "ca", "global", "web",
    "www2", "app1", "api1", "shop1", "data", "insights", "reports", "catalog",
]

SRV_PREFIXES = [
    "_sip._tcp", "_sips._tcp", "_xmpp-client._tcp", "_xmpp-server._tcp",
    "_ldap._tcp", "_kerberos._tcp", "_autodiscover._tcp", "_caldav._tcp",
    "_carddav._tcp", "_imaps._tcp", "_submission._tcp",
]

HOST_EXTRACT_RE = re.compile(r"\b([a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9-]+)+)\b", re.I)


LogCallback = Callable[[str, str], None]


class SubdomainDiscoveryEngine:
    """Multi-technique subdomain discovery engine."""

    def __init__(self, log_fn: Optional[LogCallback] = None):
        self.settings = get_settings()
        self._log = log_fn or (lambda level, msg: None)

    def _add_candidate(
        self,
        candidates: Dict[str, Set[str]],
        raw_host: str,
        root_domain: str,
        source: str,
    ) -> None:
        host = (raw_host or "").strip().lower().rstrip(".")
        if host.startswith("*."):
            host = host[2:]
        if "@" in host:
            host = host.split("@")[-1]
        if ":" in host and not is_ip_address(host):
            host = host.split(":")[0]
        if not host or not is_valid_hostname(host):
            return
        if not belongs_to_root_domain(host, root_domain):
            return
        candidates.setdefault(host, set()).add(source)

    async def discover(
        self,
        root_domain: str,
        target_hostname: str,
        enable_crtsh: bool = True,
        enable_dns_bruteforce: bool = True,
        enable_search_discovery: bool = True,
        enable_api_sources: bool = True,
        enable_cli_tools: bool = True,
    ) -> Dict[str, List[str]]:
        candidates: Dict[str, Set[str]] = {}

        # Always seed the root domain and entered target hostname
        self._add_candidate(candidates, root_domain, root_domain, "seed")
        self._add_candidate(candidates, target_hostname, root_domain, "seed")
        if root_domain != "localhost" and not is_ip_address(root_domain):
            self._add_candidate(candidates, f"www.{root_domain}", root_domain, "seed")

        # Localhost or IP targets do not have external subdomains
        if root_domain == "localhost" or is_ip_address(root_domain):
            return {host: sorted(sources) for host, sources in candidates.items()}

        tasks = []
        if enable_crtsh:
            tasks.append(self._discover_crtsh(root_domain, candidates))
        if enable_dns_bruteforce:
            tasks.append(self._discover_dns_enumeration(root_domain, candidates))
        if enable_search_discovery:
            tasks.append(self._discover_search_engines(root_domain, candidates))
        if enable_api_sources:
            tasks.append(self._discover_securitytrails(root_domain, candidates))
            tasks.append(self._discover_virustotal(root_domain, candidates))
        if enable_cli_tools:
            tasks.append(self._discover_cli_tools(root_domain, candidates))

        results = await asyncio.gather(*tasks, return_exceptions=True)
        for res in results:
            if isinstance(res, Exception):
                self._log("WARNING", f"Discovery source error: {res}")

        return {host: sorted(sources) for host, sources in sorted(candidates.items())}

    async def _discover_crtsh(self, root_domain: str, candidates: Dict[str, Set[str]]) -> None:
        url = f"https://crt.sh/?q=%25.{root_domain}&output=json"
        self._log("INFO", f"Querying Certificate Transparency (crt.sh) for {root_domain}")
        headers = {"User-Agent": self.settings.default_user_agent, "Accept": "application/json"}
        for attempt in range(2):
            try:
                async with httpx.AsyncClient(timeout=25.0, headers=headers) as client:
                    resp = await client.get(url)
                    if resp.status_code != 200:
                        self._log("WARNING", f"crt.sh returned HTTP {resp.status_code} (attempt {attempt + 1})")
                        await asyncio.sleep(1.5)
                        continue
                    data = resp.json()
                    before = len(candidates)
                    for entry in data:
                        for field in ("name_value", "common_name"):
                            val = entry.get(field) or ""
                            for line in str(val).splitlines():
                                self._add_candidate(candidates, line, root_domain, "crt.sh")
                    added = len(candidates) - before
                    self._log("INFO", f"crt.sh discovery completed: +{added} unique subdomains")
                    return
            except Exception as exc:
                if attempt == 1:
                    self._log("WARNING", f"crt.sh lookup failed: {exc}")
                await asyncio.sleep(1.0)

    async def _discover_dns_enumeration(self, root_domain: str, candidates: Dict[str, Set[str]]) -> None:
        self._log("INFO", f"Running DNS record inspection & enumeration for {root_domain}")
        resolver = dns.asyncresolver.Resolver(configure=False)
        resolver.nameservers = ["8.8.8.8", "1.1.1.1", "9.9.9.9"]
        resolver.lifetime = 3.0
        resolver.timeout = 1.5

        # Probe public DNS; fall back to system DNS if public DNS is unreachable
        try:
            await resolver.resolve(root_domain, "A")
        except Exception:
            sys_res = dns.asyncresolver.Resolver()
            sys_res.lifetime = 2.5
            sys_res.timeout = 1.2
            try:
                await sys_res.resolve(root_domain, "A")
                resolver = sys_res
            except Exception:
                pass

        # 1. Inspect MX, NS, TXT records for referenced subdomains
        for rtype in ("MX", "NS", "TXT"):
            try:
                answers = await resolver.resolve(root_domain, rtype)
                for rdata in answers:
                    text = str(rdata)
                    for match in HOST_EXTRACT_RE.findall(text):
                        self._add_candidate(candidates, match, root_domain, f"dns_{rtype.lower()}")
            except Exception:
                pass

        for srv in SRV_PREFIXES:
            try:
                answers = await resolver.resolve(f"{srv}.{root_domain}", "SRV")
                for rdata in answers:
                    self._add_candidate(candidates, str(rdata.target), root_domain, "dns_srv")
            except Exception:
                pass

        # 2. Wildcard DNS check to prevent false positives during brute-force
        wildcard_ips: Set[str] = set()
        for _ in range(2):
            probe = f"wc-{secrets.token_hex(6)}.{root_domain}"
            try:
                ans = await resolver.resolve(probe, "A")
                for r in ans:
                    wildcard_ips.add(str(r))
            except Exception:
                pass

        if wildcard_ips:
            self._log("INFO", f"Wildcard DNS detected on *.{root_domain} ({', '.join(sorted(wildcard_ips))}); filtering brute-force hits")

        # 3. Concurrent DNS brute-force over common wordlist
        sem = asyncio.Semaphore(25)
        before = len(candidates)

        async def _probe_sub(label: str) -> None:
            fqdn = f"{label}.{root_domain}"
            if fqdn in candidates:
                return
            async with sem:
                try:
                    ans = await resolver.resolve(fqdn, "A")
                    ips = {str(r) for r in ans}
                    if ips and (not wildcard_ips or not ips.issubset(wildcard_ips)):
                        self._add_candidate(candidates, fqdn, root_domain, "dns_enum")
                except Exception:
                    try:
                        await resolver.resolve(fqdn, "CNAME")
                        if not wildcard_ips:
                            self._add_candidate(candidates, fqdn, root_domain, "dns_enum")
                    except Exception:
                        pass

        await asyncio.gather(*(_probe_sub(label) for label in COMMON_SUBDOMAINS))
        self._log("INFO", f"DNS enumeration completed: +{len(candidates) - before} unique subdomains")

    async def _discover_search_engines(self, root_domain: str, candidates: Dict[str, Set[str]]) -> None:
        self._log("INFO", f"Running passive search engine discovery for {root_domain}")
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
            "Accept-Language": "en-US,en;q=0.9",
        }
        queries = [
            f"https://html.duckduckgo.com/html/?q=site%3A{root_domain}",
            f"https://www.bing.com/search?q=site%3A{root_domain}",
        ]
        before = len(candidates)
        async with httpx.AsyncClient(timeout=15.0, headers=headers, follow_redirects=True) as client:
            for q_url in queries:
                try:
                    resp = await client.get(q_url)
                    if resp.status_code == 200:
                        decoded_text = unquote(unquote(resp.text))
                        for match in HOST_EXTRACT_RE.findall(decoded_text):
                            self._add_candidate(candidates, match, root_domain, "search_engine")
                except Exception as exc:
                    self._log("WARNING", f"Search engine query skipped ({q_url}): {exc}")
        self._log("INFO", f"Search engine discovery completed: +{len(candidates) - before} unique subdomains")

    async def _discover_securitytrails(self, root_domain: str, candidates: Dict[str, Set[str]]) -> None:
        api_key = self.settings.securitytrails_api_key.strip()
        if not api_key:
            return
        self._log("INFO", f"Querying SecurityTrails API for {root_domain}")
        url = f"https://api.securitytrails.com/v1/domain/{root_domain}/subdomains"
        headers = {"APIKEY": api_key, "Accept": "application/json"}
        before = len(candidates)
        try:
            async with httpx.AsyncClient(timeout=20.0, headers=headers) as client:
                resp = await client.get(url)
                if resp.status_code == 200:
                    data = resp.json()
                    for sub in data.get("subdomains", []):
                        self._add_candidate(candidates, f"{sub}.{root_domain}", root_domain, "securitytrails")
                    self._log("INFO", f"SecurityTrails completed: +{len(candidates) - before} subdomains")
                else:
                    self._log("WARNING", f"SecurityTrails returned HTTP {resp.status_code}")
        except Exception as exc:
            self._log("WARNING", f"SecurityTrails API error: {exc}")

    async def _discover_virustotal(self, root_domain: str, candidates: Dict[str, Set[str]]) -> None:
        api_key = self.settings.virustotal_api_key.strip()
        if not api_key:
            return
        self._log("INFO", f"Querying VirusTotal API for {root_domain}")
        url: Optional[str] = f"https://www.virustotal.com/api/v3/domains/{root_domain}/subdomains?limit=40"
        headers = {"x-apikey": api_key, "Accept": "application/json"}
        before = len(candidates)
        try:
            async with httpx.AsyncClient(timeout=20.0, headers=headers) as client:
                pages = 0
                while url and pages < 5:
                    resp = await client.get(url)
                    if resp.status_code != 200:
                        self._log("WARNING", f"VirusTotal returned HTTP {resp.status_code}")
                        break
                    data = resp.json()
                    for item in data.get("data", []):
                        self._add_candidate(candidates, item.get("id", ""), root_domain, "virustotal")
                    url = data.get("links", {}).get("next")
                    pages += 1
            self._log("INFO", f"VirusTotal completed: +{len(candidates) - before} subdomains")
        except Exception as exc:
            self._log("WARNING", f"VirusTotal API error: {exc}")

    async def _discover_cli_tools(self, root_domain: str, candidates: Dict[str, Set[str]]) -> None:
        tools: List[Tuple[str, List[str]]] = []
        subfinder_bin = shutil.which(self.settings.subfinder_path)
        if subfinder_bin:
            tools.append(("subfinder", [subfinder_bin, "-d", root_domain, "-silent"]))
        amass_bin = shutil.which(self.settings.amass_path)
        if amass_bin:
            tools.append(("amass", [amass_bin, "enum", "-passive", "-d", root_domain]))

        for name, cmd in tools:
            self._log("INFO", f"Running {name} passive enumeration for {root_domain}")
            before = len(candidates)
            try:
                proc = await asyncio.create_subprocess_exec(
                    *cmd,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                )
                stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=45.0)
                for line in stdout.decode("utf-8", errors="ignore").splitlines():
                    self._add_candidate(candidates, line, root_domain, name)
                self._log("INFO", f"{name} completed: +{len(candidates) - before} subdomains")
            except Exception as exc:
                self._log("WARNING", f"{name} execution failed or timed out: {exc}")
