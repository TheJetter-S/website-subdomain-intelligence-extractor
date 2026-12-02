import React, { useCallback, useEffect, useRef, useState } from 'react';
import {
  Activity,
  BarChart3,
  Camera,
  Code2,
  Download,
  FileSearch,
  FileText,
  Globe,
  History,
  LayoutDashboard,
  Moon,
  Pause,
  Play,
  Radar,
  RefreshCw,
  RotateCcw,
  Search,
  SlidersHorizontal,
  Square,
  Sun,
  Trash2,
} from 'lucide-react';
import { api } from './api';
import { ContentViewer } from './components/ContentViewer';
import { ElementExplorer } from './components/ElementExplorer';
import { ExportCenter } from './components/ExportCenter';
import { GlobalSearch } from './components/GlobalSearch';
import { HtmlIntelligence } from './components/HtmlIntelligence';
import { OverviewDashboard } from './components/OverviewDashboard';
import { PageExplorer } from './components/PageExplorer';
import { StatusBadge } from './components/StatusBadge';
import { SubdomainExplorer } from './components/SubdomainExplorer';
import { VisualSnapshots } from './components/VisualSnapshots';
import type {
  IntegrationStatus,
  PageDetail,
  PageSummary,
  PaginatedPages,
  Scan,
  ScanConfig,
  ScanLog,
  Subdomain,
} from './types';

type TabKey =
  | 'overview'
  | 'html_intel'
  | 'snapshots'
  | 'subdomains'
  | 'pages'
  | 'elements'
  | 'search'
  | 'viewer'
  | 'export';

const DEFAULT_CONFIG: ScanConfig = {
  max_depth: 3,
  max_pages_per_subdomain: 150,
  max_total_pages: 1000,
  rate_limit_rps: 2.0,
  concurrency: 4,
  timeout_seconds: 20,
  use_playwright: true,
  respect_robots: true,
  enable_crtsh: true,
  enable_dns_bruteforce: true,
  enable_search_discovery: true,
  enable_api_sources: true,
  enable_cli_tools: true,
  capture_snapshots: true,
  snapshot_viewports: ['desktop'],
  snapshot_image_format: 'png',
  snapshot_quality: 92,
  snapshot_optimize_png: true,
  snapshot_concurrency: 2,
};

const ACTIVE_STATUSES = new Set(['queued', 'discovering', 'validating', 'crawling']);

export default function App() {
  const [darkMode, setDarkMode] = useState<boolean>(() => {
    const saved = localStorage.getItem('webintel_theme');
    return saved ? saved === 'dark' : true;
  });

  const [targetUrl, setTargetUrl] = useState('');
  const [config, setConfig] = useState<ScanConfig>(DEFAULT_CONFIG);
  const [showConfig, setShowConfig] = useState(false);
  const [startingScan, setStartingScan] = useState(false);
  const [errorBanner, setErrorBanner] = useState<string | null>(null);

  const [integrations, setIntegrations] = useState<IntegrationStatus | null>(null);
  const [backendOffline, setBackendOffline] = useState(false);
  const [scans, setScans] = useState<Scan[]>([]);
  const [activeScanId, setActiveScanId] = useState<string | null>(null);
  const [activeScan, setActiveScan] = useState<Scan | null>(null);

  const [activeTab, setActiveTab] = useState<TabKey>('overview');
  const [subdomains, setSubdomains] = useState<Subdomain[]>([]);
  const [selectedSubdomainIds, setSelectedSubdomainIds] = useState<number[]>([]);

  const [pagesData, setPagesData] = useState<PaginatedPages>({
    items: [],
    total: 0,
    page: 1,
    page_size: 25,
    total_pages: 1,
  });
  const [pageSubdomainFilter, setPageSubdomainFilter] = useState<number | null>(null);
  const [pageStatusFilter, setPageStatusFilter] = useState<string>('all');
  const [pageSearch, setPageSearch] = useState('');
  const [pageSortBy, setPageSortBy] = useState('id');
  const [pageSortDir, setPageSortDir] = useState<'asc' | 'desc'>('asc');
  const [pageNum, setPageNum] = useState(1);
  const [selectedPageIds, setSelectedPageIds] = useState<number[]>([]);

  const [selectedPageDetail, setSelectedPageDetail] = useState<PageDetail | null>(null);
  const [loadingPageDetail, setLoadingPageDetail] = useState(false);
  const [logs, setLogs] = useState<ScanLog[]>([]);
  const [elementFilterTag, setElementFilterTag] = useState<string>('all');
  const [elementFilterSubId, setElementFilterSubId] = useState<number | null>(null);
  const [elementFilterPageId, setElementFilterPageId] = useState<number | null>(null);
  const [adminToken, setAdminToken] = useState<string>(
    () => localStorage.getItem('webintel_admin_token') || ''
  );

  const sseRef = useRef<EventSource | null>(null);

  useEffect(() => {
    const root = document.documentElement;
    if (darkMode) {
      root.classList.add('dark');
      localStorage.setItem('webintel_theme', 'dark');
    } else {
      root.classList.remove('dark');
      localStorage.setItem('webintel_theme', 'light');
    }
  }, [darkMode]);

  const loadScanHistory = useCallback(async () => {
    try {
      const list = await api.listScans();
      setScans(list);
      if (!activeScanId && list.length > 0) {
        setActiveScanId(list[0].id);
        setActiveScan(list[0]);
      }
    } catch {
      // ignore initial load error if backend still starting
    }
  }, [activeScanId]);

  useEffect(() => {
    api
      .health()
      .then((res) => {
        setIntegrations(res);
        setBackendOffline(false);
      })
      .catch(() => {
        setBackendOffline(true);
      });
    loadScanHistory();
  }, [loadScanHistory]);

  const refreshSubdomainsAndLogs = useCallback(async (scanId: string) => {
    try {
      const [subs, logRows] = await Promise.all([
        api.listSubdomains(scanId),
        api.getLogs(scanId),
      ]);
      setSubdomains(subs);
      setLogs(logRows);
    } catch {
      // ignore transient error
    }
  }, []);

  const refreshPages = useCallback(async (scanId: string) => {
    try {
      const res = await api.listPages(scanId, {
        subdomainId: pageSubdomainFilter,
        status: pageStatusFilter,
        search: pageSearch,
        sortBy: pageSortBy,
        sortDir: pageSortDir,
        page: pageNum,
        pageSize: 25,
      });
      setPagesData(res);
    } catch {
      // ignore transient error
    }
  }, [pageSubdomainFilter, pageStatusFilter, pageSearch, pageSortBy, pageSortDir, pageNum]);

  const refreshActiveScan = useCallback(async () => {
    if (!activeScanId) return;
    try {
      const updated = await api.getScan(activeScanId);
      setActiveScan(updated);
      setScans((prev) => prev.map((s) => (s.id === updated.id ? updated : s)));
      refreshSubdomainsAndLogs(activeScanId);
      refreshPages(activeScanId);
    } catch {
      // ignore transient error
    }
  }, [activeScanId, refreshSubdomainsAndLogs, refreshPages]);

  useEffect(() => {
    if (!activeScanId) return;
    api.getScan(activeScanId).then(setActiveScan).catch(() => {});
    refreshSubdomainsAndLogs(activeScanId);
    refreshPages(activeScanId);
  }, [activeScanId, refreshSubdomainsAndLogs, refreshPages]);

  // SSE live updates while active (with automatic polling fallback on disconnect / ECONNRESET)
  useEffect(() => {
    if (sseRef.current) {
      sseRef.current.close();
      sseRef.current = null;
    }
    const snapBusy =
      activeScan?.snapshot_status === 'capturing' || activeScan?.snapshot_status === 'queued';
    if (!activeScanId || !activeScan || (!ACTIVE_STATUSES.has(activeScan.status) && !snapBusy)) {
      return;
    }

    let cancelled = false;
    let pollTimer: number | null = null;
    let retryTimer: number | null = null;

    const startPollingFallback = () => {
      if (pollTimer !== null || cancelled) return;
      pollTimer = window.setInterval(async () => {
        if (cancelled) return;
        try {
          const updated = await api.getScan(activeScanId);
          setActiveScan(updated);
          setScans((prev) => prev.map((s) => (s.id === updated.id ? updated : s)));
          refreshSubdomainsAndLogs(activeScanId);
          refreshPages(activeScanId);
        } catch {
          // keep polling until backend recovers or effect unmounts
        }
      }, 2500);
    };

    const connectSse = () => {
      if (cancelled) return;
      const es = new EventSource(`/api/scans/${activeScanId}/events`);
      sseRef.current = es;

      es.addEventListener('progress', (ev) => {
        try {
          const parsed = JSON.parse((ev as MessageEvent).data);
          if (parsed.scan) {
            setActiveScan(parsed.scan);
            setScans((prev) =>
              prev.map((s) => (s.id === parsed.scan.id ? parsed.scan : s))
            );
          }
          if (parsed.logs) {
            setLogs(parsed.logs);
          }
          refreshSubdomainsAndLogs(activeScanId);
          refreshPages(activeScanId);
        } catch {
          // ignore parse error
        }
      });

      es.onerror = () => {
        es.close();
        if (sseRef.current === es) sseRef.current = null;
        startPollingFallback();
        if (!cancelled && retryTimer === null) {
          retryTimer = window.setTimeout(() => {
            retryTimer = null;
            connectSse();
          }, 4000);
        }
      };
    };

    connectSse();

    return () => {
      cancelled = true;
      if (pollTimer !== null) window.clearInterval(pollTimer);
      if (retryTimer !== null) window.clearTimeout(retryTimer);
      if (sseRef.current) {
        sseRef.current.close();
        sseRef.current = null;
      }
    };
  }, [activeScanId, activeScan?.status, activeScan?.snapshot_status, refreshSubdomainsAndLogs, refreshPages]);

  const handleStartScan = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!targetUrl.trim()) return;
    setErrorBanner(null);
    setStartingScan(true);
    try {
      const created = await api.createScan(targetUrl.trim(), config);
      setScans((prev) => [created, ...prev]);
      setActiveScanId(created.id);
      setActiveScan(created);
      setSelectedSubdomainIds([]);
      setSelectedPageIds([]);
      setPageSubdomainFilter(null);
      setSelectedPageDetail(null);
      setActiveTab('overview');
      setShowConfig(false);
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : 'Failed to start scan');
    } finally {
      setStartingScan(false);
    }
  };

  const handleSelectScan = (scan: Scan) => {
    setActiveScanId(scan.id);
    setActiveScan(scan);
    setSelectedSubdomainIds([]);
    setSelectedPageIds([]);
    setPageSubdomainFilter(null);
    setPageNum(1);
    setSelectedPageDetail(null);
  };

  const handleDeleteScan = async (scanId: string, e: React.MouseEvent) => {
    e.stopPropagation();
    await api.deleteScan(scanId);
    const remaining = scans.filter((s) => s.id !== scanId);
    setScans(remaining);
    if (activeScanId === scanId) {
      setActiveScanId(remaining[0]?.id ?? null);
      setActiveScan(remaining[0] ?? null);
    }
  };

  const handleOpenPageById = async (pageId: number) => {
    if (!activeScanId) return;
    setActiveTab('viewer');
    setLoadingPageDetail(true);
    try {
      const detail = await api.getPageDetail(activeScanId, pageId);
      setSelectedPageDetail(detail);
    } finally {
      setLoadingPageDetail(false);
    }
  };

  const handleOpenPage = async (page: PageSummary) => {
    await handleOpenPageById(page.id);
  };

  const handleControlAction = async (
    action: 'pause' | 'resume' | 'stop' | 'retry'
  ) => {
    if (!activeScanId) return;
    if (action === 'pause') await api.pauseScan(activeScanId);
    if (action === 'resume') await api.resumeScan(activeScanId);
    if (action === 'stop') await api.stopScan(activeScanId);
    if (action === 'retry') await api.retryFailed(activeScanId);
    const updated = await api.getScan(activeScanId);
    setActiveScan(updated);
    setScans((prev) => prev.map((s) => (s.id === updated.id ? updated : s)));
  };

  const handleRescanSelectedSubdomains = async () => {
    if (!activeScanId || selectedSubdomainIds.length === 0) return;
    await api.rescanSubdomains(activeScanId, selectedSubdomainIds);
    const updated = await api.getScan(activeScanId);
    setActiveScan(updated);
    setActiveTab('overview');
  };

  const isRunning = activeScan ? ACTIVE_STATUSES.has(activeScan.status) : false;

  return (
    <div className="flex min-h-screen flex-col bg-slate-50 text-slate-900 dark:bg-slate-950 dark:text-slate-100">
      {/* Top Enterprise Header */}
      <header className="sticky top-0 z-30 border-b border-slate-200 bg-white/90 backdrop-blur dark:border-slate-800/90 dark:bg-slate-950/90">
        <div className="flex flex-wrap items-center justify-between gap-4 px-5 py-3">
          <div className="flex items-center gap-3">
            <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-gradient-to-br from-cyan-500 to-blue-600 text-white shadow-sm">
              <Radar className="h-5 w-5" />
            </div>
            <div>
              <div className="flex items-center gap-2">
                <h1 className="text-sm font-bold tracking-tight text-slate-900 dark:text-white">
                  WebIntel Extractor
                </h1>
                <span className="rounded bg-cyan-500/15 px-1.5 py-0.5 font-mono text-[10px] font-semibold text-cyan-600 dark:text-cyan-400">
                  ENTERPRISE
                </span>
              </div>
              <p className="text-[11px] text-slate-500 dark:text-slate-400">
                Automated Subdomain Discovery, Full-Site Crawling &amp; Report Intelligence
              </p>
            </div>
          </div>

          {/* Target URL Launcher */}
          <form onSubmit={handleStartScan} className="relative flex flex-1 max-w-2xl items-center gap-2">
            <div className="relative flex-1">
              <Globe className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-slate-400" />
              <input
                type="text"
                value={targetUrl}
                onChange={(e) => setTargetUrl(e.target.value)}
                placeholder="Enter authorized website URL (e.g., https://example.com)"
                className="w-full rounded-lg border border-slate-300 bg-white py-2 pl-9 pr-3 text-sm text-slate-900 placeholder:text-slate-400 focus:border-cyan-500 focus:outline-none dark:border-slate-700 dark:bg-slate-900 dark:text-white"
              />
            </div>
            <button
              type="button"
              onClick={() => setShowConfig((v) => !v)}
              className={`inline-flex items-center gap-1.5 rounded-lg border px-3 py-2 text-xs font-medium transition ${
                showConfig
                  ? 'border-cyan-500 bg-cyan-500/10 text-cyan-600 dark:text-cyan-400'
                  : 'border-slate-300 text-slate-700 hover:bg-slate-100 dark:border-slate-700 dark:text-slate-300 dark:hover:bg-slate-900'
              }`}
            >
              <SlidersHorizontal className="h-3.5 w-3.5" />
              Options
            </button>
            <button
              type="submit"
              disabled={startingScan || !targetUrl.trim()}
              className="inline-flex items-center gap-1.5 rounded-lg bg-cyan-600 px-4 py-2 text-xs font-semibold text-white shadow-sm transition hover:bg-cyan-500 disabled:opacity-50"
            >
              <Play className="h-3.5 w-3.5" />
              {startingScan ? 'Launching...' : 'Start Scan'}
            </button>

            {/* Advanced Crawler & Discovery Config Popover */}
            {showConfig && (
              <div className="absolute right-0 top-12 z-40 w-full max-w-lg rounded-xl border border-slate-200 bg-white p-5 shadow-xl dark:border-slate-800 dark:bg-slate-900">
                <div className="mb-3 flex items-center justify-between">
                  <span className="text-xs font-semibold uppercase tracking-wider text-slate-500">
                    Scan &amp; Discovery Configuration
                  </span>
                  <button
                    type="button"
                    onClick={() => setShowConfig(false)}
                    className="text-xs text-slate-400 hover:text-slate-200"
                  >
                    Close
                  </button>
                </div>
                <div className="grid grid-cols-2 gap-3 text-xs">
                  <label className="space-y-1">
                    <span className="text-slate-500 dark:text-slate-400">Max Crawl Depth</span>
                    <input
                      type="number"
                      min={0}
                      max={10}
                      value={config.max_depth}
                      onChange={(e) => setConfig({ ...config, max_depth: Number(e.target.value) })}
                      className="w-full rounded border border-slate-300 bg-transparent px-2.5 py-1.5 dark:border-slate-700"
                    />
                  </label>
                  <label className="space-y-1">
                    <span className="text-slate-500 dark:text-slate-400">Max Pages / Subdomain</span>
                    <input
                      type="number"
                      min={1}
                      max={5000}
                      value={config.max_pages_per_subdomain}
                      onChange={(e) =>
                        setConfig({ ...config, max_pages_per_subdomain: Number(e.target.value) })
                      }
                      className="w-full rounded border border-slate-300 bg-transparent px-2.5 py-1.5 dark:border-slate-700"
                    />
                  </label>
                  <label className="space-y-1">
                    <span className="text-slate-500 dark:text-slate-400">Max Total Pages</span>
                    <input
                      type="number"
                      min={1}
                      max={20000}
                      value={config.max_total_pages}
                      onChange={(e) =>
                        setConfig({ ...config, max_total_pages: Number(e.target.value) })
                      }
                      className="w-full rounded border border-slate-300 bg-transparent px-2.5 py-1.5 dark:border-slate-700"
                    />
                  </label>
                  <label className="space-y-1">
                    <span className="text-slate-500 dark:text-slate-400">Rate Limit (req/s)</span>
                    <input
                      type="number"
                      step="0.5"
                      min={0.1}
                      max={20}
                      value={config.rate_limit_rps}
                      onChange={(e) =>
                        setConfig({ ...config, rate_limit_rps: Number(e.target.value) })
                      }
                      className="w-full rounded border border-slate-300 bg-transparent px-2.5 py-1.5 dark:border-slate-700"
                    />
                  </label>
                  <label className="space-y-1">
                    <span className="text-slate-500 dark:text-slate-400">Concurrency</span>
                    <input
                      type="number"
                      min={1}
                      max={16}
                      value={config.concurrency}
                      onChange={(e) =>
                        setConfig({ ...config, concurrency: Number(e.target.value) })
                      }
                      className="w-full rounded border border-slate-300 bg-transparent px-2.5 py-1.5 dark:border-slate-700"
                    />
                  </label>
                  <label className="space-y-1">
                    <span className="text-slate-500 dark:text-slate-400">Timeout (seconds)</span>
                    <input
                      type="number"
                      min={5}
                      max={90}
                      value={config.timeout_seconds}
                      onChange={(e) =>
                        setConfig({ ...config, timeout_seconds: Number(e.target.value) })
                      }
                      className="w-full rounded border border-slate-300 bg-transparent px-2.5 py-1.5 dark:border-slate-700"
                    />
                  </label>
                </div>

                <div className="mt-4 grid grid-cols-2 gap-2 border-t border-slate-200 pt-3 text-xs dark:border-slate-800">
                  {(
                    [
                      ['use_playwright', 'Playwright JS Rendering'],
                      ['respect_robots', 'Respect robots.txt'],
                      ['enable_crtsh', 'crt.sh Transparency'],
                      ['enable_dns_bruteforce', 'DNS Enumeration'],
                      ['enable_search_discovery', 'Search Engine Discovery'],
                      ['enable_api_sources', 'Passive DNS APIs'],
                    ] as const
                  ).map(([key, label]) => (
                    <label key={key} className="flex cursor-pointer items-center gap-2">
                      <input
                        type="checkbox"
                        checked={config[key]}
                        onChange={(e) => setConfig({ ...config, [key]: e.target.checked })}
                        className="rounded border-slate-300 dark:border-slate-700"
                      />
                      <span>{label}</span>
                    </label>
                  ))}
                </div>

                <div className="mt-3 space-y-2 border-t border-slate-200 pt-3 text-xs dark:border-slate-800">
                  <div className="flex items-center justify-between">
                    <label className="flex cursor-pointer items-center gap-2 font-medium">
                      <input
                        type="checkbox"
                        checked={config.capture_snapshots}
                        onChange={(e) =>
                          setConfig({ ...config, capture_snapshots: e.target.checked })
                        }
                        className="rounded border-slate-300 dark:border-slate-700"
                      />
                      <span>Capture Full-Page Visual Snapshots</span>
                    </label>
                    <select
                      value={config.snapshot_image_format}
                      onChange={(e) =>
                        setConfig({
                          ...config,
                          snapshot_image_format: e.target.value as 'png' | 'jpeg',
                        })
                      }
                      className="rounded border border-slate-300 bg-transparent px-2 py-1 font-mono text-[11px] dark:border-slate-700"
                    >
                      <option value="png">PNG</option>
                      <option value="jpeg">JPEG</option>
                    </select>
                  </div>
                  {config.capture_snapshots && (
                    <div className="flex flex-wrap gap-2">
                      {(
                        [
                          ['desktop', 'Desktop 1920×1080'],
                          ['laptop', 'Laptop 1366×768'],
                          ['tablet', 'Tablet 768×1024'],
                          ['mobile', 'Mobile 390×844'],
                        ] as const
                      ).map(([vp, lbl]) => {
                        const checked = config.snapshot_viewports.includes(vp);
                        return (
                          <label key={vp} className="flex cursor-pointer items-center gap-1.5 text-[11px]">
                            <input
                              type="checkbox"
                              checked={checked}
                              onChange={() => {
                                const next = checked
                                  ? config.snapshot_viewports.filter((x) => x !== vp)
                                  : [...config.snapshot_viewports, vp];
                                setConfig({
                                  ...config,
                                  snapshot_viewports: next.length > 0 ? next : ['desktop'],
                                });
                              }}
                              className="rounded border-slate-300 dark:border-slate-700"
                            />
                            <span>{lbl}</span>
                          </label>
                        );
                      })}
                    </div>
                  )}
                </div>

                {integrations?.auth_required && (
                  <div className="mt-3 border-t border-slate-200 pt-3 text-xs dark:border-slate-800">
                    <label className="block space-y-1">
                      <span className="text-slate-500 dark:text-slate-400">
                        Admin API Token (required for scan management)
                      </span>
                      <input
                        type="password"
                        value={adminToken}
                        onChange={(e) => {
                          setAdminToken(e.target.value);
                          localStorage.setItem('webintel_admin_token', e.target.value);
                        }}
                        placeholder="Enter WEBINTEL_ADMIN_TOKEN..."
                        className="w-full rounded border border-slate-300 bg-transparent px-2.5 py-1.5 font-mono dark:border-slate-700"
                      />
                    </label>
                  </div>
                )}
              </div>
            )}
          </form>

          <div className="flex items-center gap-2">
            {integrations && (
              <div className="hidden items-center gap-1.5 text-[11px] text-slate-500 xl:flex">
                <span
                  className={`rounded-full px-2 py-0.5 ${
                    integrations.playwright_available
                      ? 'bg-emerald-500/10 text-emerald-500'
                      : 'bg-slate-500/10 text-slate-400'
                  }`}
                >
                  Playwright {integrations.playwright_available ? 'Ready' : 'Off'}
                </span>
                {integrations.ssrf_protection_enabled && (
                  <span className="rounded-full bg-emerald-500/10 px-2 py-0.5 text-emerald-500">
                    SSRF Guard
                  </span>
                )}
                {integrations.securitytrails_configured && (
                  <span className="rounded-full bg-cyan-500/10 px-2 py-0.5 text-cyan-500">
                    SecurityTrails
                  </span>
                )}
                {integrations.virustotal_configured && (
                  <span className="rounded-full bg-cyan-500/10 px-2 py-0.5 text-cyan-500">
                    VirusTotal
                  </span>
                )}
              </div>
            )}
            <button
              type="button"
              onClick={() => setDarkMode((d) => !d)}
              className="rounded-lg border border-slate-200 p-2 text-slate-600 transition hover:bg-slate-100 dark:border-slate-800 dark:text-slate-300 dark:hover:bg-slate-900"
              title="Toggle theme"
            >
              {darkMode ? <Sun className="h-4 w-4" /> : <Moon className="h-4 w-4" />}
            </button>
          </div>
        </div>
        {backendOffline && (
          <div className="border-t border-amber-500/30 bg-amber-500/10 px-5 py-2 text-xs text-amber-600 dark:text-amber-300">
            Backend API service is currently unreachable at <code className="font-mono">/api</code>.
            For local standalone dev, start uvicorn in <code className="font-mono">backend\</code>{' '}
            or run <code className="font-mono">vercel dev</code> from the repo root.
          </div>
        )}
        {errorBanner && (
          <div className="border-t border-rose-500/30 bg-rose-500/10 px-5 py-2 text-xs text-rose-500">
            {errorBanner}
          </div>
        )}
      </header>

      <div className="flex flex-1 overflow-hidden">
        {/* Left Navigation & Scan History Sidebar */}
        <aside className="flex w-64 shrink-0 flex-col border-r border-slate-200 bg-white dark:border-slate-800/90 dark:bg-slate-950">
          <nav className="space-y-1 p-3">
            {(
              [
                ['overview', 'Overview Dashboard', LayoutDashboard],
                ['html_intel', `HTML Intelligence (${(activeScan?.stats.total_html_elements ?? 0).toLocaleString()})`, BarChart3],
                ['snapshots', `Visual Snapshots (${activeScan?.stats.total_snapshots_captured ?? 0})`, Camera],
                ['subdomains', `Subdomain Explorer (${subdomains.length})`, Globe],
                ['pages', `Page Explorer (${activeScan?.stats.total_pages_discovered ?? 0})`, FileText],
                ['elements', 'Element Explorer', Code2],
                ['search', 'Global Search', Search],
                ['viewer', 'Content Viewer', FileSearch],
                ['export', 'Export & Reports', Download],
              ] as const
            ).map(([key, label, Icon]) => (
              <button
                key={key}
                type="button"
                onClick={() => setActiveTab(key)}
                className={`flex w-full items-center gap-2.5 rounded-lg px-3 py-2 text-left text-xs font-medium transition ${
                  activeTab === key
                    ? 'bg-cyan-600/15 text-cyan-600 dark:text-cyan-400'
                    : 'text-slate-600 hover:bg-slate-100 dark:text-slate-400 dark:hover:bg-slate-900 dark:hover:text-slate-200'
                }`}
              >
                <Icon className="h-4 w-4 shrink-0" />
                <span className="truncate">{label}</span>
              </button>
            ))}
          </nav>

          <div className="mt-2 flex items-center gap-2 border-t border-slate-200 px-4 py-2.5 text-[11px] font-semibold uppercase tracking-wider text-slate-400 dark:border-slate-800">
            <History className="h-3.5 w-3.5" />
            <span>Scan History ({scans.length})</span>
          </div>

          <div className="flex-1 space-y-1 overflow-y-auto px-3 pb-4">
            {scans.length === 0 ? (
              <div className="px-2 py-4 text-xs text-slate-400">
                No scans yet. Enter a URL above to begin.
              </div>
            ) : (
              scans.map((s) => (
                <div
                  key={s.id}
                  onClick={() => handleSelectScan(s)}
                  className={`group flex cursor-pointer items-center justify-between rounded-lg border px-2.5 py-2 transition ${
                    s.id === activeScanId
                      ? 'border-cyan-500/40 bg-cyan-500/10'
                      : 'border-transparent hover:bg-slate-100 dark:hover:bg-slate-900'
                  }`}
                >
                  <div className="min-w-0 flex-1">
                    <div className="truncate font-mono text-xs font-medium text-slate-900 dark:text-slate-100">
                      {s.root_domain}
                    </div>
                    <div className="mt-0.5 flex items-center gap-2 text-[10px] text-slate-500">
                      <span className="capitalize">{s.status}</span>
                      <span>·</span>
                      <span>{s.stats.total_pages_crawled} pages</span>
                    </div>
                  </div>
                  <button
                    type="button"
                    onClick={(e) => handleDeleteScan(s.id, e)}
                    className="rounded p-1 text-slate-400 opacity-0 transition hover:bg-rose-500/10 hover:text-rose-500 group-hover:opacity-100"
                    title="Delete scan"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                </div>
              ))
            )}
          </div>
        </aside>

        {/* Main Workspace */}
        <main className="flex-1 overflow-y-auto p-6">
          {!activeScan ? (
            <div className="mx-auto mt-16 max-w-xl text-center">
              <div className="mx-auto flex h-14 w-14 items-center justify-center rounded-2xl bg-cyan-500/15 text-cyan-500">
                <Radar className="h-7 w-7" />
              </div>
              <h2 className="mt-4 text-xl font-semibold text-slate-900 dark:text-white">
                Launch Your First Intelligence Scan
              </h2>
              <p className="mt-2 text-sm text-slate-500 dark:text-slate-400">
                Enter an authorized domain URL above. WebIntel will automatically discover
                subdomains via Certificate Transparency, DNS enumeration, and search engines,
                validate accessibility, crawl internal &amp; JS-rendered pages, and build
                un-truncated PDF and Word reports.
              </p>
            </div>
          ) : (
            <div className="mx-auto max-w-7xl space-y-6">
              {/* Live Scan Control & Telemetry Bar */}
              <div className="rounded-xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900/90">
                <div className="flex flex-wrap items-center justify-between gap-4">
                  <div className="min-w-0 space-y-1">
                    <div className="flex flex-wrap items-center gap-2.5">
                      <span className="font-mono text-base font-bold text-slate-900 dark:text-white">
                        {activeScan.root_domain}
                      </span>
                      <StatusBadge status={activeScan.status} />
                      <span className="text-xs text-slate-500 dark:text-slate-400">
                        {activeScan.target_url}
                      </span>
                    </div>
                    {isRunning && (activeScan.current_subdomain || activeScan.current_page_url) && (
                      <div className="flex items-center gap-2 font-mono text-xs text-cyan-600 dark:text-cyan-400">
                        <Activity className="h-3.5 w-3.5 animate-pulse shrink-0" />
                        <span className="truncate">
                          Processing: {activeScan.current_subdomain || ''}{' '}
                          {activeScan.current_page_url ? `→ ${activeScan.current_page_url}` : ''}
                        </span>
                      </div>
                    )}
                  </div>

                  {/* Lifecycle Controls */}
                  <div className="flex flex-wrap items-center gap-2">
                    {isRunning && (
                      <button
                        type="button"
                        onClick={() => handleControlAction('pause')}
                        className="inline-flex items-center gap-1.5 rounded-lg border border-amber-500/40 bg-amber-500/10 px-3 py-1.5 text-xs font-medium text-amber-600 hover:bg-amber-500/20 dark:text-amber-400"
                      >
                        <Pause className="h-3.5 w-3.5" /> Pause
                      </button>
                    )}
                    {(activeScan.status === 'paused' || activeScan.status === 'stopped') && (
                      <button
                        type="button"
                        onClick={() => handleControlAction('resume')}
                        className="inline-flex items-center gap-1.5 rounded-lg border border-emerald-500/40 bg-emerald-500/10 px-3 py-1.5 text-xs font-medium text-emerald-600 hover:bg-emerald-500/20 dark:text-emerald-400"
                      >
                        <Play className="h-3.5 w-3.5" /> Resume
                      </button>
                    )}
                    {(isRunning || activeScan.status === 'paused') && (
                      <button
                        type="button"
                        onClick={() => handleControlAction('stop')}
                        className="inline-flex items-center gap-1.5 rounded-lg border border-rose-500/40 bg-rose-500/10 px-3 py-1.5 text-xs font-medium text-rose-600 hover:bg-rose-500/20 dark:text-rose-400"
                      >
                        <Square className="h-3.5 w-3.5" /> Stop
                      </button>
                    )}
                    {activeScan.stats.total_pages_failed > 0 && !isRunning && (
                      <button
                        type="button"
                        onClick={() => handleControlAction('retry')}
                        className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-100 dark:border-slate-700 dark:text-slate-300 dark:hover:bg-slate-800"
                      >
                        <RotateCcw className="h-3.5 w-3.5" /> Retry Failed (
                        {activeScan.stats.total_pages_failed})
                      </button>
                    )}
                    <button
                      type="button"
                      onClick={() => {
                        refreshSubdomainsAndLogs(activeScan.id);
                        refreshPages(activeScan.id);
                        api.getScan(activeScan.id).then(setActiveScan).catch(() => {});
                      }}
                      className="inline-flex items-center gap-1 rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs text-slate-600 hover:bg-slate-100 dark:border-slate-800 dark:text-slate-300 dark:hover:bg-slate-800"
                      title="Refresh data"
                    >
                      <RefreshCw className="h-3.5 w-3.5" />
                    </button>
                    <button
                      type="button"
                      onClick={() => setActiveTab('export')}
                      className="inline-flex items-center gap-1.5 rounded-lg bg-slate-900 px-3 py-1.5 text-xs font-medium text-white hover:bg-slate-800 dark:bg-cyan-600 dark:hover:bg-cyan-500"
                    >
                      <Download className="h-3.5 w-3.5" /> Download Results
                    </button>
                  </div>
                </div>

                {/* Progress Bar */}
                <div className="mt-3 h-1.5 w-full overflow-hidden rounded-full bg-slate-200 dark:bg-slate-800">
                  <div
                    className="h-full rounded-full bg-gradient-to-r from-cyan-500 to-blue-500 transition-all duration-300"
                    style={{ width: `${activeScan.stats.completion_percentage}%` }}
                  />
                </div>
              </div>

              {/* Active View */}
              {activeTab === 'overview' && (
                <OverviewDashboard
                  scan={activeScan}
                  subdomains={subdomains}
                  logs={logs}
                  onNavigateTab={(t) => setActiveTab(t)}
                />
              )}

              {activeTab === 'html_intel' && (
                <HtmlIntelligence
                  scanId={activeScan.id}
                  subdomains={subdomains}
                  onSelectTagInExplorer={(tag, subId) => {
                    setElementFilterTag(tag);
                    setElementFilterSubId(subId);
                    setElementFilterPageId(null);
                    setActiveTab('elements');
                  }}
                />
              )}

              {activeTab === 'snapshots' && (
                <VisualSnapshots
                  scan={activeScan}
                  allScans={scans}
                  subdomains={subdomains}
                  onOpenPageInViewer={handleOpenPageById}
                  onRefreshScan={refreshActiveScan}
                />
              )}

              {activeTab === 'elements' && (
                <ElementExplorer
                  scanId={activeScan.id}
                  subdomains={subdomains}
                  initialTag={elementFilterTag}
                  initialSubdomainId={elementFilterSubId}
                  initialPageId={elementFilterPageId}
                  onOpenPageInViewer={handleOpenPageById}
                />
              )}

              {activeTab === 'search' && (
                <GlobalSearch
                  scanId={activeScan.id}
                  subdomains={subdomains}
                  onOpenInViewer={handleOpenPageById}
                  onInspectInElements={(tag, pgId) => {
                    setElementFilterTag(tag);
                    setElementFilterSubId(null);
                    setElementFilterPageId(pgId);
                    setActiveTab('elements');
                  }}
                />
              )}

              {activeTab === 'subdomains' && (
                <SubdomainExplorer
                  subdomains={subdomains}
                  selectedSubdomainIds={selectedSubdomainIds}
                  onToggleSelect={(id) =>
                    setSelectedSubdomainIds((prev) =>
                      prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]
                    )
                  }
                  onSelectAll={setSelectedSubdomainIds}
                  onOpenSubdomainPages={(subId) => {
                    setPageSubdomainFilter(subId);
                    setPageNum(1);
                    setActiveTab('pages');
                  }}
                  onRescanSelected={handleRescanSelectedSubdomains}
                  onExportSelected={() => setActiveTab('export')}
                />
              )}

              {activeTab === 'pages' && (
                <PageExplorer
                  data={pagesData}
                  subdomains={subdomains}
                  subdomainFilter={pageSubdomainFilter}
                  statusFilter={pageStatusFilter}
                  search={pageSearch}
                  sortBy={pageSortBy}
                  sortDir={pageSortDir}
                  selectedPageIds={selectedPageIds}
                  onSubdomainFilterChange={(id) => {
                    setPageSubdomainFilter(id);
                    setPageNum(1);
                  }}
                  onStatusFilterChange={(st) => {
                    setPageStatusFilter(st);
                    setPageNum(1);
                  }}
                  onSearchChange={(q) => {
                    setPageSearch(q);
                    setPageNum(1);
                  }}
                  onSortChange={(col) => {
                    if (pageSortBy === col) {
                      setPageSortDir((d) => (d === 'asc' ? 'desc' : 'asc'));
                    } else {
                      setPageSortBy(col);
                      setPageSortDir('desc');
                    }
                    setPageNum(1);
                  }}
                  onPageChange={setPageNum}
                  onToggleSelectPage={(id) =>
                    setSelectedPageIds((prev) =>
                      prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]
                    )
                  }
                  onSelectAllVisible={(ids) => setSelectedPageIds(ids)}
                  onOpenPage={handleOpenPage}
                  onExportSelected={() => setActiveTab('export')}
                />
              )}

              {activeTab === 'viewer' && (
                <ContentViewer
                  page={selectedPageDetail}
                  loading={loadingPageDetail}
                  onBack={() => setActiveTab('pages')}
                  onInspectPageElements={(pgId) => {
                    setElementFilterTag('all');
                    setElementFilterSubId(null);
                    setElementFilterPageId(pgId);
                    setActiveTab('elements');
                  }}
                  onOpenSnapshots={() => setActiveTab('snapshots')}
                />
              )}

              {activeTab === 'export' && (
                <ExportCenter
                  scanId={activeScan.id}
                  selectedSubdomainIds={selectedSubdomainIds}
                  selectedPageIds={selectedPageIds}
                />
              )}
            </div>
          )}
        </main>
      </div>
    </div>
  );
}
