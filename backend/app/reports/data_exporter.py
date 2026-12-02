import html as html_lib
import json
import re
import zipfile
from pathlib import Path
from typing import List, Optional
import pandas as pd
from sqlalchemy.orm import Session
from app.reports.pdf_exporter import query_export_dataset, query_export_elements
from app.services.scan_manager import compute_scan_stats


def generate_json_export(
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
    sub_map = {s.id: s.hostname for s in subdomains}

    payload = {
        "scan": {
            "id": scan.id,
            "target_url": scan.target_url,
            "root_domain": scan.root_domain,
            "status": scan.status,
            "created_at": scan.created_at.isoformat() if scan.created_at else None,
            "started_at": scan.started_at.isoformat() if scan.started_at else None,
            "completed_at": scan.completed_at.isoformat() if scan.completed_at else None,
            "stats": stats.model_dump(),
        },
        "subdomains": [
            {
                "id": s.id,
                "hostname": s.hostname,
                "status": s.status,
                "discovery_sources": s.discovery_sources,
                "dns_resolved": s.dns_resolved,
                "ip_addresses": s.ip_addresses,
                "cname_records": s.cname_records,
                "http_available": s.http_available,
                "https_available": s.https_available,
                "http_status_code": s.http_status_code,
                "final_url": s.final_url,
                "redirect_chain": s.redirect_chain,
                "robots_txt_status": s.robots_txt_status,
                "sitemap_urls": s.sitemap_urls,
                "pages_discovered": s.pages_discovered,
                "pages_crawled": s.pages_crawled,
                "words_extracted": s.words_extracted,
                "chars_extracted": s.chars_extracted,
            }
            for s in subdomains
        ],
        "pages": [
            {
                "id": p.id,
                "subdomain_id": p.subdomain_id,
                "subdomain": sub_map.get(p.subdomain_id, ""),
                "url": p.url,
                "normalized_url": p.normalized_url,
                "canonical_url": p.canonical_url,
                "final_url": p.final_url,
                "http_status_code": p.http_status_code,
                "title": p.title,
                "meta_title": p.meta_title,
                "meta_description": p.meta_description,
                "meta_keywords": p.meta_keywords,
                "og_metadata": p.og_metadata,
                "structured_data_jsonld": p.structured_data_jsonld,
                "breadcrumbs": p.breadcrumbs,
                "structured_content": p.structured_content,
                "raw_text": p.raw_text,
                "raw_text_with_chrome": p.raw_text_with_chrome,
                "iframe_contents": p.iframe_contents or [],
                "internal_links": p.internal_links,
                "external_links": p.external_links,
                "image_urls": p.image_urls,
                "document_links": p.document_links,
                "word_count": p.word_count,
                "char_count": p.char_count,
                "html_elements_count": len(elements_by_page.get(p.id, [])),
                "hidden_elements_count": p.hidden_elements_count,
                "depth": p.depth,
                "render_method": p.render_method,
                "extracted_at": p.extracted_at.isoformat() if p.extracted_at else None,
                "elements": [
                    {
                        "element_id": el.id,
                        "tag": el.tag_name,
                        "text": el.text_content,
                        "raw_html": el.raw_html,
                        "attributes": el.attributes_json,
                        "html_id": el.html_id,
                        "css_classes": el.css_classes,
                        "parent_tag": el.parent_tag,
                        "parent_element_order": el.parent_element_order,
                        "parent_hierarchy": el.parent_hierarchy,
                        "children_info": el.children_info,
                        "xpath": el.xpath,
                        "dom_depth": el.dom_depth,
                        "element_order": el.element_order,
                        "visibility_status": el.visibility_status,
                        "page_url": p.url,
                        "subdomain": sub_map.get(p.subdomain_id, ""),
                    }
                    for el in elements_by_page.get(p.id, [])
                ],
            }
            for p in pages
        ],
    }

    output_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    return output_path


def generate_csv_export(
    db: Session,
    scan_id: str,
    output_path: Path,
    subdomain_ids: Optional[List[int]] = None,
    page_ids: Optional[List[int]] = None,
    tag_names: Optional[List[str]] = None,
) -> Path:
    """Export one HTML element per row (or page URL rows if no element rows exist)."""
    _, subdomains, pages = query_export_dataset(db, scan_id, subdomain_ids, page_ids)
    elements_by_page = query_export_elements(db, scan_id, pages, tag_names=tag_names)
    sub_map = {s.id: s.hostname for s in subdomains}

    rows = []
    for p in pages:
        sub_host = sub_map.get(p.subdomain_id, "")
        for el in elements_by_page.get(p.id, []):
            rows.append(
                {
                    "element_id": el.id,
                    "page_id": p.id,
                    "subdomain": sub_host,
                    "page_url": p.url,
                    "tag_name": el.tag_name,
                    "text_content": el.text_content,
                    "attributes_json": json.dumps(el.attributes_json or {}, ensure_ascii=False),
                    "html_id": el.html_id or "",
                    "css_classes": " ".join(el.css_classes or []),
                    "parent_tag": el.parent_tag or "",
                    "xpath": el.xpath,
                    "dom_depth": el.dom_depth,
                    "element_order": el.element_order,
                    "visibility_status": el.visibility_status,
                    "extracted_at": el.extracted_at.isoformat() if el.extracted_at else "",
                }
            )

    if not rows and not tag_names:
        # Fallback for pages crawled prior to element-level upgrade
        rows = [
            {
                "page_id": p.id,
                "subdomain": sub_map.get(p.subdomain_id, ""),
                "title": p.title or "",
                "url": p.url,
                "canonical_url": p.canonical_url or "",
                "final_url": p.final_url or "",
                "http_status_code": p.http_status_code,
                "status": p.status,
                "word_count": p.word_count,
                "char_count": p.char_count,
                "extracted_at": p.extracted_at.isoformat() if p.extracted_at else "",
            }
            for p in pages
        ]

    df = pd.DataFrame(rows)
    df.to_csv(output_path, index=False, encoding="utf-8-sig")
    return output_path


def generate_html_export(
    db: Session,
    scan_id: str,
    output_path: Path,
    subdomain_ids: Optional[List[int]] = None,
    page_ids: Optional[List[int]] = None,
) -> tuple[Path, str]:
    """Export original HTML snapshot(s). Returns (path, media_type)."""
    scan, subdomains, pages = query_export_dataset(db, scan_id, subdomain_ids, page_ids)
    sub_map = {s.id: s.hostname for s in subdomains}

    if len(pages) == 1:
        p = pages[0]
        snap = p.raw_html_snapshot or f"<!-- No raw HTML stored for {p.url} -->"
        output_path.write_text(snap, encoding="utf-8")
        return output_path, "text/html"

    # Package multiple page snapshots into a clean ZIP archive with an index manifest
    zip_path = output_path.with_suffix(".zip")
    index_links = []
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for idx, p in enumerate(pages, start=1):
            sub_host = re.sub(r"[^a-zA-Z0-9._-]", "_", sub_map.get(p.subdomain_id, "host"))
            slug = re.sub(r"[^a-zA-Z0-9_-]", "_", (p.title or f"page_{p.id}")[:40]).strip("_") or f"page_{p.id}"
            fname = f"pages/{idx:04d}_{sub_host}_{p.id}_{slug}.html"
            snap = p.raw_html_snapshot or f"<!-- No raw HTML stored for {p.url} -->"
            zf.writestr(fname, snap.encode("utf-8"))
            index_links.append(
                f"<li><a href='{html_lib.escape(fname)}'>{html_lib.escape(p.title or p.url)}</a> "
                f"<code>{html_lib.escape(p.url)}</code> ({p.html_elements_count} elements)</li>"
            )
        manifest = (
            "<!doctype html><html><head><meta charset='utf-8'>"
            f"<title>HTML Snapshots - {html_lib.escape(scan.root_domain)}</title></head><body>"
            f"<h1>Original Extracted HTML Snapshots ({len(pages)} pages)</h1>"
            f"<ol>{''.join(index_links)}</ol></body></html>"
        )
        zf.writestr("index.html", manifest.encode("utf-8"))
    return zip_path, "application/zip"
