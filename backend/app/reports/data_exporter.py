import json
from pathlib import Path
from typing import List, Optional
import pandas as pd
from sqlalchemy.orm import Session
from app.reports.pdf_exporter import query_export_dataset
from app.services.scan_manager import compute_scan_stats


def generate_json_export(
    db: Session,
    scan_id: str,
    output_path: Path,
    subdomain_ids: Optional[List[int]] = None,
    page_ids: Optional[List[int]] = None,
) -> Path:
    scan, subdomains, pages = query_export_dataset(db, scan_id, subdomain_ids, page_ids)
    stats = compute_scan_stats(db, scan_id)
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
                "internal_links": p.internal_links,
                "external_links": p.external_links,
                "image_urls": p.image_urls,
                "document_links": p.document_links,
                "word_count": p.word_count,
                "char_count": p.char_count,
                "depth": p.depth,
                "render_method": p.render_method,
                "extracted_at": p.extracted_at.isoformat() if p.extracted_at else None,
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
) -> Path:
    _, subdomains, pages = query_export_dataset(db, scan_id, subdomain_ids, page_ids)
    sub_map = {s.id: s.hostname for s in subdomains}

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
            "internal_links_count": p.internal_links_count,
            "external_links_count": p.external_links_count,
            "document_links_count": len(p.document_links or []),
            "depth": p.depth,
            "discovery_source": p.discovery_source,
            "render_method": p.render_method,
            "extracted_at": p.extracted_at.isoformat() if p.extracted_at else "",
        }
        for p in pages
    ]

    df = pd.DataFrame(rows)
    df.to_csv(output_path, index=False, encoding="utf-8-sig")
    return output_path
