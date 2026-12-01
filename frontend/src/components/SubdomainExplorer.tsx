import React, { useMemo, useState } from 'react';
import { Download, ExternalLink, RefreshCw, Search, Shield } from 'lucide-react';
import type { Subdomain } from '../types';
import { StatusBadge } from './StatusBadge';

interface Props {
  subdomains: Subdomain[];
  selectedSubdomainIds: number[];
  onToggleSelect: (id: number) => void;
  onSelectAll: (ids: number[]) => void;
  onOpenSubdomainPages: (subdomainId: number) => void;
  onRescanSelected: () => void;
  onExportSelected: () => void;
}

export const SubdomainExplorer: React.FC<Props> = ({
  subdomains,
  selectedSubdomainIds,
  onToggleSelect,
  onSelectAll,
  onOpenSubdomainPages,
  onRescanSelected,
  onExportSelected,
}) => {
  const [statusFilter, setStatusFilter] = useState<string>('all');
  const [search, setSearch] = useState('');

  const filtered = useMemo(() => {
    return subdomains.filter((s) => {
      if (statusFilter !== 'all' && s.status !== statusFilter) return false;
      if (search.trim()) {
        const q = search.trim().toLowerCase();
        return (
          s.hostname.toLowerCase().includes(q) ||
          (s.ip_addresses || []).some((ip) => ip.includes(q))
        );
      }
      return true;
    });
  }, [subdomains, statusFilter, search]);

  const counts = useMemo(() => {
    const c = { all: subdomains.length, accessible: 0, inaccessible: 0, unresolved: 0 };
    for (const s of subdomains) {
      if (s.status === 'accessible') c.accessible++;
      else if (s.status === 'inaccessible') c.inaccessible++;
      else if (s.status === 'unresolved') c.unresolved++;
    }
    return c;
  }, [subdomains]);

  const allFilteredSelected =
    filtered.length > 0 && filtered.every((s) => selectedSubdomainIds.includes(s.id));

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-1.5 rounded-lg border border-slate-200 bg-white p-1 dark:border-slate-800 dark:bg-slate-900">
          {(['all', 'accessible', 'inaccessible', 'unresolved'] as const).map((st) => (
            <button
              key={st}
              type="button"
              onClick={() => setStatusFilter(st)}
              className={`rounded-md px-3 py-1.5 text-xs font-medium capitalize transition ${
                statusFilter === st
                  ? 'bg-cyan-600 text-white shadow-sm'
                  : 'text-slate-600 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800'
              }`}
            >
              {st} ({counts[st]})
            </button>
          ))}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <div className="relative">
            <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-slate-400" />
            <input
              type="text"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Filter hostname or IP..."
              className="w-60 rounded-lg border border-slate-200 bg-white py-1.5 pl-9 pr-3 text-sm text-slate-900 focus:border-cyan-500 focus:outline-none dark:border-slate-800 dark:bg-slate-900 dark:text-slate-100"
            />
          </div>

          {selectedSubdomainIds.length > 0 && (
            <>
              <button
                type="button"
                onClick={onRescanSelected}
                className="inline-flex items-center gap-1.5 rounded-lg border border-cyan-500/40 bg-cyan-500/10 px-3 py-1.5 text-xs font-medium text-cyan-600 transition hover:bg-cyan-500/20 dark:text-cyan-400"
              >
                <RefreshCw className="h-3.5 w-3.5" />
                Rescan ({selectedSubdomainIds.length})
              </button>
              <button
                type="button"
                onClick={onExportSelected}
                className="inline-flex items-center gap-1.5 rounded-lg bg-slate-900 px-3 py-1.5 text-xs font-medium text-white transition hover:bg-slate-800 dark:bg-cyan-600 dark:hover:bg-cyan-500"
              >
                <Download className="h-3.5 w-3.5" />
                Export Selected ({selectedSubdomainIds.length})
              </button>
            </>
          )}
        </div>
      </div>

      <div className="overflow-x-auto rounded-xl border border-slate-200 bg-white dark:border-slate-800 dark:bg-slate-900/90">
        <table className="w-full border-collapse text-left text-sm">
          <thead>
            <tr className="border-b border-slate-200 bg-slate-50 text-xs font-semibold uppercase tracking-wider text-slate-500 dark:border-slate-800 dark:bg-slate-950/60 dark:text-slate-400">
              <th className="w-10 px-4 py-3">
                <input
                  type="checkbox"
                  checked={allFilteredSelected}
                  onChange={() =>
                    onSelectAll(allFilteredSelected ? [] : filtered.map((s) => s.id))
                  }
                  className="rounded border-slate-300 dark:border-slate-700"
                />
              </th>
              <th className="px-4 py-3">Subdomain</th>
              <th className="px-4 py-3">Status</th>
              <th className="px-4 py-3">HTTP</th>
              <th className="px-4 py-3">HTTPS</th>
              <th className="px-4 py-3">IP Address</th>
              <th className="px-4 py-3 text-right">Discovered</th>
              <th className="px-4 py-3 text-right">Crawled</th>
              <th className="px-4 py-3 text-right">Extracted Words</th>
              <th className="px-4 py-3">Last Scanned</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-200 dark:divide-slate-800">
            {filtered.length === 0 ? (
              <tr>
                <td colSpan={10} className="px-4 py-12 text-center text-sm text-slate-400">
                  No subdomains match the current filter.
                </td>
              </tr>
            ) : (
              filtered.map((sub) => (
                <tr
                  key={sub.id}
                  onClick={() => onOpenSubdomainPages(sub.id)}
                  className="cursor-pointer transition hover:bg-slate-50 dark:hover:bg-slate-800/50"
                >
                  <td
                    className="px-4 py-3"
                    onClick={(e) => {
                      e.stopPropagation();
                      onToggleSelect(sub.id);
                    }}
                  >
                    <input
                      type="checkbox"
                      checked={selectedSubdomainIds.includes(sub.id)}
                      onChange={() => {}}
                      className="rounded border-slate-300 dark:border-slate-700"
                    />
                  </td>
                  <td className="px-4 py-3">
                    <div className="flex items-center gap-2 font-mono text-xs font-medium text-slate-900 dark:text-slate-100">
                      <span>{sub.hostname}</span>
                      {sub.final_url && (
                        <a
                          href={sub.final_url}
                          target="_blank"
                          rel="noreferrer"
                          onClick={(e) => e.stopPropagation()}
                          className="text-slate-400 hover:text-cyan-500"
                          title={sub.final_url}
                        >
                          <ExternalLink className="h-3 w-3" />
                        </a>
                      )}
                    </div>
                    <div className="mt-0.5 flex flex-wrap gap-1">
                      {(sub.discovery_sources || []).map((src) => (
                        <span
                          key={src}
                          className="rounded bg-slate-100 px-1.5 py-0.5 text-[10px] text-slate-500 dark:bg-slate-800 dark:text-slate-400"
                        >
                          {src}
                        </span>
                      ))}
                    </div>
                  </td>
                  <td className="px-4 py-3">
                    <StatusBadge status={sub.status} />
                  </td>
                  <td className="px-4 py-3 font-mono text-xs text-slate-600 dark:text-slate-300">
                    {sub.http_status_code ?? '—'}
                  </td>
                  <td className="px-4 py-3">
                    {sub.https_available ? (
                      <span className="inline-flex items-center gap-1 text-xs font-medium text-emerald-600 dark:text-emerald-400">
                        <Shield className="h-3.5 w-3.5" /> Yes
                      </span>
                    ) : (
                      <span className="text-xs text-slate-400">No</span>
                    )}
                  </td>
                  <td className="px-4 py-3 font-mono text-xs text-slate-600 dark:text-slate-300">
                    {(sub.ip_addresses || []).slice(0, 2).join(', ') || '—'}
                  </td>
                  <td className="px-4 py-3 text-right font-mono text-xs tabular-nums text-slate-700 dark:text-slate-300">
                    {sub.pages_discovered}
                  </td>
                  <td className="px-4 py-3 text-right font-mono text-xs tabular-nums text-slate-900 dark:text-white">
                    {sub.pages_crawled}
                  </td>
                  <td className="px-4 py-3 text-right font-mono text-xs tabular-nums text-slate-900 dark:text-white">
                    {sub.words_extracted.toLocaleString()}
                  </td>
                  <td className="px-4 py-3 text-xs text-slate-500 dark:text-slate-400">
                    {sub.last_scanned_at
                      ? new Date(sub.last_scanned_at).toLocaleString()
                      : '—'}
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
};
