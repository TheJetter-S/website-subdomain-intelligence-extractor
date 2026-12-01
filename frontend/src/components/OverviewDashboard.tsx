import React from 'react';
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { Activity, FileText, Globe, Link2, ShieldCheck, Terminal } from 'lucide-react';
import type { Scan, ScanLog, Subdomain } from '../types';

interface Props {
  scan: Scan;
  subdomains: Subdomain[];
  logs: ScanLog[];
  onNavigateTab: (tab: 'subdomains' | 'pages') => void;
}

export const OverviewDashboard: React.FC<Props> = ({
  scan,
  subdomains,
  logs,
  onNavigateTab,
}) => {
  const { stats } = scan;

  const subPieData = [
    { name: 'Accessible', value: stats.accessible_subdomains, color: '#10b981' },
    { name: 'Inaccessible', value: stats.inaccessible_subdomains, color: '#f43f5e' },
    { name: 'Unresolved', value: stats.unresolved_subdomains, color: '#f59e0b' },
    { name: 'Pending', value: stats.pending_subdomains, color: '#64748b' },
  ].filter((d) => d.value > 0);

  const topSubdomainsData = [...subdomains]
    .filter((s) => s.pages_crawled > 0 || s.pages_discovered > 0)
    .sort((a, b) => b.pages_crawled - a.pages_crawled)
    .slice(0, 8)
    .map((s) => ({
      name: s.hostname.replace(`.${scan.root_domain}`, '') || s.hostname,
      crawled: s.pages_crawled,
      discovered: s.pages_discovered,
      words: s.words_extracted,
    }));

  return (
    <div className="space-y-6">
      {/* Primary Telemetry Strip */}
      <div className="grid grid-cols-2 gap-px overflow-hidden rounded-xl border border-slate-200 bg-slate-200 dark:border-slate-800 dark:bg-slate-800 md:grid-cols-5">
        <div className="bg-white p-4 dark:bg-slate-900/90">
          <div className="flex items-center justify-between text-xs font-medium text-slate-500 dark:text-slate-400">
            <span>Root Domain</span>
            <Globe className="h-3.5 w-3.5 text-cyan-500" />
          </div>
          <div className="mt-1.5 truncate font-mono text-base font-semibold text-slate-900 dark:text-white">
            {scan.root_domain}
          </div>
          <div className="mt-1 text-xs text-slate-500 dark:text-slate-400">
            Phase: <span className="font-medium text-slate-700 dark:text-slate-300">{scan.current_phase.replace(/_/g, ' ')}</span>
          </div>
        </div>

        <button
          type="button"
          onClick={() => onNavigateTab('subdomains')}
          className="bg-white p-4 text-left transition hover:bg-slate-50 dark:bg-slate-900/90 dark:hover:bg-slate-900"
        >
          <div className="flex items-center justify-between text-xs font-medium text-slate-500 dark:text-slate-400">
            <span>Subdomains</span>
            <ShieldCheck className="h-3.5 w-3.5 text-emerald-500" />
          </div>
          <div className="mt-1.5 text-2xl font-bold tabular-nums text-slate-900 dark:text-white">
            {stats.total_subdomains}
          </div>
          <div className="mt-1 flex items-center gap-2 text-xs">
            <span className="text-emerald-600 dark:text-emerald-400">{stats.accessible_subdomains} accessible</span>
            <span className="text-rose-500">{stats.inaccessible_subdomains} down</span>
          </div>
        </button>

        <button
          type="button"
          onClick={() => onNavigateTab('pages')}
          className="bg-white p-4 text-left transition hover:bg-slate-50 dark:bg-slate-900/90 dark:hover:bg-slate-900"
        >
          <div className="flex items-center justify-between text-xs font-medium text-slate-500 dark:text-slate-400">
            <span>Pages Crawled</span>
            <FileText className="h-3.5 w-3.5 text-blue-500" />
          </div>
          <div className="mt-1.5 text-2xl font-bold tabular-nums text-slate-900 dark:text-white">
            {stats.total_pages_crawled.toLocaleString()}
            <span className="ml-1.5 text-sm font-normal text-slate-500">
              / {stats.total_pages_discovered.toLocaleString()}
            </span>
          </div>
          <div className="mt-1 text-xs text-slate-500 dark:text-slate-400">
            {stats.total_pages_pending} pending · {stats.total_pages_failed} failed
          </div>
        </button>

        <div className="bg-white p-4 dark:bg-slate-900/90">
          <div className="flex items-center justify-between text-xs font-medium text-slate-500 dark:text-slate-400">
            <span>Extracted Text</span>
            <Activity className="h-3.5 w-3.5 text-indigo-500" />
          </div>
          <div className="mt-1.5 text-2xl font-bold tabular-nums text-slate-900 dark:text-white">
            {stats.total_words_extracted.toLocaleString()}
            <span className="ml-1 text-xs font-normal text-slate-500">words</span>
          </div>
          <div className="mt-1 text-xs tabular-nums text-slate-500 dark:text-slate-400">
            {stats.total_chars_extracted.toLocaleString()} characters
          </div>
        </div>

        <div className="bg-white p-4 dark:bg-slate-900/90">
          <div className="flex items-center justify-between text-xs font-medium text-slate-500 dark:text-slate-400">
            <span>Links &amp; Progress</span>
            <Link2 className="h-3.5 w-3.5 text-amber-500" />
          </div>
          <div className="mt-1.5 text-2xl font-bold tabular-nums text-slate-900 dark:text-white">
            {stats.completion_percentage}%
          </div>
          <div className="mt-1 text-xs tabular-nums text-slate-500 dark:text-slate-400">
            {stats.total_links_extracted.toLocaleString()} links mapped
          </div>
        </div>
      </div>

      {/* Charts Row */}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
        <div className="rounded-xl border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900/80">
          <h3 className="text-sm font-semibold text-slate-900 dark:text-white">
            Subdomain Accessibility Breakdown
          </h3>
          <p className="mt-0.5 text-xs text-slate-500 dark:text-slate-400">
            DNS &amp; HTTP/HTTPS reachability across {stats.total_subdomains} candidates
          </p>
          <div className="mt-4 h-56">
            {subPieData.length > 0 ? (
              <ResponsiveContainer width="100%" height="100%">
                <PieChart>
                  <Pie
                    data={subPieData}
                    dataKey="value"
                    nameKey="name"
                    cx="50%"
                    cy="50%"
                    innerRadius={52}
                    outerRadius={80}
                    paddingAngle={3}
                  >
                    {subPieData.map((entry) => (
                      <Cell key={entry.name} fill={entry.color} />
                    ))}
                  </Pie>
                  <Tooltip
                    contentStyle={{
                      backgroundColor: '#0f172a',
                      borderColor: '#334155',
                      borderRadius: '8px',
                      color: '#f8fafc',
                      fontSize: '12px',
                    }}
                  />
                </PieChart>
              </ResponsiveContainer>
            ) : (
              <div className="flex h-full items-center justify-center text-xs text-slate-400">
                Waiting for subdomain discovery...
              </div>
            )}
          </div>
          <div className="mt-2 flex flex-wrap justify-center gap-4 text-xs">
            {subPieData.map((d) => (
              <div key={d.name} className="flex items-center gap-1.5">
                <span className="h-2.5 w-2.5 rounded-full" style={{ backgroundColor: d.color }} />
                <span className="text-slate-600 dark:text-slate-300">
                  {d.name}: <strong>{d.value}</strong>
                </span>
              </div>
            ))}
          </div>
        </div>

        <div className="rounded-xl border border-slate-200 bg-white p-5 dark:border-slate-800 dark:bg-slate-900/80 lg:col-span-2">
          <h3 className="text-sm font-semibold text-slate-900 dark:text-white">
            Pages Crawled vs. Discovered by Subdomain
          </h3>
          <p className="mt-0.5 text-xs text-slate-500 dark:text-slate-400">
            Top active hosts under {scan.root_domain}
          </p>
          <div className="mt-4 h-64">
            {topSubdomainsData.length > 0 ? (
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={topSubdomainsData} margin={{ top: 8, right: 16, left: -12, bottom: 8 }}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#334155" opacity={0.25} />
                  <XAxis dataKey="name" tick={{ fontSize: 11, fill: '#94a3b8' }} />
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
                  <Bar dataKey="discovered" name="Discovered" fill="#475569" radius={[4, 4, 0, 0]} />
                  <Bar dataKey="crawled" name="Crawled" fill="#06b6d4" radius={[4, 4, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            ) : (
              <div className="flex h-full items-center justify-center text-xs text-slate-400">
                No pages crawled yet
              </div>
            )}
          </div>
        </div>
      </div>

      {/* Live Execution Log */}
      <div className="rounded-xl border border-slate-200 bg-white dark:border-slate-800 dark:bg-slate-900/80">
        <div className="flex items-center justify-between border-b border-slate-200 px-5 py-3 dark:border-slate-800">
          <div className="flex items-center gap-2 text-sm font-semibold text-slate-900 dark:text-white">
            <Terminal className="h-4 w-4 text-cyan-500" />
            <span>Execution &amp; Crawler Log</span>
          </div>
          <span className="text-xs text-slate-500 dark:text-slate-400">
            Showing latest {logs.length} events
          </span>
        </div>
        <div className="max-h-64 overflow-y-auto p-3 font-mono text-xs">
          {logs.length === 0 ? (
            <div className="py-6 text-center text-slate-400">No log entries yet</div>
          ) : (
            <div className="space-y-1">
              {logs.map((log) => {
                const lvlCls =
                  log.level === 'ERROR'
                    ? 'text-rose-500'
                    : log.level === 'WARNING'
                    ? 'text-amber-500'
                    : 'text-cyan-500';
                return (
                  <div
                    key={log.id}
                    className="flex items-start gap-2.5 rounded px-2 py-1 hover:bg-slate-100 dark:hover:bg-slate-800/50"
                  >
                    <span className="shrink-0 text-slate-400">
                      {new Date(log.created_at).toLocaleTimeString()}
                    </span>
                    <span className={`w-14 shrink-0 font-semibold ${lvlCls}`}>{log.level}</span>
                    <span className="w-20 shrink-0 truncate text-slate-500">[{log.phase}]</span>
                    <span className="break-all text-slate-700 dark:text-slate-200">{log.message}</span>
                  </div>
                );
              })}
            </div>
          )}
        </div>
      </div>
    </div>
  );
};
