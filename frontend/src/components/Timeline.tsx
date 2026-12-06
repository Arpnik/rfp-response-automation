import { useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import type { AgentStep } from '../api/types';
import { formatTime, humanize, needsHuman, relativeTime } from '../lib/format';
import { useSteps, type StepFilter } from '../lib/useSteps';
import { Badge, Confidence, Empty, ErrorBox, Loading, StatusBadge } from './ui';

const ACTOR_DOT: Record<AgentStep['actor'], string> = {
  agent: 'bg-blue-500',
  human: 'bg-emerald-500',
  system: 'bg-slate-400',
};

export function Timeline({
  filter,
  traceUrl,
  traceLog,
  compact,
  newestFirst,
}: {
  filter: StepFilter;
  traceUrl?: string | null;
  traceLog?: string | null;
  compact?: boolean;
  newestFirst?: boolean;
}) {
  const { items, isLoading, error } = useSteps(filter);
  const bottom = useRef<HTMLDivElement>(null);
  const ordered = newestFirst ? [...items].reverse() : items;

  useEffect(() => {
    if (!newestFirst) bottom.current?.scrollIntoView({ block: 'end' });
  }, [items.length, newestFirst]);

  if (isLoading) return <Loading />;
  if (error) return <ErrorBox error={error} />;
  if (!items.length) return <Empty>No agent steps yet.</Empty>;

  // A thread is paused when its latest step is waiting; show that clearly at the end.
  const last = items[items.length - 1];
  return (
    <div className="space-y-1.5">
      {newestFirst && <WaitingMarker step={last} />}
      {ordered.map((s, i) => (
        <StepRow
          key={s.id ?? `${s.created_at}-${i}`}
          step={s}
          traceUrl={traceUrl}
          traceLog={traceLog}
          compact={compact}
        />
      ))}
      {!newestFirst && <WaitingMarker step={last} />}
      <div ref={bottom} />
    </div>
  );
}

function WaitingMarker({ step }: { step: AgentStep }) {
  if (step.status === 'waiting_for_human')
    return (
      <div className="rounded-md border-2 border-dashed border-amber-400 bg-amber-50 px-3 py-2 text-xs font-medium text-amber-900">
        ⏸ Paused — waiting for a person ({humanize(step.node)}).
      </div>
    );
  if (step.status === 'waiting_for_reply')
    return (
      <div className="rounded-md border border-dashed border-violet-300 bg-violet-50 px-3 py-2 text-xs font-medium text-violet-900">
        ✉ Waiting for an email reply ({humanize(step.node)}).
      </div>
    );
  return null;
}

export function StepRow({
  step,
  traceUrl,
  traceLog,
  compact,
}: {
  step: AgentStep;
  traceUrl?: string | null;
  traceLog?: string | null;
  compact?: boolean;
}) {
  const [open, setOpen] = useState(false);
  const attention = needsHuman(step);
  return (
    <div
      className={`rounded-md border bg-white text-xs ${
        step.status === 'error'
          ? 'border-red-300'
          : step.status === 'waiting_for_human'
            ? 'border-amber-300 bg-amber-50/40'
            : 'border-slate-200'
      }`}
    >
      <button onClick={() => setOpen(!open)} className="flex w-full items-start gap-2 px-2.5 py-2 text-left">
        <span className={`mt-1 h-2 w-2 shrink-0 rounded-full ${ACTOR_DOT[step.actor]}`} title={step.actor} />
        <div className="min-w-0 flex-1">
          <div className="flex items-start gap-2">
            <div className="flex min-w-0 flex-1 flex-wrap items-center gap-1.5">
              <span className="font-semibold text-slate-800">{humanize(step.node)}</span>
              <span className="text-slate-500">· {step.action}</span>
              <StatusBadge status={step.status} />
              {attention && step.status === 'waiting_for_human' && <Badge tone="amber">Needs you</Badge>}
              {step.model && <Badge tone="blue">LLM</Badge>}
              <Confidence value={step.confidence} threshold={step.threshold} />
            </div>
            <time
              dateTime={step.created_at ?? undefined}
              title={relativeTime(step.created_at)}
              className="shrink-0 pt-0.5 text-[11px] whitespace-nowrap text-slate-400 tabular-nums"
            >
              {formatTime(step.created_at)}
            </time>
          </div>
          <div className={`mt-0.5 text-slate-600 ${open ? '' : 'line-clamp-2'}`}>{step.reasoning}</div>
          <div className="mt-0.5 flex flex-wrap gap-x-2 text-[11px] text-slate-400">
            {!compact && step.thread_ref && step.thread_ref !== 'inbox' && (
              <Link
                onClick={(e) => e.stopPropagation()}
                to={`/rfps/${step.thread_ref}`}
                className="hover:underline"
              >
                {step.thread_ref}
              </Link>
            )}
            {step.lane_ref && <span>{step.lane_ref}</span>}
            <span className="truncate">source: {step.source_ref}</span>
          </div>
        </div>
      </button>
      {open && <StepDetail step={step} traceUrl={traceUrl} traceLog={traceLog} />}
    </div>
  );
}

function StepDetail({
  step,
  traceUrl,
  traceLog,
}: {
  step: AgentStep;
  traceUrl?: string | null;
  traceLog?: string | null;
}) {
  return (
    <div className="space-y-2 border-t border-slate-100 px-3 py-2">
      <Detail label="Source">{step.source_ref}</Detail>
      <Detail label="Actor">
        {humanize(step.actor)} · {formatTime(step.created_at)}
      </Detail>
      {step.confidence != null && (
        <Detail label="Confidence">
          {step.confidence.toFixed(2)}
          {step.threshold != null &&
            ` vs threshold ${step.threshold.toFixed(2)} — ${step.confidence >= step.threshold ? 'used automatically' : 'sent to a person'}`}
        </Detail>
      )}
      {step.evidence.length > 0 && (
        <Detail label="Evidence">
          <ul className="space-y-1">
            {step.evidence.slice(0, 12).map((e, i) => (
              <li key={i} className="rounded bg-slate-50 px-2 py-1">
                {e.quote && <q className="italic text-slate-700">{e.quote}</q>}
                <span className="ml-1 text-slate-400">
                  {[e.source_id, e.cell].filter(Boolean).join(' · ')}
                  {e.start != null && ` [${e.start}–${e.end}]`}
                </span>
              </li>
            ))}
          </ul>
        </Detail>
      )}
      {step.model && (
        <Detail label="Model">
          {step.model}{' '}
          {step.prompt_version && <span className="text-slate-500">· prompt {step.prompt_version}</span>}
          {step.model_params && <Json value={step.model_params} />}
        </Detail>
      )}
      {step.output && (
        <Detail label="Output">
          <Json value={step.output} />
        </Detail>
      )}
      {step.input_snapshot && (
        <Detail label="Input">
          <Json value={step.input_snapshot} />
        </Detail>
      )}
      {step.langfuse_trace_id && (
        <Detail label="Developer">
          {traceUrl ? (
            <a
              href={traceUrl.replace('{trace_id}', step.langfuse_trace_id)}
              target="_blank"
              rel="noreferrer"
              className="text-blue-600 hover:underline"
            >
              Open Langfuse trace ↗
            </a>
          ) : (
            <span className="font-mono text-slate-500">
              trace {step.langfuse_trace_id}
              {traceLog && ` · in ${traceLog}`}
            </span>
          )}
        </Detail>
      )}
    </div>
  );
}

function Detail({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="grid grid-cols-[72px_1fr] gap-2">
      <div className="font-medium text-slate-500">{label}</div>
      <div className="min-w-0 break-words text-slate-700">{children}</div>
    </div>
  );
}

function Json({ value }: { value: unknown }) {
  return (
    <pre className="mt-1 max-h-48 overflow-auto rounded bg-slate-900 p-2 text-[11px] leading-snug text-slate-100">
      {JSON.stringify(value, null, 2)}
    </pre>
  );
}
