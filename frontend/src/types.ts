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
  total_words: number;
  total_chars: number;
}

export interface IntegrationStatus {
  securitytrails_configured: boolean;
  virustotal_configured: boolean;
  amass_available: boolean;
  subfinder_available: boolean;
  playwright_available: boolean;
}
