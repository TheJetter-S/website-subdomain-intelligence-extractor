import React, { useEffect, useState } from 'react';
import {
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { Code2, EyeOff, FileText, Hash, Image, Layers, Link2, Table2 } from 'lucide-react';
import { api } from '../api';
import type { HtmlIntelligence as HtmlIntelligenceData, Subdomain } from '../types';

interface Props {
  scanId: string;
  subdomains: Subdomain[];
  onSelectTagInExplorer: (tag: string, subdomainId: number | null) => void;
}

export const HtmlIntelligence: React.FC<Props> = ({
  scanId,
  subdomains,
  onSelectTagInExplorer,
}) => {
  const [subdomainId, setSubdomainId] = useState<number | null>(null);
  const [data, setData] = useState<HtmlIntelligenceData | null>(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    let active = true;
    setLoading(true);
    api
      .getHtmlIntelligence(scanId, subdomainId)
      .then((res) => {
        if (active) setData(res);
      })
      .catch(() => {})
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [scanId, subdomainId]);

  const metrics = data
    ? [
        { label: 'Total HTML Elements', value: data.total_elements, icon: Layers, color: 'text-cyan-500' },
        { label: 'Paragraphs (<p>)', value: data.total_paragraphs, icon: FileText, color: 'text-blue-500' },
        { label: 'Headings (h1–h6)', value: data.total_headings, icon: Hash, color: 'text-indigo-500' },
        { label: 'Links (<a>)', value: data.total_links, icon: Link2, color: 'text-emerald-500' },
        { label: 'Divs (<div>)', value: data.total_divs, icon: Code2, color: 'text-amber-500' },
        { label: 'Spans (<span>)', value: data.total_spans, icon: Code2, color: 'text-violet-500' },
        { label: 'Buttons (<button>)', value: data.total_buttons, icon: Layers, color: 'text-sky-500' },
        { label: 'Images (<img>)', value: data.total_images, icon: Image, color: 'text-pink-500' },
        { label: 'Tables (<table>)', value: data.total_tables, icon: Table2, color: 'text-teal-500' },
        { label: 'Visible Words', value: data.total_visible_words, icon: FileText, color: 'text-emerald-500' },
        { label: 'Hidden Elements', value: data.total_hidden_elements, icon: EyeOff, color: 'text-rose-500' },
        { label: 'Pages Processed', value: data.total_pages_processed, icon: FileText, color: 'text-cyan-500' },
      ]
    : [];

  const chartData = (data?.tag_distribution || []).slice(0, 16);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-base font-semibold text-slate-900 dark:text-white">
            HTML Intelligence &amp; Tag Telemetry
          </h2>
          <p className="text-xs text-slate-500 dark:text-slate-400">
            Live tag-level counts extracted from actual crawled DOM trees
          </p>
        </div>

        <select
          value={subdomainId ?? ''}
          onChange={(e) => setSubdomainId(e.target.value ? Number(e.target.value) : null)}
          className="rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-800 focus:border-cyan-500 focus:outline-none dark:border-slate-800 dark:bg-slate-900 dark:text-slate-100"
        >
          <option value="">All Subdomains ({subdomains.length})</option>
          {subdomains.map((s) => (
            <option key={s.id} value={s.id}>
              {s.hostname} ({s.pages_crawled} crawled)
            </option>
          ))}
        </select>
      </div>

      {loading && !data ? (
        <div className="flex h-48 items-center justify-center rounded-xl border border-slate-200 bg-white text-sm text-slate-400 dark:border-slate-800 dark:bg-slate-900">
          Loading HTML intelligence...
        </div>
      ) : !data ? null : (
        <>
          <div className="grid grid-cols-2 gap-px overflow-hidden rounded-xl border border-slate-200 bg-slate-200 dark:border-slate-800 dark:bg-slate-800 sm:grid-cols-3 lg:grid-cols-4">
            {metrics.map((m) => {
              const Icon = m.icon;
              return (
                <div key={m.label} className="bg-white p-4 dark:bg-slate-900/90">
                  <div className="flex items-center justify-between text-xs font-medium text-slate-500 dark:text-slate-400">
                    <span>{m.label}</span>
                    <Icon className={`h-3.5 w-3.5 ${m.color}`} />
                  </div>
                  <div className="mt-1.5 font-mono text-2xl font-bold tabular-nums text-slate-900 dark:text-white">
                    {m.value.toLocaleString()}
                  </div>
                </div>
              );
            })}
          </div>

          <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
            {/* Bar Chart */}
            <div className="rounded-xl border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900/80 lg:col-span-2">
              <div className="flex items-center justify-between">
                <div>
                  <h3 className="text-sm font-semibold text-slate-900 dark:text-white">
                    HTML Tag Distribution (Top 16 Tags)
                  </h3>
                  <p className="mt-0.5 text-xs text-slate-500 dark:text-slate-400">
                    Visible: {data.total_visible_elements.toLocaleString()} · Hidden:{' '}
                    {data.total_hidden_elements.toLocaleString()} · Metadata:{' '}
                    {data.total_metadata_elements.toLocaleString()} · JSON-LD:{' '}
                    {data.total_structured_data_elements.toLocaleString()} · Iframes:{' '}
                    {data.total_iframe_elements.toLocaleString()}
                  </p>
                </div>
              </div>
              <div className="mt-4 h-72">
                {chartData.length > 0 ? (
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart data={chartData} margin={{ top: 10, right: 16, left: -10, bottom: 8 }}>
                      <CartesianGrid strokeDasharray="3 3" stroke="#334155" opacity={0.25} />
                      <XAxis dataKey="tag" tick={{ fontSize: 11, fill: '#94a3b8' }} />
                      <YAxis tick={{ fontSize: 11, fill: '#94a3b8' }} />
                      <Tooltip
                        contentStyle={{
                          backgroundColor: '#0f172a',
                          borderColor: '#334155',
                          borderRadius: '8px',
                          color: '#f8fafc',
                          fontSize: '12px',
                        }}
                      />
                      <Bar dataKey="count" name="Elements" fill="#06b6d4" radius={[4, 4, 0, 0]} />
                    </BarChart>
                  </ResponsiveContainer>
                ) : (
                  <div className="flex h-full items-center justify-center text-xs text-slate-400">
                    No HTML elements extracted yet.
                  </div>
                )}
              </div>
            </div>

            {/* Tag Breakdown Table */}
            <div className="rounded-xl border border-slate-200 bg-white dark:border-slate-800 dark:bg-slate-900/80">
              <div className="border-b border-slate-200 px-4 py-3 dark:border-slate-800">
                <h3 className="text-sm font-semibold text-slate-900 dark:text-white">
                  All Extracted Tags ({data.tag_distribution.length})
                </h3>
                <p className="text-[11px] text-slate-500">Click any tag to inspect elements</p>
              </div>
              <div className="max-h-72 overflow-y-auto">
                <table className="w-full text-left text-xs">
                  <thead className="sticky top-0 bg-slate-50 text-[11px] uppercase text-slate-500 dark:bg-slate-950">
                    <tr>
                      <th className="px-4 py-2">HTML Tag</th>
                      <th className="px-4 py-2 text-right">Count</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-200 dark:divide-slate-800">
                    {data.tag_distribution.map((row) => (
                      <tr
                        key={row.tag}
                        onClick={() => onSelectTagInExplorer(row.tag, subdomainId)}
                        className="cursor-pointer transition hover:bg-slate-50 dark:hover:bg-slate-800/50"
                      >
                        <td className="px-4 py-2 font-mono font-semibold text-cyan-600 dark:text-cyan-400">
                          &lt;{row.tag}&gt;
                        </td>
                        <td className="px-4 py-2 text-right font-mono tabular-nums text-slate-800 dark:text-slate-200">
                          {row.count.toLocaleString()}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          </div>
        </>
      )}
    </div>
  );
};
