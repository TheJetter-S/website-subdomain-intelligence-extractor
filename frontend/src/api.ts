import type {
  ExportPreview,
  GlobalSearchResult,
  HtmlIntelligence,
  IntegrationStatus,
  PageDetail,
  PaginatedElements,
  PaginatedPages,
  PaginatedSnapshots,
  Scan,
  ScanConfig,
  ScanLog,
  SnapshotCompareResult,
  SnapshotStats,
  Subdomain,
} from './types';

const API_BASE = '/api';

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const adminToken = localStorage.getItem('webintel_admin_token') || '';
  const authHeaders: Record<string, string> = adminToken
    ? { 'X-API-Key': adminToken }
    : {};

  let res: Response;
  try {
    res = await fetch(`${API_BASE}${path}`, {
      headers: {
        'Content-Type': 'application/json',
        ...authHeaders,
        ...(init?.headers || {}),
      },
      ...init,
    });
  } catch {
    throw new Error(
      'Cannot reach the Backend API service. Ensure the backend is running.'
    );
  }
  if (!res.ok) {
    const text = await res.text();
    if (res.status >= 500 && !text.trim()) {
      throw new Error(
        'Backend API service is unreachable or returned an empty 500 error.'
      );
    }
    throw new Error(text || `HTTP ${res.status}`);
  }
  return res.json() as Promise<T>;
}

export const api = {
  health: () => request<IntegrationStatus>('/health'),

  listScans: () => request<Scan[]>('/scans'),
  getScan: (scanId: string) => request<Scan>(`/scans/${scanId}`),
  createScan: (target_url: string, config: ScanConfig) =>
    request<Scan>('/scans', {
      method: 'POST',
      body: JSON.stringify({ target_url, config }),
    }),
  deleteScan: (scanId: string) =>
    request<{ deleted: boolean }>(`/scans/${scanId}`, { method: 'DELETE' }),

  pauseScan: (scanId: string) =>
    request<{ ok: boolean }>(`/scans/${scanId}/pause`, { method: 'POST' }),
  resumeScan: (scanId: string) =>
    request<{ ok: boolean }>(`/scans/${scanId}/resume`, { method: 'POST' }),
  stopScan: (scanId: string) =>
    request<{ ok: boolean }>(`/scans/${scanId}/stop`, { method: 'POST' }),
  retryFailed: (scanId: string) =>
    request<{ ok: boolean; requeued_pages: number }>(`/scans/${scanId}/retry-failed`, {
      method: 'POST',
    }),
  rescanSubdomains: (scanId: string, subdomainIds: number[]) =>
    request<{ ok: boolean; requeued_subdomains: number }>(
      `/scans/${scanId}/rescan-subdomains`,
      {
        method: 'POST',
        body: JSON.stringify({ subdomain_ids: subdomainIds }),
      }
    ),

  listSubdomains: (scanId: string, status?: string, search?: string) => {
    const params = new URLSearchParams();
    if (status && status !== 'all') params.set('status', status);
    if (search) params.set('search', search);
    const qs = params.toString();
    return request<Subdomain[]>(`/scans/${scanId}/subdomains${qs ? `?${qs}` : ''}`);
  },

  listPages: (
    scanId: string,
    opts: {
      subdomainId?: number | null;
      status?: string;
      search?: string;
      sortBy?: string;
      sortDir?: string;
      page?: number;
      pageSize?: number;
    }
  ) => {
    const params = new URLSearchParams();
    if (opts.subdomainId != null) params.set('subdomain_id', String(opts.subdomainId));
    if (opts.status && opts.status !== 'all') params.set('status', opts.status);
    if (opts.search) params.set('search', opts.search);
    if (opts.sortBy) params.set('sort_by', opts.sortBy);
    if (opts.sortDir) params.set('sort_dir', opts.sortDir);
    params.set('page', String(opts.page ?? 1));
    params.set('page_size', String(opts.pageSize ?? 25));
    return request<PaginatedPages>(`/scans/${scanId}/pages?${params.toString()}`);
  },

  getPageDetail: (scanId: string, pageId: number) =>
    request<PageDetail>(`/scans/${scanId}/pages/${pageId}`),

  getPageHtmlUrl: (scanId: string, pageId: number) =>
    `${API_BASE}/scans/${scanId}/pages/${pageId}/html`,

  getHtmlIntelligence: (scanId: string, subdomainId?: number | null, pageId?: number | null) => {
    const params = new URLSearchParams();
    if (subdomainId != null) params.set('subdomain_id', String(subdomainId));
    if (pageId != null) params.set('page_id', String(pageId));
    const qs = params.toString();
    return request<HtmlIntelligence>(`/scans/${scanId}/html-intelligence${qs ? `?${qs}` : ''}`);
  },

  listElements: (
    scanId: string,
    opts: {
      subdomainId?: number | null;
      pageId?: number | null;
      tagName?: string;
      visibilityStatus?: string;
      htmlId?: string;
      cssClass?: string;
      search?: string;
      sortBy?: string;
      sortDir?: string;
      page?: number;
      pageSize?: number;
    }
  ) => {
    const params = new URLSearchParams();
    if (opts.subdomainId != null) params.set('subdomain_id', String(opts.subdomainId));
    if (opts.pageId != null) params.set('page_id', String(opts.pageId));
    if (opts.tagName && opts.tagName !== 'all') params.set('tag_name', opts.tagName);
    if (opts.visibilityStatus && opts.visibilityStatus !== 'all') {
      params.set('visibility_status', opts.visibilityStatus);
    }
    if (opts.htmlId) params.set('html_id', opts.htmlId);
    if (opts.cssClass) params.set('css_class', opts.cssClass);
    if (opts.search) params.set('search', opts.search);
    if (opts.sortBy) params.set('sort_by', opts.sortBy);
    if (opts.sortDir) params.set('sort_dir', opts.sortDir);
    params.set('page', String(opts.page ?? 1));
    params.set('page_size', String(opts.pageSize ?? 50));
    return request<PaginatedElements>(`/scans/${scanId}/elements?${params.toString()}`);
  },

  globalSearch: (
    scanId: string,
    opts: {
      q: string;
      tagName?: string;
      subdomainId?: number | null;
      visibilityStatus?: string;
      page?: number;
      pageSize?: number;
    }
  ) => {
    const params = new URLSearchParams();
    params.set('q', opts.q);
    if (opts.tagName && opts.tagName !== 'all') params.set('tag_name', opts.tagName);
    if (opts.subdomainId != null) params.set('subdomain_id', String(opts.subdomainId));
    if (opts.visibilityStatus && opts.visibilityStatus !== 'all') {
      params.set('visibility_status', opts.visibilityStatus);
    }
    params.set('page', String(opts.page ?? 1));
    params.set('page_size', String(opts.pageSize ?? 40));
    return request<GlobalSearchResult>(`/scans/${scanId}/search?${params.toString()}`);
  },

  getLogs: (scanId: string) => request<ScanLog[]>(`/scans/${scanId}/logs`),

  previewExport: (
    scanId: string,
    subdomainIds?: number[],
    pageIds?: number[],
    tagNames?: string[]
  ) => {
    const params = new URLSearchParams();
    if (subdomainIds && subdomainIds.length > 0) params.set('subdomain_ids', subdomainIds.join(','));
    if (pageIds && pageIds.length > 0) params.set('page_ids', pageIds.join(','));
    if (tagNames && tagNames.length > 0) params.set('tag_names', tagNames.join(','));
    const qs = params.toString();
    return request<ExportPreview>(`/scans/${scanId}/export/preview${qs ? `?${qs}` : ''}`);
  },

  getExportUrl: (
    scanId: string,
    fmt: 'pdf' | 'docx' | 'json' | 'csv' | 'html',
    subdomainIds?: number[],
    pageIds?: number[],
    tagNames?: string[]
  ) => {
    const params = new URLSearchParams();
    if (subdomainIds && subdomainIds.length > 0) params.set('subdomain_ids', subdomainIds.join(','));
    if (pageIds && pageIds.length > 0) params.set('page_ids', pageIds.join(','));
    if (tagNames && tagNames.length > 0) params.set('tag_names', tagNames.join(','));
    const qs = params.toString();
    return `${API_BASE}/scans/${scanId}/export/${fmt}${qs ? `?${qs}` : ''}`;
  },

  getSnapshotStats: (scanId: string) =>
    request<SnapshotStats>(`/scans/${scanId}/snapshots/stats`),

  listSnapshots: (
    scanId: string,
    opts: {
      subdomainId?: number | null;
      pageId?: number | null;
      viewportName?: string;
      status?: string;
      search?: string;
      page?: number;
      pageSize?: number;
    }
  ) => {
    const params = new URLSearchParams();
    if (opts.subdomainId != null) params.set('subdomain_id', String(opts.subdomainId));
    if (opts.pageId != null) params.set('page_id', String(opts.pageId));
    if (opts.viewportName && opts.viewportName !== 'all') params.set('viewport_name', opts.viewportName);
    if (opts.status && opts.status !== 'all') params.set('status', opts.status);
    if (opts.search) params.set('search', opts.search);
    params.set('page', String(opts.page ?? 1));
    params.set('page_size', String(opts.pageSize ?? 30));
    return request<PaginatedSnapshots>(`/scans/${scanId}/snapshots?${params.toString()}`);
  },

  startSnapshots: (
    scanId: string,
    payload: {
      viewports: string[];
      image_format: 'png' | 'jpeg';
      quality?: number;
      optimize_png?: boolean;
      concurrency?: number;
      timeout_seconds?: number;
      subdomain_ids?: number[];
      page_ids?: number[];
      force_recapture?: boolean;
    }
  ) =>
    request<{ ok: boolean; queued_snapshots: number }>(`/scans/${scanId}/snapshots/start`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  pauseSnapshots: (scanId: string) =>
    request<{ ok: boolean }>(`/scans/${scanId}/snapshots/pause`, { method: 'POST' }),
  resumeSnapshots: (scanId: string) =>
    request<{ ok: boolean }>(`/scans/${scanId}/snapshots/resume`, { method: 'POST' }),
  stopSnapshots: (scanId: string) =>
    request<{ ok: boolean }>(`/scans/${scanId}/snapshots/stop`, { method: 'POST' }),
  retryFailedSnapshots: (scanId: string) =>
    request<{ ok: boolean; requeued_snapshots: number }>(
      `/scans/${scanId}/snapshots/retry-failed`,
      { method: 'POST' }
    ),

  compareSnapshots: (
    leftScanId: string,
    rightScanId: string,
    viewportName: string,
    search?: string
  ) => {
    const params = new URLSearchParams({
      left_scan_id: leftScanId,
      right_scan_id: rightScanId,
      viewport_name: viewportName,
    });
    if (search) params.set('search', search);
    return request<SnapshotCompareResult>(`/snapshots/compare?${params.toString()}`);
  },

  getSnapshotExportUrl: (
    scanId: string,
    fmt: 'zip' | 'pdf',
    opts?: { subdomainId?: number | null; pageId?: number | null; viewportName?: string }
  ) => {
    const params = new URLSearchParams();
    if (opts?.subdomainId != null) params.set('subdomain_id', String(opts.subdomainId));
    if (opts?.pageId != null) params.set('page_id', String(opts.pageId));
    if (opts?.viewportName && opts.viewportName !== 'all') params.set('viewport_name', opts.viewportName);
    const qs = params.toString();
    return `${API_BASE}/scans/${scanId}/snapshots/export/${fmt}${qs ? `?${qs}` : ''}`;
  },
};
