import React from 'react';
import {
  ArrowDownUp,
  ChevronLeft,
  ChevronRight,
  Download,
  ExternalLink,
  Search,
} from 'lucide-react';
import type { PageSummary, PaginatedPages, Subdomain } from '../types';
import { StatusBadge } from './StatusBadge';

interface Props {
  data: PaginatedPages;
  subdomains: Subdomain[];
  subdomainFilter: number | null;
  statusFilter: string;
  search: string;
  sortBy: string;
  sortDir: 'asc' | 'desc';
  selectedPageIds: number[];
  onSubdomainFilterChange: (id: number | null) => void;
  onStatusFilterChange: (status: string) => void;
  onSearchChange: (val: string) => void;
  onSortChange: (col: string) => void;
  onPageChange: (page: number) => void;
  onToggleSelectPage: (id: number) => void;
  onSelectAllVisible: (ids: number[]) => void;
  onOpenPage: (page: PageSummary) => void;
  onExportSelected: () => void;
}

export const PageExplorer: React.FC<Props> = ({
  data,
  subdomains,
  subdomainFilter,
  statusFilter,
  search,
  sortBy,
  sortDir,
  selectedPageIds,
  onSubdomainFilterChange,
  onStatusFilterChange,
  onSearchChange,
  onSortChange,
  onPageChange,
  onToggleSelectPage,
  onSelectAllVisible,
  onOpenPage,
  onExportSelected,
}) => {
  const visibleIds = data.items.map((p) => p.id);
  const allVisibleSelected =
    visibleIds.length > 0 && visibleIds.every((id) => selectedPageIds.includes(id));

  const renderSortHeader = (label: string, col: string, alignRight = false) => (
    <th
      onClick={() => onSortChange(col)}
      className={`cursor-pointer select-none px-4 py-3 transition hover:text-slate-900 dark:hover:text-white ${
        alignRight ? 'text-right' : ''
      }`}
    >
      <span className={`inline-flex items-center gap-1 ${alignRight ? 'justify-end' : ''}`}>
        {label}
        <ArrowDownUp
          className={`h-3 w-3 ${
            sortBy === col ? 'text-cyan-500' : 'opacity-40'
          }`}
        />
        {sortBy === col && (
          <span className="text-[10px] text-cyan-500">{sortDir === 'asc' ? '↑' : '↓'}</span>
        )}
      </span>
    </th>
  );

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-2">
          <select
            value={subdomainFilter ?? ''}
            onChange={(e) =>
              onSubdomainFilterChange(e.target.value ? Number(e.target.value) : null)
            }
            className="rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-800 focus:border-cyan-500 focus:outline-none dark:border-slate-800 dark:bg-slate-900 dark:text-slate-100"
          >
            <option value="">All Subdomains ({subdomains.length})</option>
            {subdomains.map((s) => (
              <option key={s.id} value={s.id}>
                {s.hostname} ({s.pages_crawled}/{s.pages_discovered})
              </option>
            ))}
          </select>

          <select
            value={statusFilter}
            onChange={(e) => onStatusFilterChange(e.target.value)}
            className="rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-800 focus:border-cyan-500 focus:outline-none dark:border-slate-800 dark:bg-slate-900 dark:text-slate-100"
          >
            <option value="all">All Statuses</option>
            <option value="crawled">Crawled</option>
            <option value="pending">Pending</option>
            <option value="failed">Failed</option>
            <option value="skipped">Skipped</option>
          </select>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <div className="relative">
            <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-slate-400" />
            <input
              type="text"
              value={search}
              onChange={(e) => onSearchChange(e.target.value)}
              placeholder="Search title, URL, or content..."
              className="w-72 rounded-lg border border-slate-200 bg-white py-1.5 pl-9 pr-3 text-sm text-slate-900 focus:border-cyan-500 focus:outline-none dark:border-slate-800 dark:bg-slate-900 dark:text-slate-100"
            />
          </div>

          {selectedPageIds.length > 0 && (
            <button
              type="button"
              onClick={onExportSelected}
              className="inline-flex items-center gap-1.5 rounded-lg bg-slate-900 px-3 py-1.5 text-xs font-medium text-white transition hover:bg-slate-800 dark:bg-cyan-600 dark:hover:bg-cyan-500"
            >
              <Download className="h-3.5 w-3.5" />
              Export Selected ({selectedPageIds.length})
            </button>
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
                  checked={allVisibleSelected}
                  onChange={() => onSelectAllVisible(allVisibleSelected ? [] : visibleIds)}
                  className="rounded border-slate-300 dark:border-slate-700"
                />
              </th>
              {renderSortHeader('Page Title', 'title')}
              {renderSortHeader('Page URL', 'url')}
              {renderSortHeader('HTTP', 'http_status_code')}
              {renderSortHeader('Words', 'word_count', true)}
              {renderSortHeader('Characters', 'char_count', true)}
              {renderSortHeader('Status', 'status')}
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-200 dark:divide-slate-800">
            {data.items.length === 0 ? (
              <tr>
                <td colSpan={7} className="px-4 py-12 text-center text-sm text-slate-400">
                  No pages found matching the current filters.
                </td>
              </tr>
            ) : (
              data.items.map((p) => (
                <tr
                  key={p.id}
                  onClick={() => onOpenPage(p)}
                  className="cursor-pointer transition hover:bg-slate-50 dark:hover:bg-slate-800/50"
                >
                  <td
                    className="px-4 py-3"
                    onClick={(e) => {
                      e.stopPropagation();
                      onToggleSelectPage(p.id);
                    }}
                  >
                    <input
                      type="checkbox"
                      checked={selectedPageIds.includes(p.id)}
                      onChange={() => {}}
                      className="rounded border-slate-300 dark:border-slate-700"
                    />
                  </td>
                  <td className="max-w-xs px-4 py-3">
                    <div className="truncate font-medium text-slate-900 dark:text-white">
                      {p.title || 'Untitled Page'}
                    </div>
                    <div className="mt-0.5 text-[11px] text-slate-500">
                      {p.subdomain_hostname} · depth {p.depth} · {p.discovery_source}
                    </div>
                  </td>
                  <td className="max-w-sm px-4 py-3">
                    <div className="flex items-center gap-1.5 font-mono text-xs text-cyan-700 dark:text-cyan-400">
                      <span className="truncate">{p.url}</span>
                      <a
                        href={p.url}
                        target="_blank"
                        rel="noreferrer"
                        onClick={(e) => e.stopPropagation()}
                        className="shrink-0 text-slate-400 hover:text-cyan-500"
                      >
                        <ExternalLink className="h-3 w-3" />
                      </a>
                    </div>
                  </td>
                  <td className="px-4 py-3 font-mono text-xs text-slate-700 dark:text-slate-300">
                    {p.http_status_code ?? '—'}
                  </td>
                  <td className="px-4 py-3 text-right font-mono text-xs tabular-nums text-slate-900 dark:text-white">
                    {p.word_count.toLocaleString()}
                  </td>
                  <td className="px-4 py-3 text-right font-mono text-xs tabular-nums text-slate-600 dark:text-slate-300">
                    {p.char_count.toLocaleString()}
                  </td>
                  <td className="px-4 py-3">
                    <StatusBadge status={p.status} />
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>

      {/* Pagination */}
      <div className="flex items-center justify-between text-xs text-slate-500 dark:text-slate-400">
        <span>
          Showing page <strong>{data.page}</strong> of <strong>{data.total_pages}</strong> (
          {data.total.toLocaleString()} total pages)
        </span>
        <div className="flex items-center gap-2">
          <button
            type="button"
            disabled={data.page <= 1}
            onClick={() => onPageChange(data.page - 1)}
            className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-2.5 py-1 font-medium text-slate-700 disabled:opacity-40 dark:border-slate-800 dark:bg-slate-900 dark:text-slate-300"
          >
            <ChevronLeft className="h-3.5 w-3.5" /> Prev
          </button>
          <button
            type="button"
            disabled={data.page >= data.total_pages}
            onClick={() => onPageChange(data.page + 1)}
            className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-2.5 py-1 font-medium text-slate-700 disabled:opacity-40 dark:border-slate-800 dark:bg-slate-900 dark:text-slate-300"
          >
            Next <ChevronRight className="h-3.5 w-3.5" />
          </button>
        </div>
      </div>
    </div>
  );
};
