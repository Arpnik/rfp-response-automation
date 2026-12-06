import { useMutation, useQueryClient } from '@tanstack/react-query';
import { useEffect } from 'react';
import { Link } from 'react-router-dom';
import { api } from '../../api/client';
import type { ProgressStage, RfpDetail, RfpProgress } from '../../api/types';
import { formatTime } from '../../lib/format';
import { useReviewer } from '../../lib/reviewer';
import { useSteps } from '../../lib/useSteps';
import { Attachments } from '../Attachments';
import { RfpEmails } from '../RfpEmails';
import { ReprocessLatestReply } from '../ReprocessButton';
import { CheckpointPanel } from '../checkpoints/CheckpointPanel';
import { StepRow } from '../Timeline';
import { Button, Empty, ErrorBox } from '../ui';
import { LOOP_NOUN, STATUS_LOOK } from './status';

// Steps recorded under a helper or the runner that belong to a stage.
const EXTRA_NODES: Record<string, string[]> = { intake: ['column_mapper'] };

/** Side drawer for one stage: what it is waiting on, the error, the action form, and its agent steps. */
export function StageDrawer({
  stage,
  progress,
  detail,
  onClose,
}: {
  stage: ProgressStage;
  progress: RfpProgress;
  detail: RfpDetail;
  onClose: () => void;
}) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && onClose();
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [onClose]);

  const look = STATUS_LOOK[stage.status];
  const nodes = new Set([
    ...stage.nodes,
    ...(EXTRA_NODES[stage.key] ?? []),
    ...(stage.status === 'error' ? ['runner'] : []),
  ]);
  const { items, isLoading } = useSteps({ thread_ref: progress.rfp_ref });
  const steps = items
    .filter((s) => nodes.has(s.node) && (s.node !== 'runner' || s.status === 'error'))
    .reverse();
  const checkpoints = detail.checkpoints.filter((c) => stage.checkpoint_ids.includes(c.id));
  const stageNodes = progress.nodes.filter((n) => n.stage === stage.key);

  return (
    <div className="fixed inset-0 z-40 flex justify-end">
      {/* The backdrop is its own button, so clicking outside the drawer closes it (Esc does too). */}
      <button
        type="button"
        tabIndex={-1}
        aria-label="Close details"
        onClick={onClose}
        className="absolute inset-0 cursor-default bg-slate-900/20"
      />
      <aside
        role="dialog"
        aria-label={`${stage.label} details`}
        className="relative flex h-full w-[520px] max-w-full flex-col overflow-hidden bg-white shadow-2xl"
      >
        <header
          className={`flex items-start justify-between gap-2 border-b-4 px-4 py-3 ${look.box.replace(/ring-\S+|animate-pulse/g, '')}`}
        >
          <div>
            <div className="text-xs text-slate-500">
              {progress.rfp_ref} · stage {progress.stages.findIndex((s) => s.key === stage.key) + 1} of{' '}
              {progress.stages.length}
            </div>
            <h2 className={`text-lg font-semibold ${look.text}`}>
              {look.icon} {stage.label}
            </h2>
            <div className={`text-sm font-medium ${look.text}`}>{look.label}</div>
          </div>
          <Button variant="ghost" onClick={onClose} title="Close (Esc)">
            ✕
          </Button>
        </header>

        <div className="flex-1 space-y-4 overflow-y-auto p-4 text-sm">
          <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-xs">
            {stage.summary && (
              <>
                <dt className="text-slate-500">Summary</dt>
                <dd>{stage.summary}</dd>
              </>
            )}
            <dt className="text-slate-500">Started</dt>
            <dd>{formatTime(stage.started_at)}</dd>
            <dt className="text-slate-500">Last activity</dt>
            <dd>{formatTime(stage.updated_at)}</dd>
            <dt className="text-slate-500">Agent steps</dt>
            <dd>{stage.step_count}</dd>
            {stage.loops > 0 && (
              <>
                <dt className="text-slate-500">Loops</dt>
                <dd>
                  {stage.loops} {LOOP_NOUN[stage.key] ?? 'loop'}
                  {stage.loops > 1 ? 's' : ''} sent
                </dd>
              </>
            )}
          </dl>

          {stage.key === 'intake' && <OriginalEmail detail={detail} />}
          {stage.key === 'pricing' && (
            <section>
              <h3 className="mb-1.5 text-xs font-semibold tracking-wide text-slate-500 uppercase">
                Pricing emails (oldest first)
              </h3>
              <RfpEmails
                rfpRef={progress.rfp_ref}
                kinds={['pricing_request', 'pricing_reply']}
                emptyText="No pricing emails yet."
              />
            </section>
          )}
          {!progress.finished &&
            progress.current_stage === stage.key &&
            (stage.key === 'pricing' || stage.key === 'shipper_reply') && (
              <ReprocessLatestReply
                rfpRef={progress.rfp_ref}
                kind={stage.key === 'pricing' ? 'pricing_reply' : 'shipper_reply'}
              />
            )}
          {stage.status === 'error' && <ErrorPanel rfpRef={progress.rfp_ref} error={stage.error} />}
          {stage.status === 'waiting_reply' && (
            <div className="rounded-md border border-violet-200 bg-violet-50 px-3 py-2 text-violet-900">
              ✉ Waiting for an email reply. The run resumes on its own when the reply arrives in the app
              inbox.
            </div>
          )}
          {stage.status === 'stopped' && (
            <div className="rounded-md border border-slate-300 bg-slate-100 px-3 py-2 text-slate-700">
              ■ The run ended at this stage ({progress.outcome ?? 'stopped'}). See the steps below for the
              reason.
            </div>
          )}

          {checkpoints.length > 0 && (
            <section className="space-y-2">
              <h3 className="text-xs font-semibold uppercase tracking-wide text-amber-700">
                ⚑ Blocked on you
              </h3>
              {checkpoints.map((cp) => (
                <CheckpointPanel key={cp.id} cp={cp} importJobId={detail.import_job_id} />
              ))}
            </section>
          )}

          <section>
            <h3 className="mb-1.5 text-xs font-semibold uppercase tracking-wide text-slate-500">
              Nodes in this stage
            </h3>
            <ul className="space-y-1">
              {stageNodes.map((n) => {
                const l = STATUS_LOOK[n.status];
                return (
                  <li
                    key={n.id}
                    className={`flex items-center gap-2 rounded border px-2 py-1 text-xs ${l.box.replace(/ring-\S+|animate-pulse/g, '')}`}
                  >
                    <span className={l.text}>{l.icon}</span>
                    <span className="flex-1">{n.label}</span>
                    {n.visits > 0 && <span className="text-slate-500">×{n.visits}</span>}
                    <span className={`${l.text}`}>{l.label}</span>
                  </li>
                );
              })}
            </ul>
          </section>

          <section>
            <h3 className="mb-1.5 text-xs font-semibold uppercase tracking-wide text-slate-500">
              Agent steps (newest first)
            </h3>
            {isLoading ? null : steps.length ? (
              <div className="space-y-1.5">
                {steps.map((s, i) => (
                  <StepRow key={s.id ?? i} step={s} compact />
                ))}
              </div>
            ) : (
              <Empty>No steps in this stage yet.</Empty>
            )}
          </section>
        </div>
      </aside>
    </div>
  );
}

function ErrorPanel({ rfpRef, error }: { rfpRef: string; error: string | null }) {
  const { reviewer } = useReviewer();
  const qc = useQueryClient();
  const m = useMutation({
    mutationFn: () => api.action(rfpRef, 'retry', reviewer),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['rfp', rfpRef] }),
  });
  return (
    <div className="rounded-md border border-red-300 bg-red-50 px-3 py-2 text-red-900">
      <div className="font-semibold">✕ The run failed here</div>
      <pre className="mt-1 whitespace-pre-wrap break-words font-mono text-xs">
        {error ?? 'See the red step below.'}
      </pre>
      <div className="mt-1 text-xs">
        Fix the cause (for example the mail server or Claude API), then retry from this step.
      </div>
      <div className="mt-2">
        <Button variant="primary" busy={m.isPending} onClick={() => m.mutate()}>
          Retry
        </Button>
      </div>
      <ErrorBox error={m.error} />
    </div>
  );
}

/** The shipper's original request: where the workflow starts. */
function OriginalEmail({ detail }: { detail: RfpDetail }) {
  const r = detail.rfp;
  return (
    <section className="overflow-hidden rounded-md border border-slate-300">
      <div className="border-b border-slate-200 bg-slate-100 px-3 py-2 text-xs">
        <div className="font-semibold text-slate-800">✉ Original request from the shipper</div>
        <div className="mt-0.5 text-slate-600">
          From <b>{r.sender_name ? `${r.sender_name} <${r.sender_address}>` : r.sender_address}</b> ·{' '}
          {formatTime(r.received_at)}
        </div>
        {r.subject && <div className="text-slate-600">Subject: {r.subject}</div>}
      </div>
      <pre className="max-h-80 overflow-auto whitespace-pre-wrap bg-white px-3 py-2 font-sans text-sm text-slate-700">
        {detail.raw_text || '—'}
      </pre>
      {detail.attachments.length > 0 && (
        <div className="border-t border-slate-200 bg-slate-50 px-3 py-2">
          <div className="mb-1.5 text-xs font-medium text-slate-600">
            Attachments ({detail.attachments.length})
          </div>
          <Attachments items={detail.attachments} compact />
        </div>
      )}
      {detail.import_job_id && !detail.attachments.some((a) => a.import_job_id === detail.import_job_id) && (
        <div className="border-t border-slate-200 bg-white px-3 py-1.5 text-xs">
          <Link className="text-blue-600 hover:underline" to={`/imports/${detail.import_job_id}`}>
            Lane file (import #{detail.import_job_id})
          </Link>
        </div>
      )}
    </section>
  );
}
