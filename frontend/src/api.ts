import type {
  ExportPreview,
  IntegrationStatus,
  PageDetail,
  PaginatedPages,
  Scan,
  ScanConfig,
  ScanLog,
  Subdomain,
} from './types';

const API_BASE = '/api';

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`${API_BASE}${path}`, {
      headers: { 'Content-Type': 'application/json', ...(init?.headers || {}) },
      ...init,
    });
  } catch {
    throw new Error(
      'Cannot reach Backend API (http://127.0.0.1:8000). Make sure uvicorn is running.'
    );
  }
  if (!res.ok) {
    const text = await res.text();
    if (res.status >= 500 && !text.trim()) {
      throw new Error(
        'Backend API unreachable on http://127.0.0.1:8000. Start it with: .\\.venv\\Scripts\\python -m uvicorn app.main:app --host 127.0.0.1 --port 8000'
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

  getLogs: (scanId: string) => request<ScanLog[]>(`/scans/${scanId}/logs`),

  previewExport: (scanId: string, subdomainIds?: number[], pageIds?: number[]) => {
    const params = new URLSearchParams();
    if (subdomainIds && subdomainIds.length > 0) params.set('subdomain_ids', subdomainIds.join(','));
    if (pageIds && pageIds.length > 0) params.set('page_ids', pageIds.join(','));
    const qs = params.toString();
    return request<ExportPreview>(`/scans/${scanId}/export/preview${qs ? `?${qs}` : ''}`);
  },

  getExportUrl: (
    scanId: string,
    fmt: 'pdf' | 'docx' | 'json' | 'csv',
    subdomainIds?: number[],
    pageIds?: number[]
  ) => {
    const params = new URLSearchParams();
    if (subdomainIds && subdomainIds.length > 0) params.set('subdomain_ids', subdomainIds.join(','));
    if (pageIds && pageIds.length > 0) params.set('page_ids', pageIds.join(','));
    const qs = params.toString();
    return `${API_BASE}/scans/${scanId}/export/${fmt}${qs ? `?${qs}` : ''}`;
  },
};
