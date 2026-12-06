import { useQuery } from '@tanstack/react-query';
import { useMemo, useState } from 'react';
import { api } from '../../api/client';
import type { RfpDetail } from '../../api/types';
import { formatTime } from '../../lib/format';
import { ReprocessLatestReply } from '../ReprocessButton';
import { Card, ErrorBox, Loading } from '../ui';
import { FlowChart, type FlowStart } from './FlowChart';
import { StageDrawer } from './StageDrawer';
import { StagePipeline } from './StagePipeline';
import { STATUS_LOOK } from './status';

const VIEW_KEY = 'rfp.progress.view';

/** Where this RFP is in the workflow: a stage pipeline, or the full flowchart. Click a stage for details. */
export function RfpProgressCard({ detail }: { detail: RfpDetail }) {
  const r = detail.rfp;
  const ref = r.rfp_ref;
  // ['rfp', ref, ...] so every live step for this RFP refreshes it (see LiveProvider).
  const q = useQuery({ queryKey: ['rfp', ref, 'progress'], queryFn: () => api.progress(ref) });
  const [flow, setFlowState] = useState(() => localStorage.getItem(VIEW_KEY) === 'flow');
  const [open, setOpen] = useState<string | null>(null);
  const setFlow = (v: boolean) => {
    setFlowState(v);
    localStorage.setItem(VIEW_KEY, v ? 'flow' : 'pipeline');
  };
  // The flowchart starts with the shipper's email.
  const start: FlowStart = useMemo(
    () => ({
      label: 'Shipper emailed an RFP',
      sub: `${r.sender_name ?? r.sender_address} · ${formatTime(r.received_at)}${r.subject ? ` · “${r.subject}”` : ''}`,
    }),
    [r.sender_name, r.sender_address, r.received_at, r.subject],
  );

  const p = q.data;
  const stage = p?.stages.find((s) => s.key === open);
  const blockers = p?.stages.filter((s) => s.status === 'waiting_human' || s.status === 'error') ?? [];

  return (
    <Card
      title={
        <span className="flex items-center gap-2">
          Workflow progress
          {p?.finished && (
            <span className="rounded bg-slate-700 px-1.5 py-0.5 text-[10px] font-medium text-white">
              finished · {p.outcome ?? 'ended'}
            </span>
          )}
        </span>
      }
      actions={
        <label className="flex cursor-pointer items-center gap-1.5 text-xs text-slate-600">
          <input type="checkbox" checked={flow} onChange={(e) => setFlow(e.target.checked)} />
          Show full flowchart
        </label>
      }
    >
      {q.isLoading && <Loading />}
      {q.error && <ErrorBox error={q.error} />}
      {p && (
        <div className="space-y-3">
          <Legend />
          {blockers.length > 0 && (
            <div className="flex flex-wrap gap-2">
              {blockers.map((b) => {
                const look = STATUS_LOOK[b.status];
                return (
                  <button
                    key={b.key}
                    onClick={() => setOpen(b.key)}
                    className={`rounded-md border px-2.5 py-1 text-xs font-medium ${look.head} ${look.text} ${borders(b.status)}`}
                  >
                    {look.icon} {b.label}: {b.status === 'error' ? 'failed' : (b.blocker ?? 'needs you')} →
                  </button>
                );
              })}
            </div>
          )}
          {flow ? (
            <FlowChart progress={p} start={start} onSelect={setOpen} />
          ) : (
            <StagePipeline stages={p.stages} current={p.current_stage} onSelect={setOpen} />
          )}
          {/* While the run is at an email stage, the latest reply it read can be read again from here. */}
          {!p.finished && (p.current_stage === 'pricing' || p.current_stage === 'shipper_reply') && (
            <ReprocessLatestReply
              rfpRef={ref}
              kind={p.current_stage === 'pricing' ? 'pricing_reply' : 'shipper_reply'}
            />
          )}
        </div>
      )}
      {p && stage && <StageDrawer stage={stage} progress={p} detail={detail} onClose={() => setOpen(null)} />}
    </Card>
  );
}

const borders = (s: keyof typeof STATUS_LOOK) =>
  STATUS_LOOK[s].box
    .split(' ')
    .filter((c) => c.startsWith('border'))
    .join(' ');

function Legend() {
  const shown = ['done', 'running', 'waiting_human', 'waiting_reply', 'error', 'stopped', 'pending'] as const;
  return (
    <div className="flex flex-wrap items-center gap-3 rounded-md bg-slate-50 px-2.5 py-1.5 text-[11px] text-slate-600">
      {shown.map((s) => (
        <span key={s} className="flex items-center gap-1">
          <span className={`inline-block h-3 w-3 rounded border-2 ${STATUS_LOOK[s].head} ${borders(s)}`} />
          {STATUS_LOOK[s].label}
        </span>
      ))}
      <span className="ml-auto flex items-center gap-1.5 text-slate-500">
        <span
          aria-hidden
          className="flex h-3.5 w-3.5 items-center justify-center rounded-full border border-slate-400 font-serif text-[9px] leading-none font-bold italic"
        >
          i
        </span>
        Click a stage for steps, reasons, errors and actions
      </span>
    </div>
  );
}
