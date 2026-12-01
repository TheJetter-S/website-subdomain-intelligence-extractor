import gzip
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from typing import List, Optional, Set
from urllib.parse import urljoin, urlparse
from urllib.robotparser import RobotFileParser
import httpx
from app.utils.url_utils import is_non_html_asset, normalize_url


@dataclass
class RobotsInfo:
    status: str = "not_found"  # found | not_found | error | ignored
    parser: Optional[RobotFileParser] = None
    crawl_delay: Optional[float] = None
    sitemaps: List[str] = field(default_factory=list)


async def fetch_robots_txt(
    base_url: str,
    user_agent: str,
    client: httpx.AsyncClient,
) -> RobotsInfo:
    info = RobotsInfo()
    parsed = urlparse(base_url)
    robots_url = f"{parsed.scheme}://{parsed.netloc}/robots.txt"

    try:
        resp = await client.get(robots_url, follow_redirects=True)
        if resp.status_code == 200 and "text" in (resp.headers.get("content-type", "text/plain")).lower():
            info.status = "found"
            rp = RobotFileParser()
            lines = resp.text.splitlines()
            rp.parse(lines)
            info.parser = rp
            try:
                delay = rp.crawl_delay(user_agent) or rp.crawl_delay("*")
                if delay is not None:
                    info.crawl_delay = float(delay)
            except Exception:
                pass
            for line in lines:
                stripped = line.strip()
                if stripped.lower().startswith("sitemap:"):
                    sm_url = stripped.split(":", 1)[1].strip()
                    if sm_url:
                        info.sitemaps.append(urljoin(robots_url, sm_url))
        elif resp.status_code in (401, 403, 404, 410):
            info.status = "not_found"
        else:
            info.status = f"http_{resp.status_code}"
    except Exception:
        info.status = "error"

    return info


def is_allowed_by_robots(robots: RobotsInfo, url: str, user_agent: str, respect_robots: bool) -> bool:
    if not respect_robots or robots.parser is None:
        return True
    try:
        return robots.parser.can_fetch(user_agent, url) or robots.parser.can_fetch("*", url)
    except Exception:
        return True


async def discover_sitemap_urls(
    base_url: str,
    target_hostname: str,
    robots_sitemaps: List[str],
    client: httpx.AsyncClient,
    max_sitemaps: int = 25,
    max_urls: int = 2000,
) -> tuple[List[str], List[str]]:
    """Return (discovered_sitemap_file_urls, discovered_page_urls)."""
    parsed = urlparse(base_url)
    origin = f"{parsed.scheme}://{parsed.netloc}"

    candidate_sitemaps: List[str] = list(dict.fromkeys([
        *robots_sitemaps,
        f"{origin}/sitemap.xml",
        f"{origin}/sitemap_index.xml",
        f"{origin}/wp-sitemap.xml",
        f"{origin}/sitemap-index.xml",
    ]))

    visited_sitemaps: Set[str] = set()
    valid_sitemaps: List[str] = []
    discovered_pages: List[str] = []
    seen_pages: Set[str] = set()

    queue = list(candidate_sitemaps)
    while queue and len(visited_sitemaps) < max_sitemaps and len(discovered_pages) < max_urls:
        sm_url = queue.pop(0)
        if sm_url in visited_sitemaps:
            continue
        visited_sitemaps.add(sm_url)

        try:
            resp = await client.get(sm_url, follow_redirects=True)
            if resp.status_code != 200:
                continue

            content = resp.content
            if sm_url.endswith(".gz") or resp.headers.get("content-encoding") == "gzip":
                try:
                    content = gzip.decompress(content)
                except Exception:
                    pass

            text = content.decode("utf-8", errors="ignore").strip()
            if "<" not in text:
                continue

            root = ET.fromstring(text)
        except Exception:
            continue

        valid_sitemaps.append(sm_url)
        tag_name = root.tag.lower().split("}")[-1]

        if tag_name == "sitemapindex":
            for loc in root.findall(".//{*}sitemap/{*}loc"):
                if loc.text:
                    child_sm = loc.text.strip()
                    if child_sm not in visited_sitemaps:
                        queue.append(child_sm)
        elif tag_name == "urlset":
            for loc in root.findall(".//{*}url/{*}loc"):
                if not loc.text:
                    continue
                norm = normalize_url(loc.text.strip(), origin)
                if not norm:
                    continue
                host = (urlparse(norm).hostname or "").lower()
                if host != target_hostname:
                    continue
                if is_non_html_asset(norm):
                    continue
                if norm not in seen_pages:
                    seen_pages.add(norm)
                    discovered_pages.append(norm)
                    if len(discovered_pages) >= max_urls:
                        break

    return valid_sitemaps, discovered_pages
