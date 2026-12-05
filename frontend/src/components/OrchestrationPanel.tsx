import { useQuery } from '@tanstack/react-query';
import { Link, useLocation } from 'react-router-dom';
import { api } from '../api/client';
import { usePanel } from '../lib/panel';
import { Timeline } from './Timeline';
import { Button } from './ui';

/** Docked on the right of every page: steps for the RFP being viewed, the inbox, or everything. */
export function OrchestrationPanel() {
  const { rfpRef, laneRef, setFocus, open, setOpen } = usePanel();
  const { pathname } = useLocation();
  const config = useQuery({ queryKey: ['config'], queryFn: api.config });

  if (!open) {
    return (
      <button
        onClick={() => setOpen(true)}
        className="fixed right-0 top-1/2 z-20 -translate-y-1/2 rounded-l-md bg-slate-800 px-1.5 py-3 text-xs font-medium text-white [writing-mode:vertical-rl]"
      >
        Agent orchestration
      </button>
    );
  }

  const onInbox = pathname.startsWith('/inbox');
  const filter = rfpRef
    ? { thread_ref: rfpRef, lane_ref: laneRef ?? undefined }
    : onInbox
      ? { thread_ref: 'inbox' }
      : {};
  const scope = rfpRef ? (laneRef ? `${rfpRef} · ${laneRef}` : rfpRef) : onInbox ? 'Inbox' : 'All activity';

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
          <Link to="/orchestration" className="text-xs text-blue-600 hover:underline">
            Full page
          </Link>
          <Button variant="ghost" onClick={() => setOpen(false)} title="Hide panel">
            ✕
          </Button>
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

function Legend({ color, label }: { color: string; label: string }) {
  return (
    <span className="flex items-center gap-1">
      <span className={`h-2 w-2 rounded-full ${color}`} />
      {label}
    </span>
  );
}
