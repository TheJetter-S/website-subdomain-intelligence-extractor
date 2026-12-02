export interface ScanConfig {
  max_depth: number;
  max_pages_per_subdomain: number;
  max_total_pages: number;
  rate_limit_rps: number;
  concurrency: number;
  timeout_seconds: number;
  use_playwright: boolean;
  respect_robots: boolean;
  enable_crtsh: boolean;
  enable_dns_bruteforce: boolean;
  enable_search_discovery: boolean;
  enable_api_sources: boolean;
  enable_cli_tools: boolean;
  capture_snapshots: boolean;
  snapshot_viewports: string[];
  snapshot_image_format: 'png' | 'jpeg';
  snapshot_quality: number;
  snapshot_optimize_png: boolean;
  snapshot_concurrency: number;
}

export interface ScanStats {
  total_subdomains: number;
  accessible_subdomains: number;
  inaccessible_subdomains: number;
  unresolved_subdomains: number;
  pending_subdomains: number;
  total_pages_discovered: number;
  total_pages_crawled: number;
  total_pages_pending: number;
  total_pages_failed: number;
  total_words_extracted: number;
  total_chars_extracted: number;
  total_links_extracted: number;
  total_html_elements: number;
  total_hidden_elements: number;
  total_visible_elements: number;
  total_snapshots_captured: number;
  total_snapshots_failed: number;
  total_snapshots_pending: number;
  completion_percentage: number;
}

export interface Scan {
  id: string;
  target_url: string;
  root_domain: string;
  status: string;
  current_phase: string;
  current_subdomain: string | null;
  current_page_url: string | null;
  config: ScanConfig;
  error_message: string | null;
  created_at: string;
  started_at: string | null;
  completed_at: string | null;
  updated_at: string;
  snapshot_status: string;
  snapshot_current_url: string | null;
  snapshot_current_viewport: string | null;
  last_snapshot_at: string | null;
  stats: ScanStats;
}

export interface Subdomain {
  id: number;
  scan_id: string;
  hostname: string;
  discovery_sources: string[];
  status: 'pending' | 'accessible' | 'inaccessible' | 'unresolved';
  dns_resolved: boolean;
  ip_addresses: string[];
  cname_records: string[];
  http_available: boolean;
  https_available: boolean;
  http_status_code: number | null;
  final_url: string | null;
  redirect_chain: Array<{ url: string; status_code: number }>;
  robots_txt_status: string | null;
  sitemap_urls: string[];
  pages_discovered: number;
  pages_crawled: number;
  pages_failed: number;
  words_extracted: number;
  chars_extracted: number;
  last_scanned_at: string | null;
  error_message: string | null;
}

export interface PageSummary {
  id: number;
  scan_id: string;
  subdomain_id: number;
  subdomain_hostname: string;
  url: string;
  normalized_url: string;
  canonical_url: string | null;
  final_url: string | null;
  status: 'pending' | 'crawling' | 'crawled' | 'failed' | 'skipped';
  http_status_code: number | null;
  title: string | null;
  word_count: number;
  char_count: number;
  html_elements_count: number;
  hidden_elements_count: number;
  internal_links_count: number;
  external_links_count: number;
  depth: number;
  discovery_source: string;
  render_method: string;
  error_message: string | null;
  extracted_at: string | null;
}

export interface StructuredContent {
  headings?: Array<{ level: string; text: string }>;
  paragraphs?: string[];
  divs?: string[];
  spans?: string[];
  anchors?: Array<{ text: string; href: string }>;
  buttons?: string[];
  nav_items?: string[];
  footer_items?: string[];
  list_items?: string[];
  tables?: Array<{ headers: string[]; rows: string[][] }>;
  form_fields?: Array<{ kind: string; text: string; name?: string; for?: string }>;
  image_alts?: Array<{ alt: string; src: string }>;
  aria_labels?: Array<{ tag: string; label: string }>;
  ordered_blocks?: Array<{ type: string; text: string }>;
  hidden_elements?: Array<{ tag: string; text: string; xpath: string; element_order: number }>;
}

export interface PageDetail extends PageSummary {
  content_type: string | null;
  meta_title: string | null;
  meta_description: string | null;
  meta_keywords: string | null;
  og_metadata: Record<string, string>;
  structured_data_jsonld: unknown[];
  breadcrumbs: string[];
  structured_content: StructuredContent;
  raw_text: string;
  raw_text_with_chrome: string;
  raw_html_snapshot: string;
  iframe_contents: Array<{ src: string; title: string; text: string }>;
  internal_links: string[];
  external_links: string[];
  image_urls: Array<{ src: string; alt: string }>;
  document_links: string[];
}

export interface PaginatedPages {
  items: PageSummary[];
  total: number;
  page: number;
  page_size: number;
  total_pages: number;
}

export interface HtmlElementRecord {
  id: number;
  scan_id: string;
  page_id: number;
  subdomain_id: number;
  page_url: string;
  page_title: string | null;
  subdomain_hostname: string;
  tag_name: string;
  text_content: string;
  raw_html: string;
  attributes_json: Record<string, unknown>;
  html_id: string | null;
  css_classes: string[];
  parent_tag: string | null;
  parent_element_order: number | null;
  parent_hierarchy: Array<{ tag: string; id?: string | null; classes?: string[] }>;
  children_info: Array<{ tag: string; id?: string | null; classes?: string[]; element_order: number }>;
  xpath: string;
  dom_depth: number;
  element_order: number;
  visibility_status: 'visible' | 'hidden' | 'metadata' | 'structured_data' | 'iframe' | string;
  extracted_at: string;
}

export interface PaginatedElements {
  items: HtmlElementRecord[];
  total: number;
  page: number;
  page_size: number;
  total_pages: number;
}

export interface TagCount {
  tag: string;
  count: number;
}

export interface HtmlIntelligence {
  scan_id: string;
  total_elements: number;
  total_paragraphs: number;
  total_headings: number;
  total_links: number;
  total_divs: number;
  total_spans: number;
  total_buttons: number;
  total_images: number;
  total_tables: number;
  total_visible_words: number;
  total_hidden_elements: number;
  total_visible_elements: number;
  total_metadata_elements: number;
  total_structured_data_elements: number;
  total_iframe_elements: number;
  total_pages_processed: number;
  tag_distribution: TagCount[];
}

export interface GlobalSearchResult {
  query: string;
  total_matches: number;
  page: number;
  page_size: number;
  total_pages: number;
  items: HtmlElementRecord[];
}

export interface ScanLog {
  id: number;
  level: string;
  phase: string;
  message: string;
  created_at: string;
}

export interface ExportPreview {
  scan_id: string;
  root_domain: string;
  subdomains_count: number;
  accessible_subdomains_count: number;
  pages_count: number;
  elements_count: number;
  total_words: number;
  total_chars: number;
}

export interface IntegrationStatus {
  securitytrails_configured: boolean;
  virustotal_configured: boolean;
  amass_available: boolean;
  subfinder_available: boolean;
  playwright_available: boolean;
  auth_required?: boolean;
  ssrf_protection_enabled?: boolean;
  snapshot_storage_backend?: string;
}

export interface PageSnapshotRecord {
  id: number;
  scan_id: string;
  subdomain_id: number;
  subdomain_hostname: string;
  page_id: number;
  page_title: string | null;
  page_url: string;
  normalized_url: string;
  viewport_name: 'desktop' | 'laptop' | 'tablet' | 'mobile' | string;
  viewport_width: number;
  viewport_height: number;
  full_page_width: number | null;
  full_page_height: number | null;
  image_format: string;
  status: 'pending' | 'capturing' | 'captured' | 'failed' | 'skipped' | string;
  storage_backend: string;
  storage_key: string;
  file_size_bytes: number;
  content_hash: string | null;
  http_status_code: number | null;
  error_message: string | null;
  retry_count: number;
  captured_at: string | null;
  image_url: string;
}

export interface PaginatedSnapshots {
  items: PageSnapshotRecord[];
  total: number;
  page: number;
  page_size: number;
  total_pages: number;
}

export interface SubdomainSnapshotBreakdown {
  subdomain_id: number;
  hostname: string;
  status: string;
  pages_discovered: number;
  pages_captured: number;
  screenshots_captured: number;
  failed_snapshots: number;
  pending_snapshots: number;
  storage_bytes: number;
}

export interface SnapshotStats {
  scan_id: string;
  snapshot_status: string;
  current_url: string | null;
  current_viewport: string | null;
  total_subdomains: number;
  accessible_subdomains: number;
  total_discovered_pages: number;
  pages_captured: number;
  failed_snapshots: number;
  pending_snapshots: number;
  total_screenshots: number;
  capture_progress_percentage: number;
  total_storage_bytes: number;
  last_snapshot_at: string | null;
  subdomain_breakdown: SubdomainSnapshotBreakdown[];
}

export interface SnapshotCompareItem {
  normalized_url: string;
  page_url: string;
  page_title: string | null;
  subdomain_hostname: string;
  viewport_name: string;
  left_snapshot_id: number;
  right_snapshot_id: number;
  left_captured_at: string | null;
  right_captured_at: string | null;
  left_dimensions: string;
  right_dimensions: string;
  diff_percentage: number;
  size_changed: boolean;
  left_image_url: string;
  right_image_url: string;
  diff_image_url: string;
}

export interface SnapshotCompareResult {
  left_scan_id: string;
  right_scan_id: string;
  viewport_name: string;
  total_compared: number;
  items: SnapshotCompareItem[];
}
