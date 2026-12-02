import React, { useMemo, useState } from 'react';
import {
  ArrowLeft,
  Camera,
  Check,
  Code2,
  Copy,
  Download,
  ExternalLink,
  FileText,
  Layers,
  Link2,
  Search,
} from 'lucide-react';
import { api } from '../api';
import type { PageDetail } from '../types';
import { StatusBadge } from './StatusBadge';

interface Props {
  page: PageDetail | null;
  loading: boolean;
  onBack: () => void;
  onInspectPageElements?: (pageId: number) => void;
  onOpenSnapshots?: () => void;
}

function highlightText(text: string, query: string): React.ReactNode {
  const q = query.trim();
  if (!q) return text;
  const escaped = q.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  const parts = text.split(new RegExp(`(${escaped})`, 'gi'));
  return parts.map((part, idx) =>
    part.toLowerCase() === q.toLowerCase() ? (
      <mark key={idx} className="rounded bg-amber-400/40 px-0.5 text-slate-950 dark:text-white">
        {part}
      </mark>
    ) : (
      <React.Fragment key={idx}>{part}</React.Fragment>
    )
  );
}

export const ContentViewer: React.FC<Props> = ({
  page,
  loading,
  onBack,
  onInspectPageElements,
  onOpenSnapshots,
}) => {
  const [viewMode, setViewMode] = useState<'structured' | 'raw'>('structured');
  const [structuredTab, setStructuredTab] = useState<
    'flow' | 'elements' | 'metadata' | 'links'
  >('flow');
  const [includeChrome, setIncludeChrome] = useState(false);
  const [searchQuery, setSearchQuery] = useState('');
  const [copied, setCopied] = useState(false);

  const rawDisplay = useMemo(() => {
    if (!page) return '';
    return includeChrome ? page.raw_text_with_chrome || page.raw_text : page.raw_text;
  }, [page, includeChrome]);

  const matchCount = useMemo(() => {
    const q = searchQuery.trim();
    if (!q || !page) return 0;
    const escaped = q.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
    const source = viewMode === 'raw' ? rawDisplay : page.raw_text_with_chrome || page.raw_text;
    const matches = source.match(new RegExp(escaped, 'gi'));
    return matches ? matches.length : 0;
  }, [searchQuery, page, viewMode, rawDisplay]);

  if (loading) {
    return (
      <div className="flex h-72 items-center justify-center rounded-xl border border-slate-200 bg-white text-sm text-slate-500 dark:border-slate-800 dark:bg-slate-900">
        Loading extracted page content...
      </div>
    );
  }

  if (!page) {
    return (
      <div className="flex h-72 flex-col items-center justify-center rounded-xl border border-dashed border-slate-300 bg-white/50 text-center dark:border-slate-800 dark:bg-slate-900/40">
        <FileText className="h-8 w-8 text-slate-400" />
        <p className="mt-2 text-sm font-medium text-slate-700 dark:text-slate-300">
          Select a page from Page Explorer to inspect its extracted content
        </p>
      </div>
    );
  }

  const sc = page.structured_content || {};

  const handleCopy = async () => {
    await navigator.clipboard.writeText(rawDisplay || '');
    setCopied(true);
    setTimeout(() => setCopied(false), 1800);
  };

  return (
    <div className="space-y-5">
      {/* Header Bar */}
      <div className="flex flex-wrap items-start justify-between gap-4 rounded-xl border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900/90">
        <div className="min-w-0 flex-1 space-y-1.5">
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={onBack}
              className="inline-flex items-center gap-1 rounded-md border border-slate-200 px-2 py-1 text-xs font-medium text-slate-600 hover:bg-slate-100 dark:border-slate-700 dark:text-slate-300 dark:hover:bg-slate-800"
            >
              <ArrowLeft className="h-3.5 w-3.5" /> Back
            </button>
            <StatusBadge status={page.status} />
            <span className="rounded bg-slate-100 px-2 py-0.5 font-mono text-xs text-slate-600 dark:bg-slate-800 dark:text-slate-300">
              HTTP {page.http_status_code ?? '—'}
            </span>
            <span className="rounded bg-cyan-500/10 px-2 py-0.5 font-mono text-xs text-cyan-600 dark:text-cyan-400">
              {page.render_method}
            </span>
            {onInspectPageElements && (
              <button
                type="button"
                onClick={() => onInspectPageElements(page.id)}
                className="inline-flex items-center gap-1 rounded-md border border-cyan-500/40 bg-cyan-500/10 px-2 py-1 text-xs font-medium text-cyan-600 hover:bg-cyan-500/20 dark:text-cyan-400"
              >
                <Code2 className="h-3.5 w-3.5" /> Inspect DOM ({page.html_elements_count})
              </button>
            )}
            {onOpenSnapshots && (
              <button
                type="button"
                onClick={onOpenSnapshots}
                className="inline-flex items-center gap-1 rounded-md border border-indigo-500/40 bg-indigo-500/10 px-2 py-1 text-xs font-medium text-indigo-600 hover:bg-indigo-500/20 dark:text-indigo-400"
              >
                <Camera className="h-3.5 w-3.5" /> Visual Snapshots
              </button>
            )}
            <a
              href={api.getPageHtmlUrl(page.scan_id, page.id)}
              download={`page_${page.id}_snapshot.html`}
              className="inline-flex items-center gap-1 rounded-md border border-slate-200 px-2 py-1 text-xs font-medium text-slate-600 hover:bg-slate-100 dark:border-slate-700 dark:text-slate-300 dark:hover:bg-slate-800"
            >
              <Download className="h-3.5 w-3.5" /> Raw HTML
            </a>
          </div>
          <h2 className="text-lg font-semibold text-slate-900 dark:text-white">
            {page.title || 'Untitled Page'}
          </h2>
          <div className="flex flex-wrap items-center gap-3 text-xs text-slate-500 dark:text-slate-400">
            <a
              href={page.url}
              target="_blank"
              rel="noreferrer"
              className="inline-flex items-center gap-1 font-mono text-cyan-600 hover:underline dark:text-cyan-400"
            >
              {page.url} <ExternalLink className="h-3 w-3" />
            </a>
          </div>
          {page.meta_description && (
            <p className="text-xs text-slate-600 dark:text-slate-300">{page.meta_description}</p>
          )}
        </div>

        <div className="flex shrink-0 flex-wrap gap-4 border-l border-slate-200 pl-4 text-right dark:border-slate-800">
          <div>
            <div className="text-[11px] uppercase tracking-wider text-slate-400">Words</div>
            <div className="font-mono text-lg font-bold text-slate-900 dark:text-white">
              {page.word_count.toLocaleString()}
            </div>
          </div>
          <div>
            <div className="text-[11px] uppercase tracking-wider text-slate-400">Characters</div>
            <div className="font-mono text-lg font-bold text-slate-900 dark:text-white">
              {page.char_count.toLocaleString()}
            </div>
          </div>
          <div>
            <div className="text-[11px] uppercase tracking-wider text-slate-400">Links</div>
            <div className="font-mono text-lg font-bold text-slate-900 dark:text-white">
              {(page.internal_links_count + page.external_links_count).toLocaleString()}
            </div>
          </div>
        </div>
      </div>

      {/* Mode Switcher & Search */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2">
          <div className="flex rounded-lg border border-slate-200 bg-white p-1 dark:border-slate-800 dark:bg-slate-900">
            <button
              type="button"
              onClick={() => setViewMode('structured')}
              className={`inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 text-xs font-medium transition ${
                viewMode === 'structured'
                  ? 'bg-cyan-600 text-white'
                  : 'text-slate-600 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800'
              }`}
            >
              <Layers className="h-3.5 w-3.5" /> Structured Content View
            </button>
            <button
              type="button"
              onClick={() => setViewMode('raw')}
              className={`inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 text-xs font-medium transition ${
                viewMode === 'raw'
                  ? 'bg-cyan-600 text-white'
                  : 'text-slate-600 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800'
              }`}
            >
              <Code2 className="h-3.5 w-3.5" /> Raw Text View
            </button>
          </div>

          {viewMode === 'structured' && (
            <div className="flex rounded-lg border border-slate-200 bg-white p-1 text-xs dark:border-slate-800 dark:bg-slate-900">
              {(
                [
                  ['flow', 'Reading Flow'],
                  ['elements', 'HTML Elements'],
                  ['metadata', 'Metadata & JSON-LD'],
                  ['links', `Links (${page.internal_links.length + page.external_links.length})`],
                ] as const
              ).map(([k, lbl]) => (
                <button
                  key={k}
                  type="button"
                  onClick={() => setStructuredTab(k)}
                  className={`rounded-md px-2.5 py-1 font-medium transition ${
                    structuredTab === k
                      ? 'bg-slate-900 text-white dark:bg-slate-700'
                      : 'text-slate-600 hover:text-slate-900 dark:text-slate-400 dark:hover:text-white'
                  }`}
                >
                  {lbl}
                </button>
              ))}
            </div>
          )}
        </div>

        <div className="flex items-center gap-2">
          <div className="relative">
            <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-slate-400" />
            <input
              type="text"
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              placeholder="Find word or phrase in page..."
              className="w-64 rounded-lg border border-slate-200 bg-white py-1.5 pl-9 pr-3 text-sm text-slate-900 focus:border-cyan-500 focus:outline-none dark:border-slate-800 dark:bg-slate-900 dark:text-slate-100"
            />
          </div>
          {searchQuery.trim() && (
            <span className="rounded-md bg-amber-500/15 px-2.5 py-1 font-mono text-xs font-medium text-amber-600 dark:text-amber-400">
              {matchCount} match{matchCount === 1 ? '' : 'es'}
            </span>
          )}
        </div>
      </div>

      {/* Content Area */}
      {viewMode === 'raw' ? (
        <div className="rounded-xl border border-slate-200 bg-white dark:border-slate-800 dark:bg-slate-900/90">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 px-5 py-3 dark:border-slate-800">
            <label className="flex cursor-pointer items-center gap-2 text-xs text-slate-600 dark:text-slate-300">
              <input
                type="checkbox"
                checked={includeChrome}
                onChange={(e) => setIncludeChrome(e.target.checked)}
                className="rounded border-slate-300 dark:border-slate-700"
              />
              Include navigation menu &amp; footer chrome text
            </label>
            <button
              type="button"
              onClick={handleCopy}
              className="inline-flex items-center gap-1.5 rounded-md border border-slate-200 px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-100 dark:border-slate-700 dark:text-slate-200 dark:hover:bg-slate-800"
            >
              {copied ? <Check className="h-3.5 w-3.5 text-emerald-500" /> : <Copy className="h-3.5 w-3.5" />}
              {copied ? 'Copied' : 'Copy Raw Text'}
            </button>
          </div>
          <pre className="max-h-[650px] overflow-y-auto whitespace-pre-wrap p-5 font-mono text-xs leading-6 text-slate-800 dark:text-slate-200">
            {rawDisplay ? highlightText(rawDisplay, searchQuery) : 'No textual content extracted.'}
          </pre>
        </div>
      ) : structuredTab === 'flow' ? (
        <div className="space-y-3 rounded-xl border border-slate-200 bg-white p-6 dark:border-slate-800 dark:bg-slate-900/90">
          {(sc.ordered_blocks || []).length > 0 ? (
            (sc.ordered_blocks || []).map((block, idx) => {
              const t = block.type.toLowerCase();
              const isHeading = t.startsWith('h');
              return (
                <div key={idx} className="flex items-start gap-3">
                  <span className="mt-0.5 w-12 shrink-0 rounded bg-slate-100 px-1.5 py-0.5 text-center font-mono text-[10px] font-semibold uppercase text-slate-500 dark:bg-slate-800 dark:text-slate-400">
                    {block.type}
                  </span>
                  <div
                    className={`min-w-0 flex-1 whitespace-pre-wrap ${
                      isHeading
                        ? 'text-base font-semibold text-slate-900 dark:text-white'
                        : t === 'table'
                        ? 'rounded bg-slate-50 p-2 font-mono text-xs text-slate-700 dark:bg-slate-950 dark:text-slate-300'
                        : 'text-sm leading-relaxed text-slate-700 dark:text-slate-200'
                    }`}
                  >
                    {highlightText(block.text, searchQuery)}
                  </div>
                </div>
              );
            })
          ) : (
            <div className="whitespace-pre-wrap text-sm text-slate-700 dark:text-slate-200">
              {page.raw_text ? highlightText(page.raw_text, searchQuery) : 'No blocks extracted.'}
            </div>
          )}
        </div>
      ) : structuredTab === 'elements' ? (
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
          <div className="rounded-xl border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900/90">
            <h4 className="text-xs font-semibold uppercase tracking-wider text-slate-500">
              Headings (H1–H6) · {(sc.headings || []).length}
            </h4>
            <div className="mt-3 max-h-72 space-y-2 overflow-y-auto">
              {(sc.headings || []).map((h, i) => (
                <div key={i} className="flex items-start gap-2 text-sm">
                  <span className="rounded bg-cyan-500/15 px-1.5 py-0.5 font-mono text-[10px] font-bold text-cyan-600 dark:text-cyan-400">
                    {h.level}
                  </span>
                  <span className="text-slate-800 dark:text-slate-200">
                    {highlightText(h.text, searchQuery)}
                  </span>
                </div>
              ))}
            </div>
          </div>

          <div className="rounded-xl border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900/90">
            <h4 className="text-xs font-semibold uppercase tracking-wider text-slate-500">
              Buttons, Form Labels &amp; ARIA Labels
            </h4>
            <div className="mt-3 max-h-72 space-y-2 overflow-y-auto text-xs">
              {(sc.buttons || []).length > 0 && (
                <div>
                  <div className="font-semibold text-slate-700 dark:text-slate-300">Buttons:</div>
                  <div className="mt-1 flex flex-wrap gap-1.5">
                    {(sc.buttons || []).map((b, i) => (
                      <span
                        key={i}
                        className="rounded border border-slate-200 bg-slate-50 px-2 py-0.5 dark:border-slate-700 dark:bg-slate-800"
                      >
                        {highlightText(b, searchQuery)}
                      </span>
                    ))}
                  </div>
                </div>
              )}
              {(sc.form_fields || []).length > 0 && (
                <div>
                  <div className="font-semibold text-slate-700 dark:text-slate-300">Forms:</div>
                  <ul className="mt-1 list-disc pl-4 text-slate-600 dark:text-slate-300">
                    {(sc.form_fields || []).map((f, i) => (
                      <li key={i}>
                        <span className="font-mono text-[10px] uppercase text-slate-400">[{f.kind}]</span>{' '}
                        {highlightText(f.text, searchQuery)}
                      </li>
                    ))}
                  </ul>
                </div>
              )}
              {(sc.aria_labels || []).length > 0 && (
                <div>
                  <div className="font-semibold text-slate-700 dark:text-slate-300">ARIA Labels:</div>
                  <ul className="mt-1 list-disc pl-4 text-slate-600 dark:text-slate-300">
                    {(sc.aria_labels || []).map((a, i) => (
                      <li key={i}>
                        <span className="font-mono text-[10px] text-slate-400">&lt;{a.tag}&gt;</span>{' '}
                        {highlightText(a.label, searchQuery)}
                      </li>
                    ))}
                  </ul>
                </div>
              )}
            </div>
          </div>

          <div className="rounded-xl border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900/90">
            <h4 className="text-xs font-semibold uppercase tracking-wider text-slate-500">
              Navigation Menu Items · {(sc.nav_items || []).length}
            </h4>
            <div className="mt-3 flex max-h-60 flex-wrap gap-1.5 overflow-y-auto text-xs">
              {(sc.nav_items || []).map((n, i) => (
                <span
                  key={i}
                  className="rounded bg-slate-100 px-2 py-1 text-slate-700 dark:bg-slate-800 dark:text-slate-300"
                >
                  {highlightText(n, searchQuery)}
                </span>
              ))}
            </div>
          </div>

          <div className="rounded-xl border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900/90">
            <h4 className="text-xs font-semibold uppercase tracking-wider text-slate-500">
              Footer Text · {(sc.footer_items || []).length}
            </h4>
            <div className="mt-3 max-h-60 space-y-1 overflow-y-auto text-xs text-slate-600 dark:text-slate-300">
              {(sc.footer_items || []).map((ft, i) => (
                <div key={i}>{highlightText(ft, searchQuery)}</div>
              ))}
            </div>
          </div>

          {(sc.tables || []).length > 0 && (
            <div className="rounded-xl border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900/90 lg:col-span-2">
              <h4 className="text-xs font-semibold uppercase tracking-wider text-slate-500">
                Extracted Tables · {(sc.tables || []).length}
              </h4>
              <div className="mt-3 space-y-4 overflow-x-auto">
                {(sc.tables || []).map((tbl, tIdx) => (
                  <table key={tIdx} className="w-full border-collapse border border-slate-200 text-xs dark:border-slate-700">
                    {tbl.headers.length > 0 && (
                      <thead>
                        <tr className="bg-slate-100 dark:bg-slate-800">
                          {tbl.headers.map((h, hi) => (
                            <th key={hi} className="border border-slate-200 px-2.5 py-1.5 text-left dark:border-slate-700">
                              {highlightText(h, searchQuery)}
                            </th>
                          ))}
                        </tr>
                      </thead>
                    )}
                    <tbody>
                      {tbl.rows.map((row, ri) => (
                        <tr key={ri}>
                          {row.map((cell, ci) => (
                            <td key={ci} className="border border-slate-200 px-2.5 py-1.5 dark:border-slate-700">
                              {highlightText(cell, searchQuery)}
                            </td>
                          ))}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                ))}
              </div>
            </div>
          )}
        </div>
      ) : structuredTab === 'metadata' ? (
        <div className="space-y-4 rounded-xl border border-slate-200 bg-white p-5 text-xs dark:border-slate-800 dark:bg-slate-900/90">
          <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
            <div>
              <span className="font-semibold text-slate-500">Canonical URL:</span>
              <div className="mt-0.5 break-all font-mono text-slate-800 dark:text-slate-200">
                {page.canonical_url || '—'}
              </div>
            </div>
            <div>
              <span className="font-semibold text-slate-500">Extracted Timestamp:</span>
              <div className="mt-0.5 font-mono text-slate-800 dark:text-slate-200">
                {page.extracted_at ? new Date(page.extracted_at).toLocaleString() : '—'}
              </div>
            </div>
            <div>
              <span className="font-semibold text-slate-500">Meta Title:</span>
              <div className="mt-0.5 text-slate-800 dark:text-slate-200">{page.meta_title || '—'}</div>
            </div>
            <div>
              <span className="font-semibold text-slate-500">Meta Keywords:</span>
              <div className="mt-0.5 text-slate-800 dark:text-slate-200">{page.meta_keywords || '—'}</div>
            </div>
          </div>

          {page.breadcrumbs.length > 0 && (
            <div>
              <span className="font-semibold text-slate-500">Breadcrumbs:</span>
              <div className="mt-1 flex flex-wrap items-center gap-1.5">
                {page.breadcrumbs.map((b, i) => (
                  <span key={i} className="rounded bg-slate-100 px-2 py-0.5 dark:bg-slate-800">
                    {b}
                  </span>
                ))}
              </div>
            </div>
          )}

          {Object.keys(page.og_metadata || {}).length > 0 && (
            <div>
              <span className="font-semibold text-slate-500">Open Graph &amp; Social Metadata:</span>
              <div className="mt-1.5 grid grid-cols-1 gap-1.5 rounded-lg bg-slate-50 p-3 font-mono dark:bg-slate-950">
                {Object.entries(page.og_metadata).map(([k, v]) => (
                  <div key={k} className="break-all">
                    <span className="text-cyan-600 dark:text-cyan-400">{k}:</span> {v}
                  </div>
                ))}
              </div>
            </div>
          )}

          {page.structured_data_jsonld.length > 0 && (
            <div>
              <span className="font-semibold text-slate-500">Structured Data (JSON-LD):</span>
              <pre className="mt-1.5 max-h-72 overflow-auto rounded-lg bg-slate-950 p-3 font-mono text-[11px] text-emerald-300">
                {JSON.stringify(page.structured_data_jsonld, null, 2)}
              </pre>
            </div>
          )}
        </div>
      ) : (
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
          <div className="rounded-xl border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900/90">
            <h4 className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-slate-500">
              <Link2 className="h-3.5 w-3.5 text-cyan-500" /> Internal Links ({page.internal_links.length})
            </h4>
            <ul className="mt-3 max-h-72 space-y-1.5 overflow-y-auto font-mono text-xs">
              {page.internal_links.map((lnk, i) => (
                <li key={i} className="truncate">
                  <a href={lnk} target="_blank" rel="noreferrer" className="text-cyan-600 hover:underline dark:text-cyan-400">
                    {lnk}
                  </a>
                </li>
              ))}
            </ul>
          </div>

          <div className="rounded-xl border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900/90">
            <h4 className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-slate-500">
              <ExternalLink className="h-3.5 w-3.5 text-amber-500" /> External Links ({page.external_links.length})
            </h4>
            <ul className="mt-3 max-h-72 space-y-1.5 overflow-y-auto font-mono text-xs">
              {page.external_links.map((lnk, i) => (
                <li key={i} className="truncate">
                  <a href={lnk} target="_blank" rel="noreferrer" className="text-slate-700 hover:underline dark:text-slate-300">
                    {lnk}
                  </a>
                </li>
              ))}
            </ul>
          </div>

          <div className="rounded-xl border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900/90">
            <h4 className="text-xs font-semibold uppercase tracking-wider text-slate-500">
              Document Links (PDF / DOCX / XLSX) · {page.document_links.length}
            </h4>
            <ul className="mt-3 max-h-56 space-y-1.5 overflow-y-auto font-mono text-xs">
              {page.document_links.length === 0 ? (
                <li className="text-slate-400">No document links detected on this page.</li>
              ) : (
                page.document_links.map((d, i) => (
                  <li key={i} className="truncate">
                    <a href={d} target="_blank" rel="noreferrer" className="text-emerald-600 hover:underline dark:text-emerald-400">
                      {d}
                    </a>
                  </li>
                ))
              )}
            </ul>
          </div>

          <div className="rounded-xl border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900/90">
            <h4 className="text-xs font-semibold uppercase tracking-wider text-slate-500">
              Image URLs &amp; Alt Text · {page.image_urls.length}
            </h4>
            <ul className="mt-3 max-h-56 space-y-1.5 overflow-y-auto text-xs">
              {page.image_urls.slice(0, 100).map((img, i) => (
                <li key={i} className="truncate">
                  <span className="font-medium text-slate-700 dark:text-slate-300">
                    {img.alt ? `"${img.alt}" — ` : ''}
                  </span>
                  <span className="font-mono text-slate-500">{img.src}</span>
                </li>
              ))}
            </ul>
          </div>
        </div>
      )}
    </div>
  );
};
