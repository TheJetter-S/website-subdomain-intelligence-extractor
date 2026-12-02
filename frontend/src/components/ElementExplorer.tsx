import React, { useEffect, useState } from 'react';
import {
  Check,
  ChevronLeft,
  ChevronRight,
  Code2,
  Copy,
  ExternalLink,
  Search,
} from 'lucide-react';
import { api } from '../api';
import type {
  HtmlElementRecord,
  PageSummary,
  PaginatedElements,
  Subdomain,
  TagCount,
} from '../types';

interface Props {
  scanId: string;
  subdomains: Subdomain[];
  initialTag?: string;
  initialSubdomainId?: number | null;
  initialPageId?: number | null;
  onOpenPageInViewer?: (pageId: number) => void;
}

const VIS_BADGES: Record<string, string> = {
  visible: 'bg-emerald-500/15 text-emerald-600 dark:text-emerald-400 border-emerald-500/30',
  hidden: 'bg-rose-500/15 text-rose-600 dark:text-rose-400 border-rose-500/30',
  metadata: 'bg-indigo-500/15 text-indigo-600 dark:text-indigo-400 border-indigo-500/30',
  structured_data: 'bg-amber-500/15 text-amber-600 dark:text-amber-400 border-amber-500/30',
  iframe: 'bg-cyan-500/15 text-cyan-600 dark:text-cyan-400 border-cyan-500/30',
};

export const ElementExplorer: React.FC<Props> = ({
  scanId,
  subdomains,
  initialTag = 'all',
  initialSubdomainId = null,
  initialPageId = null,
  onOpenPageInViewer,
}) => {
  const [subdomainId, setSubdomainId] = useState<number | null>(initialSubdomainId);
  const [pageId, setPageId] = useState<number | null>(initialPageId);
  const [tagFilter, setTagFilter] = useState<string>(initialTag || 'all');
  const [visibilityFilter, setVisibilityFilter] = useState<string>('all');
  const [search, setSearch] = useState('');
  const [htmlIdFilter, setHtmlIdFilter] = useState('');
  const [cssClassFilter, setCssClassFilter] = useState('');
  const [sortBy, setSortBy] = useState<'element_order' | 'dom_depth' | 'tag_name'>('element_order');
  const [sortDir, setSortDir] = useState<'asc' | 'desc'>('asc');
  const [pageNum, setPageNum] = useState(1);

  const [availableTags, setAvailableTags] = useState<TagCount[]>([]);
  const [pagesForFilter, setPagesForFilter] = useState<PageSummary[]>([]);
  const [elementsData, setElementsData] = useState<PaginatedElements>({
    items: [],
    total: 0,
    page: 1,
    page_size: 50,
    total_pages: 1,
  });
  const [selectedEl, setSelectedEl] = useState<HtmlElementRecord | null>(null);
  const [loading, setLoading] = useState(false);
  const [copiedRaw, setCopiedRaw] = useState(false);

  useEffect(() => {
    setTagFilter(initialTag || 'all');
    setSubdomainId(initialSubdomainId ?? null);
    setPageId(initialPageId ?? null);
    setPageNum(1);
  }, [initialTag, initialSubdomainId, initialPageId]);

  useEffect(() => {
    api
      .getHtmlIntelligence(scanId, subdomainId, pageId)
      .then((res) => setAvailableTags(res.tag_distribution))
      .catch(() => {});
  }, [scanId, subdomainId, pageId]);

  useEffect(() => {
    api
      .listPages(scanId, { subdomainId, status: 'crawled', page: 1, pageSize: 200 })
      .then((res) => setPagesForFilter(res.items))
      .catch(() => {});
  }, [scanId, subdomainId]);

  useEffect(() => {
    let active = true;
    setLoading(true);
    api
      .listElements(scanId, {
        subdomainId,
        pageId,
        tagName: tagFilter,
        visibilityStatus: visibilityFilter,
        htmlId: htmlIdFilter,
        cssClass: cssClassFilter,
        search,
        sortBy,
        sortDir,
        page: pageNum,
        pageSize: 50,
      })
      .then((res) => {
        if (!active) return;
        setElementsData(res);
        if (res.items.length > 0 && (!selectedEl || !res.items.some((i) => i.id === selectedEl.id))) {
          setSelectedEl(res.items[0]);
        } else if (res.items.length === 0) {
          setSelectedEl(null);
        }
      })
      .catch(() => {})
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [
    scanId,
    subdomainId,
    pageId,
    tagFilter,
    visibilityFilter,
    htmlIdFilter,
    cssClassFilter,
    search,
    sortBy,
    sortDir,
    pageNum,
  ]);

  const handleCopyRaw = async () => {
    if (!selectedEl) return;
    await navigator.clipboard.writeText(selectedEl.raw_html);
    setCopiedRaw(true);
    setTimeout(() => setCopiedRaw(false), 1600);
  };

  return (
    <div className="space-y-4">
      {/* Filter Controls */}
      <div className="flex flex-wrap items-center gap-2 rounded-xl border border-slate-200 bg-white p-3 dark:border-slate-800 dark:bg-slate-900/90">
        <select
          value={subdomainId ?? ''}
          onChange={(e) => {
            setSubdomainId(e.target.value ? Number(e.target.value) : null);
            setPageId(null);
            setPageNum(1);
          }}
          className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100"
        >
          <option value="">All Subdomains</option>
          {subdomains.map((s) => (
            <option key={s.id} value={s.id}>
              {s.hostname}
            </option>
          ))}
        </select>

        <select
          value={pageId ?? ''}
          onChange={(e) => {
            setPageId(e.target.value ? Number(e.target.value) : null);
            setPageNum(1);
          }}
          className="max-w-xs rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100"
        >
          <option value="">All Pages ({pagesForFilter.length})</option>
          {pagesForFilter.map((p) => (
            <option key={p.id} value={p.id}>
              {p.title ? `${p.title.slice(0, 38)} — ` : ''}
              {p.url}
            </option>
          ))}
        </select>

        <select
          value={tagFilter}
          onChange={(e) => {
            setTagFilter(e.target.value);
            setPageNum(1);
          }}
          className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 font-mono text-xs dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100"
        >
          <option value="all">All HTML Tags</option>
          {availableTags.map((t) => (
            <option key={t.tag} value={t.tag}>
              &lt;{t.tag}&gt; ({t.count.toLocaleString()})
            </option>
          ))}
        </select>

        <select
          value={visibilityFilter}
          onChange={(e) => {
            setVisibilityFilter(e.target.value);
            setPageNum(1);
          }}
          className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100"
        >
          <option value="all">All Visibility</option>
          <option value="visible">Visible</option>
          <option value="hidden">Hidden DOM</option>
          <option value="metadata">Metadata (&lt;head&gt;)</option>
          <option value="structured_data">JSON-LD</option>
          <option value="iframe">Iframe</option>
        </select>

        <div className="relative flex-1 min-w-[180px]">
          <Search className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-slate-400" />
          <input
            type="text"
            value={search}
            onChange={(e) => {
              setSearch(e.target.value);
              setPageNum(1);
            }}
            placeholder="Search text, ID, class, XPath..."
            className="w-full rounded-lg border border-slate-200 bg-white py-1.5 pl-8 pr-2.5 text-xs focus:border-cyan-500 focus:outline-none dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100"
          />
        </div>

        <input
          type="text"
          value={htmlIdFilter}
          onChange={(e) => {
            setHtmlIdFilter(e.target.value);
            setPageNum(1);
          }}
          placeholder="#id"
          className="w-24 rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 font-mono text-xs focus:border-cyan-500 focus:outline-none dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100"
        />

        <input
          type="text"
          value={cssClassFilter}
          onChange={(e) => {
            setCssClassFilter(e.target.value);
            setPageNum(1);
          }}
          placeholder=".class"
          className="w-28 rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 font-mono text-xs focus:border-cyan-500 focus:outline-none dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100"
        />

        <select
          value={`${sortBy}:${sortDir}`}
          onChange={(e) => {
            const [sb, sd] = e.target.value.split(':');
            setSortBy(sb as 'element_order' | 'dom_depth' | 'tag_name');
            setSortDir(sd as 'asc' | 'desc');
            setPageNum(1);
          }}
          className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100"
        >
          <option value="element_order:asc">Order ↑</option>
          <option value="element_order:desc">Order ↓</option>
          <option value="dom_depth:asc">DOM Depth ↑</option>
          <option value="dom_depth:desc">DOM Depth ↓</option>
          <option value="tag_name:asc">Tag Name A–Z</option>
        </select>
      </div>

      {/* Master-Detail Split */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
        {/* Elements List */}
        <div className="flex flex-col rounded-xl border border-slate-200 bg-white dark:border-slate-800 dark:bg-slate-900/90 lg:col-span-6">
          <div className="flex items-center justify-between border-b border-slate-200 px-4 py-2.5 text-xs text-slate-500 dark:border-slate-800">
            <span>
              {loading
                ? 'Loading elements...'
                : `${elementsData.total.toLocaleString()} matching HTML elements`}
            </span>
            <span>
              Page {elementsData.page}/{elementsData.total_pages}
            </span>
          </div>

          <div className="max-h-[620px] divide-y divide-slate-200 overflow-y-auto dark:divide-slate-800">
            {elementsData.items.length === 0 ? (
              <div className="p-8 text-center text-xs text-slate-400">
                No HTML elements match your current filters.
              </div>
            ) : (
              elementsData.items.map((el) => {
                const isSelected = selectedEl?.id === el.id;
                const visCls = VIS_BADGES[el.visibility_status] || VIS_BADGES.visible;
                return (
                  <div
                    key={el.id}
                    onClick={() => setSelectedEl(el)}
                    className={`cursor-pointer px-4 py-3 transition ${
                      isSelected
                        ? 'bg-cyan-500/10'
                        : 'hover:bg-slate-50 dark:hover:bg-slate-800/50'
                    }`}
                  >
                    <div className="flex flex-wrap items-center gap-1.5">
                      <span className="font-mono text-[11px] text-slate-400">
                        #{el.element_order}
                      </span>
                      <span className="rounded bg-slate-900 px-1.5 py-0.5 font-mono text-[11px] font-semibold text-cyan-300 dark:bg-slate-800">
                        &lt;{el.tag_name}&gt;
                      </span>
                      <span
                        className={`rounded-full border px-2 py-0.5 text-[10px] font-medium capitalize ${visCls}`}
                      >
                        {el.visibility_status.replace('_', ' ')}
                      </span>
                      {el.html_id && (
                        <span className="rounded bg-amber-500/10 px-1.5 py-0.5 font-mono text-[10px] text-amber-600 dark:text-amber-400">
                          #{el.html_id}
                        </span>
                      )}
                      {el.css_classes.slice(0, 2).map((cls) => (
                        <span
                          key={cls}
                          className="rounded bg-slate-100 px-1.5 py-0.5 font-mono text-[10px] text-slate-600 dark:bg-slate-800 dark:text-slate-400"
                        >
                          .{cls}
                        </span>
                      ))}
                    </div>
                    <p className="mt-1.5 line-clamp-2 text-xs text-slate-800 dark:text-slate-200">
                      {el.text_content || <span className="italic text-slate-400">(no text content)</span>}
                    </p>
                    <div className="mt-1 truncate font-mono text-[10px] text-slate-400">
                      {el.xpath} · {el.page_url}
                    </div>
                  </div>
                );
              })
            )}
          </div>

          <div className="flex items-center justify-between border-t border-slate-200 px-4 py-2 text-xs dark:border-slate-800">
            <button
              type="button"
              disabled={elementsData.page <= 1}
              onClick={() => setPageNum((p) => Math.max(1, p - 1))}
              className="inline-flex items-center gap-1 rounded border border-slate-200 px-2 py-1 disabled:opacity-40 dark:border-slate-700"
            >
              <ChevronLeft className="h-3.5 w-3.5" /> Prev
            </button>
            <button
              type="button"
              disabled={elementsData.page >= elementsData.total_pages}
              onClick={() => setPageNum((p) => p + 1)}
              className="inline-flex items-center gap-1 rounded border border-slate-200 px-2 py-1 disabled:opacity-40 dark:border-slate-700"
            >
              Next <ChevronRight className="h-3.5 w-3.5" />
            </button>
          </div>
        </div>

        {/* Element Inspector */}
        <div className="rounded-xl border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900/90 lg:col-span-6">
          {!selectedEl ? (
            <div className="flex h-80 flex-col items-center justify-center text-center text-xs text-slate-400">
              <Code2 className="mb-2 h-7 w-7 opacity-60" />
              Select any HTML element on the left to inspect its complete text, raw HTML, attributes,
              and DOM hierarchy.
            </div>
          ) : (
            <div className="space-y-4">
              <div className="flex flex-wrap items-start justify-between gap-2 border-b border-slate-200 pb-3 dark:border-slate-800">
                <div>
                  <div className="flex items-center gap-2">
                    <span className="rounded bg-cyan-600 px-2 py-0.5 font-mono text-xs font-bold text-white">
                      &lt;{selectedEl.tag_name}&gt;
                    </span>
                    <span className="font-mono text-xs text-slate-500">
                      Order #{selectedEl.element_order} · Depth {selectedEl.dom_depth}
                    </span>
                    <span
                      className={`rounded-full border px-2 py-0.5 text-[10px] font-medium capitalize ${
                        VIS_BADGES[selectedEl.visibility_status] || VIS_BADGES.visible
                      }`}
                    >
                      {selectedEl.visibility_status.replace('_', ' ')}
                    </span>
                  </div>
                  <div className="mt-1.5 flex flex-wrap items-center gap-2 text-xs">
                    <a
                      href={selectedEl.page_url}
                      target="_blank"
                      rel="noreferrer"
                      className="inline-flex items-center gap-1 font-mono text-cyan-600 hover:underline dark:text-cyan-400"
                    >
                      {selectedEl.page_url} <ExternalLink className="h-3 w-3" />
                    </a>
                    {onOpenPageInViewer && (
                      <button
                        type="button"
                        onClick={() => onOpenPageInViewer(selectedEl.page_id)}
                        className="rounded border border-slate-200 px-2 py-0.5 text-[11px] hover:bg-slate-100 dark:border-slate-700 dark:hover:bg-slate-800"
                      >
                        Open Page
                      </button>
                    )}
                  </div>
                </div>
              </div>

              <div>
                <div className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">
                  XPath &amp; Parent Hierarchy
                </div>
                <div className="mt-1 rounded bg-slate-50 p-2 font-mono text-xs text-slate-800 dark:bg-slate-950 dark:text-cyan-300">
                  {selectedEl.xpath}
                </div>
                {selectedEl.parent_hierarchy.length > 0 && (
                  <div className="mt-2 flex flex-wrap items-center gap-1 font-mono text-[11px]">
                    {selectedEl.parent_hierarchy.map((anc, i) => (
                      <React.Fragment key={i}>
                        <span className="rounded bg-slate-100 px-1.5 py-0.5 text-slate-700 dark:bg-slate-800 dark:text-slate-300">
                          {anc.tag}
                          {anc.id ? `#${anc.id}` : ''}
                        </span>
                        <span className="text-slate-400">/</span>
                      </React.Fragment>
                    ))}
                    <span className="rounded bg-cyan-500/20 px-1.5 py-0.5 font-semibold text-cyan-600 dark:text-cyan-300">
                      {selectedEl.tag_name}
                    </span>
                  </div>
                )}
              </div>

              <div>
                <div className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">
                  Extracted Text Content (Complete)
                </div>
                <div className="mt-1 max-h-44 overflow-y-auto whitespace-pre-wrap rounded-lg border border-slate-200 bg-slate-50 p-3 text-xs leading-relaxed text-slate-900 dark:border-slate-800 dark:bg-slate-950 dark:text-slate-100">
                  {selectedEl.text_content || '(empty)'}
                </div>
              </div>

              <div>
                <div className="flex items-center justify-between">
                  <span className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">
                    Raw HTML
                  </span>
                  <button
                    type="button"
                    onClick={handleCopyRaw}
                    className="inline-flex items-center gap-1 rounded border border-slate-200 px-2 py-0.5 text-[11px] hover:bg-slate-100 dark:border-slate-700 dark:hover:bg-slate-800"
                  >
                    {copiedRaw ? <Check className="h-3 w-3 text-emerald-500" /> : <Copy className="h-3 w-3" />}
                    {copiedRaw ? 'Copied' : 'Copy HTML'}
                  </button>
                </div>
                <pre className="mt-1 max-h-48 overflow-auto whitespace-pre-wrap break-all rounded-lg bg-slate-950 p-3 font-mono text-[11px] text-emerald-300">
                  {selectedEl.raw_html}
                </pre>
              </div>

              <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
                <div>
                  <div className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">
                    HTML Attributes
                  </div>
                  <pre className="mt-1 max-h-36 overflow-auto rounded-lg bg-slate-50 p-2.5 font-mono text-[11px] text-slate-700 dark:bg-slate-950 dark:text-slate-300">
                    {JSON.stringify(selectedEl.attributes_json, null, 2)}
                  </pre>
                </div>
                <div>
                  <div className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">
                    Direct Children ({selectedEl.children_info.length})
                  </div>
                  <div className="mt-1 max-h-36 overflow-y-auto rounded-lg bg-slate-50 p-2.5 font-mono text-[11px] dark:bg-slate-950">
                    {selectedEl.children_info.length === 0 ? (
                      <span className="text-slate-400">Leaf element (no child tags)</span>
                    ) : (
                      <ul className="space-y-1">
                        {selectedEl.children_info.map((ch, idx) => (
                          <li key={idx} className="text-slate-700 dark:text-slate-300">
                            #{ch.element_order} &lt;{ch.tag}&gt;
                            {ch.id ? `#${ch.id}` : ''}
                            {ch.classes && ch.classes.length > 0 ? `.${ch.classes.join('.')}` : ''}
                          </li>
                        ))}
                      </ul>
                    )}
                  </div>
                </div>
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
};
