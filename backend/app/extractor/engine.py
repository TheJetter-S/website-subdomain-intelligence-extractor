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
BLOCK_TAGS = {
    "p", "h1", "h2", "h3", "h4", "h5", "h6", "li", "blockquote",
    "pre", "table", "article", "section", "figure", "figcaption",
}
STRIP_TAGS = {"script", "style", "noscript", "template", "svg", "canvas", "iframe"}
SKIP_RAW_ELEMENT_TAGS = {"style"}
HIDDEN_STYLE_RE = re.compile(
    r"(?:display\s*:\s*none|visibility\s*:\s*hidden|opacity\s*:\s*0(?:\.0+)?(?:\s*;|\s*$))",
    re.I,
)
HIDDEN_CLASS_NAMES = {"hidden", "d-none", "sr-only", "visually-hidden", "is-hidden"}
INTERNAL_PW_HIDDEN_ATTR = "data-webintel-hidden"
MAX_RAW_HTML_CHARS = 500_000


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


def _serialize_attrs(attrs: Dict[str, Any]) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    for k, v in (attrs or {}).items():
        if k == INTERNAL_PW_HIDDEN_ATTR:
            continue
        if isinstance(v, list):
            out[k] = [str(item) for item in v]
        elif v is None:
            out[k] = ""
        else:
            out[k] = str(v)
    return out


def _is_tag_hidden(el: Tag, inherited_hidden: bool) -> bool:
    if inherited_hidden:
        return True
    tag = (el.name or "").lower()
    if tag in ("noscript", "template"):
        return True
    if el.get(INTERNAL_PW_HIDDEN_ATTR) == "true":
        return True
    if el.has_attr("hidden"):
        return True
    if (el.get("aria-hidden") or "").strip().lower() == "true":
        return True
    if tag == "input" and (el.get("type") or "").strip().lower() == "hidden":
        return True
    style = el.get("style") or ""
    if style and HIDDEN_STYLE_RE.search(style):
        return True
    classes = {c.lower() for c in (el.get("class") or [])}
    if classes & HIDDEN_CLASS_NAMES:
        return True
    return False


@dataclass
class ExtractedHtmlElement:
    tag_name: str
    text_content: str
    raw_html: str
    attributes_json: Dict[str, Any]
    html_id: Optional[str]
    css_classes: List[str]
    css_classes_text: str
    parent_tag: Optional[str]
    parent_element_order: Optional[int]
    parent_hierarchy: List[Dict[str, Any]]
    children_info: List[Dict[str, Any]]
    xpath: str
    dom_depth: int
    element_order: int
    visibility_status: str  # visible | hidden | metadata | structured_data | iframe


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
    raw_html_snapshot: str = ""
    iframe_contents: List[Dict[str, str]] = field(default_factory=list)
    html_elements: List[ExtractedHtmlElement] = field(default_factory=list)
    source_dom_element_count: int = 0
    hidden_elements_count: int = 0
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
    """Extracts complete, faithful textual content, tag-level HTML elements, metadata, and links."""

    def _extract_all_dom_elements(
        self,
        soup: BeautifulSoup,
        iframe_contents: List[Dict[str, str]],
    ) -> tuple[List[ExtractedHtmlElement], int, int]:
        """Traverse the full DOM tree before destructive stripping and record every HTML element."""
        elements: List[ExtractedHtmlElement] = []
        order_by_id: Dict[int, int] = {}
        element_by_order: Dict[int, ExtractedHtmlElement] = {}
        iframe_map: Dict[str, str] = {
            (ic.get("src") or "").strip(): ic.get("text") or ""
            for ic in (iframe_contents or [])
            if ic.get("src") or ic.get("text")
        }

        root_tags = [c for c in soup.contents if isinstance(c, Tag)]

        # Precompute sibling XPath segment for every tag node
        def _should_skip_tag(tag_obj: Tag) -> bool:
            tname = (tag_obj.name or "").lower()
            if not tname or tname in SKIP_RAW_ELEMENT_TAGS:
                return True
            if tname == "script":
                stype = (tag_obj.get("type") or "").lower()
                return "ld+json" not in stype
            return False

        def _walk(
            el: Tag,
            parent_xpath: str,
            xpath_segment: str,
            depth: int,
            ancestors: List[Dict[str, Any]],
            parent_order: Optional[int],
            in_head: bool,
            inherited_hidden: bool,
        ) -> None:
            if _should_skip_tag(el):
                return

            tag_name = el.name.lower()
            is_head_branch = in_head or tag_name == "head"
            is_hidden = _is_tag_hidden(el, inherited_hidden)

            if tag_name == "script":
                visibility_status = "structured_data"
            elif tag_name == "iframe":
                visibility_status = "iframe"
            elif is_head_branch:
                visibility_status = "metadata"
            elif is_hidden:
                visibility_status = "hidden"
            else:
                visibility_status = "visible"

            attrs_clean = _serialize_attrs(el.attrs)
            css_classes = [str(c) for c in (el.get("class") or [])] if el.get("class") else []
            html_id = str(el.get("id")) if el.get("id") else None

            if tag_name == "meta":
                m_key = attrs_clean.get("name") or attrs_clean.get("property") or attrs_clean.get("http-equiv") or ""
                m_val = attrs_clean.get("content") or attrs_clean.get("charset") or ""
                text_content = _clean_inline(f"{m_key}: {m_val}" if m_key and m_val else (m_val or m_key))
            elif tag_name in ("input", "textarea"):
                raw_txt = _clean_inline(el.get_text(" ", strip=True))
                val = attrs_clean.get("value") or attrs_clean.get("placeholder") or attrs_clean.get("aria-label") or ""
                text_content = raw_txt or _clean_inline(str(val))
            elif tag_name == "img":
                text_content = _clean_inline(str(attrs_clean.get("alt") or attrs_clean.get("title") or ""))
            elif tag_name == "iframe":
                src_str = str(attrs_clean.get("src") or "").strip()
                title_str = str(attrs_clean.get("title") or "").strip()
                captured = iframe_map.get(src_str, "")
                parts = [p for p in (title_str, captured, src_str if not (title_str or captured) else "") if p]
                text_content = _clean_inline(" ".join(parts))
            elif tag_name == "script":
                text_content = (el.string or el.get_text() or "").strip()
            else:
                text_content = _clean_inline(el.get_text(" ", strip=True))

            # Build raw HTML without internal Playwright visibility marker
            had_marker = el.has_attr(INTERNAL_PW_HIDDEN_ATTR)
            marker_val = el.attrs.pop(INTERNAL_PW_HIDDEN_ATTR, None) if had_marker else None
            raw_html = str(el)
            if len(raw_html) > MAX_RAW_HTML_CHARS:
                raw_html = raw_html[:MAX_RAW_HTML_CHARS] + "\n<!-- truncated large wrapper raw_html -->"
            if had_marker and marker_val is not None:
                el.attrs[INTERNAL_PW_HIDDEN_ATTR] = marker_val

            current_xpath = f"{parent_xpath}/{xpath_segment}" if parent_xpath else f"/{xpath_segment}"
            order_num = len(elements) + 1
            order_by_id[id(el)] = order_num

            record = ExtractedHtmlElement(
                tag_name=tag_name,
                text_content=text_content,
                raw_html=raw_html,
                attributes_json=attrs_clean,
                html_id=html_id,
                css_classes=css_classes,
                css_classes_text=" ".join(css_classes),
                parent_tag=ancestors[-1]["tag"] if ancestors else None,
                parent_element_order=parent_order,
                parent_hierarchy=list(ancestors),
                children_info=[],
                xpath=current_xpath,
                dom_depth=depth,
                element_order=order_num,
                visibility_status=visibility_status,
            )
            elements.append(record)
            element_by_order[order_num] = record

            if parent_order is not None and parent_order in element_by_order:
                element_by_order[parent_order].children_info.append(
                    {
                        "tag": tag_name,
                        "id": html_id,
                        "classes": css_classes,
                        "element_order": order_num,
                    }
                )

            next_ancestors = ancestors + [
                {"tag": tag_name, "id": html_id, "classes": css_classes}
            ]

            child_tags = [c for c in el.children if isinstance(c, Tag) and not _should_skip_tag(c)]
            tag_totals: Dict[str, int] = {}
            for ct in child_tags:
                tn = ct.name.lower()
                tag_totals[tn] = tag_totals.get(tn, 0) + 1

            tag_seen: Dict[str, int] = {}
            for ct in child_tags:
                tn = ct.name.lower()
                tag_seen[tn] = tag_seen.get(tn, 0) + 1
                seg = f"{tn}[{tag_seen[tn]}]" if tag_totals[tn] > 1 else tn
                _walk(
                    ct,
                    current_xpath,
                    seg,
                    depth + 1,
                    next_ancestors,
                    order_num,
                    is_head_branch,
                    is_hidden,
                )

        root_totals: Dict[str, int] = {}
        for rt in root_tags:
            if not _should_skip_tag(rt):
                tn = rt.name.lower()
                root_totals[tn] = root_totals.get(tn, 0) + 1
        root_seen: Dict[str, int] = {}
        for rt in root_tags:
            if _should_skip_tag(rt):
                continue
            tn = rt.name.lower()
            root_seen[tn] = root_seen.get(tn, 0) + 1
            seg = f"{tn}[{root_seen[tn]}]" if root_totals[tn] > 1 else tn
            _walk(rt, "", seg, 0, [], None, False, False)

        hidden_count = sum(1 for item in elements if item.visibility_status == "hidden")
        return elements, len(elements), hidden_count

    def extract(
        self,
        html: str,
        page_url: str,
        root_domain: str,
        iframe_contents: Optional[List[Dict[str, str]]] = None,
    ) -> ExtractedPageData:
        result = ExtractedPageData()
        clean_snapshot_html = re.sub(rf'\s+{INTERNAL_PW_HIDDEN_ATTR}="true"', "", html or "")
        result.raw_html_snapshot = clean_snapshot_html
        result.iframe_contents = list(iframe_contents or [])

        soup = BeautifulSoup(html or "", "lxml")

        # 0. Extract complete tag-level DOM hierarchy BEFORE any decomposition
        elements, dom_count, hidden_count = self._extract_all_dom_elements(
            soup, result.iframe_contents
        )
        result.html_elements = elements
        result.source_dom_element_count = dom_count
        result.hidden_elements_count = hidden_count

        # Remove internal Playwright visibility marker from soup before further clean extraction
        for marked in soup.find_all(attrs={INTERNAL_PW_HIDDEN_ATTR: True}):
            if marked.get(INTERNAL_PW_HIDDEN_ATTR) == "true" and not marked.has_attr("aria-hidden"):
                # Keep aria-hidden untouched; remove only temporary marker after recording hidden text
                pass

        # 1. Extract metadata BEFORE stripping script[type=application/ld+json]
        title_tag = soup.find("title")
        if title_tag:
            result.title = _clean_inline(title_tag.get_text(" ", strip=True))

        canonical_tag = soup.find(
            "link",
            rel=lambda r: r and "canonical" in [x.lower() for x in (r if isinstance(r, list) else [r])],
        )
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
                    external_set.add(norm)
            else:
                external_set.add(norm)

            if a.find_parent("nav") or a.find_parent(attrs={"role": "navigation"}):
                if target_host == page_host:
                    nav_link_set.add(norm)
            if a.find_parent("footer") or a.find_parent(attrs={"role": "contentinfo"}):
                if target_host == page_host:
                    footer_link_set.add(norm)
            rel_vals = (
                [r.lower() for r in (a.get("rel") or [])]
                if isinstance(a.get("rel"), list)
                else [str(a.get("rel") or "").lower()]
            )
            aria_lbl = (a.get("aria-label") or "").lower()
            if (
                "next" in rel_vals
                or "prev" in rel_vals
                or "next" in aria_lbl
                or a.find_parent(attrs={"aria-label": re.compile(r"pagination", re.I)})
                or a.find_parent(class_=re.compile(r"pagination|pager", re.I))
            ) and target_host == page_host:
                pagination_set.add(norm)

        for link_tag in soup.find_all("link", href=True):
            rel_vals = (
                [r.lower() for r in (link_tag.get("rel") or [])]
                if isinstance(link_tag.get("rel"), list)
                else [str(link_tag.get("rel") or "").lower()]
            )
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

        # 3. Remove comments, scripts, styles, tracking tags, and hidden elements for Clean Content
        for comment in soup.find_all(string=lambda t: isinstance(t, Comment)):
            comment.extract()
        for tag in soup.find_all(STRIP_TAGS):
            tag.decompose()
        for el in list(soup.find_all(True)):
            if getattr(el, "attrs", None) is None:
                continue
            if _is_tag_hidden(el, False):
                el.decompose()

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
                if el.name == "div" and el.find(["p", "li", "div"]):
                    continue
                txt = _clean_inline(el.get_text(" ", strip=True))
                if txt and txt not in seen_footer:
                    seen_footer.add(txt)
                    footer_items.append(txt)

        raw_text_with_chrome = _clean_multiline(body.get_text("\n", strip=True))

        # 6. Structured element lists on full visible body (preserving repeated elements!)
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

        divs: List[str] = []
        for div in body.find_all("div"):
            if div.find(BLOCK_TAGS | {"div"}):
                direct_txt = _clean_inline(
                    " ".join(str(s) for s in div.find_all(string=True, recursive=False))
                )
                if len(direct_txt) >= 3:
                    divs.append(direct_txt)
                continue
            txt = _clean_inline(div.get_text(" ", strip=True))
            if txt:
                divs.append(txt)

        spans: List[str] = []
        for sp in body.find_all("span"):
            if sp.find_parent(["p", "h1", "h2", "h3", "h4", "h5", "h6", "li", "td", "th", "a", "button"]):
                continue
            txt = _clean_inline(sp.get_text(" ", strip=True))
            if txt:
                spans.append(txt)

        anchors: List[Dict[str, str]] = []
        for a in body.find_all("a"):
            txt = _clean_inline(a.get_text(" ", strip=True))
            href = a.get("href") or ""
            if txt:
                anchors.append({"text": txt, "href": normalize_url(href, page_url) or href})

        buttons: List[str] = []
        for btn in (
            body.find_all(["button"])
            + body.find_all("input", attrs={"type": ["submit", "button", "reset"]})
            + body.find_all(attrs={"role": "button"})
        ):
            txt = _clean_inline(btn.get_text(" ", strip=True) or btn.get("value") or btn.get("aria-label") or "")
            if txt:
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

        # 7. Ordered content blocks (preserve ALL paragraphs, headings, lists, tables in sequence)
        ordered_blocks: List[Dict[str, Any]] = []
        main_soup = BeautifulSoup(str(body), "lxml")
        for chrome in main_soup.find_all(["nav", "footer"]) + main_soup.find_all(
            attrs={"role": ["navigation", "contentinfo"]}
        ):
            chrome.decompose()

        main_root = main_soup.body or main_soup
        for el in main_root.find_all(
            ["h1", "h2", "h3", "h4", "h5", "h6", "p", "li", "blockquote", "pre", "table", "figcaption", "div"]
        ):
            if el.name == "li" and el.find_parent("table"):
                continue
            if el.name == "p" and el.find_parent(["li", "table", "blockquote"]):
                continue
            if el.name == "div":
                if el.find(BLOCK_TAGS | {"div"}):
                    direct_txt = _clean_inline(
                        " ".join(str(s) for s in el.find_all(string=True, recursive=False))
                    )
                    if len(direct_txt) >= 3:
                        ordered_blocks.append({"type": "div", "text": direct_txt})
                    continue
                if el.find_parent(["p", "li", "table", "blockquote", "h1", "h2", "h3", "h4", "h5", "h6"]):
                    continue
                txt = _clean_inline(el.get_text(" ", strip=True))
                if txt:
                    ordered_blocks.append({"type": "div", "text": txt})
                continue

            if el.name == "table":
                t_lines = []
                for tr in el.find_all("tr"):
                    cells = [_clean_inline(c.get_text(" ", strip=True)) for c in tr.find_all(["th", "td"])]
                    if any(cells):
                        t_lines.append(" | ".join(cells))
                if t_lines:
                    ordered_blocks.append({"type": "table", "text": "\n".join(t_lines)})
                continue

            txt = _clean_inline(el.get_text(" ", strip=True))
            if txt:
                ordered_blocks.append({"type": el.name, "text": txt})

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
            "hidden_elements": [
                {
                    "tag": e.tag_name,
                    "text": e.text_content,
                    "xpath": e.xpath,
                    "element_order": e.element_order,
                }
                for e in elements
                if e.visibility_status == "hidden" and e.text_content
            ],
        }
        return result
