import React, { useEffect, useMemo, useState } from 'react';
import {
  Code2,
  Download,
  FileJson,
  FileSpreadsheet,
  FileText,
  FileType2,
  Loader2,
} from 'lucide-react';
import { api } from '../api';
import type { ExportPreview } from '../types';

interface Props {
  scanId: string;
  selectedSubdomainIds: number[];
  selectedPageIds: number[];
}

const COMMON_EXPORT_TAGS = ['p', 'h1', 'h2', 'h3', 'a', 'div', 'span', 'li', 'button', 'table', 'img'];

export const ExportCenter: React.FC<Props> = ({
  scanId,
  selectedSubdomainIds,
  selectedPageIds,
}) => {
  const [scope, setScope] = useState<'all' | 'subdomains' | 'pages'>('all');
  const [tagFilterInput, setTagFilterInput] = useState('');
  const [preview, setPreview] = useState<ExportPreview | null>(null);
  const [loadingPreview, setLoadingPreview] = useState(false);
  const [downloadingFmt, setDownloadingFmt] = useState<string | null>(null);

  const parsedTags = useMemo(() => {
    const items = tagFilterInput
      .split(',')
      .map((t) => t.trim().toLowerCase())
      .filter(Boolean);
    return items.length > 0 ? Array.from(new Set(items)) : undefined;
  }, [tagFilterInput]);

  useEffect(() => {
    let active = true;
    setLoadingPreview(true);
    const subIds = scope === 'subdomains' ? selectedSubdomainIds : undefined;
    const pgIds = scope === 'pages' ? selectedPageIds : undefined;
    api
      .previewExport(scanId, subIds, pgIds, parsedTags)
      .then((res) => {
        if (active) setPreview(res);
      })
      .catch(() => {})
      .finally(() => {
        if (active) setLoadingPreview(false);
      });
    return () => {
      active = false;
    };
  }, [scanId, scope, selectedSubdomainIds, selectedPageIds, parsedTags]);

  const toggleQuickTag = (tag: string) => {
    const current = new Set(parsedTags || []);
    if (current.has(tag)) current.delete(tag);
    else current.add(tag);
    setTagFilterInput(Array.from(current).join(', '));
  };

  const handleDownload = async (fmt: 'pdf' | 'docx' | 'json' | 'csv' | 'html') => {
    setDownloadingFmt(fmt);
    try {
      const subIds = scope === 'subdomains' ? selectedSubdomainIds : undefined;
      const pgIds = scope === 'pages' ? selectedPageIds : undefined;
      const url = api.getExportUrl(scanId, fmt, subIds, pgIds, parsedTags);
      const res = await fetch(url);
      if (!res.ok) throw new Error('Export failed');
      const blob = await res.blob();
      const cd = res.headers.get('content-disposition') || '';
      const fnameMatch = cd.match(/filename="?([^"]+)"?/i);
      const fallbackExt = fmt === 'html' && (preview?.pages_count ?? 0) > 1 ? 'zip' : fmt;
      const fileName =
        fnameMatch?.[1] || `WebIntel_Report_${preview?.root_domain || 'export'}.${fallbackExt}`;

      const a = document.createElement('a');
      const objectUrl = URL.createObjectURL(blob);
      a.href = objectUrl;
      a.download = fileName;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(objectUrl);
    } finally {
      setDownloadingFmt(null);
    }
  };

  return (
    <div className="space-y-6">
      <div className="rounded-xl border border-slate-200 bg-white p-6 dark:border-slate-800 dark:bg-slate-900/90">
        <h3 className="text-base font-semibold text-slate-900 dark:text-white">
          Export Scope, Tag Filter &amp; Pre-Download Verification
        </h3>
        <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
          All exported reports include 100% of crawled pages and HTML elements within the selected
          scope without truncating extracted content.
        </p>

        <div className="mt-4 flex flex-wrap gap-2">
          <button
            type="button"
            onClick={() => setScope('all')}
            className={`rounded-lg border px-4 py-2 text-xs font-medium transition ${
              scope === 'all'
                ? 'border-cyan-500 bg-cyan-500/15 text-cyan-600 dark:text-cyan-400'
                : 'border-slate-200 text-slate-600 hover:bg-slate-50 dark:border-slate-800 dark:text-slate-300 dark:hover:bg-slate-800'
            }`}
          >
            All Domains &amp; Crawled Pages
          </button>
          <button
            type="button"
            disabled={selectedSubdomainIds.length === 0}
            onClick={() => setScope('subdomains')}
            className={`rounded-lg border px-4 py-2 text-xs font-medium transition disabled:opacity-40 ${
              scope === 'subdomains'
                ? 'border-cyan-500 bg-cyan-500/15 text-cyan-600 dark:text-cyan-400'
                : 'border-slate-200 text-slate-600 hover:bg-slate-50 dark:border-slate-800 dark:text-slate-300 dark:hover:bg-slate-800'
            }`}
          >
            Selected Subdomains ({selectedSubdomainIds.length})
          </button>
          <button
            type="button"
            disabled={selectedPageIds.length === 0}
            onClick={() => setScope('pages')}
            className={`rounded-lg border px-4 py-2 text-xs font-medium transition disabled:opacity-40 ${
              scope === 'pages'
                ? 'border-cyan-500 bg-cyan-500/15 text-cyan-600 dark:text-cyan-400'
                : 'border-slate-200 text-slate-600 hover:bg-slate-50 dark:border-slate-800 dark:text-slate-300 dark:hover:bg-slate-800'
            }`}
          >
            Selected Pages ({selectedPageIds.length})
          </button>
        </div>

        {/* HTML Tag Filter */}
        <div className="mt-4 space-y-2 border-t border-slate-200 pt-4 dark:border-slate-800">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <label className="text-xs font-medium text-slate-700 dark:text-slate-300">
              Filter by HTML Tags (optional — leave empty for all elements &amp; content):
            </label>
            {tagFilterInput && (
              <button
                type="button"
                onClick={() => setTagFilterInput('')}
                className="text-xs text-cyan-600 hover:underline dark:text-cyan-400"
              >
                Clear tag filter
              </button>
            )}
          </div>
          <input
            type="text"
            value={tagFilterInput}
            onChange={(e) => setTagFilterInput(e.target.value)}
            placeholder="e.g. p, h1, h2, a, table (comma-separated)"
            className="w-full max-w-lg rounded-lg border border-slate-200 bg-white px-3 py-1.5 font-mono text-xs text-slate-900 focus:border-cyan-500 focus:outline-none dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100"
          />
          <div className="flex flex-wrap gap-1.5">
            {COMMON_EXPORT_TAGS.map((t) => {
              const active = parsedTags?.includes(t);
              return (
                <button
                  key={t}
                  type="button"
                  onClick={() => toggleQuickTag(t)}
                  className={`rounded border px-2 py-0.5 font-mono text-[11px] transition ${
                    active
                      ? 'border-cyan-500 bg-cyan-500/20 text-cyan-600 dark:text-cyan-300'
                      : 'border-slate-200 text-slate-500 hover:bg-slate-100 dark:border-slate-800 dark:text-slate-400 dark:hover:bg-slate-800'
                  }`}
                >
                  &lt;{t}&gt;
                </button>
              );
            })}
          </div>
        </div>

        {/* Actual Dataset Preview Banner */}
        <div className="mt-5 grid grid-cols-2 gap-4 rounded-xl border border-slate-200 bg-slate-50 p-4 dark:border-slate-800 dark:bg-slate-950/70 md:grid-cols-5">
          <div>
            <div className="text-[11px] uppercase tracking-wider text-slate-400">
              Subdomains
            </div>
            <div className="mt-1 font-mono text-xl font-bold text-slate-900 dark:text-white">
              {loadingPreview ? '…' : preview?.subdomains_count ?? 0}
            </div>
          </div>
          <div>
            <div className="text-[11px] uppercase tracking-wider text-slate-400">
              Crawled Pages
            </div>
            <div className="mt-1 font-mono text-xl font-bold text-cyan-600 dark:text-cyan-400">
              {loadingPreview ? '…' : preview?.pages_count ?? 0}
            </div>
          </div>
          <div>
            <div className="text-[11px] uppercase tracking-wider text-slate-400">
              HTML Elements
            </div>
            <div className="mt-1 font-mono text-xl font-bold text-indigo-600 dark:text-indigo-400">
              {loadingPreview ? '…' : (preview?.elements_count ?? 0).toLocaleString()}
            </div>
          </div>
          <div>
            <div className="text-[11px] uppercase tracking-wider text-slate-400">
              Words
            </div>
            <div className="mt-1 font-mono text-xl font-bold text-slate-900 dark:text-white">
              {loadingPreview ? '…' : (preview?.total_words ?? 0).toLocaleString()}
            </div>
          </div>
          <div>
            <div className="text-[11px] uppercase tracking-wider text-slate-400">
              Characters
            </div>
            <div className="mt-1 font-mono text-xl font-bold text-slate-900 dark:text-white">
              {loadingPreview ? '…' : (preview?.total_chars ?? 0).toLocaleString()}
            </div>
          </div>
        </div>
      </div>

      {/* Export Format Actions */}
      <div className="grid grid-cols-1 gap-4 md:grid-cols-2 lg:grid-cols-3">
        <button
          type="button"
          disabled={downloadingFmt !== null || (preview?.pages_count ?? 0) === 0}
          onClick={() => handleDownload('pdf')}
          className="flex items-center justify-between rounded-xl border border-slate-200 bg-white p-5 text-left transition hover:border-cyan-500/60 hover:bg-slate-50 disabled:opacity-50 dark:border-slate-800 dark:bg-slate-900/90 dark:hover:bg-slate-900"
        >
          <div className="flex items-start gap-3.5">
            <div className="rounded-lg bg-rose-500/15 p-2.5 text-rose-500">
              <FileText className="h-6 w-6" />
            </div>
            <div>
              <div className="text-sm font-semibold text-slate-900 dark:text-white">
                Professional PDF Report
              </div>
              <div className="mt-0.5 text-xs text-slate-500 dark:text-slate-400">
                Subdomain summary, HTML tag labels, stats, and full content for {preview?.pages_count ?? 0} pages.
              </div>
            </div>
          </div>
          {downloadingFmt === 'pdf' ? (
            <Loader2 className="h-5 w-5 animate-spin text-cyan-500" />
          ) : (
            <Download className="h-5 w-5 text-slate-400" />
          )}
        </button>

        <button
          type="button"
          disabled={downloadingFmt !== null || (preview?.pages_count ?? 0) === 0}
          onClick={() => handleDownload('docx')}
          className="flex items-center justify-between rounded-xl border border-slate-200 bg-white p-5 text-left transition hover:border-cyan-500/60 hover:bg-slate-50 disabled:opacity-50 dark:border-slate-800 dark:bg-slate-900/90 dark:hover:bg-slate-900"
        >
          <div className="flex items-start gap-3.5">
            <div className="rounded-lg bg-blue-500/15 p-2.5 text-blue-500">
              <FileType2 className="h-6 w-6" />
            </div>
            <div>
              <div className="text-sm font-semibold text-slate-900 dark:text-white">
                Editable Microsoft Word (DOCX)
              </div>
              <div className="mt-0.5 text-xs text-slate-500 dark:text-slate-400">
                Organized by subdomain &amp; page with HTML tag labels and un-truncated text.
              </div>
            </div>
          </div>
          {downloadingFmt === 'docx' ? (
            <Loader2 className="h-5 w-5 animate-spin text-cyan-500" />
          ) : (
            <Download className="h-5 w-5 text-slate-400" />
          )}
        </button>

        <button
          type="button"
          disabled={downloadingFmt !== null}
          onClick={() => handleDownload('json')}
          className="flex items-center justify-between rounded-xl border border-slate-200 bg-white p-5 text-left transition hover:border-cyan-500/60 hover:bg-slate-50 disabled:opacity-50 dark:border-slate-800 dark:bg-slate-900/90 dark:hover:bg-slate-900"
        >
          <div className="flex items-start gap-3.5">
            <div className="rounded-lg bg-amber-500/15 p-2.5 text-amber-500">
              <FileJson className="h-6 w-6" />
            </div>
            <div>
              <div className="text-sm font-semibold text-slate-900 dark:text-white">
                Structured Dataset (JSON)
              </div>
              <div className="mt-0.5 text-xs text-slate-500 dark:text-slate-400">
                Complete element records with raw HTML, attributes, XPath, and DOM hierarchy.
              </div>
            </div>
          </div>
          {downloadingFmt === 'json' ? (
            <Loader2 className="h-5 w-5 animate-spin text-cyan-500" />
          ) : (
            <Download className="h-5 w-5 text-slate-400" />
          )}
        </button>

        <button
          type="button"
          disabled={downloadingFmt !== null}
          onClick={() => handleDownload('csv')}
          className="flex items-center justify-between rounded-xl border border-slate-200 bg-white p-5 text-left transition hover:border-cyan-500/60 hover:bg-slate-50 disabled:opacity-50 dark:border-slate-800 dark:bg-slate-900/90 dark:hover:bg-slate-900"
        >
          <div className="flex items-start gap-3.5">
            <div className="rounded-lg bg-emerald-500/15 p-2.5 text-emerald-500">
              <FileSpreadsheet className="h-6 w-6" />
            </div>
            <div>
              <div className="text-sm font-semibold text-slate-900 dark:text-white">
                Element-Level CSV
              </div>
              <div className="mt-0.5 text-xs text-slate-500 dark:text-slate-400">
                One HTML element per row with tag, text, attributes, XPath, URL, and subdomain.
              </div>
            </div>
          </div>
          {downloadingFmt === 'csv' ? (
            <Loader2 className="h-5 w-5 animate-spin text-cyan-500" />
          ) : (
            <Download className="h-5 w-5 text-slate-400" />
          )}
        </button>

        <button
          type="button"
          disabled={downloadingFmt !== null || (preview?.pages_count ?? 0) === 0}
          onClick={() => handleDownload('html')}
          className="flex items-center justify-between rounded-xl border border-slate-200 bg-white p-5 text-left transition hover:border-cyan-500/60 hover:bg-slate-50 disabled:opacity-50 dark:border-slate-800 dark:bg-slate-900/90 dark:hover:bg-slate-900"
        >
          <div className="flex items-start gap-3.5">
            <div className="rounded-lg bg-cyan-500/15 p-2.5 text-cyan-500">
              <Code2 className="h-6 w-6" />
            </div>
            <div>
              <div className="text-sm font-semibold text-slate-900 dark:text-white">
                Original HTML Snapshot(s)
              </div>
              <div className="mt-0.5 text-xs text-slate-500 dark:text-slate-400">
                Download exact captured HTML ({(preview?.pages_count ?? 0) === 1 ? '.html file' : '.zip archive with index'}).
              </div>
            </div>
          </div>
          {downloadingFmt === 'html' ? (
            <Loader2 className="h-5 w-5 animate-spin text-cyan-500" />
          ) : (
            <Download className="h-5 w-5 text-slate-400" />
          )}
        </button>
      </div>
    </div>
  );
};
