import re
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsdecls, qn
from docx.shared import Inches, Pt, RGBColor
from sqlalchemy.orm import Session

from app.models import Page
from app.reports.pdf_exporter import query_export_dataset, query_export_elements
from app.services.scan_manager import compute_scan_stats

XML_INVALID_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def _clean_doc_text(text: Optional[str]) -> str:
    if not text:
        return ""
    return XML_INVALID_RE.sub("", str(text))


def _add_page_number_field(run) -> None:
    fld_begin = parse_xml(r'<w:fldChar %s w:fldCharType="begin"/>' % nsdecls("w"))
    instr = parse_xml(r'<w:instrText %s xml:space="preserve"> PAGE </w:instrText>' % nsdecls("w"))
    fld_sep = parse_xml(r'<w:fldChar %s w:fldCharType="separate"/>' % nsdecls("w"))
    fld_end = parse_xml(r'<w:fldChar %s w:fldCharType="end"/>' % nsdecls("w"))
    run._r.append(fld_begin)
    run._r.append(instr)
    run._r.append(fld_sep)
    run._r.append(fld_end)


def _add_numpages_field(run) -> None:
    fld_begin = parse_xml(r'<w:fldChar %s w:fldCharType="begin"/>' % nsdecls("w"))
    instr = parse_xml(r'<w:instrText %s xml:space="preserve"> NUMPAGES </w:instrText>' % nsdecls("w"))
    fld_sep = parse_xml(r'<w:fldChar %s w:fldCharType="separate"/>' % nsdecls("w"))
    fld_end = parse_xml(r'<w:fldChar %s w:fldCharType="end"/>' % nsdecls("w"))
    run._r.append(fld_begin)
    run._r.append(instr)
    run._r.append(fld_sep)
    run._r.append(fld_end)


def _style_table_header(row, bg_hex: str = "0F172A") -> None:
    for cell in row.cells:
        shading = parse_xml(f'<w:shd {nsdecls("w")} w:fill="{bg_hex}"/>')
        cell._tc.get_or_add_tcPr().append(shading)
        for p in cell.paragraphs:
            for r in p.runs:
                r.bold = True
                r.font.color.rgb = RGBColor(255, 255, 255)
                r.font.size = Pt(9)


def generate_docx_report(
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

    doc = Document()
    normal_style = doc.styles["Normal"]
    normal_style.font.name = "Calibri"
    normal_style.font.size = Pt(10.5)

    for sec in doc.sections:
        sec.top_margin = Inches(0.8)
        sec.bottom_margin = Inches(0.8)
        sec.left_margin = Inches(0.75)
        sec.right_margin = Inches(0.75)
        sec.different_first_page_header_footer = True

        hdr = sec.header.paragraphs[0]
        hdr.text = f"Website & Subdomain Intelligence Report — {_clean_doc_text(scan.root_domain)}"
        hdr.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        for r in hdr.runs:
            r.font.size = Pt(8.5)
            r.font.color.rgb = RGBColor(100, 116, 139)

        ftr = sec.footer.paragraphs[0]
        ftr.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        r1 = ftr.add_run("WebIntel Extractor  |  Page ")
        r1.font.size = Pt(8.5)
        r1.font.color.rgb = RGBColor(100, 116, 139)
        r_pg = ftr.add_run()
        r_pg.font.size = Pt(8.5)
        _add_page_number_field(r_pg)
        r2 = ftr.add_run(" of ")
        r2.font.size = Pt(8.5)
        r_np = ftr.add_run()
        r_np.font.size = Pt(8.5)
        _add_numpages_field(r_np)

    generated_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    total_export_words = sum(p.word_count for p in pages)
    total_export_chars = sum(p.char_count for p in pages)

    # 1. Cover Page
    p_kicker = doc.add_paragraph("WEBSITE & SUBDOMAIN INTELLIGENCE REPORT")
    p_kicker.runs[0].bold = True
    p_kicker.runs[0].font.color.rgb = RGBColor(30, 58, 138)

    p_title = doc.add_heading(f"Intelligence & Content Report: {_clean_doc_text(scan.root_domain)}", level=0)
    p_title.paragraph_format.space_after = Pt(12)

    cover_details = [
        ("Target Entry URL", _clean_doc_text(scan.target_url)),
        ("Root Domain", _clean_doc_text(scan.root_domain)),
        ("Scan ID", _clean_doc_text(scan.id)),
        ("Scan Status", _clean_doc_text(scan.status.upper())),
        ("Report Generated", generated_at),
        ("Subdomains Included", str(len(subdomains))),
        ("Accessible Subdomains Included", str(sum(1 for s in subdomains if s.status == "accessible"))),
        ("Crawled Pages Included", str(len(pages))),
        ("Total Extracted Words", f"{total_export_words:,}"),
        ("Total Extracted Characters", f"{total_export_chars:,}"),
    ]
    tbl_cov = doc.add_table(rows=1, cols=2)
    tbl_cov.style = "Table Grid"
    tbl_cov.rows[0].cells[0].text = "Attribute"
    tbl_cov.rows[0].cells[1].text = "Value"
    _style_table_header(tbl_cov.rows[0])
    for k, v in cover_details:
        row = tbl_cov.add_row()
        row.cells[0].text = k
        row.cells[1].text = v

    doc.add_page_break()

    # 2. Website Information & Extraction Summary
    doc.add_heading("1. Website Information & Extraction Summary", level=1)
    summary_p = doc.add_paragraph(
        f"This report contains the complete subdomain discovery results, accessibility validation, "
        f"page inventory, metadata, links, and full un-truncated textual content extracted from "
        f"{_clean_doc_text(scan.root_domain)}. Overall scan completion: {stats.completion_percentage}% "
        f"({stats.total_pages_crawled} crawled / {stats.total_pages_discovered} discovered)."
    )
    summary_p.paragraph_format.space_after = Pt(8)

    # 3. Subdomain Discovery Report
    doc.add_heading("2. Subdomain Discovery & Accessibility Status", level=1)
    tbl_sub = doc.add_table(rows=1, cols=7)
    tbl_sub.style = "Table Grid"
    headers = ["Subdomain", "Status", "HTTP Code", "HTTPS", "IP Addresses", "Pages", "Words"]
    for idx, h in enumerate(headers):
        tbl_sub.rows[0].cells[idx].text = h
    _style_table_header(tbl_sub.rows[0], "1E3A8A")

    for s in subdomains:
        r = tbl_sub.add_row()
        r.cells[0].text = _clean_doc_text(s.hostname)
        r.cells[1].text = _clean_doc_text(s.status)
        r.cells[2].text = str(s.http_status_code or "-")
        r.cells[3].text = "Yes" if s.https_available else "No"
        r.cells[4].text = _clean_doc_text(", ".join(s.ip_addresses or []) or "-")
        r.cells[5].text = f"{s.pages_crawled}/{s.pages_discovered}"
        r.cells[6].text = f"{s.words_extracted:,}"

    doc.add_page_break()

    # 4. Complete Page URL Inventory
    doc.add_heading(f"3. Complete Page URL Inventory ({len(pages)} Pages)", level=1)
    tbl_inv = doc.add_table(rows=1, cols=6)
    tbl_inv.style = "Table Grid"
    inv_headers = ["#", "Page Title", "Page URL", "HTTP", "Words", "Chars"]
    for idx, h in enumerate(inv_headers):
        tbl_inv.rows[0].cells[idx].text = h
    _style_table_header(tbl_inv.rows[0], "0F172A")

    for idx, p in enumerate(pages, start=1):
        r = tbl_inv.add_row()
        r.cells[0].text = str(idx)
        r.cells[1].text = _clean_doc_text(p.title or "Untitled")
        r.cells[2].text = _clean_doc_text(p.url)
        r.cells[3].text = str(p.http_status_code or "-")
        r.cells[4].text = f"{p.word_count:,}"
        r.cells[5].text = f"{p.char_count:,}"

    doc.add_page_break()

    # 5. Domain-wise & Page-wise Complete Extracted Content (NO TRUNCATION)
    doc.add_heading("4. Domain-Wise & Page-Wise Complete Extracted Content", level=1)
    pages_by_sub: dict[int, List[Page]] = {}
    for p in pages:
        pages_by_sub.setdefault(p.subdomain_id, []).append(p)

    global_idx = 0
    for sub in subdomains:
        sub_pages = pages_by_sub.get(sub.id, [])
        if not sub_pages:
            continue
        doc.add_heading(f"Subdomain: {_clean_doc_text(sub.hostname)} ({len(sub_pages)} pages)", level=2)
        p_sub_meta = doc.add_paragraph(
            f"Status: {_clean_doc_text(sub.status)} | Final URL: {_clean_doc_text(sub.final_url or '-')} | "
            f"IPs: {_clean_doc_text(', '.join(sub.ip_addresses or []) or '-')}"
        )
        for run in p_sub_meta.runs:
            run.font.size = Pt(9)
            run.font.color.rgb = RGBColor(71, 85, 105)

        for page in sub_pages:
            global_idx += 1
            doc.add_heading(f"Page {global_idx}: {_clean_doc_text(page.title or 'Untitled Page')}", level=3)

            tbl_pm = doc.add_table(rows=5, cols=2)
            tbl_pm.style = "Table Grid"
            meta_rows = [
                ("Page URL", _clean_doc_text(page.url)),
                ("Canonical URL", _clean_doc_text(page.canonical_url or "-")),
                ("HTTP Status / Render", f"{page.http_status_code or '-'} ({_clean_doc_text(page.render_method)})"),
                ("Word / Character Count", f"{page.word_count:,} words / {page.char_count:,} characters"),
                ("Extraction Timestamp", _clean_doc_text(str(page.extracted_at or "-"))),
            ]
            for r_i, (mk, mv) in enumerate(meta_rows):
                tbl_pm.rows[r_i].cells[0].text = mk
                tbl_pm.rows[r_i].cells[1].text = mv

            if page.meta_description:
                mp = doc.add_paragraph(f"Meta Description: {_clean_doc_text(page.meta_description)}")
                mp.runs[0].italic = True
            if page.meta_keywords:
                mk_p = doc.add_paragraph(f"Meta Keywords: {_clean_doc_text(page.meta_keywords)}")
                mk_p.runs[0].italic = True

            doc.add_paragraph("Extracted Content (with HTML Tag Labels):").runs[0].bold = True
            sc = page.structured_content or {}
            page_elements = elements_by_page.get(page.id, [])
            if tag_names and page_elements:
                for el in page_elements:
                    el_txt = _clean_doc_text(el.text_content or "")
                    if not el_txt.strip():
                        continue
                    ep = doc.add_paragraph()
                    er = ep.add_run(f"[{el.tag_name.upper()}] ")
                    er.bold = True
                    er.font.color.rgb = RGBColor(30, 58, 138)
                    ep.add_run(el_txt)
            else:
                ordered_blocks = sc.get("ordered_blocks") or []

                if ordered_blocks:
                    for block in ordered_blocks:
                        b_type = str(block.get("type", "p")).lower()
                        b_text = _clean_doc_text(block.get("text") or "")
                        if not b_text.strip():
                            continue
                        if b_type in ("h1", "h2", "h3", "h4", "h5", "h6"):
                            hp = doc.add_paragraph()
                            hr = hp.add_run(f"[{b_type.upper()}] {b_text}")
                            hr.bold = True
                            hr.font.color.rgb = RGBColor(15, 23, 42)
                        elif b_type == "li":
                            lp = doc.add_paragraph(style="List Bullet")
                            lr_tag = lp.add_run("[LI] ")
                            lr_tag.bold = True
                            lp.add_run(b_text)
                        else:
                            bp = doc.add_paragraph()
                            br_tag = bp.add_run(f"[{b_type.upper()}] ")
                            br_tag.bold = True
                            br_tag.font.color.rgb = RGBColor(71, 85, 105)
                            bp.add_run(b_text)
                elif page.raw_text:
                    for para in _clean_doc_text(page.raw_text).splitlines():
                        if para.strip():
                            doc.add_paragraph(para)

            nav_items = sc.get("nav_items") or []
            footer_items = sc.get("footer_items") or []
            form_fields = sc.get("form_fields") or []
            if nav_items:
                p_nav = doc.add_paragraph(f"Navigation Menu Text: {_clean_doc_text(' | '.join(nav_items))}")
                p_nav.runs[0].font.size = Pt(9)
            if footer_items:
                p_ft = doc.add_paragraph(f"Footer Text: {_clean_doc_text(' | '.join(footer_items))}")
                p_ft.runs[0].font.size = Pt(9)
            if form_fields:
                ff_str = ", ".join(f"{f.get('kind')}: {f.get('text')}" for f in form_fields)
                p_ff = doc.add_paragraph(f"Form Labels / Placeholders: {_clean_doc_text(ff_str)}")
                p_ff.runs[0].font.size = Pt(9)

            if page.internal_links:
                doc.add_paragraph(f"Internal Links ({len(page.internal_links)}):").runs[0].bold = True
                for lnk in page.internal_links:
                    p_l = doc.add_paragraph(_clean_doc_text(lnk), style="List Bullet")
                    for r in p_l.runs:
                        r.font.size = Pt(8.5)
            if page.external_links:
                doc.add_paragraph(f"External Links ({len(page.external_links)}):").runs[0].bold = True
                for lnk in page.external_links:
                    p_l = doc.add_paragraph(_clean_doc_text(lnk), style="List Bullet")
                    for r in p_l.runs:
                        r.font.size = Pt(8.5)
            if page.document_links:
                doc.add_paragraph(f"Document Links ({len(page.document_links)}):").runs[0].bold = True
                for lnk in page.document_links:
                    p_l = doc.add_paragraph(_clean_doc_text(lnk), style="List Bullet")
                    for r in p_l.runs:
                        r.font.size = Pt(8.5)

    # 6. Scan Completion Summary
    doc.add_page_break()
    doc.add_heading("5. Scan Completion Summary", level=1)
    doc.add_paragraph(
        f"Export completed for {_clean_doc_text(scan.root_domain)}. "
        f"Subdomains included: {len(subdomains)}. "
        f"Pages included (with complete extracted text): {len(pages)}. "
        f"Total words: {total_export_words:,}. Total characters: {total_export_chars:,}."
    )

    doc.save(str(output_path))
    return output_path
