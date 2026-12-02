from datetime import datetime
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field, field_validator


class ScanConfig(BaseModel):
    max_depth: int = Field(default=3, ge=0, le=10)
    max_pages_per_subdomain: int = Field(default=150, ge=1, le=5000)
    max_total_pages: int = Field(default=1000, ge=1, le=20000)
    rate_limit_rps: float = Field(default=2.0, ge=0.1, le=20.0)
    concurrency: int = Field(default=4, ge=1, le=16)
    timeout_seconds: int = Field(default=20, ge=5, le=90)
    use_playwright: bool = True
    respect_robots: bool = True
    enable_crtsh: bool = True
    enable_dns_bruteforce: bool = True
    enable_search_discovery: bool = True
    enable_api_sources: bool = True
    enable_cli_tools: bool = True
    capture_snapshots: bool = True
    snapshot_viewports: List[str] = Field(default_factory=lambda: ["desktop"])
    snapshot_image_format: str = Field(default="png")
    snapshot_quality: int = Field(default=92, ge=10, le=100)
    snapshot_optimize_png: bool = True
    snapshot_concurrency: int = Field(default=2, ge=1, le=8)


class ScanCreateRequest(BaseModel):
    target_url: str = Field(..., min_length=3, max_length=2048)
    config: ScanConfig = Field(default_factory=ScanConfig)

    @field_validator("target_url")
    @classmethod
    def validate_url(cls, v: str) -> str:
        val = v.strip()
        if not val.startswith(("http://", "https://")):
            val = f"https://{val}"
        return val


class RescanSubdomainsRequest(BaseModel):
    subdomain_ids: List[int] = Field(..., min_length=1)


class ScanStats(BaseModel):
    total_subdomains: int = 0
    accessible_subdomains: int = 0
    inaccessible_subdomains: int = 0
    unresolved_subdomains: int = 0
    pending_subdomains: int = 0
    total_pages_discovered: int = 0
    total_pages_crawled: int = 0
    total_pages_pending: int = 0
    total_pages_failed: int = 0
    total_words_extracted: int = 0
    total_chars_extracted: int = 0
    total_links_extracted: int = 0
    total_html_elements: int = 0
    total_hidden_elements: int = 0
    total_visible_elements: int = 0
    total_snapshots_captured: int = 0
    total_snapshots_failed: int = 0
    total_snapshots_pending: int = 0
    completion_percentage: float = 0.0


class ScanOut(BaseModel):
    id: str
    target_url: str
    root_domain: str
    status: str
    current_phase: str
    current_subdomain: Optional[str] = None
    current_page_url: Optional[str] = None
    config: Dict[str, Any]
    error_message: Optional[str] = None
    created_at: datetime
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    updated_at: datetime
    snapshot_status: str = "idle"
    snapshot_current_url: Optional[str] = None
    snapshot_current_viewport: Optional[str] = None
    last_snapshot_at: Optional[datetime] = None
    stats: ScanStats

    model_config = {"from_attributes": True}


class SubdomainOut(BaseModel):
    id: int
    scan_id: str
    hostname: str
    discovery_sources: List[str]
    status: str
    dns_resolved: bool
    ip_addresses: List[str]
    cname_records: List[str]
    http_available: bool
    https_available: bool
    http_status_code: Optional[int] = None
    final_url: Optional[str] = None
    redirect_chain: List[Dict[str, Any]]
    robots_txt_status: Optional[str] = None
    sitemap_urls: List[str]
    pages_discovered: int
    pages_crawled: int
    pages_failed: int
    words_extracted: int
    chars_extracted: int
    last_scanned_at: Optional[datetime] = None
    error_message: Optional[str] = None

    model_config = {"from_attributes": True}


class PageSummaryOut(BaseModel):
    id: int
    scan_id: str
    subdomain_id: int
    subdomain_hostname: str = ""
    url: str
    normalized_url: str
    canonical_url: Optional[str] = None
    final_url: Optional[str] = None
    status: str
    http_status_code: Optional[int] = None
    title: Optional[str] = None
    word_count: int
    char_count: int
    html_elements_count: int = 0
    hidden_elements_count: int = 0
    internal_links_count: int
    external_links_count: int
    depth: int
    discovery_source: str
    render_method: str
    error_message: Optional[str] = None
    extracted_at: Optional[datetime] = None


class PageDetailOut(PageSummaryOut):
    content_type: Optional[str] = None
    meta_title: Optional[str] = None
    meta_description: Optional[str] = None
    meta_keywords: Optional[str] = None
    og_metadata: Dict[str, Any]
    structured_data_jsonld: List[Any]
    breadcrumbs: List[Any]
    structured_content: Dict[str, Any]
    raw_text: str
    raw_text_with_chrome: str
    raw_html_snapshot: str = ""
    iframe_contents: List[Dict[str, Any]] = Field(default_factory=list)
    internal_links: List[str]
    external_links: List[str]
    image_urls: List[Dict[str, Any]]
    document_links: List[str]


class PaginatedPagesOut(BaseModel):
    items: List[PageSummaryOut]
    total: int
    page: int
    page_size: int
    total_pages: int


class HtmlElementOut(BaseModel):
    id: int
    scan_id: str
    page_id: int
    subdomain_id: int
    page_url: str = ""
    page_title: Optional[str] = None
    subdomain_hostname: str = ""
    tag_name: str
    text_content: str
    raw_html: str
    attributes_json: Dict[str, Any]
    html_id: Optional[str] = None
    css_classes: List[str]
    parent_tag: Optional[str] = None
    parent_element_order: Optional[int] = None
    parent_hierarchy: List[Dict[str, Any]]
    children_info: List[Dict[str, Any]]
    xpath: str
    dom_depth: int
    element_order: int
    visibility_status: str
    extracted_at: datetime


class PaginatedElementsOut(BaseModel):
    items: List[HtmlElementOut]
    total: int
    page: int
    page_size: int
    total_pages: int


class TagCountOut(BaseModel):
    tag: str
    count: int


class HtmlIntelligenceOut(BaseModel):
    scan_id: str
    total_elements: int
    total_paragraphs: int
    total_headings: int
    total_links: int
    total_divs: int
    total_spans: int
    total_buttons: int
    total_images: int
    total_tables: int
    total_visible_words: int
    total_hidden_elements: int
    total_visible_elements: int
    total_metadata_elements: int
    total_structured_data_elements: int
    total_iframe_elements: int
    total_pages_processed: int
    tag_distribution: List[TagCountOut]


class GlobalSearchOut(BaseModel):
    query: str
    total_matches: int
    page: int
    page_size: int
    total_pages: int
    items: List[HtmlElementOut]


class ScanLogOut(BaseModel):
    id: int
    level: str
    phase: str
    message: str
    created_at: datetime

    model_config = {"from_attributes": True}


class ExportPreviewOut(BaseModel):
    scan_id: str
    root_domain: str
    subdomains_count: int
    accessible_subdomains_count: int
    pages_count: int
    elements_count: int = 0
    total_words: int
    total_chars: int


class IntegrationStatusOut(BaseModel):
    securitytrails_configured: bool
    virustotal_configured: bool
    amass_available: bool
    subfinder_available: bool
    playwright_available: bool
    auth_required: bool = False
    ssrf_protection_enabled: bool = True
    snapshot_storage_backend: str = "local"


class SnapshotStartRequest(BaseModel):
    viewports: List[str] = Field(default_factory=lambda: ["desktop"])
    image_format: str = Field(default="png")
    quality: int = Field(default=92, ge=10, le=100)
    optimize_png: bool = True
    concurrency: int = Field(default=2, ge=1, le=8)
    timeout_seconds: int = Field(default=25, ge=5, le=90)
    subdomain_ids: Optional[List[int]] = None
    page_ids: Optional[List[int]] = None
    force_recapture: bool = False


class PageSnapshotOut(BaseModel):
    id: int
    scan_id: str
    subdomain_id: int
    subdomain_hostname: str = ""
    page_id: int
    page_title: Optional[str] = None
    page_url: str
    normalized_url: str
    viewport_name: str
    viewport_width: int
    viewport_height: int
    full_page_width: Optional[int] = None
    full_page_height: Optional[int] = None
    image_format: str
    status: str
    storage_backend: str
    storage_key: str
    file_size_bytes: int
    content_hash: Optional[str] = None
    http_status_code: Optional[int] = None
    error_message: Optional[str] = None
    retry_count: int = 0
    captured_at: Optional[datetime] = None
    image_url: str = ""


class PaginatedSnapshotsOut(BaseModel):
    items: List[PageSnapshotOut]
    total: int
    page: int
    page_size: int
    total_pages: int


class SubdomainSnapshotBreakdownOut(BaseModel):
    subdomain_id: int
    hostname: str
    status: str
    pages_discovered: int
    pages_captured: int
    screenshots_captured: int
    failed_snapshots: int
    pending_snapshots: int
    storage_bytes: int


class SnapshotStatsOut(BaseModel):
    scan_id: str
    snapshot_status: str
    current_url: Optional[str] = None
    current_viewport: Optional[str] = None
    total_subdomains: int
    accessible_subdomains: int
    total_discovered_pages: int
    pages_captured: int
    failed_snapshots: int
    pending_snapshots: int
    total_screenshots: int
    capture_progress_percentage: float
    total_storage_bytes: int
    last_snapshot_at: Optional[datetime] = None
    subdomain_breakdown: List[SubdomainSnapshotBreakdownOut]


class SnapshotCompareItemOut(BaseModel):
    normalized_url: str
    page_url: str
    page_title: Optional[str] = None
    subdomain_hostname: str
    viewport_name: str
    left_snapshot_id: int
    right_snapshot_id: int
    left_captured_at: Optional[datetime] = None
    right_captured_at: Optional[datetime] = None
    left_dimensions: str
    right_dimensions: str
    diff_percentage: float
    size_changed: bool
    left_image_url: str
    right_image_url: str
    diff_image_url: str


class SnapshotCompareOut(BaseModel):
    left_scan_id: str
    right_scan_id: str
    viewport_name: str
    total_compared: int
    items: List[SnapshotCompareItemOut]
