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
    total_words: int
    total_chars: int


class IntegrationStatusOut(BaseModel):
    securitytrails_configured: bool
    virustotal_configured: bool
    amass_available: bool
    subfinder_available: bool
    playwright_available: bool
