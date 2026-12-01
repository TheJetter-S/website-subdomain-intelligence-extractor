import uuid
from datetime import datetime, timezone
from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import relationship
from app.database import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Scan(Base):
    __tablename__ = "scans"

    id = Column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    target_url = Column(String(2048), nullable=False)
    root_domain = Column(String(512), nullable=False, index=True)
    status = Column(String(32), nullable=False, default="queued", index=True)
    current_phase = Column(String(64), nullable=False, default="initializing")
    current_subdomain = Column(String(512), nullable=True)
    current_page_url = Column(Text, nullable=True)
    config = Column(JSON, nullable=False, default=dict)
    error_message = Column(Text, nullable=True)

    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    started_at = Column(DateTime(timezone=True), nullable=True)
    completed_at = Column(DateTime(timezone=True), nullable=True)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)

    subdomains = relationship("Subdomain", back_populates="scan", cascade="all, delete-orphan")
    pages = relationship("Page", back_populates="scan", cascade="all, delete-orphan")
    logs = relationship("ScanLog", back_populates="scan", cascade="all, delete-orphan")


class Subdomain(Base):
    __tablename__ = "subdomains"
    __table_args__ = (
        UniqueConstraint("scan_id", "hostname", name="uq_scan_subdomain_hostname"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    scan_id = Column(String(36), ForeignKey("scans.id", ondelete="CASCADE"), nullable=False, index=True)
    hostname = Column(String(512), nullable=False, index=True)
    discovery_sources = Column(JSON, nullable=False, default=list)
    status = Column(String(32), nullable=False, default="pending", index=True)

    dns_resolved = Column(Boolean, nullable=False, default=False)
    ip_addresses = Column(JSON, nullable=False, default=list)
    cname_records = Column(JSON, nullable=False, default=list)

    http_available = Column(Boolean, nullable=False, default=False)
    https_available = Column(Boolean, nullable=False, default=False)
    http_status_code = Column(Integer, nullable=True)
    final_url = Column(Text, nullable=True)
    redirect_chain = Column(JSON, nullable=False, default=list)

    robots_txt_status = Column(String(32), nullable=True)
    sitemap_urls = Column(JSON, nullable=False, default=list)

    pages_discovered = Column(Integer, nullable=False, default=0)
    pages_crawled = Column(Integer, nullable=False, default=0)
    pages_failed = Column(Integer, nullable=False, default=0)
    words_extracted = Column(Integer, nullable=False, default=0)
    chars_extracted = Column(Integer, nullable=False, default=0)

    last_scanned_at = Column(DateTime(timezone=True), nullable=True)
    error_message = Column(Text, nullable=True)

    scan = relationship("Scan", back_populates="subdomains")
    pages = relationship("Page", back_populates="subdomain", cascade="all, delete-orphan")


class Page(Base):
    __tablename__ = "pages"
    __table_args__ = (
        UniqueConstraint("scan_id", "normalized_url", name="uq_scan_page_normalized_url"),
        Index("ix_pages_scan_status", "scan_id", "status"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    scan_id = Column(String(36), ForeignKey("scans.id", ondelete="CASCADE"), nullable=False, index=True)
    subdomain_id = Column(Integer, ForeignKey("subdomains.id", ondelete="CASCADE"), nullable=False, index=True)

    url = Column(Text, nullable=False)
    normalized_url = Column(String(2048), nullable=False, index=True)
    canonical_url = Column(Text, nullable=True)
    final_url = Column(Text, nullable=True)

    status = Column(String(32), nullable=False, default="pending", index=True)
    http_status_code = Column(Integer, nullable=True)
    content_type = Column(String(256), nullable=True)

    title = Column(Text, nullable=True)
    meta_title = Column(Text, nullable=True)
    meta_description = Column(Text, nullable=True)
    meta_keywords = Column(Text, nullable=True)
    og_metadata = Column(JSON, nullable=False, default=dict)
    structured_data_jsonld = Column(JSON, nullable=False, default=list)
    breadcrumbs = Column(JSON, nullable=False, default=list)

    structured_content = Column(JSON, nullable=False, default=dict)
    raw_text = Column(Text, nullable=False, default="")
    raw_text_with_chrome = Column(Text, nullable=False, default="")

    internal_links = Column(JSON, nullable=False, default=list)
    external_links = Column(JSON, nullable=False, default=list)
    image_urls = Column(JSON, nullable=False, default=list)
    document_links = Column(JSON, nullable=False, default=list)

    word_count = Column(Integer, nullable=False, default=0)
    char_count = Column(Integer, nullable=False, default=0)
    internal_links_count = Column(Integer, nullable=False, default=0)
    external_links_count = Column(Integer, nullable=False, default=0)

    depth = Column(Integer, nullable=False, default=0)
    discovery_source = Column(String(64), nullable=False, default="seed")
    render_method = Column(String(32), nullable=False, default="httpx")
    error_message = Column(Text, nullable=True)
    retry_count = Column(Integer, nullable=False, default=0)
    extracted_at = Column(DateTime(timezone=True), nullable=True)

    scan = relationship("Scan", back_populates="pages")
    subdomain = relationship("Subdomain", back_populates="pages")


class ScanLog(Base):
    __tablename__ = "scan_logs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    scan_id = Column(String(36), ForeignKey("scans.id", ondelete="CASCADE"), nullable=False, index=True)
    level = Column(String(16), nullable=False, default="INFO")
    phase = Column(String(64), nullable=False, default="general")
    message = Column(Text, nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)

    scan = relationship("Scan", back_populates="logs")
