import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional, Tuple
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)
from sqlalchemy.orm import Session

from app.models import HtmlElement, Page, Scan, Subdomain
from app.services.scan_manager import compute_scan_stats

XML_INVALID_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def _safe_xml(text: Optional[str]) -> str:
    if not text:
        return ""
    cleaned = XML_INVALID_RE.sub("", str(text))
    return escape(cleaned)


def _register_fonts() -> Tuple[str, str]:
    """Register Unicode TrueType fonts if present on host OS, else fallback to Helvetica."""
    candidates = [
        ("ArialUnicode", r"C:\Windows\Fonts\arial.ttf", r"C:\Windows\Fonts\arialbd.ttf"),
        ("DejaVuSans", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
    ]
    for family, reg_path, bold_path in candidates:
        if os.path.exists(reg_path):
            try:
                if family not in pdfmetrics.getRegisteredFontNames():
                    pdfmetrics.registerFont(TTFont(family, reg_path))
                bold_name = f"{family}-Bold"
                if os.path.exists(bold_path) and bold_name not in pdfmetrics.getRegisteredFontNames():
                    pdfmetrics.registerFont(TTFont(bold_name, bold_path))
                    return family, bold_name
                return family, family
            except Exception:
                pass
    return "Helvetica", "Helvetica-Bold"


def query_export_dataset(
    db: Session,
    scan_id: str,
    subdomain_ids: Optional[List[int]] = None,
    page_ids: Optional[List[int]] = None,
) -> Tuple[Scan, List[Subdomain], List[Page]]:
    scan = db.get(Scan, scan_id)
    if not scan:
        raise ValueError(f"Scan {scan_id} not found")

    sub_q = db.query(Subdomain).filter(Subdomain.scan_id == scan_id)
    page_q = db.query(Page).filter(Page.scan_id == scan_id, Page.status == "crawled")

    if page_ids:
        page_q = page_q.filter(Page.id.in_(page_ids))
        pages = page_q.order_by(Page.subdomain_id.asc(), Page.id.asc()).all()
        sub_id_set = sorted({p.subdomain_id for p in pages})
        subdomains = (
            sub_q.filter(Subdomain.id.in_(sub_id_set)).order_by(Subdomain.hostname.asc()).all()
            if sub_id_set
            else []
        )
        return scan, subdomains, pages

    if subdomain_ids:
        sub_q = sub_q.filter(Subdomain.id.in_(subdomain_ids))
        page_q = page_q.filter(Page.subdomain_id.in_(subdomain_ids))

    subdomains = sub_q.order_by(Subdomain.hostname.asc()).all()
    pages = page_q.order_by(Page.subdomain_id.asc(), Page.id.asc()).all()
    return scan, subdomains, pages


def query_export_elements(
    db: Session,
    scan_id: str,
    pages: List[Page],
    tag_names: Optional[List[str]] = None,
) -> dict[int, List[HtmlElement]]:
    if not pages:
        return {}
    page_ids = [p.id for p in pages]
    q = db.query(HtmlElement).filter(
        HtmlElement.scan_id == scan_id,
        HtmlElement.page_id.in_(page_ids),
    )
    if tag_names:
        norm_tags = [t.strip().lower() for t in tag_names if t.strip()]
        if norm_tags:
            q = q.filter(HtmlElement.tag_name.in_(norm_tags))
    rows = q.order_by(HtmlElement.page_id.asc(), HtmlElement.element_order.asc()).all()
    grouped: dict[int, List[HtmlElement]] = {}
    for el in rows:
        grouped.setdefault(el.page_id, []).append(el)
    return grouped


def generate_pdf_report(
    db: Session,
    scan_id: str,
    output_path: Path,
    subdomain_ids: Optional[List[int]] = None,
    page_ids: Optional[List[int]] = None,
    tag_names: Optional[List[str]] = None,
) -> Path:
    scan, subdomains, pages = query_export_dataset(db, scan_id, subdomain_ids, page_ids)
    stats = compute_scan_stats(db, scan_id)
    elements_by_page = query_export_elements(db, scan_id, pages, tag_names=tag_names)

    font_regular, font_bold = _register_fonts()
    styles = getSampleStyleSheet()

    style_cover_title = ParagraphStyle(
        "CoverTitle",
        parent=styles["Title"],
        fontName=font_bold,
        fontSize=24,
        leading=30,
        textColor=colors.HexColor("#0f172a"),
        spaceAfter=12,
    )
    style_cover_sub = ParagraphStyle(
        "CoverSub",
        parent=styles["Normal"],
        fontName=font_regular,
        fontSize=12,
        leading=17,
        textColor=colors.HexColor("#334155"),
        spaceAfter=8,
    )
    style_h1 = ParagraphStyle(
        "SectionH1",
        parent=styles["Heading1"],
        fontName=font_bold,
        fontSize=16,
        leading=21,
        textColor=colors.HexColor("#0f172a"),
        spaceBefore=12,
        spaceAfter=8,
    )
    style_h2 = ParagraphStyle(
        "SectionH2",
        parent=styles["Heading2"],
        fontName=font_bold,
        fontSize=13,
        leading=17,
        textColor=colors.HexColor("#1e3a8a"),
        spaceBefore=10,
        spaceAfter=6,
    )
    style_h3 = ParagraphStyle(
        "SectionH3",
        parent=styles["Heading3"],
        fontName=font_bold,
        fontSize=11,
        leading=15,
        textColor=colors.HexColor("#0f766e"),
        spaceBefore=8,
        spaceAfter=4,
    )
    style_body = ParagraphStyle(
        "BodyContent",
        parent=styles["Normal"],
        fontName=font_regular,
        fontSize=9.5,
        leading=13.5,
        textColor=colors.HexColor("#1e293b"),
        spaceAfter=5,
        wordWrap="CJK",
    )
    style_meta = ParagraphStyle(
        "MetaSmall",
        parent=styles["Normal"],
        fontName=font_regular,
        fontSize=8.5,
        leading=12,
        textColor=colors.HexColor("#475569"),
        spaceAfter=3,
        wordWrap="CJK",
    )
    style_tbl_cell = ParagraphStyle(
        "TblCell",
        parent=styles["Normal"],
        fontName=font_regular,
        fontSize=8,
        leading=10.5,
        textColor=colors.HexColor("#0f172a"),
        wordWrap="CJK",
    )
    style_tbl_hdr = ParagraphStyle(
        "TblHdr",
        parent=styles["Normal"],
        fontName=font_bold,
        fontSize=8.5,
        leading=11,
        textColor=colors.white,
        wordWrap="CJK",
    )

    doc = SimpleDocTemplate(
        str(output_path),
        pagesize=A4,
        leftMargin=16 * mm,
        rightMargin=16 * mm,
        topMargin=20 * mm,
        bottomMargin=18 * mm,
        title=f"Website Intelligence Report - {scan.root_domain}",
        author="WebIntel Extractor",
    )

    generated_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    root_domain_label = _safe_xml(scan.root_domain)

    def _draw_header_footer(canvas, doc_obj):
        canvas.saveState()
        page_num = canvas.getPageNumber()
        if page_num > 1:
            canvas.setFont(font_regular, 8)
            canvas.setFillColor(colors.HexColor("#64748b"))
            canvas.drawString(16 * mm, A4[1] - 12 * mm, f"Website & Subdomain Intelligence Report — {scan.root_domain}")
            canvas.drawRightString(A4[0] - 16 * mm, A4[1] - 12 * mm, f"Generated {generated_at}")
            canvas.setStrokeColor(colors.HexColor("#cbd5e1"))
            canvas.line(16 * mm, A4[1] - 14 * mm, A4[0] - 16 * mm, A4[1] - 14 * mm)

            canvas.line(16 * mm, 13 * mm, A4[0] - 16 * mm, 13 * mm)
            canvas.drawString(16 * mm, 8.5 * mm, "Confidential Website Intelligence Extraction")
            canvas.drawRightString(A4[0] - 16 * mm, 8.5 * mm, f"Page {page_num}")
        canvas.restoreState()

    story = []

    # 1. Cover Page
    story.append(Spacer(1, 28 * mm))
    story.append(Paragraph("WEBSITE &amp; SUBDOMAIN INTELLIGENCE REPORT", style_meta))
    story.append(Spacer(1, 4 * mm))
    story.append(Paragraph(f"Complete Content &amp; Infrastructure Extraction:<br/>{root_domain_label}", style_cover_title))
    story.append(Spacer(1, 6 * mm))
    story.append(Paragraph(f"<b>Target Entry URL:</b> {_safe_xml(scan.target_url)}", style_cover_sub))
    story.append(Paragraph(f"<b>Root Domain:</b> {root_domain_label}", style_cover_sub))
    story.append(Paragraph(f"<b>Scan ID:</b> {_safe_xml(scan.id)}", style_cover_sub))
    story.append(Paragraph(f"<b>Scan Status:</b> {_safe_xml(scan.status.upper())}", style_cover_sub))
    story.append(Paragraph(f"<b>Report Generated:</b> {_safe_xml(generated_at)}", style_cover_sub))
    story.append(Spacer(1, 10 * mm))

    total_export_words = sum(p.word_count for p in pages)
    total_export_chars = sum(p.char_count for p in pages)
    total_export_elements = sum(len(elements_by_page.get(p.id, [])) for p in pages)

    cover_summary = [
        [Paragraph("Metric", style_tbl_hdr), Paragraph("Value", style_tbl_hdr)],
        [Paragraph("Subdomains Included in Report", style_tbl_cell), Paragraph(str(len(subdomains)), style_tbl_cell)],
        [Paragraph("Accessible Subdomains", style_tbl_cell), Paragraph(str(sum(1 for s in subdomains if s.status == "accessible")), style_tbl_cell)],
        [Paragraph("Total Crawled Pages Included", style_tbl_cell), Paragraph(str(len(pages)), style_tbl_cell)],
        [Paragraph("HTML Elements Included", style_tbl_cell), Paragraph(f"{total_export_elements:,}", style_tbl_cell)],
        [Paragraph("Total Extracted Words (Included Pages)", style_tbl_cell), Paragraph(f"{total_export_words:,}", style_tbl_cell)],
        [Paragraph("Total Extracted Characters (Included Pages)", style_tbl_cell), Paragraph(f"{total_export_chars:,}", style_tbl_cell)],
        [Paragraph("Overall Scan Completion", style_tbl_cell), Paragraph(f"{stats.completion_percentage}%", style_tbl_cell)],
    ]
    tbl_cover = Table(cover_summary, colWidths=[95 * mm, 75 * mm])
    tbl_cover.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0f172a")),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f8fafc")]),
        ("PADDING", (0, 0), (-1, -1), 6),
    ]))
    story.append(tbl_cover)
    story.append(PageBreak())

    # 2. Website Information & Extraction Summary
    story.append(Paragraph("1. Website Information &amp; Extraction Summary", style_h1))
    info_rows = [
        [Paragraph("Property", style_tbl_hdr), Paragraph("Details", style_tbl_hdr)],
        [Paragraph("Target URL", style_tbl_cell), Paragraph(_safe_xml(scan.target_url), style_tbl_cell)],
        [Paragraph("Root Domain", style_tbl_cell), Paragraph(root_domain_label, style_tbl_cell)],
        [Paragraph("Started At", style_tbl_cell), Paragraph(_safe_xml(str(scan.started_at or scan.created_at)), style_tbl_cell)],
        [Paragraph("Completed At", style_tbl_cell), Paragraph(_safe_xml(str(scan.completed_at or "In Progress / Stopped")), style_tbl_cell)],
        [Paragraph("Discovered Subdomains (Scan Total)", style_tbl_cell), Paragraph(str(stats.total_subdomains), style_tbl_cell)],
        [Paragraph("Accessible / Inaccessible / Unresolved", style_tbl_cell), Paragraph(f"{stats.accessible_subdomains} / {stats.inaccessible_subdomains} / {stats.unresolved_subdomains}", style_tbl_cell)],
        [Paragraph("Pages Discovered / Crawled / Failed", style_tbl_cell), Paragraph(f"{stats.total_pages_discovered} / {stats.total_pages_crawled} / {stats.total_pages_failed}", style_tbl_cell)],
    ]
    tbl_info = Table(info_rows, colWidths=[65 * mm, 110 * mm])
    tbl_info.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1e3a8a")),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f8fafc")]),
        ("PADDING", (0, 0), (-1, -1), 5),
    ]))
    story.append(tbl_info)
    story.append(Spacer(1, 6 * mm))

    # 3. Subdomain Discovery & Accessibility Report
    story.append(Paragraph("2. Subdomain Discovery &amp; Accessibility Status", style_h1))
    sub_rows = [[
        Paragraph("Subdomain", style_tbl_hdr),
        Paragraph("Status", style_tbl_hdr),
        Paragraph("HTTP", style_tbl_hdr),
        Paragraph("HTTPS", style_tbl_hdr),
        Paragraph("IP Addresses", style_tbl_hdr),
        Paragraph("Pages", style_tbl_hdr),
        Paragraph("Words", style_tbl_hdr),
    ]]
    for s in subdomains:
        sub_rows.append([
            Paragraph(_safe_xml(s.hostname), style_tbl_cell),
            Paragraph(_safe_xml(s.status), style_tbl_cell),
            Paragraph(str(s.http_status_code or "-"), style_tbl_cell),
            Paragraph("Yes" if s.https_available else "No", style_tbl_cell),
            Paragraph(_safe_xml(", ".join(s.ip_addresses or []) or "-"), style_tbl_cell),
            Paragraph(f"{s.pages_crawled}/{s.pages_discovered}", style_tbl_cell),
            Paragraph(f"{s.words_extracted:,}", style_tbl_cell),
        ])
    tbl_subs = Table(sub_rows, colWidths=[48 * mm, 22 * mm, 14 * mm, 14 * mm, 38 * mm, 19 * mm, 20 * mm], repeatRows=1)
    tbl_subs.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0f172a")),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#cbd5e1")),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f8fafc")]),
        ("PADDING", (0, 0), (-1, -1), 4),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
    ]))
    story.append(tbl_subs)
    story.append(PageBreak())

    # 4. Complete Page URL Inventory
    story.append(Paragraph(f"3. Complete Page URL Inventory ({len(pages)} Pages)", style_h1))
    inv_rows = [[
        Paragraph("#", style_tbl_hdr),
        Paragraph("Page Title", style_tbl_hdr),
        Paragraph("Page URL", style_tbl_hdr),
        Paragraph("HTTP", style_tbl_hdr),
        Paragraph("Words", style_tbl_hdr),
        Paragraph("Chars", style_tbl_hdr),
    ]]
    for idx, p in enumerate(pages, start=1):
        inv_rows.append([
            Paragraph(str(idx), style_tbl_cell),
            Paragraph(_safe_xml(p.title or "Untitled"), style_tbl_cell),
            Paragraph(_safe_xml(p.url), style_tbl_cell),
            Paragraph(str(p.http_status_code or "-"), style_tbl_cell),
            Paragraph(f"{p.word_count:,}", style_tbl_cell),
            Paragraph(f"{p.char_count:,}", style_tbl_cell),
        ])
    tbl_inv = Table(inv_rows, colWidths=[10 * mm, 48 * mm, 73 * mm, 14 * mm, 15 * mm, 15 * mm], repeatRows=1)
    tbl_inv.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1e3a8a")),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#cbd5e1")),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f8fafc")]),
        ("PADDING", (0, 0), (-1, -1), 4),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
    ]))
    story.append(tbl_inv)
    story.append(PageBreak())

    # 5. Domain-wise & Page-wise Complete Extracted Content (NO TRUNCATION)
    story.append(Paragraph("4. Domain-Wise &amp; Page-Wise Complete Extracted Content", style_h1))
    sub_map = {s.id: s for s in subdomains}
    pages_by_sub: dict[int, List[Page]] = {}
    for p in pages:
        pages_by_sub.setdefault(p.subdomain_id, []).append(p)

    global_page_counter = 0
    for sub in subdomains:
        sub_pages = pages_by_sub.get(sub.id, [])
        if not sub_pages:
            continue
        story.append(Paragraph(f"Subdomain: {_safe_xml(sub.hostname)} ({len(sub_pages)} pages)", style_h2))
        story.append(
            Paragraph(
                f"Status: {_safe_xml(sub.status)} | Final URL: {_safe_xml(sub.final_url or '-')} | IPs: {_safe_xml(', '.join(sub.ip_addresses or []) or '-')}",
                style_meta,
            )
        )

        for p in sub_pages:
            global_page_counter += 1
            story.append(
                Paragraph(
                    f"Page {global_page_counter}: {_safe_xml(p.title or 'Untitled Page')}",
                    style_h3,
                )
            )
            meta_lines = [
                f"<b>URL:</b> {_safe_xml(p.url)}",
                f"<b>Canonical URL:</b> {_safe_xml(p.canonical_url or '-')} | <b>HTTP Status:</b> {p.http_status_code or '-'} | <b>Render:</b> {_safe_xml(p.render_method)}",
                f"<b>Words:</b> {p.word_count:,} | <b>Characters:</b> {p.char_count:,} | <b>Extracted:</b> {_safe_xml(str(p.extracted_at or '-'))}",
            ]
            if p.meta_description:
                meta_lines.append(f"<b>Meta Description:</b> {_safe_xml(p.meta_description)}")
            if p.meta_keywords:
                meta_lines.append(f"<b>Meta Keywords:</b> {_safe_xml(p.meta_keywords)}")
            for ml in meta_lines:
                story.append(Paragraph(ml, style_meta))

            story.append(Spacer(1, 2 * mm))
            sc = p.structured_content or {}
            page_elements = elements_by_page.get(p.id, [])
            if tag_names and page_elements:
                for el in page_elements:
                    if not (el.text_content or "").strip():
                        continue
                    story.append(
                        Paragraph(
                            f"<b>[{_safe_xml(el.tag_name.upper())}]</b> ({_safe_xml(el.visibility_status)}) {_safe_xml(el.text_content)}",
                            style_body,
                        )
                    )
            else:
                ordered_blocks = sc.get("ordered_blocks") or []

                if ordered_blocks:
                    for block in ordered_blocks:
                        b_type = str(block.get("type", "p")).lower()
                        b_text = block.get("text") or ""
                        if not b_text.strip():
                            continue
                        prefix = f"[{b_type.upper()}] "
                        for line in b_text.splitlines():
                            if line.strip():
                                story.append(Paragraph(f"{_safe_xml(prefix)}{_safe_xml(line)}", style_body))
                                prefix = ""
                elif p.raw_text:
                    for para in p.raw_text.splitlines():
                        if para.strip():
                            story.append(Paragraph(_safe_xml(para), style_body))

                # Include tag-level summary counts for this page
                if page_elements:
                    tag_tally: dict[str, int] = {}
                    for el in page_elements:
                        tag_tally[el.tag_name] = tag_tally.get(el.tag_name, 0) + 1
                    top_tags_str = ", ".join(
                        f"<{k}>: {v}" for k, v in sorted(tag_tally.items(), key=lambda x: -x[1])[:12]
                    )
                    story.append(
                        Paragraph(
                            f"<b>HTML Tag Distribution ({len(page_elements)} elements):</b> {_safe_xml(top_tags_str)}",
                            style_meta,
                        )
                    )

            # Navigation & Footer extras if present
            nav_items = sc.get("nav_items") or []
            footer_items = sc.get("footer_items") or []
            form_fields = sc.get("form_fields") or []
            if nav_items:
                story.append(Paragraph(f"<b>Navigation Menu Text:</b> {_safe_xml(' | '.join(nav_items))}", style_meta))
            if footer_items:
                story.append(Paragraph(f"<b>Footer Text:</b> {_safe_xml(' | '.join(footer_items))}", style_meta))
            if form_fields:
                ff_str = ", ".join(f"{f.get('kind')}: {f.get('text')}" for f in form_fields)
                story.append(Paragraph(f"<b>Form Labels/Placeholders:</b> {_safe_xml(ff_str)}", style_meta))

            # Extracted links (complete lists)
            if p.internal_links:
                story.append(Paragraph(f"<b>Internal Links ({len(p.internal_links)}):</b>", style_meta))
                for link in p.internal_links:
                    story.append(Paragraph(f"&bull; {_safe_xml(link)}", style_meta))
            if p.external_links:
                story.append(Paragraph(f"<b>External Links ({len(p.external_links)}):</b>", style_meta))
                for link in p.external_links:
                    story.append(Paragraph(f"&bull; {_safe_xml(link)}", style_meta))
            if p.document_links:
                story.append(Paragraph(f"<b>Document Links ({len(p.document_links)}):</b>", style_meta))
                for link in p.document_links:
                    story.append(Paragraph(f"&bull; {_safe_xml(link)}", style_meta))

            story.append(Spacer(1, 4 * mm))

    # 6. Scan Completion Summary
    story.append(PageBreak())
    story.append(Paragraph("5. Scan Completion Summary", style_h1))
    story.append(
        Paragraph(
            f"Report export completed for <b>{root_domain_label}</b>. "
            f"Total subdomains included: <b>{len(subdomains)}</b>. "
            f"Total crawled pages included with complete un-truncated text: <b>{len(pages)}</b>. "
            f"Total extracted words across included pages: <b>{total_export_words:,}</b> ({total_export_chars:,} characters).",
            style_body,
        )
    )

    doc.build(story, onFirstPage=_draw_header_footer, onLaterPages=_draw_header_footer)
    return output_path
