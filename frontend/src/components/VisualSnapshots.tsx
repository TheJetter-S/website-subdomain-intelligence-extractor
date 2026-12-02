import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  Camera,
  ChevronLeft,
  ChevronRight,
  Columns2,
  Download,
  ExternalLink,
  FileArchive,
  FileText,
  GitCompare,
  Laptop,
  Maximize2,
  Monitor,
  Pause,
  Play,
  RefreshCw,
  RotateCcw,
  Search,
  Smartphone,
  Square,
  Tablet,
  X,
} from 'lucide-react';
import { api } from '../api';
import type {
  PageSnapshotRecord,
  PaginatedSnapshots,
  Scan,
  SnapshotCompareItem,
  SnapshotCompareResult,
  SnapshotStats,
  Subdomain,
} from '../types';
import { StatusBadge } from './StatusBadge';

interface Props {
  scan: Scan;
  allScans: Scan[];
  subdomains: Subdomain[];
  onOpenPageInViewer: (pageId: number) => void;
  onRefreshScan?: () => void | Promise<void>;
}

const VIEWPORT_OPTIONS = [
  { key: 'desktop', label: 'Desktop', dims: '1920×1080', Icon: Monitor },
  { key: 'laptop', label: 'Laptop', dims: '1366×768', Icon: Laptop },
  { key: 'tablet', label: 'Tablet', dims: '768×1024', Icon: Tablet },
  { key: 'mobile', label: 'Mobile', dims: '390×844', Icon: Smartphone },
] as const;

function formatBytes(bytes: number): string {
  if (!bytes) return '0 KB';
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

export const VisualSnapshots: React.FC<Props> = ({
  scan,
  allScans,
  subdomains,
  onOpenPageInViewer,
  onRefreshScan,
}) => {
  const [subTab, setSubTab] = useState<'gallery' | 'viewport_compare' | 'scan_diff'>('gallery');
  const [stats, setStats] = useState<SnapshotStats | null>(null);
  const [snapshotsData, setSnapshotsData] = useState<PaginatedSnapshots>({
    items: [],
    total: 0,
    page: 1,
    page_size: 24,
    total_pages: 1,
  });

  // Filters
  const [subdomainId, setSubdomainId] = useState<number | null>(null);
  const [viewportFilter, setViewportFilter] = useState<string>('all');
  const [statusFilter, setStatusFilter] = useState<string>('all');
  const [search, setSearch] = useState('');
  const [pageNum, setPageNum] = useState(1);

  // Capture trigger options (Desktop 1920x1080 default; other viewports optional)
  const [selectedVps, setSelectedVps] = useState<string[]>(['desktop']);
  const [captureFmt, setCaptureFmt] = useState<'png' | 'jpeg'>('png');
  const [triggering, setTriggering] = useState(false);
  const [exporting, setExporting] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);

  // Fullscreen & Viewport Compare state
  const [fullscreenSnap, setFullscreenSnap] = useState<PageSnapshotRecord | null>(null);
  const [comparePageId, setComparePageId] = useState<number | null>(null);
  const [pageViewportShots, setPageViewportShots] = useState<PageSnapshotRecord[]>([]);

  // Before-and-After Scan Diff state
  const sameDomainScans = useMemo(
    () => allScans.filter((s) => s.root_domain === scan.root_domain),
    [allScans, scan.root_domain]
  );
  const [leftScanId, setLeftScanId] = useState<string>(() => {
    const others = allScans.filter((s) => s.root_domain === scan.root_domain && s.id !== scan.id);
    return others[0]?.id || scan.id;
  });
  const [rightScanId, setRightScanId] = useState<string>(scan.id);
  const [diffViewport, setDiffViewport] = useState<string>('desktop');
  const [diffSearch, setDiffSearch] = useState('');
  const [diffResult, setDiffResult] = useState<SnapshotCompareResult | null>(null);
  const [loadingDiff, setLoadingDiff] = useState(false);
  const [selectedDiffItem, setSelectedDiffItem] = useState<SnapshotCompareItem | null>(null);

  useEffect(() => {
    setRightScanId(scan.id);
    const prev = allScans.find((s) => s.root_domain === scan.root_domain && s.id !== scan.id);
    if (prev) setLeftScanId(prev.id);
  }, [scan.id, scan.root_domain, allScans]);

  const loadSnapshotData = useCallback(async () => {
    try {
      const [st, list] = await Promise.all([
        api.getSnapshotStats(scan.id),
        api.listSnapshots(scan.id, {
          subdomainId,
          viewportName: viewportFilter,
          status: statusFilter,
          search,
          page: pageNum,
          pageSize: 24,
        }),
      ]);
      setStats(st);
      setSnapshotsData(list);
    } catch {
      // ignore transient error
    }
  }, [scan.id, subdomainId, viewportFilter, statusFilter, search, pageNum]);

  useEffect(() => {
    loadSnapshotData();
  }, [loadSnapshotData, scan.stats.total_snapshots_captured, scan.snapshot_status]);

  useEffect(() => {
    if (comparePageId == null) return;
    api
      .listSnapshots(scan.id, { pageId: comparePageId, pageSize: 20 })
      .then((res) => setPageViewportShots(res.items))
      .catch(() => {});
  }, [scan.id, comparePageId]);

  const isCapturing =
    stats?.snapshot_status === 'capturing' ||
    stats?.snapshot_status === 'queued' ||
    scan.snapshot_status === 'capturing' ||
    scan.snapshot_status === 'queued' ||
    scan.current_phase === 'capturing_snapshots';

  useEffect(() => {
    if (!isCapturing && !triggering) return;
    const id = window.setInterval(() => {
      loadSnapshotData();
      onRefreshScan?.();
    }, 2000);
    return () => window.clearInterval(id);
  }, [isCapturing, triggering, loadSnapshotData, onRefreshScan]);

  const handleToggleVp = (vp: string) => {
    setSelectedVps((prev) =>
      prev.includes(vp)
        ? prev.length > 1
          ? prev.filter((x) => x !== vp)
          : prev
        : [...prev, vp]
    );
  };

  const handleStartCapture = async (forceRecapture = false) => {
    setActionError(null);
    setTriggering(true);
    try {
      await api.startSnapshots(scan.id, {
        viewports: selectedVps,
        image_format: captureFmt,
        subdomain_ids: subdomainId ? [subdomainId] : undefined,
        force_recapture: forceRecapture,
      });
      await loadSnapshotData();
      await onRefreshScan?.();
    } catch (err) {
      setActionError(err instanceof Error ? err.message : 'Failed to start snapshot capture');
    } finally {
      setTriggering(false);
    }
  };

  const handleSnapshotAction = async (fn: () => Promise<unknown>) => {
    setActionError(null);
    try {
      await fn();
      await loadSnapshotData();
      await onRefreshScan?.();
    } catch (err) {
      setActionError(err instanceof Error ? err.message : 'Snapshot action failed');
    }
  };

  const handleExport = async (fmt: 'zip' | 'pdf') => {
    setActionError(null);
    setExporting(fmt);
    try {
      const url = api.getSnapshotExportUrl(scan.id, fmt, {
        subdomainId,
        viewportName: viewportFilter,
      });
      const res = await fetch(url);
      if (!res.ok) throw new Error('Snapshot export failed');
      const blob = await res.blob();
      const a = document.createElement('a');
      const objUrl = URL.createObjectURL(blob);
      a.href = objUrl;
      a.download = `WebIntel_Snapshots_${scan.root_domain}.${fmt}`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(objUrl);
    } catch (err) {
      setActionError(err instanceof Error ? err.message : 'Snapshot export failed');
    } finally {
      setExporting(null);
    }
  };

  const runComparison = async () => {
    if (!leftScanId || !rightScanId) return;
    setLoadingDiff(true);
    try {
      const res = await api.compareSnapshots(leftScanId, rightScanId, diffViewport, diffSearch);
      setDiffResult(res);
      setSelectedDiffItem(res.items[0] ?? null);
    } finally {
      setLoadingDiff(false);
    }
  };

  const openDesktopVsMobile = (pageId: number) => {
    setComparePageId(pageId);
    setSubTab('viewport_compare');
  };

  return (
    <div className="space-y-6">
      {/* Section Header */}
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 className="text-base font-bold text-slate-900 dark:text-white">
            Website Visual Snapshots
          </h2>
          <p className="text-xs text-slate-500 dark:text-slate-400">
            Full-page visual capture, subdomain organization, comparison &amp; exports for{' '}
            <span className="font-mono text-cyan-600 dark:text-cyan-400">{scan.root_domain}</span>
          </p>
        </div>
        {subdomainId !== null && (
          <button
            type="button"
            onClick={() => setSubdomainId(null)}
            className="rounded-lg border border-cyan-500/30 bg-cyan-500/10 px-2.5 py-1 text-xs font-medium text-cyan-600 dark:text-cyan-400"
          >
            Filtered to 1 Subdomain · Clear
          </button>
        )}
      </div>

      {/* Snapshot Dashboard Metrics */}
      <div className="grid grid-cols-2 gap-px overflow-hidden rounded-xl border border-slate-200 bg-slate-200 dark:border-slate-800 dark:bg-slate-800 md:grid-cols-4 lg:grid-cols-8">
        <div className="bg-white p-3.5 dark:bg-slate-900/90">
          <div className="text-[11px] font-medium text-slate-500">Domains / Subs</div>
          <div className="mt-1 font-mono text-xl font-bold text-slate-900 dark:text-white">
            {stats?.total_subdomains ?? 0}
          </div>
          <div className="text-[10px] text-emerald-500">
            {stats?.accessible_subdomains ?? 0} accessible
          </div>
        </div>

        <div className="bg-white p-3.5 dark:bg-slate-900/90">
          <div className="text-[11px] font-medium text-slate-500">Pages Discovered</div>
          <div className="mt-1 font-mono text-xl font-bold text-slate-900 dark:text-white">
            {stats?.total_discovered_pages ?? 0}
          </div>
        </div>

        <div className="bg-white p-3.5 dark:bg-slate-900/90">
          <div className="text-[11px] font-medium text-slate-500">Pages Captured</div>
          <div className="mt-1 font-mono text-xl font-bold text-emerald-600 dark:text-emerald-400">
            {stats?.pages_captured ?? 0}
          </div>
        </div>

        <div className="bg-white p-3.5 dark:bg-slate-900/90">
          <div className="text-[11px] font-medium text-slate-500">Failed</div>
          <div className="mt-1 font-mono text-xl font-bold text-rose-500">
            {stats?.failed_snapshots ?? 0}
          </div>
        </div>

        <div className="bg-white p-3.5 dark:bg-slate-900/90">
          <div className="text-[11px] font-medium text-slate-500">Pending</div>
          <div className="mt-1 font-mono text-xl font-bold text-amber-500">
            {stats?.pending_snapshots ?? 0}
          </div>
        </div>

        <div className="bg-white p-3.5 dark:bg-slate-900/90">
          <div className="text-[11px] font-medium text-slate-500">Screenshots</div>
          <div className="mt-1 font-mono text-xl font-bold text-cyan-600 dark:text-cyan-400">
            {stats?.total_screenshots ?? 0}
          </div>
        </div>

        <div className="bg-white p-3.5 dark:bg-slate-900/90">
          <div className="text-[11px] font-medium text-slate-500">Progress</div>
          <div className="mt-1 font-mono text-xl font-bold text-slate-900 dark:text-white">
            {stats?.capture_progress_percentage ?? 0}%
          </div>
          <div className="text-[10px] text-slate-400">
            {formatBytes(stats?.total_storage_bytes ?? 0)}
          </div>
        </div>

        <div className="bg-white p-3.5 dark:bg-slate-900/90">
          <div className="text-[11px] font-medium text-slate-500">Last Snapshot</div>
          <div className="mt-1 text-xs font-medium text-slate-700 dark:text-slate-200">
            {stats?.last_snapshot_at
              ? new Date(stats.last_snapshot_at).toLocaleString()
              : 'Not captured'}
          </div>
          <div className="mt-1">
            <StatusBadge status={stats?.snapshot_status || 'idle'} />
          </div>
        </div>
      </div>

      {/* Snapshot Control & Launch Strip */}
      <div className="rounded-xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900/90">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-xs font-semibold text-slate-700 dark:text-slate-300">
              Viewports:
            </span>
            {VIEWPORT_OPTIONS.map(({ key, label, dims, Icon }) => {
              const active = selectedVps.includes(key);
              return (
                <button
                  key={key}
                  type="button"
                  onClick={() => handleToggleVp(key)}
                  className={`inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-xs font-medium transition ${
                    active
                      ? 'border-cyan-500 bg-cyan-500/15 text-cyan-600 dark:text-cyan-400'
                      : 'border-slate-200 text-slate-500 hover:bg-slate-100 dark:border-slate-800 dark:text-slate-400 dark:hover:bg-slate-800'
                  }`}
                >
                  <Icon className="h-3.5 w-3.5" />
                  <span>{label}</span>
                  <span className="font-mono text-[10px] opacity-70">{dims}</span>
                </button>
              );
            })}

            <select
              value={captureFmt}
              onChange={(e) => setCaptureFmt(e.target.value as 'png' | 'jpeg')}
              className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 font-mono text-xs dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100"
            >
              <option value="png">PNG</option>
              <option value="jpeg">JPEG</option>
            </select>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              disabled={triggering || isCapturing}
              onClick={() => handleStartCapture(false)}
              className="inline-flex items-center gap-1.5 rounded-lg bg-cyan-600 px-3.5 py-1.5 text-xs font-semibold text-white transition hover:bg-cyan-500 disabled:opacity-50"
            >
              <Camera className="h-3.5 w-3.5" />
              {triggering ? 'Queuing...' : isCapturing ? 'Capturing...' : 'Capture Snapshots'}
            </button>

            {snapshotsData.total > 0 && !isCapturing && (
              <button
                type="button"
                disabled={triggering}
                onClick={() => handleStartCapture(true)}
                className="inline-flex items-center gap-1 rounded-lg border border-cyan-500/40 bg-cyan-500/10 px-2.5 py-1.5 text-xs font-medium text-cyan-600 transition hover:bg-cyan-500/20 dark:text-cyan-400 disabled:opacity-50"
                title="Replace existing captures with selected viewports in 2x HD clarity"
              >
                <RotateCcw className="h-3.5 w-3.5" /> Re-capture HD
              </button>
            )}

            {isCapturing && (
              <button
                type="button"
                onClick={() => handleSnapshotAction(() => api.pauseSnapshots(scan.id))}
                className="inline-flex items-center gap-1 rounded-lg border border-amber-500/40 bg-amber-500/10 px-2.5 py-1.5 text-xs font-medium text-amber-500"
              >
                <Pause className="h-3.5 w-3.5" /> Pause
              </button>
            )}
            {(stats?.snapshot_status === 'paused' || stats?.snapshot_status === 'stopped') && (
              <button
                type="button"
                onClick={() => handleSnapshotAction(() => api.resumeSnapshots(scan.id))}
                className="inline-flex items-center gap-1 rounded-lg border border-emerald-500/40 bg-emerald-500/10 px-2.5 py-1.5 text-xs font-medium text-emerald-500"
              >
                <Play className="h-3.5 w-3.5" /> Resume
              </button>
            )}
            {(isCapturing || stats?.snapshot_status === 'paused') && (
              <button
                type="button"
                onClick={() => handleSnapshotAction(() => api.stopSnapshots(scan.id))}
                className="inline-flex items-center gap-1 rounded-lg border border-rose-500/40 bg-rose-500/10 px-2.5 py-1.5 text-xs font-medium text-rose-500"
              >
                <Square className="h-3.5 w-3.5" /> Stop
              </button>
            )}
            {(stats?.failed_snapshots ?? 0) > 0 && !isCapturing && (
              <button
                type="button"
                onClick={() => handleSnapshotAction(() => api.retryFailedSnapshots(scan.id))}
                className="inline-flex items-center gap-1 rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs font-medium dark:border-slate-700"
              >
                <RotateCcw className="h-3.5 w-3.5" /> Retry Failed ({stats?.failed_snapshots})
              </button>
            )}

            <button
              type="button"
              onClick={() => {
                loadSnapshotData();
                onRefreshScan?.();
              }}
              className="rounded-lg border border-slate-200 p-1.5 text-slate-500 hover:bg-slate-100 dark:border-slate-800 dark:hover:bg-slate-800"
              title="Refresh snapshots"
            >
              <RefreshCw className="h-3.5 w-3.5" />
            </button>

            <button
              type="button"
              disabled={exporting !== null || (stats?.total_screenshots ?? 0) === 0}
              onClick={() => handleExport('zip')}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-100 disabled:opacity-40 dark:border-slate-700 dark:text-slate-200 dark:hover:bg-slate-800"
            >
              <FileArchive className="h-3.5 w-3.5 text-amber-500" />
              {exporting === 'zip'
                ? 'Zipping...'
                : subdomainId !== null
                  ? 'Subdomain ZIP'
                  : 'Website ZIP'}
            </button>

            <button
              type="button"
              disabled={exporting !== null || (stats?.total_screenshots ?? 0) === 0}
              onClick={() => handleExport('pdf')}
              className="inline-flex items-center gap-1.5 rounded-lg bg-slate-900 px-3 py-1.5 text-xs font-medium text-white hover:bg-slate-800 disabled:opacity-40 dark:bg-indigo-600 dark:hover:bg-indigo-500"
            >
              <FileText className="h-3.5 w-3.5" />
              {exporting === 'pdf'
                ? 'Building PDF...'
                : subdomainId !== null
                  ? 'Subdomain PDF'
                  : 'Website PDF Report'}
            </button>
          </div>
        </div>

        {actionError && (
          <div className="mt-3 rounded-lg border border-rose-500/30 bg-rose-500/10 px-3 py-2 text-xs text-rose-500">
            {actionError}
          </div>
        )}

        {isCapturing && stats?.current_url && (
          <div className="mt-3 flex items-center gap-2 font-mono text-xs text-cyan-600 dark:text-cyan-400">
            <Camera className="h-3.5 w-3.5 animate-pulse" />
            <span className="truncate">
              Capturing [{stats.current_viewport || 'desktop'}]: {stats.current_url}
            </span>
          </div>
        )}
      </div>

      {/* Subdomain Breakdown Table */}
      {(stats?.subdomain_breakdown?.length ?? 0) > 0 && (
        <div className="overflow-x-auto rounded-xl border border-slate-200 bg-white dark:border-slate-800 dark:bg-slate-900/90">
          <div className="border-b border-slate-200 px-4 py-2.5 text-xs font-semibold text-slate-700 dark:border-slate-800 dark:text-slate-300">
            Subdomain Visual Snapshot Breakdown (click a row to filter Explorer)
          </div>
          <table className="w-full text-left text-xs">
            <thead className="bg-slate-50 text-[11px] uppercase text-slate-500 dark:bg-slate-950/60">
              <tr>
                <th className="px-4 py-2">Subdomain</th>
                <th className="px-4 py-2">Host Status</th>
                <th className="px-4 py-2 text-right">Discovered Pages</th>
                <th className="px-4 py-2 text-right">Pages Captured</th>
                <th className="px-4 py-2 text-right">Screenshots</th>
                <th className="px-4 py-2 text-right">Failed</th>
                <th className="px-4 py-2 text-right">Storage</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-200 dark:divide-slate-800">
              {stats!.subdomain_breakdown.map((b) => (
                <tr
                  key={b.subdomain_id}
                  onClick={() => {
                    setSubdomainId(subdomainId === b.subdomain_id ? null : b.subdomain_id);
                    setPageNum(1);
                    setSubTab('gallery');
                  }}
                  className={`cursor-pointer transition ${
                    subdomainId === b.subdomain_id
                      ? 'bg-cyan-500/10'
                      : 'hover:bg-slate-50 dark:hover:bg-slate-800/50'
                  }`}
                >
                  <td className="px-4 py-2 font-mono font-medium text-slate-900 dark:text-white">
                    {b.hostname}
                  </td>
                  <td className="px-4 py-2">
                    <StatusBadge status={b.status} />
                  </td>
                  <td className="px-4 py-2 text-right font-mono">{b.pages_discovered}</td>
                  <td className="px-4 py-2 text-right font-mono text-emerald-500">{b.pages_captured}</td>
                  <td className="px-4 py-2 text-right font-mono">{b.screenshots_captured}</td>
                  <td className="px-4 py-2 text-right font-mono text-rose-500">{b.failed_snapshots}</td>
                  <td className="px-4 py-2 text-right font-mono text-slate-500">
                    {formatBytes(b.storage_bytes)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {/* Mode Tabs */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex rounded-lg border border-slate-200 bg-white p-1 text-xs dark:border-slate-800 dark:bg-slate-900">
          <button
            type="button"
            onClick={() => setSubTab('gallery')}
            className={`inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 font-medium transition ${
              subTab === 'gallery'
                ? 'bg-cyan-600 text-white'
                : 'text-slate-600 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800'
            }`}
          >
            <Camera className="h-3.5 w-3.5" /> Snapshot Explorer ({snapshotsData.total})
          </button>
          <button
            type="button"
            onClick={() => setSubTab('viewport_compare')}
            className={`inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 font-medium transition ${
              subTab === 'viewport_compare'
                ? 'bg-cyan-600 text-white'
                : 'text-slate-600 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800'
            }`}
          >
            <Columns2 className="h-3.5 w-3.5" /> Desktop vs. Mobile
          </button>
          <button
            type="button"
            onClick={() => setSubTab('scan_diff')}
            className={`inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 font-medium transition ${
              subTab === 'scan_diff'
                ? 'bg-cyan-600 text-white'
                : 'text-slate-600 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800'
            }`}
          >
            <GitCompare className="h-3.5 w-3.5" /> Before &amp; After Diff
          </button>
        </div>

        {subTab === 'gallery' && (
          <div className="flex flex-wrap items-center gap-2">
            <select
              value={subdomainId ?? ''}
              onChange={(e) => {
                setSubdomainId(e.target.value ? Number(e.target.value) : null);
                setPageNum(1);
              }}
              className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs dark:border-slate-800 dark:bg-slate-900 dark:text-slate-100"
            >
              <option value="">All Subdomains</option>
              {subdomains.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.hostname}
                </option>
              ))}
            </select>

            <select
              value={viewportFilter}
              onChange={(e) => {
                setViewportFilter(e.target.value);
                setPageNum(1);
              }}
              className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs dark:border-slate-800 dark:bg-slate-900 dark:text-slate-100"
            >
              <option value="all">All Viewports</option>
              <option value="desktop">Desktop (1920×1080)</option>
              <option value="laptop">Laptop (1366×768)</option>
              <option value="tablet">Tablet (768×1024)</option>
              <option value="mobile">Mobile (390×844)</option>
            </select>

            <select
              value={statusFilter}
              onChange={(e) => {
                setStatusFilter(e.target.value);
                setPageNum(1);
              }}
              className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs dark:border-slate-800 dark:bg-slate-900 dark:text-slate-100"
            >
              <option value="all">All Statuses</option>
              <option value="captured">Captured</option>
              <option value="failed">Failed</option>
              <option value="pending">Pending</option>
            </select>

            <div className="relative">
              <Search className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-slate-400" />
              <input
                type="text"
                value={search}
                onChange={(e) => {
                  setSearch(e.target.value);
                  setPageNum(1);
                }}
                placeholder="Search page URL or title..."
                className="w-56 rounded-lg border border-slate-200 bg-white py-1.5 pl-8 pr-3 text-xs focus:border-cyan-500 focus:outline-none dark:border-slate-800 dark:bg-slate-900 dark:text-slate-100"
              />
            </div>
          </div>
        )}
      </div>

      {/* GALLERY TAB */}
      {subTab === 'gallery' && (
        <div className="space-y-4">
          {snapshotsData.items.length === 0 ? (
            <div className="flex h-64 flex-col items-center justify-center rounded-xl border border-dashed border-slate-300 bg-white/50 text-center text-xs text-slate-400 dark:border-slate-800 dark:bg-slate-900/40">
              <Camera className="mb-2 h-8 w-8 opacity-60" />
              No snapshots match your current filter. Click <strong>Capture Snapshots</strong> above
              to generate full-page screenshots for this scan.
            </div>
          ) : (
            <div className="grid grid-cols-1 gap-5 md:grid-cols-2 xl:grid-cols-3">
              {snapshotsData.items.map((snap) => (
                <div
                  key={snap.id}
                  className="flex flex-col overflow-hidden rounded-xl border border-slate-200 bg-white dark:border-slate-800 dark:bg-slate-900/90"
                >
                  {/* Thumbnail Preview */}
                  <div className="relative aspect-video overflow-hidden border-b border-slate-200 bg-slate-950 dark:border-slate-800">
                    {snap.status === 'captured' ? (
                      <img
                        src={snap.image_url}
                        alt={snap.page_title || snap.page_url}
                        loading="lazy"
                        onClick={() => setFullscreenSnap(snap)}
                        className="h-full w-full cursor-pointer object-cover object-top transition duration-300 hover:scale-[1.02]"
                      />
                    ) : (
                      <div className="flex h-full flex-col items-center justify-center p-4 text-center text-xs">
                        <StatusBadge status={snap.status} />
                        {snap.error_message && (
                          <p className="mt-2 line-clamp-3 text-rose-400">{snap.error_message}</p>
                        )}
                      </div>
                    )}

                    <div className="absolute left-2.5 top-2.5 flex items-center gap-1.5">
                      <span className="rounded bg-slate-950/85 px-2 py-0.5 font-mono text-[10px] font-semibold uppercase text-cyan-300 backdrop-blur">
                        {snap.viewport_name} ({snap.viewport_width}×{snap.viewport_height})
                      </span>
                      {snap.full_page_height && (
                        <span className="rounded bg-slate-950/80 px-1.5 py-0.5 font-mono text-[10px] text-slate-300">
                          {snap.full_page_width}×{snap.full_page_height}px
                        </span>
                      )}
                    </div>

                    {snap.status === 'captured' && (
                      <button
                        type="button"
                        onClick={() => setFullscreenSnap(snap)}
                        className="absolute right-2.5 top-2.5 rounded-lg bg-slate-950/80 p-1.5 text-white hover:bg-cyan-600"
                        title="Open full-screen screenshot"
                      >
                        <Maximize2 className="h-3.5 w-3.5" />
                      </button>
                    )}
                  </div>

                  {/* Metadata & Actions */}
                  <div className="flex flex-1 flex-col justify-between p-4">
                    <div className="space-y-1">
                      <div className="flex items-center justify-between gap-2">
                        <span className="truncate font-semibold text-sm text-slate-900 dark:text-white">
                          {snap.page_title || 'Untitled Page'}
                        </span>
                        <StatusBadge status={snap.status} />
                      </div>
                      <a
                        href={snap.page_url}
                        target="_blank"
                        rel="noreferrer"
                        className="flex items-center gap-1 truncate font-mono text-[11px] text-cyan-600 hover:underline dark:text-cyan-400"
                      >
                        {snap.page_url} <ExternalLink className="h-3 w-3 shrink-0" />
                      </a>
                      <div className="flex flex-wrap items-center gap-2 pt-1 text-[11px] text-slate-500">
                        <span className="font-mono">{snap.subdomain_hostname}</span>
                        <span>·</span>
                        <span>{formatBytes(snap.file_size_bytes)}</span>
                        {snap.captured_at && (
                          <>
                            <span>·</span>
                            <span>{new Date(snap.captured_at).toLocaleString()}</span>
                          </>
                        )}
                      </div>
                    </div>

                    <div className="mt-3 flex flex-wrap items-center gap-1.5 border-t border-slate-200 pt-3 dark:border-slate-800">
                      <button
                        type="button"
                        onClick={() => onOpenPageInViewer(snap.page_id)}
                        className="rounded border border-slate-200 px-2 py-1 text-[11px] font-medium text-slate-700 hover:bg-slate-100 dark:border-slate-700 dark:text-slate-300 dark:hover:bg-slate-800"
                      >
                        HTML &amp; Text
                      </button>
                      <button
                        type="button"
                        onClick={() => openDesktopVsMobile(snap.page_id)}
                        className="rounded border border-slate-200 px-2 py-1 text-[11px] font-medium text-slate-700 hover:bg-slate-100 dark:border-slate-700 dark:text-slate-300 dark:hover:bg-slate-800"
                      >
                        Compare Views
                      </button>
                      {snap.status === 'captured' && (
                        <div className="ml-auto flex items-center gap-1">
                          <a
                            href={api.getSnapshotExportUrl(scan.id, 'zip', { pageId: snap.page_id })}
                            download
                            className="inline-flex items-center gap-1 rounded border border-slate-200 px-2 py-1 text-[11px] font-medium text-slate-700 hover:bg-slate-100 dark:border-slate-700 dark:text-slate-300 dark:hover:bg-slate-800"
                            title="Export all viewports for this page as ZIP"
                          >
                            <FileArchive className="h-3 w-3 text-amber-500" /> Page ZIP
                          </a>
                          <a
                            href={`${snap.image_url}?download=1`}
                            download
                            className="inline-flex items-center gap-1 rounded bg-slate-900 px-2.5 py-1 text-[11px] font-medium text-white hover:bg-slate-800 dark:bg-cyan-600 dark:hover:bg-cyan-500"
                          >
                            <Download className="h-3 w-3" /> Save
                          </a>
                        </div>
                      )}
                    </div>
                  </div>
                </div>
              ))}
            </div>
          )}

          {snapshotsData.total_pages > 1 && (
            <div className="flex items-center justify-end gap-2 text-xs">
              <button
                type="button"
                disabled={snapshotsData.page <= 1}
                onClick={() => setPageNum((p) => Math.max(1, p - 1))}
                className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-2.5 py-1 disabled:opacity-40 dark:border-slate-800 dark:bg-slate-900"
              >
                <ChevronLeft className="h-3.5 w-3.5" /> Prev
              </button>
              <span className="text-slate-500">
                Page {snapshotsData.page} of {snapshotsData.total_pages}
              </span>
              <button
                type="button"
                disabled={snapshotsData.page >= snapshotsData.total_pages}
                onClick={() => setPageNum((p) => p + 1)}
                className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-2.5 py-1 disabled:opacity-40 dark:border-slate-800 dark:bg-slate-900"
              >
                Next <ChevronRight className="h-3.5 w-3.5" />
              </button>
            </div>
          )}
        </div>
      )}

      {/* DESKTOP VS MOBILE SIDE-BY-SIDE */}
      {subTab === 'viewport_compare' && (
        <div className="space-y-4">
          {!comparePageId ? (
            <div className="rounded-xl border border-dashed border-slate-300 bg-white/50 p-10 text-center text-xs text-slate-400 dark:border-slate-800 dark:bg-slate-900/40">
              Click <strong>Compare Views</strong> on any snapshot card in Snapshot Explorer to view
              its Desktop, Laptop, Tablet, and Mobile captures side-by-side.
            </div>
          ) : (
            <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
              {pageViewportShots.map((shot) => (
                <div
                  key={shot.id}
                  className="overflow-hidden rounded-xl border border-slate-200 bg-white dark:border-slate-800 dark:bg-slate-900/90"
                >
                  <div className="flex items-center justify-between border-b border-slate-200 px-4 py-2.5 text-xs dark:border-slate-800">
                    <span className="font-mono font-semibold uppercase text-cyan-600 dark:text-cyan-400">
                      {shot.viewport_name} ({shot.viewport_width}×{shot.viewport_height})
                    </span>
                    <span className="font-mono text-slate-500">
                      {shot.full_page_width}×{shot.full_page_height}px · {formatBytes(shot.file_size_bytes)}
                    </span>
                  </div>
                  <div className="max-h-[650px] overflow-y-auto bg-slate-950 p-2">
                    {shot.status === 'captured' ? (
                      <img
                        src={shot.image_url}
                        alt={`${shot.viewport_name} view`}
                        className="mx-auto w-full rounded object-contain"
                      />
                    ) : (
                      <div className="p-8 text-center text-xs text-rose-400">
                        {shot.error_message || shot.status}
                      </div>
                    )}
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {/* BEFORE & AFTER DIFF */}
      {subTab === 'scan_diff' && (
        <div className="space-y-4">
          <div className="flex flex-wrap items-center gap-3 rounded-xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900/90">
            <label className="text-xs">
              <span className="mr-1.5 text-slate-500">Baseline (Before):</span>
              <select
                value={leftScanId}
                onChange={(e) => setLeftScanId(e.target.value)}
                className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 font-mono text-xs dark:border-slate-700 dark:bg-slate-950"
              >
                {sameDomainScans.map((s) => (
                  <option key={s.id} value={s.id}>
                    {s.id.slice(0, 8)} — {new Date(s.created_at).toLocaleString()} ({s.stats.total_snapshots_captured} shots)
                  </option>
                ))}
              </select>
            </label>

            <label className="text-xs">
              <span className="mr-1.5 text-slate-500">Target (After):</span>
              <select
                value={rightScanId}
                onChange={(e) => setRightScanId(e.target.value)}
                className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 font-mono text-xs dark:border-slate-700 dark:bg-slate-950"
              >
                {sameDomainScans.map((s) => (
                  <option key={s.id} value={s.id}>
                    {s.id.slice(0, 8)} — {new Date(s.created_at).toLocaleString()} ({s.stats.total_snapshots_captured} shots)
                  </option>
                ))}
              </select>
            </label>

            <select
              value={diffViewport}
              onChange={(e) => setDiffViewport(e.target.value)}
              className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs dark:border-slate-700 dark:bg-slate-950"
            >
              <option value="desktop">Desktop</option>
              <option value="laptop">Laptop</option>
              <option value="tablet">Tablet</option>
              <option value="mobile">Mobile</option>
            </select>

            <input
              type="text"
              value={diffSearch}
              onChange={(e) => setDiffSearch(e.target.value)}
              placeholder="Filter URL..."
              className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs dark:border-slate-700 dark:bg-slate-950"
            />

            <button
              type="button"
              disabled={loadingDiff || sameDomainScans.length < 1}
              onClick={runComparison}
              className="inline-flex items-center gap-1.5 rounded-lg bg-cyan-600 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-cyan-500 disabled:opacity-50"
            >
              <GitCompare className="h-3.5 w-3.5" />
              {loadingDiff ? 'Comparing...' : 'Compare Scans'}
            </button>
          </div>

          {diffResult && (
            <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
              <div className="max-h-[600px] divide-y divide-slate-200 overflow-y-auto rounded-xl border border-slate-200 bg-white dark:divide-slate-800 dark:border-slate-800 dark:bg-slate-900/90 lg:col-span-4">
                {diffResult.items.length === 0 ? (
                  <div className="p-6 text-center text-xs text-slate-400">
                    No matching captured URLs found between these two scans for viewport {diffViewport}.
                  </div>
                ) : (
                  diffResult.items.map((item) => (
                    <div
                      key={`${item.left_snapshot_id}-${item.right_snapshot_id}`}
                      onClick={() => setSelectedDiffItem(item)}
                      className={`cursor-pointer p-3.5 transition ${
                        selectedDiffItem?.right_snapshot_id === item.right_snapshot_id
                          ? 'bg-cyan-500/10'
                          : 'hover:bg-slate-50 dark:hover:bg-slate-800/50'
                      }`}
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="truncate text-xs font-semibold text-slate-900 dark:text-white">
                          {item.page_title || item.page_url}
                        </span>
                        <span
                          className={`rounded-full px-2 py-0.5 font-mono text-[10px] font-bold ${
                            item.diff_percentage > 1
                              ? 'bg-rose-500/15 text-rose-500'
                              : 'bg-emerald-500/15 text-emerald-500'
                          }`}
                        >
                          {item.diff_percentage}% diff
                        </span>
                      </div>
                      <div className="mt-1 truncate font-mono text-[10px] text-slate-400">
                        {item.page_url}
                      </div>
                    </div>
                  ))
                )}
              </div>

              <div className="rounded-xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900/90 lg:col-span-8">
                {!selectedDiffItem ? (
                  <div className="flex h-64 items-center justify-center text-xs text-slate-400">
                    Select a matched page on the left to inspect Before, After, and Pixel Diff.
                  </div>
                ) : (
                  <div className="space-y-3">
                    <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                      <span className="font-mono text-cyan-600 dark:text-cyan-400">
                        {selectedDiffItem.page_url}
                      </span>
                      <span className="font-mono text-slate-500">
                        Before: {selectedDiffItem.left_dimensions} → After: {selectedDiffItem.right_dimensions} ·{' '}
                        <strong>{selectedDiffItem.diff_percentage}% visual change</strong>
                      </span>
                    </div>

                    <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
                      <div className="space-y-1">
                        <div className="text-[11px] font-semibold uppercase text-slate-500">
                          Before
                        </div>
                        <div className="max-h-[540px] overflow-y-auto rounded border border-slate-200 bg-slate-950 p-1 dark:border-slate-800">
                          <img src={selectedDiffItem.left_image_url} alt="Before" className="w-full" />
                        </div>
                      </div>
                      <div className="space-y-1">
                        <div className="text-[11px] font-semibold uppercase text-slate-500">
                          After
                        </div>
                        <div className="max-h-[540px] overflow-y-auto rounded border border-slate-200 bg-slate-950 p-1 dark:border-slate-800">
                          <img src={selectedDiffItem.right_image_url} alt="After" className="w-full" />
                        </div>
                      </div>
                      <div className="space-y-1">
                        <div className="text-[11px] font-semibold uppercase text-rose-500">
                          Visual Diff Highlight
                        </div>
                        <div className="max-h-[540px] overflow-y-auto rounded border border-rose-500/30 bg-slate-950 p-1">
                          <img src={selectedDiffItem.diff_image_url} alt="Diff Overlay" className="w-full" />
                        </div>
                      </div>
                    </div>
                  </div>
                )}
              </div>
            </div>
          )}
        </div>
      )}

      {/* Fullscreen Lightbox Modal */}
      {fullscreenSnap && (
        <div
          className="fixed inset-0 z-50 flex flex-col bg-slate-950/95 backdrop-blur-sm"
          onClick={() => setFullscreenSnap(null)}
        >
          <div
            className="flex items-center justify-between border-b border-slate-800 px-5 py-3 text-xs text-slate-200"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="min-w-0">
              <div className="truncate font-semibold">
                {fullscreenSnap.page_title || 'Untitled Page'} [{fullscreenSnap.viewport_name.toUpperCase()} {fullscreenSnap.viewport_width}×{fullscreenSnap.viewport_height}]
              </div>
              <div className="truncate font-mono text-[11px] text-cyan-400">
                {fullscreenSnap.page_url} · {fullscreenSnap.full_page_width}×{fullscreenSnap.full_page_height}px
                {fullscreenSnap.captured_at
                  ? ` · ${new Date(fullscreenSnap.captured_at).toLocaleString()}`
                  : ''}
              </div>
            </div>
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={() => {
                  const pid = fullscreenSnap.page_id;
                  setFullscreenSnap(null);
                  onOpenPageInViewer(pid);
                }}
                className="rounded border border-slate-700 bg-slate-900 px-3 py-1.5 font-medium text-slate-200 hover:bg-slate-800"
              >
                View HTML &amp; Text
              </button>
              <a
                href={`${fullscreenSnap.image_url}?download=1`}
                download
                className="inline-flex items-center gap-1 rounded bg-cyan-600 px-3 py-1.5 font-medium text-white hover:bg-cyan-500"
              >
                <Download className="h-3.5 w-3.5" /> Download
              </a>
              <button
                type="button"
                onClick={() => setFullscreenSnap(null)}
                className="rounded-lg border border-slate-700 p-1.5 text-slate-300 hover:bg-slate-800"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
          </div>
          <div
            className="flex-1 overflow-y-auto p-6"
            onClick={(e) => e.stopPropagation()}
          >
            <img
              src={fullscreenSnap.image_url}
              alt={fullscreenSnap.page_title || fullscreenSnap.page_url}
              className="mx-auto max-w-full rounded-lg border border-slate-800 shadow-2xl"
            />
          </div>
        </div>
      )}
    </div>
  );
};
