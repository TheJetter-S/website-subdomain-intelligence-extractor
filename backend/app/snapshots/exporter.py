import json
import zipfile
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from PIL import Image
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (
    Image as RLImage,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)
from sqlalchemy.orm import Session

from app.models import Page, PageSnapshot, Scan, Subdomain
from app.reports.pdf_exporter import _register_fonts, _safe_xml
from app.snapshots.storage import SnapshotStorage, sanitize_segment


def _query_snapshots(
    db: Session,
    scan_id: str,
    subdomain_id: Optional[int] = None,
    page_id: Optional[int] = None,
    viewport_name: Optional[str] = None,
    only_captured: bool = True,
) -> Tuple[Scan, List[Tuple[PageSnapshot, Page, Subdomain]]]:
    scan = db.get(Scan, scan_id)
    if not scan:
        raise ValueError(f"Scan {scan_id} not found")

    q = (
        db.query(PageSnapshot, Page, Subdomain)
        .join(Page, PageSnapshot.page_id == Page.id)
        .join(Subdomain, PageSnapshot.subdomain_id == Subdomain.id)
        .filter(PageSnapshot.scan_id == scan_id)
    )
    if only_captured:
        q = q.filter(PageSnapshot.status == "captured")
    if subdomain_id is not None:
        q = q.filter(PageSnapshot.subdomain_id == subdomain_id)
    if page_id is not None:
        q = q.filter(PageSnapshot.page_id == page_id)
    if viewport_name and viewport_name != "all":
        q = q.filter(PageSnapshot.viewport_name == viewport_name)

    rows = q.order_by(Subdomain.hostname.asc(), Page.id.asc(), PageSnapshot.viewport_name.asc()).all()
    return scan, rows


def generate_snapshots_zip(
    db: Session,
    scan_id: str,
    output_path: Path,
    subdomain_id: Optional[int] = None,
    page_id: Optional[int] = None,
    viewport_name: Optional[str] = None,
) -> Path:
    scan, rows = _query_snapshots(db, scan_id, subdomain_id, page_id, viewport_name, only_captured=True)
    storage = SnapshotStorage()

    meta_by_sub: Dict[str, List[dict]] = {}
    with zipfile.ZipFile(output_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for snap, page, sub in rows:
            img_bytes = storage.read_bytes(snap.storage_key, snap.remote_url)
            if not img_bytes:
                continue
            sub_seg = sanitize_segment(sub.hostname, "host")
            vp_seg = sanitize_segment(snap.viewport_name, "desktop")
            fname = Path(snap.storage_key).name if snap.storage_key else f"page_{page.id}.{snap.image_format}"
            arc_path = f"WebIntel_Snapshots/{sub_seg}/{vp_seg}/{fname}"
            zf.writestr(arc_path, img_bytes)

            meta_by_sub.setdefault(sub.hostname, []).append(
                {
                    "snapshot_id": snap.id,
                    "page_id": page.id,
                    "page_title": page.title,
                    "page_url": snap.page_url,
                    "http_status_code": snap.http_status_code,
                    "viewport": snap.viewport_name,
                    "viewport_dimensions": f"{snap.viewport_width}x{snap.viewport_height}",
                    "full_page_dimensions": f"{snap.full_page_width or snap.viewport_width}x{snap.full_page_height or snap.viewport_height}",
                    "format": snap.image_format,
                    "file_size_bytes": snap.file_size_bytes,
                    "file_path": f"{vp_seg}/{fname}",
                    "captured_at": snap.captured_at.isoformat() if snap.captured_at else None,
                }
            )

        for hostname, records in meta_by_sub.items():
            sub_seg = sanitize_segment(hostname, "host")
            zf.writestr(
                f"WebIntel_Snapshots/{sub_seg}/snapshot_metadata.json",
                json.dumps(records, indent=2, ensure_ascii=False).encode("utf-8"),
            )

        summary = {
            "scan_id": scan.id,
            "root_domain": scan.root_domain,
            "target_url": scan.target_url,
            "total_screenshots": sum(len(v) for v in meta_by_sub.values()),
            "subdomains": sorted(meta_by_sub.keys()),
            "exported_at": datetime.now(timezone.utc).isoformat(),
        }
        zf.writestr(
            "WebIntel_Snapshots/summary.json",
            json.dumps(summary, indent=2, ensure_ascii=False).encode("utf-8"),
        )

    return output_path


def _slice_image_for_pdf(
    img_bytes: bytes,
    target_width_pt: float,
    max_slice_height_pt: float,
    viewport_w: int = 1920,
    viewport_h: int = 1080,
) -> List[Tuple[BytesIO, float, float]]:
    """Slice full-page screenshots into clean browser-screen viewports with crisp 4:4:4 JPEG encoding."""
    img = Image.open(BytesIO(img_bytes))
    if img.mode == "RGBA":
        bg = Image.new("RGB", img.size, (255, 255, 255))
        bg.paste(img, mask=img.split()[3])
        img = bg
    elif img.mode != "RGB":
        img = img.convert("RGB")

    px_w, px_h = img.size
    if px_w <= 0 or px_h <= 0:
        return []

    # Avoid blowing up tiny/narrow images beyond frame height or ugly extreme upscaling
    effective_target_w = target_width_pt
    if px_w < 600:
        effective_target_w = min(target_width_pt, max(120.0, float(px_w) * 2.0))
    elif viewport_w < 900 and px_w < 1200:
        effective_target_w = min(target_width_pt, max(target_width_pt * 0.42, float(px_w) * 0.45))

    scale = effective_target_w / float(px_w)

    # Align slice height cleanly to natural 1920x1080 screen height when it fits inside page budget
    dpr = max(1.0, float(px_w) / float(max(1, viewport_w)))
    natural_screen_px_h = int(round(viewport_h * dpr))
    natural_screen_pt_h = natural_screen_px_h * scale
    if natural_screen_pt_h <= max_slice_height_pt and natural_screen_px_h > 0:
        slice_px_h = natural_screen_px_h
    else:
        slice_px_h = max(1, int(max_slice_height_pt / scale))

    # If a tiny single-slice image is still taller than max_slice_height_pt, shrink proportionally to fit
    if px_h <= slice_px_h and (px_h * scale) > max_slice_height_pt:
        scale = max_slice_height_pt / float(px_h)
        effective_target_w = float(px_w) * scale

    slices: List[Tuple[BytesIO, float, float]] = []
    y = 0
    while y < px_h:
        bottom = min(px_h, y + slice_px_h)
        crop = img.crop((0, y, px_w, bottom))
        buf = BytesIO()
        crop.save(buf, format="JPEG", quality=95, subsampling=0, optimize=True)
        buf.seek(0)
        draw_h = min(max_slice_height_pt, (bottom - y) * scale)
        slices.append((buf, effective_target_w, draw_h))
        y = bottom
    return slices


def generate_snapshots_pdf(
    db: Session,
    scan_id: str,
    output_path: Path,
    subdomain_id: Optional[int] = None,
    page_id: Optional[int] = None,
    viewport_name: Optional[str] = None,
) -> Path:
    scan, rows = _query_snapshots(db, scan_id, subdomain_id, page_id, viewport_name, only_captured=True)
    storage = SnapshotStorage()
    font_regular, font_bold = _register_fonts()
    styles = getSampleStyleSheet()

    style_title = ParagraphStyle(
        "SnapTitle", parent=styles["Title"], fontName=font_bold, fontSize=22, leading=28,
        textColor=colors.HexColor("#0f172a"), spaceAfter=10,
    )
    style_h1 = ParagraphStyle(
        "SnapH1", parent=styles["Heading1"], fontName=font_bold, fontSize=15, leading=20,
        textColor=colors.HexColor("#0f172a"), spaceBefore=10, spaceAfter=6,
    )
    style_h2 = ParagraphStyle(
        "SnapH2", parent=styles["Heading2"], fontName=font_bold, fontSize=12, leading=16,
        textColor=colors.HexColor("#1e3a8a"), spaceBefore=8, spaceAfter=4,
    )
    style_meta = ParagraphStyle(
        "SnapMeta", parent=styles["Normal"], fontName=font_regular, fontSize=8.5, leading=12,
        textColor=colors.HexColor("#475569"), spaceAfter=3, wordWrap="CJK",
    )
    style_cell = ParagraphStyle(
        "SnapCell", parent=styles["Normal"], fontName=font_regular, fontSize=8, leading=10.5,
        textColor=colors.HexColor("#0f172a"), wordWrap="CJK",
    )
    style_hdr = ParagraphStyle(
        "SnapHdr", parent=styles["Normal"], fontName=font_bold, fontSize=8.5, leading=11,
        textColor=colors.white, wordWrap="CJK",
    )

    page_size = landscape(A4)
    doc = SimpleDocTemplate(
        str(output_path),
        pagesize=page_size,
        leftMargin=10 * mm,
        rightMargin=10 * mm,
        topMargin=14 * mm,
        bottomMargin=12 * mm,
        title=f"Website Visual Snapshot Report - {scan.root_domain}",
        author="WebIntel Visual Snapshot Engine",
    )

    generated_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    def _draw_chrome(canvas, _doc):
        canvas.saveState()
        pg = canvas.getPageNumber()
        if pg > 1:
            canvas.setFont(font_regular, 8)
            canvas.setFillColor(colors.HexColor("#64748b"))
            canvas.drawString(10 * mm, page_size[1] - 9 * mm, f"WebIntel Visual Snapshot Report — {scan.root_domain}")
            canvas.drawRightString(page_size[0] - 10 * mm, page_size[1] - 9 * mm, generated_at)
            canvas.drawString(10 * mm, 6 * mm, "Website & Subdomain Visual Intelligence (Desktop 1920×1080 View)")
            canvas.drawRightString(page_size[0] - 10 * mm, 6 * mm, f"Page {pg}")
        canvas.restoreState()

    story = []
    total_bytes = sum(s.file_size_bytes for s, _, _ in rows)
    unique_subs = sorted({sub.hostname for _, _, sub in rows})
    unique_pages = len({p.id for _, p, _ in rows})

    # Cover Page
    story.append(Spacer(1, 14 * mm))
    story.append(Paragraph("WEBSITE &amp; SUBDOMAIN VISUAL SNAPSHOT REPORT", style_meta))
    story.append(Spacer(1, 3 * mm))
    story.append(Paragraph(f"Visual Archive: {_safe_xml(scan.root_domain)}", style_title))
    story.append(Spacer(1, 4 * mm))
    story.append(Paragraph(f"<b>Target Entry URL:</b> {_safe_xml(scan.target_url)}", style_meta))
    story.append(Paragraph(f"<b>Scan ID:</b> {_safe_xml(scan.id)}", style_meta))
    story.append(Paragraph(f"<b>Generated:</b> {_safe_xml(generated_at)}", style_meta))
    story.append(Spacer(1, 6 * mm))

    cov_tbl = Table(
        [
            [Paragraph("Snapshot Metric", style_hdr), Paragraph("Value", style_hdr)],
            [Paragraph("Subdomains Captured", style_cell), Paragraph(str(len(unique_subs)), style_cell)],
            [Paragraph("Unique Pages Captured", style_cell), Paragraph(str(unique_pages), style_cell)],
            [Paragraph("Total Full-Page Screenshots", style_cell), Paragraph(str(len(rows)), style_cell)],
            [Paragraph("Total Snapshot Storage", style_cell), Paragraph(f"{total_bytes / (1024 * 1024):.2f} MB", style_cell)],
        ],
        colWidths=[150 * mm, 120 * mm],
    )
    cov_tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0f172a")),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f8fafc")]),
        ("PADDING", (0, 0), (-1, -1), 6),
    ]))
    story.append(cov_tbl)
    story.append(PageBreak())

    # Subdomain Summary Table
    story.append(Paragraph("1. Subdomain Visual Snapshot Summary", style_h1))
    sub_tally: Dict[str, dict] = {}
    for snap, page, sub in rows:
        entry = sub_tally.setdefault(sub.hostname, {"pages": set(), "shots": 0, "bytes": 0})
        entry["pages"].add(page.id)
        entry["shots"] += 1
        entry["bytes"] += snap.file_size_bytes

    sub_rows = [[
        Paragraph("Subdomain", style_hdr),
        Paragraph("Pages Captured", style_hdr),
        Paragraph("Screenshots", style_hdr),
        Paragraph("Storage (KB)", style_hdr),
    ]]
    for host in sorted(sub_tally):
        st = sub_tally[host]
        sub_rows.append([
            Paragraph(_safe_xml(host), style_cell),
            Paragraph(str(len(st["pages"])), style_cell),
            Paragraph(str(st["shots"]), style_cell),
            Paragraph(f"{st['bytes'] / 1024:.1f}", style_cell),
        ])
    t_sub = Table(sub_rows, colWidths=[140 * mm, 45 * mm, 45 * mm, 45 * mm], repeatRows=1)
    t_sub.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1e3a8a")),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#cbd5e1")),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f8fafc")]),
        ("PADDING", (0, 0), (-1, -1), 5),
    ]))
    story.append(t_sub)
    story.append(PageBreak())

    # Page-by-Page Visual Snapshots (Landscape 16:9 Desktop Viewport Frames grouped by subdomain)
    max_frame_w = float(doc.width - 8)
    max_slice_h_pt = float(max(240.0, doc.height - 115.0))
    target_w_pt = min(max_frame_w, max_slice_h_pt * (16.0 / 9.0))

    last_host: Optional[str] = None
    for idx, (snap, page, sub) in enumerate(rows, start=1):
        img_bytes = storage.read_bytes(snap.storage_key, snap.remote_url)
        if sub.hostname != last_host:
            if last_host is not None:
                story.append(PageBreak())
            story.append(Paragraph(f"Subdomain: {_safe_xml(sub.hostname)}", style_h1))
            last_host = sub.hostname
        header_p = Paragraph(
            f"<b>{idx}. {_safe_xml(page.title or 'Untitled Page')}</b> "
            f"[{_safe_xml(snap.viewport_name.upper())} {snap.viewport_width}×{snap.viewport_height}]",
            style_h2,
        )
        meta_p = Paragraph(
            f"<b>URL:</b> {_safe_xml(snap.page_url)} &nbsp;|&nbsp; "
            f"<b>Resolution:</b> {snap.full_page_width or '-'}×{snap.full_page_height or '-'} px &nbsp;|&nbsp; "
            f"<b>HTTP:</b> {snap.http_status_code or '-'} &nbsp;|&nbsp; "
            f"<b>Captured:</b> {_safe_xml(str(snap.captured_at or '-'))}",
            style_meta,
        )

        if img_bytes:
            try:
                slices = _slice_image_for_pdf(
                    img_bytes,
                    target_w_pt,
                    max_slice_h_pt,
                    viewport_w=snap.viewport_width or 1920,
                    viewport_h=snap.viewport_height or 1080,
                )
                for s_idx, (buf, w_pt, h_pt) in enumerate(slices):
                    if s_idx == 0:
                        story.append(header_p)
                        story.append(meta_p)
                    else:
                        story.append(PageBreak())
                        story.append(
                            Paragraph(
                                f"<b>{idx}. {_safe_xml(page.title or 'Untitled Page')}</b> "
                                f"<i>(scrolled view {s_idx + 1}/{len(slices)} — {_safe_xml(snap.page_url)})</i>",
                                style_meta,
                            )
                        )
                    story.append(Spacer(1, 1.5 * mm))
                    frame_tbl = Table([[RLImage(buf, width=w_pt, height=h_pt)]], colWidths=[w_pt])
                    frame_tbl.setStyle(TableStyle([
                        ("BOX", (0, 0), (-1, -1), 0.75, colors.HexColor("#cbd5e1")),
                        ("BACKGROUND", (0, 0), (-1, -1), colors.white),
                        ("LEFTPADDING", (0, 0), (-1, -1), 0),
                        ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                        ("TOPPADDING", (0, 0), (-1, -1), 0),
                        ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
                    ]))
                    story.append(frame_tbl)
            except Exception as exc:
                story.append(header_p)
                story.append(meta_p)
                story.append(Paragraph(f"<i>Unable to embed image: {_safe_xml(str(exc))}</i>", style_meta))
        else:
            story.append(header_p)
            story.append(meta_p)
            story.append(Paragraph("<i>Image file unavailable in storage.</i>", style_meta))

        if idx < len(rows):
            story.append(PageBreak())

    doc.build(story, onFirstPage=_draw_chrome, onLaterPages=_draw_chrome)
    return output_path
