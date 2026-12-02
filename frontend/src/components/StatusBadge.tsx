import React from 'react';

const STATUS_MAP: Record<string, string> = {
  accessible: 'bg-emerald-500/15 text-emerald-600 dark:text-emerald-400 border-emerald-500/30',
  crawled: 'bg-emerald-500/15 text-emerald-600 dark:text-emerald-400 border-emerald-500/30',
  completed: 'bg-emerald-500/15 text-emerald-600 dark:text-emerald-400 border-emerald-500/30',
  inaccessible: 'bg-rose-500/15 text-rose-600 dark:text-rose-400 border-rose-500/30',
  failed: 'bg-rose-500/15 text-rose-600 dark:text-rose-400 border-rose-500/30',
  unresolved: 'bg-amber-500/15 text-amber-600 dark:text-amber-400 border-amber-500/30',
  paused: 'bg-amber-500/15 text-amber-600 dark:text-amber-400 border-amber-500/30',
  stopped: 'bg-slate-500/15 text-slate-600 dark:text-slate-400 border-slate-500/30',
  skipped: 'bg-slate-500/15 text-slate-600 dark:text-slate-400 border-slate-500/30',
  pending: 'bg-slate-500/15 text-slate-600 dark:text-slate-400 border-slate-500/30',
  queued: 'bg-cyan-500/15 text-cyan-600 dark:text-cyan-400 border-cyan-500/30',
  capturing: 'bg-cyan-500/15 text-cyan-600 dark:text-cyan-400 border-cyan-500/30',
  discovering: 'bg-cyan-500/15 text-cyan-600 dark:text-cyan-400 border-cyan-500/30',
  validating: 'bg-indigo-500/15 text-indigo-600 dark:text-indigo-400 border-indigo-500/30',
  crawling: 'bg-blue-500/15 text-blue-600 dark:text-blue-400 border-blue-500/30',
};

export const StatusBadge: React.FC<{ status: string }> = ({ status }) => {
  const key = status.toLowerCase();
  const cls =
    STATUS_MAP[key] ||
    'bg-slate-500/15 text-slate-600 dark:text-slate-300 border-slate-500/30';
  const active = ['discovering', 'validating', 'crawling', 'queued', 'capturing'].includes(key);

  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-xs font-medium capitalize ${cls}`}
    >
      <span
        className={`h-1.5 w-1.5 rounded-full bg-current ${active ? 'animate-pulse' : ''}`}
      />
      {status}
    </span>
  );
};
