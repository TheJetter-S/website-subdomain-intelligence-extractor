import React, { useEffect, useState } from 'react';
import { Download, FileJson, FileSpreadsheet, FileText, FileType2, Loader2 } from 'lucide-react';
import { api } from '../api';
import type { ExportPreview } from '../types';

interface Props {
  scanId: string;
  selectedSubdomainIds: number[];
  selectedPageIds: number[];
}

export const ExportCenter: React.FC<Props> = ({
  scanId,
  selectedSubdomainIds,
  selectedPageIds,
}) => {
  const [scope, setScope] = useState<'all' | 'subdomains' | 'pages'>('all');
  const [preview, setPreview] = useState<ExportPreview | null>(null);
  const [loadingPreview, setLoadingPreview] = useState(false);
  const [downloadingFmt, setDownloadingFmt] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    setLoadingPreview(true);
    const subIds = scope === 'subdomains' ? selectedSubdomainIds : undefined;
    const pgIds = scope === 'pages' ? selectedPageIds : undefined;
    api
      .previewExport(scanId, subIds, pgIds)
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
  }, [scanId, scope, selectedSubdomainIds, selectedPageIds]);

  const handleDownload = async (fmt: 'pdf' | 'docx' | 'json' | 'csv') => {
    setDownloadingFmt(fmt);
    try {
      const subIds = scope === 'subdomains' ? selectedSubdomainIds : undefined;
      const pgIds = scope === 'pages' ? selectedPageIds : undefined;
      const url = api.getExportUrl(scanId, fmt, subIds, pgIds);
      const res = await fetch(url);
      if (!res.ok) throw new Error('Export failed');
      const blob = await res.blob();
      const a = document.createElement('a');
      const objectUrl = URL.createObjectURL(blob);
      a.href = objectUrl;
      a.download = `WebIntel_Report_${preview?.root_domain || 'export'}.${fmt}`;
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
          Export Scope &amp; Pre-Download Verification
        </h3>
        <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
          All exported PDF and Word reports include 100% of crawled pages within the selected scope
          without truncating extracted content.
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

        {/* Actual Dataset Preview Banner */}
        <div className="mt-5 grid grid-cols-2 gap-4 rounded-xl border border-slate-200 bg-slate-50 p-4 dark:border-slate-800 dark:bg-slate-950/70 md:grid-cols-4">
          <div>
            <div className="text-[11px] uppercase tracking-wider text-slate-400">
              Subdomains Included
            </div>
            <div className="mt-1 font-mono text-xl font-bold text-slate-900 dark:text-white">
              {loadingPreview ? '…' : preview?.subdomains_count ?? 0}
            </div>
          </div>
          <div>
            <div className="text-[11px] uppercase tracking-wider text-slate-400">
              Crawled Pages Included
            </div>
            <div className="mt-1 font-mono text-xl font-bold text-cyan-600 dark:text-cyan-400">
              {loadingPreview ? '…' : preview?.pages_count ?? 0}
            </div>
          </div>
          <div>
            <div className="text-[11px] uppercase tracking-wider text-slate-400">
              Extracted Words
            </div>
            <div className="mt-1 font-mono text-xl font-bold text-slate-900 dark:text-white">
              {loadingPreview ? '…' : (preview?.total_words ?? 0).toLocaleString()}
            </div>
          </div>
          <div>
            <div className="text-[11px] uppercase tracking-wider text-slate-400">
              Extracted Characters
            </div>
            <div className="mt-1 font-mono text-xl font-bold text-slate-900 dark:text-white">
              {loadingPreview ? '…' : (preview?.total_chars ?? 0).toLocaleString()}
            </div>
          </div>
        </div>
      </div>

      {/* Export Format Actions */}
      <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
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
                Cover page, subdomain inventory, complete URL table, and full un-truncated content
                for all {preview?.pages_count ?? 0} pages.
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
                Formatted Word document with headers/footers, page numbers, tables, and complete
                page-by-page extracted content.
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
                Raw Extracted Dataset (JSON)
              </div>
              <div className="mt-0.5 text-xs text-slate-500 dark:text-slate-400">
                Complete structured JSON including metadata, headings, paragraphs, JSON-LD, links,
                and raw text.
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
                URL Inventory &amp; Metrics (CSV)
              </div>
              <div className="mt-0.5 text-xs text-slate-500 dark:text-slate-400">
                Spreadsheet-ready inventory of all crawled URLs, HTTP codes, word counts, and link
                metrics.
              </div>
            </div>
          </div>
          {downloadingFmt === 'csv' ? (
            <Loader2 className="h-5 w-5 animate-spin text-cyan-500" />
          ) : (
            <Download className="h-5 w-5 text-slate-400" />
          )}
        </button>
      </div>
    </div>
  );
};
