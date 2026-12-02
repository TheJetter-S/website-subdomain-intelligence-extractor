import React, { useState } from 'react';
import { ChevronLeft, ChevronRight, Code2, ExternalLink, FileSearch, Search } from 'lucide-react';
import { api } from '../api';
import type { GlobalSearchResult, Subdomain } from '../types';

interface Props {
  scanId: string;
  subdomains: Subdomain[];
  onOpenInViewer: (pageId: number) => void;
  onInspectInElements: (tag: string, pageId: number) => void;
}

function highlightMatch(text: string, q: string): React.ReactNode {
  const term = q.trim();
  if (!term) return text;
  const escaped = term.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  return text.split(new RegExp(`(${escaped})`, 'gi')).map((part, idx) =>
    part.toLowerCase() === term.toLowerCase() ? (
      <mark key={idx} className="rounded bg-amber-400/40 px-0.5 text-slate-950 dark:text-white">
        {part}
      </mark>
    ) : (
      <React.Fragment key={idx}>{part}</React.Fragment>
    )
  );
}

export const GlobalSearch: React.FC<Props> = ({
  scanId,
  subdomains,
  onOpenInViewer,
  onInspectInElements,
}) => {
  const [queryInput, setQueryInput] = useState('');
  const [submittedQuery, setSubmittedQuery] = useState('');
  const [subdomainId, setSubdomainId] = useState<number | null>(null);
  const [tagFilter, setTagFilter] = useState('');
  const [visibilityFilter, setVisibilityFilter] = useState('all');
  const [result, setResult] = useState<GlobalSearchResult | null>(null);
  const [loading, setLoading] = useState(false);

  const runSearch = async (q: string, page = 1) => {
    const trimmed = q.trim();
    if (!trimmed) return;
    setLoading(true);
    setSubmittedQuery(trimmed);
    try {
      const res = await api.globalSearch(scanId, {
        q: trimmed,
        subdomainId,
        tagName: tagFilter.trim() || undefined,
        visibilityStatus: visibilityFilter,
        page,
        pageSize: 30,
      });
      setResult(res);
    } finally {
      setLoading(false);
    }
  };

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    runSearch(queryInput, 1);
  };

  return (
    <div className="space-y-5">
      <form
        onSubmit={handleSubmit}
        className="flex flex-wrap items-center gap-2 rounded-xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900/90"
      >
        <div className="relative flex-1 min-w-[260px]">
          <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-slate-400" />
          <input
            type="text"
            value={queryInput}
            onChange={(e) => setQueryInput(e.target.value)}
            placeholder="Search words, full sentences, HTML tags, CSS classes, #IDs, or URLs across all pages..."
            className="w-full rounded-lg border border-slate-300 bg-white py-2 pl-9 pr-3 text-sm text-slate-900 focus:border-cyan-500 focus:outline-none dark:border-slate-700 dark:bg-slate-950 dark:text-white"
          />
        </div>

        <select
          value={subdomainId ?? ''}
          onChange={(e) => setSubdomainId(e.target.value ? Number(e.target.value) : null)}
          className="rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100"
        >
          <option value="">All Subdomains</option>
          {subdomains.map((s) => (
            <option key={s.id} value={s.id}>
              {s.hostname}
            </option>
          ))}
        </select>

        <input
          type="text"
          value={tagFilter}
          onChange={(e) => setTagFilter(e.target.value)}
          placeholder="Tag (e.g. p, h1)"
          className="w-28 rounded-lg border border-slate-200 bg-white px-2.5 py-2 font-mono text-xs focus:border-cyan-500 focus:outline-none dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100"
        />

        <select
          value={visibilityFilter}
          onChange={(e) => setVisibilityFilter(e.target.value)}
          className="rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100"
        >
          <option value="all">All Visibility</option>
          <option value="visible">Visible</option>
          <option value="hidden">Hidden</option>
          <option value="metadata">Metadata</option>
        </select>

        <button
          type="submit"
          disabled={loading || !queryInput.trim()}
          className="inline-flex items-center gap-1.5 rounded-lg bg-cyan-600 px-4 py-2 text-xs font-semibold text-white transition hover:bg-cyan-500 disabled:opacity-50"
        >
          <Search className="h-3.5 w-3.5" />
          {loading ? 'Searching...' : 'Search Scan'}
        </button>
      </form>

      {!result ? (
        <div className="flex h-60 flex-col items-center justify-center rounded-xl border border-dashed border-slate-300 bg-white/50 text-center text-xs text-slate-400 dark:border-slate-800 dark:bg-slate-900/40">
          <FileSearch className="mb-2 h-8 w-8 opacity-60" />
          Enter any phrase, tag, class, element ID, or URL above to search across all extracted HTML
          elements and pages.
        </div>
      ) : (
        <div className="space-y-3">
          <div className="flex items-center justify-between text-xs text-slate-500 dark:text-slate-400">
            <span>
              Found <strong>{result.total_matches.toLocaleString()}</strong> matching elements for{' '}
              <code className="rounded bg-slate-200 px-1.5 py-0.5 font-mono text-slate-900 dark:bg-slate-800 dark:text-cyan-300">
                {result.query}
              </code>
            </span>
            <span>
              Page {result.page} of {result.total_pages}
            </span>
          </div>

          <div className="space-y-2.5">
            {result.items.length === 0 ? (
              <div className="rounded-xl border border-slate-200 bg-white p-8 text-center text-xs text-slate-400 dark:border-slate-800 dark:bg-slate-900">
                No matches found.
              </div>
            ) : (
              result.items.map((item) => (
                <div
                  key={item.id}
                  className="rounded-xl border border-slate-200 bg-white p-4 transition hover:border-cyan-500/40 dark:border-slate-800 dark:bg-slate-900/90"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="rounded bg-slate-900 px-2 py-0.5 font-mono text-xs font-semibold text-cyan-300 dark:bg-slate-800">
                        &lt;{item.tag_name}&gt;
                      </span>
                      <span className="rounded-full border border-slate-200 px-2 py-0.5 text-[10px] capitalize text-slate-600 dark:border-slate-700 dark:text-slate-300">
                        {item.visibility_status.replace('_', ' ')}
                      </span>
                      <span className="font-mono text-xs font-medium text-slate-700 dark:text-slate-300">
                        {item.subdomain_hostname}
                      </span>
                      {item.html_id && (
                        <span className="font-mono text-[11px] text-amber-500">#{item.html_id}</span>
                      )}
                      {item.css_classes.length > 0 && (
                        <span className="font-mono text-[11px] text-slate-400">
                          .{item.css_classes.slice(0, 3).join('.')}
                        </span>
                      )}
                    </div>

                    <div className="flex items-center gap-1.5">
                      <button
                        type="button"
                        onClick={() => onInspectInElements(item.tag_name, item.page_id)}
                        className="inline-flex items-center gap-1 rounded border border-slate-200 px-2 py-1 text-[11px] text-slate-600 hover:bg-slate-100 dark:border-slate-700 dark:text-slate-300 dark:hover:bg-slate-800"
                      >
                        <Code2 className="h-3 w-3" /> Inspect Tag
                      </button>
                      <button
                        type="button"
                        onClick={() => onOpenInViewer(item.page_id)}
                        className="rounded border border-cyan-500/40 bg-cyan-500/10 px-2 py-1 text-[11px] font-medium text-cyan-600 hover:bg-cyan-500/20 dark:text-cyan-400"
                      >
                        Open Page
                      </button>
                    </div>
                  </div>

                  <p className="mt-2 whitespace-pre-wrap text-sm leading-relaxed text-slate-800 dark:text-slate-100">
                    {highlightMatch(item.text_content || item.raw_html.slice(0, 300), submittedQuery)}
                  </p>

                  <div className="mt-2 flex flex-wrap items-center gap-3 font-mono text-[11px] text-slate-500">
                    <a
                      href={item.page_url}
                      target="_blank"
                      rel="noreferrer"
                      className="inline-flex items-center gap-1 text-cyan-600 hover:underline dark:text-cyan-400"
                    >
                      {highlightMatch(item.page_url, submittedQuery)} <ExternalLink className="h-3 w-3" />
                    </a>
                    <span>{item.xpath}</span>
                  </div>
                </div>
              ))
            )}
          </div>

          {result.total_pages > 1 && (
            <div className="flex items-center justify-end gap-2 text-xs">
              <button
                type="button"
                disabled={result.page <= 1}
                onClick={() => runSearch(submittedQuery, result.page - 1)}
                className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-2.5 py-1 disabled:opacity-40 dark:border-slate-800 dark:bg-slate-900"
              >
                <ChevronLeft className="h-3.5 w-3.5" /> Prev
              </button>
              <button
                type="button"
                disabled={result.page >= result.total_pages}
                onClick={() => runSearch(submittedQuery, result.page + 1)}
                className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-2.5 py-1 disabled:opacity-40 dark:border-slate-800 dark:bg-slate-900"
              >
                Next <ChevronRight className="h-3.5 w-3.5" />
              </button>
            </div>
          )}
        </div>
      )}
    </div>
  );
};
