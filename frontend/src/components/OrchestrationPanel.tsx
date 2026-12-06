import { useQuery } from '@tanstack/react-query';
import { useEffect, useState } from 'react';
import { Link, useLocation } from 'react-router-dom';
import { api } from '../api/client';
import type { AgentStep } from '../api/types';
import { formatTime, humanize, needsHuman, relativeTime } from '../lib/format';
import { usePanel } from '../lib/panel';
import { useSteps, type StepFilter } from '../lib/useSteps';
import { Timeline } from './Timeline';
import { ArrowCircleButton } from './ui';

function useScope() {
  const { rfpRef, laneRef } = usePanel();
  const { pathname } = useLocation();
  const onInbox = pathname.startsWith('/inbox');
  const filter: StepFilter = rfpRef
    ? { thread_ref: rfpRef, lane_ref: laneRef ?? undefined }
    : onInbox
      ? { thread_ref: 'inbox' }
      : {};
  const scope = rfpRef ? (laneRef ? `${rfpRef} · ${laneRef}` : rfpRef) : onInbox ? 'Inbox' : 'All activity';
  return { filter, scope };
}

/**
 * Agent orchestration: docked on the right when expanded (the full step timeline), or a thin bar at the
 * bottom when collapsed (what the agent is doing now). The full-page view stays at /orchestration.
 */
export function OrchestrationPanel({ navCollapsed }: { navCollapsed: boolean }) {
  const { expanded } = usePanel();
  const { pathname } = useLocation();
  if (pathname.startsWith('/orchestration')) return null; // the full page already shows it
  return expanded ? <ExpandedPanel /> : <CollapsedBar navCollapsed={navCollapsed} />;
}

function ExpandedPanel() {
  const { rfpRef, laneRef, setFocus, setExpanded } = usePanel();
  const { filter, scope } = useScope();
  const config = useQuery({ queryKey: ['config'], queryFn: api.config });

  return (
    <aside className="sticky top-0 flex h-screen w-[380px] shrink-0 flex-col border-l border-slate-200 bg-slate-50">
      <header className="flex items-center justify-between gap-2 border-b border-slate-200 bg-white px-3 py-2.5">
        <div className="min-w-0">
          <div className="text-sm font-semibold">Agent orchestration</div>
          <div className="flex items-center gap-1.5 truncate text-xs text-slate-500">
            <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-emerald-500" /> live · {scope}
            {laneRef && (
              <button className="text-blue-600 hover:underline" onClick={() => setFocus(rfpRef)}>
                (all lanes)
              </button>
            )}
          </div>
        </div>
        <div className="flex shrink-0 items-center gap-1">
          <Link
            to="/orchestration"
            className="rounded px-1.5 py-1 text-sm text-slate-600 hover:bg-slate-100"
            title="Full page view"
          >
            ⤢
          </Link>
          <ArrowCircleButton
            direction="down"
            label="Collapse to a summary bar"
            onClick={() => setExpanded(false)}
          />
        </div>
      </header>
      <div className="flex gap-3 border-b border-slate-200 bg-white px-3 py-1.5 text-[11px] text-slate-500">
        <Legend color="bg-blue-500" label="agent" />
        <Legend color="bg-emerald-500" label="human" />
        <Legend color="bg-slate-400" label="system" />
      </div>
      <div className="flex-1 overflow-y-auto p-2">
        <Timeline
          key={JSON.stringify(filter)}
          filter={filter}
          traceUrl={config.data?.langfuse_trace_url}
          traceLog={config.data?.trace_log}
          compact={!!rfpRef}
        />
      </div>
    </aside>
  );
}

const DOT: Record<AgentStep['status'], string> = {
  running: 'bg-blue-500 animate-pulse',
  waiting_for_human: 'bg-amber-500',
  waiting_for_reply: 'bg-violet-500',
  done: 'bg-emerald-500',
  error: 'bg-red-500',
};
const STATUS_TEXT: Record<AgentStep['status'], string> = {
  running: 'working',
  waiting_for_human: 'waiting for a person',
  waiting_for_reply: 'waiting for an email reply',
  done: 'done',
  error: 'failed',
};

/** Collapsed: one line with the latest step, how many threads need a person, and how long ago. */
/** The bar starts where the left menu ends, so it spans the rest of the width either way. */
function CollapsedBar({ navCollapsed }: { navCollapsed: boolean }) {
  const { setExpanded } = usePanel();
  const { filter, scope } = useScope();
  const { items } = useSteps(filter, 100);
  const [, tick] = useState(0);
  useEffect(() => {
    const t = setInterval(() => tick((x) => x + 1), 5000); // keep "12s ago" fresh
    return () => clearInterval(t);
  }, []);

  const last = items[items.length - 1];
  // Threads whose latest step needs a person (a checkpoint or an error).
  const latest = new Map<string, AgentStep>();
  for (const s of items) latest.set(s.thread_ref ?? '', s);
  const flagged = [...latest.values()].filter(needsHuman).length;

  return (
    <div
      className={`fixed right-0 bottom-0 z-30 flex ${navCollapsed ? 'left-14' : 'left-48'} transition-[left] duration-200 h-9 items-center gap-2 border-t border-slate-300 bg-slate-800 px-3 text-xs text-slate-100 shadow-[0_-2px_8px_rgba(0,0,0,0.15)]`}
    >
      <ArrowCircleButton
        direction="up"
        label="Expand panel"
        onClick={() => setExpanded(true)}
        className="absolute -top-3 left-1/2 -translate-x-1/2"
      />
      <button
        onClick={() => setExpanded(true)}
        className="flex min-w-0 flex-1 items-center gap-2 text-left"
        title="Expand"
      >
        <span className={`h-2 w-2 shrink-0 rounded-full ${last ? DOT[last.status] : 'bg-slate-500'}`} />
        <span className="shrink-0 font-semibold">Agent</span>
        <span className="shrink-0 text-slate-400">({scope})</span>
        {last ? (
          <span className="min-w-0 truncate">
            <b className="font-medium">{humanize(last.node)}</b>
            <span className="text-slate-300"> · {STATUS_TEXT[last.status]}</span>
            <span className="text-slate-400"> · {last.reasoning}</span>
          </span>
        ) : (
          <span className="text-slate-400">No agent steps yet</span>
        )}
      </button>
      {flagged > 0 && (
        <span
          className="shrink-0 rounded bg-amber-500 px-1.5 font-semibold text-slate-900"
          title="Threads waiting for a person"
        >
          ⚑{flagged}
        </span>
      )}
      {last && (
        <span className="shrink-0 text-slate-400 tabular-nums" title={relativeTime(last.created_at)}>
          {formatTime(last.created_at)}
        </span>
      )}
      <Link
        to="/orchestration"
        className="shrink-0 rounded px-1.5 py-0.5 hover:bg-slate-700"
        title="Full page view"
      >
        ⤢
      </Link>
    </div>
  );
}

function Legend({ color, label }: { color: string; label: string }) {
  return (
    <span className="flex items-center gap-1">
      <span className={`h-2 w-2 rounded-full ${color}`} />
      {label}
    </span>
  );
}
