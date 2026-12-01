import json
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Set
from urllib.parse import urlparse
from bs4 import BeautifulSoup, Comment, Tag
from app.utils.url_utils import (
    belongs_to_root_domain,
    is_document_url,
    normalize_url,
)

WHITESPACE_RE = re.compile(r"[ \t\r\f\v]+")
MULTI_NEWLINE_RE = re.compile(r"\n{3,}")
BLOCK_TAGS = {"p", "h1", "h2", "h3", "h4", "h5", "h6", "li", "blockquote", "pre", "table", "article", "section"}
STRIP_TAGS = {"script", "style", "noscript", "template", "svg", "canvas", "iframe"}


def _clean_inline(text: str) -> str:
    """Collapse horizontal whitespace while preserving original wording, spelling, and punctuation."""
    return WHITESPACE_RE.sub(" ", text).strip()


def _clean_multiline(text: str) -> str:
    lines = [_clean_inline(line) for line in text.splitlines()]
    joined = "\n".join(line for line in lines if line)
    return MULTI_NEWLINE_RE.sub("\n\n", joined).strip()


def _count_words(text: str) -> int:
    if not text:
        return 0
    return len(re.findall(r"\b\w+(?:['’-]\w+)*\b", text, re.UNICODE))


@dataclass
class ExtractedPageData:
    canonical_url: Optional[str] = None
    title: Optional[str] = None
    meta_title: Optional[str] = None
    meta_description: Optional[str] = None
    meta_keywords: Optional[str] = None
    og_metadata: Dict[str, str] = field(default_factory=dict)
    structured_data_jsonld: List[Any] = field(default_factory=list)
    breadcrumbs: List[str] = field(default_factory=list)
    structured_content: Dict[str, Any] = field(default_factory=dict)
    raw_text: str = ""
    raw_text_with_chrome: str = ""
    internal_links: List[str] = field(default_factory=list)
    external_links: List[str] = field(default_factory=list)
    nav_links: List[str] = field(default_factory=list)
    footer_links: List[str] = field(default_factory=list)
    pagination_links: List[str] = field(default_factory=list)
    image_urls: List[Dict[str, str]] = field(default_factory=list)
    document_links: List[str] = field(default_factory=list)
    discovered_subdomains: List[str] = field(default_factory=list)
    word_count: int = 0
    char_count: int = 0


class ContentExtractionEngine:
    """Extracts complete, faithful textual content, HTML classifications, metadata, and links."""

    def extract(self, html: str, page_url: str, root_domain: str) -> ExtractedPageData:
        result = ExtractedPageData()
        soup = BeautifulSoup(html or "", "lxml")

        # 1. Extract metadata BEFORE stripping script[type=application/ld+json]
        title_tag = soup.find("title")
        if title_tag:
            result.title = _clean_inline(title_tag.get_text(" ", strip=True))

        canonical_tag = soup.find("link", rel=lambda r: r and "canonical" in [x.lower() for x in (r if isinstance(r, list) else [r])])
        if canonical_tag and canonical_tag.get("href"):
            result.canonical_url = normalize_url(canonical_tag["href"], page_url)

        for meta in soup.find_all("meta"):
            name = (meta.get("name") or "").strip().lower()
            prop = (meta.get("property") or "").strip().lower()
            content = _clean_inline(meta.get("content") or "")
            if not content:
                continue
            if name == "title" and not result.meta_title:
                result.meta_title = content
            elif name == "description" and not result.meta_description:
                result.meta_description = content
            elif name == "keywords" and not result.meta_keywords:
                result.meta_keywords = content
            elif prop.startswith("og:") or name.startswith("og:") or name.startswith("twitter:"):
                key = prop or name
                result.og_metadata[key] = content

        if not result.meta_title:
            result.meta_title = result.og_metadata.get("og:title") or result.title

        # JSON-LD Structured Data
        for ld in soup.find_all("script", attrs={"type": re.compile(r"application/ld\+json", re.I)}):
            raw_json = (ld.string or ld.get_text() or "").strip()
            if not raw_json:
                continue
            try:
                parsed_ld = json.loads(raw_json)
                result.structured_data_jsonld.append(parsed_ld)
            except Exception:
                result.structured_data_jsonld.append({"raw": raw_json[:2000]})

        # 2. Extract Links, Images, Documents, Navigation, Footer, Pagination BEFORE stripping chrome
        page_host = (urlparse(page_url).hostname or "").lower()
        internal_set: Set[str] = set()
        external_set: Set[str] = set()
        nav_link_set: Set[str] = set()
        footer_link_set: Set[str] = set()
        pagination_set: Set[str] = set()
        doc_set: Set[str] = set()
        sub_set: Set[str] = set()

        for a in soup.find_all("a", href=True):
            norm = normalize_url(a["href"], page_url)
            if not norm:
                continue
            target_host = (urlparse(norm).hostname or "").lower()
            if is_document_url(norm):
                doc_set.add(norm)
            if belongs_to_root_domain(target_host, root_domain):
                if target_host and target_host != page_host:
                    sub_set.add(target_host)
                if target_host == page_host:
                    internal_set.add(norm)
                else:
                    # Cross-subdomain link still recorded as internal-to-org and tracked
                    external_set.add(norm)
            else:
                external_set.add(norm)

            # Classify nav / footer / pagination links
            if a.find_parent("nav") or a.find_parent(attrs={"role": "navigation"}):
                if target_host == page_host:
                    nav_link_set.add(norm)
            if a.find_parent("footer") or a.find_parent(attrs={"role": "contentinfo"}):
                if target_host == page_host:
                    footer_link_set.add(norm)
            rel_vals = [r.lower() for r in (a.get("rel") or [])] if isinstance(a.get("rel"), list) else [str(a.get("rel") or "").lower()]
            aria_lbl = (a.get("aria-label") or "").lower()
            if (
                "next" in rel_vals
                or "prev" in rel_vals
                or "next" in aria_lbl
                or a.find_parent(attrs={"aria-label": re.compile(r"pagination", re.I)})
                or a.find_parent(class_=re.compile(r"pagination|pager", re.I))
            ) and target_host == page_host:
                pagination_set.add(norm)

        # Link rel=next in <head>
        for link_tag in soup.find_all("link", href=True):
            rel_vals = [r.lower() for r in (link_tag.get("rel") or [])] if isinstance(link_tag.get("rel"), list) else [str(link_tag.get("rel") or "").lower()]
            if "next" in rel_vals or "prev" in rel_vals:
                norm = normalize_url(link_tag["href"], page_url)
                if norm and (urlparse(norm).hostname or "").lower() == page_host:
                    pagination_set.add(norm)
                    internal_set.add(norm)

        seen_imgs: Set[str] = set()
        image_alts: List[Dict[str, str]] = []
        for img in soup.find_all("img"):
            src_raw = img.get("src") or img.get("data-src") or ""
            src_norm = normalize_url(src_raw, page_url) if src_raw else None
            alt_text = _clean_inline(img.get("alt") or "")
            if src_norm and src_norm not in seen_imgs:
                seen_imgs.add(src_norm)
                result.image_urls.append({"src": src_norm, "alt": alt_text})
            if alt_text:
                image_alts.append({"alt": alt_text, "src": src_norm or ""})

        result.internal_links = sorted(internal_set)
        result.external_links = sorted(external_set)
        result.nav_links = sorted(nav_link_set)
        result.footer_links = sorted(footer_link_set)
        result.pagination_links = sorted(pagination_set)
        result.document_links = sorted(doc_set)
        result.discovered_subdomains = sorted(sub_set)

        # 3. Remove comments, scripts, styles, tracking tags, and hidden elements
        for comment in soup.find_all(string=lambda t: isinstance(t, Comment)):
            comment.extract()
        for tag in soup.find_all(STRIP_TAGS):
            tag.decompose()
        for hidden in soup.find_all(attrs={"aria-hidden": "true"}):
            hidden.decompose()

        body = soup.body or soup

        # 4. Extract Breadcrumbs
        breadcrumbs: List[str] = []
        for bc_el in body.find_all(
            lambda t: isinstance(t, Tag)
            and (
                "breadcrumb" in " ".join(t.get("class") or []).lower()
                or "breadcrumb" in (t.get("aria-label") or "").lower()
                or "BreadcrumbList" in (t.get("itemtype") or "")
            )
        ):
            items = [_clean_inline(x.get_text(" ", strip=True)) for x in bc_el.find_all(["li", "a", "span"])]
            for it in items:
                if it and it not in breadcrumbs and len(it) < 120:
                    breadcrumbs.append(it)
        result.breadcrumbs = breadcrumbs

        # 5. Extract Navigation & Footer texts separately
        nav_items: List[str] = []
        seen_nav: Set[str] = set()
        for nav in body.find_all(["nav"], recursive=True) + body.find_all(attrs={"role": "navigation"}):
            for el in nav.find_all(["a", "button", "span", "li"]):
                txt = _clean_inline(el.get_text(" ", strip=True))
                if txt and txt not in seen_nav and len(txt) < 200:
                    seen_nav.add(txt)
                    nav_items.append(txt)

        footer_items: List[str] = []
        seen_footer: Set[str] = set()
        for ft in body.find_all(["footer"], recursive=True) + body.find_all(attrs={"role": "contentinfo"}):
            for el in ft.find_all(["p", "a", "li", "span", "div"]):
                # Take leaf or near-leaf footer text
                if el.name == "div" and el.find(["p", "li", "div"]):
                    continue
                txt = _clean_inline(el.get_text(" ", strip=True))
                if txt and txt not in seen_footer:
                    seen_footer.add(txt)
                    footer_items.append(txt)

        # Full raw text including navigation & footer chrome
        raw_text_with_chrome = _clean_multiline(body.get_text("\n", strip=True))

        # 6. Structured element extraction on full body
        headings: List[Dict[str, str]] = []
        for h in body.find_all(["h1", "h2", "h3", "h4", "h5", "h6"]):
            txt = _clean_inline(h.get_text(" ", strip=True))
            if txt:
                headings.append({"level": h.name.upper(), "text": txt})

        paragraphs: List[str] = []
        for p in body.find_all("p"):
            txt = _clean_inline(p.get_text(" ", strip=True))
            if txt:
                paragraphs.append(txt)

        list_items: List[str] = []
        for li in body.find_all("li"):
            if li.find_parent("nav") or li.find_parent(attrs={"role": "navigation"}):
                continue
            # Avoid duplicating nested list text
            txt = _clean_inline(li.get_text(" ", strip=True))
            if txt:
                list_items.append(txt)

        tables: List[Dict[str, Any]] = []
        for tbl in body.find_all("table"):
            headers: List[str] = []
            rows: List[List[str]] = []
            thead = tbl.find("thead")
            if thead:
                headers = [_clean_inline(th.get_text(" ", strip=True)) for th in thead.find_all(["th", "td"])]
            for tr in tbl.find_all("tr"):
                if thead and tr.find_parent("thead"):
                    continue
                cells = [_clean_inline(c.get_text(" ", strip=True)) for c in tr.find_all(["th", "td"])]
                if any(cells):
                    if not headers and tr.find("th") and not tr.find("td"):
                        headers = cells
                    else:
                        rows.append(cells)
            if headers or rows:
                tables.append({"headers": headers, "rows": rows})

        # Meaningful divs (divs that directly own text or inline elements, not wrapping block elements)
        divs: List[str] = []
        seen_divs: Set[str] = set()
        for div in body.find_all("div"):
            if div.find(BLOCK_TAGS | {"div"}):
                # Check if div has direct text nodes of significance
                direct_txt = _clean_inline(
                    " ".join(str(s) for s in div.find_all(string=True, recursive=False))
                )
                if len(direct_txt) >= 3 and direct_txt not in seen_divs:
                    seen_divs.add(direct_txt)
                    divs.append(direct_txt)
                continue
            txt = _clean_inline(div.get_text(" ", strip=True))
            if txt and txt not in seen_divs:
                seen_divs.add(txt)
                divs.append(txt)

        spans: List[str] = []
        seen_spans: Set[str] = set()
        for sp in body.find_all("span"):
            if sp.find_parent(["p", "h1", "h2", "h3", "h4", "h5", "h6", "li", "td", "th", "a", "button"]):
                continue
            txt = _clean_inline(sp.get_text(" ", strip=True))
            if txt and txt not in seen_spans:
                seen_spans.add(txt)
                spans.append(txt)

        anchors: List[Dict[str, str]] = []
        for a in body.find_all("a"):
            txt = _clean_inline(a.get_text(" ", strip=True))
            href = a.get("href") or ""
            if txt:
                anchors.append({"text": txt, "href": normalize_url(href, page_url) or href})

        buttons: List[str] = []
        seen_btns: Set[str] = set()
        for btn in body.find_all(["button"]) + body.find_all("input", attrs={"type": ["submit", "button", "reset"]}) + body.find_all(attrs={"role": "button"}):
            txt = _clean_inline(btn.get_text(" ", strip=True) or btn.get("value") or btn.get("aria-label") or "")
            if txt and txt not in seen_btns:
                seen_btns.add(txt)
                buttons.append(txt)

        form_fields: List[Dict[str, str]] = []
        for lbl in body.find_all("label"):
            txt = _clean_inline(lbl.get_text(" ", strip=True))
            if txt:
                form_fields.append({"kind": "label", "text": txt, "for": lbl.get("for") or ""})
        for inp in body.find_all(["input", "textarea", "select"]):
            ph = _clean_inline(inp.get("placeholder") or "")
            aria = _clean_inline(inp.get("aria-label") or "")
            name = inp.get("name") or inp.get("id") or ""
            if ph:
                form_fields.append({"kind": "placeholder", "text": ph, "name": name})
            elif aria:
                form_fields.append({"kind": "aria_input", "text": aria, "name": name})

        aria_labels: List[Dict[str, str]] = []
        seen_aria: Set[str] = set()
        for el in body.find_all(attrs={"aria-label": True}):
            lbl = _clean_inline(el.get("aria-label") or "")
            if lbl and lbl not in seen_aria:
                seen_aria.add(lbl)
                aria_labels.append({"tag": el.name, "label": lbl})

        # 7. Ordered content blocks (deduplicating chrome nav/footer for primary clean reading view)
        ordered_blocks: List[Dict[str, Any]] = []
        seen_block_texts: Set[str] = set()
        # Extract main content area first (excluding nav and footer so clean raw_text avoids repeating site-wide chrome)
        main_soup = BeautifulSoup(str(body), "lxml")
        for chrome in main_soup.find_all(["nav", "footer"]) + main_soup.find_all(attrs={"role": ["navigation", "contentinfo"]}):
            chrome.decompose()

        main_root = main_soup.body or main_soup
        for el in main_root.find_all(["h1", "h2", "h3", "h4", "h5", "h6", "p", "li", "blockquote", "pre", "table", "div"]):
            if el.name == "li" and el.find_parent("table"):
                continue
            if el.name == "p" and el.find_parent(["li", "table", "blockquote"]):
                continue
            if el.name == "div":
                if el.find(BLOCK_TAGS | {"div"}):
                    direct_txt = _clean_inline(
                        " ".join(str(s) for s in el.find_all(string=True, recursive=False))
                    )
                    if len(direct_txt) >= 3 and direct_txt not in seen_block_texts:
                        seen_block_texts.add(direct_txt)
                        ordered_blocks.append({"type": "div", "text": direct_txt})
                    continue
                if el.find_parent(["p", "li", "table", "blockquote", "h1", "h2", "h3", "h4", "h5", "h6"]):
                    continue
                txt = _clean_inline(el.get_text(" ", strip=True))
                if txt and txt not in seen_block_texts:
                    seen_block_texts.add(txt)
                    ordered_blocks.append({"type": "div", "text": txt})
                continue

            if el.name == "table":
                t_lines = []
                for tr in el.find_all("tr"):
                    cells = [_clean_inline(c.get_text(" ", strip=True)) for c in tr.find_all(["th", "td"])]
                    if any(cells):
                        t_lines.append(" | ".join(cells))
                if t_lines:
                    tbl_text = "\n".join(t_lines)
                    if tbl_text not in seen_block_texts:
                        seen_block_texts.add(tbl_text)
                        ordered_blocks.append({"type": "table", "text": tbl_text})
                continue

            txt = _clean_inline(el.get_text(" ", strip=True))
            if txt and txt not in seen_block_texts:
                seen_block_texts.add(txt)
                ordered_blocks.append({"type": el.name, "text": txt})

        # Fallback: if main_root yielded nothing (e.g. page content entirely inside nav/footer or unusual tags)
        if ordered_blocks:
            clean_raw_text = "\n\n".join(block["text"] for block in ordered_blocks)
        else:
            clean_raw_text = raw_text_with_chrome

        result.raw_text = clean_raw_text
        result.raw_text_with_chrome = raw_text_with_chrome
        result.word_count = _count_words(clean_raw_text)
        result.char_count = len(clean_raw_text)

        result.structured_content = {
            "headings": headings,
            "paragraphs": paragraphs,
            "divs": divs,
            "spans": spans,
            "anchors": anchors,
            "buttons": buttons,
            "nav_items": nav_items,
            "footer_items": footer_items,
            "list_items": list_items,
            "tables": tables,
            "form_fields": form_fields,
            "image_alts": image_alts,
            "aria_labels": aria_labels,
            "ordered_blocks": ordered_blocks,
        }
        return result
