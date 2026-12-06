import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api } from '../api/client';
import type { ReprocessView, RfpEmail } from '../api/types';
import { formatTime } from '../lib/format';
import { useReviewer } from '../lib/reviewer';
import { Button, ErrorBox, InfoTip } from './ui';

const ABOUT =
  'Runs this reply through the agent again with its current instructions, for example after it was ' +
  'misread. Not possible once the proposal is accepted or rejected, after the workflow stopped waiting ' +
  'for prices, or while a checkpoint still holds this email (finish that checkpoint first).';

/**
 * Read a pricing or shipper reply again. Greyed out, with the reason in the ⓘ hint, when the server says
 * it can't be done now (e.g. the proposal is already accepted).
 */
export function ReprocessButton({
  emailId,
  reprocess,
  compact,
}: {
  emailId: number;
  reprocess: ReprocessView;
  compact?: boolean;
}) {
  const { reviewer } = useReviewer();
  const qc = useQueryClient();
  const m = useMutation({
    mutationFn: () => api.reprocess(emailId, reviewer),
    onSuccess: () => {
      for (const key of ['inbox', 'email', 'rfp', 'rfps', 'rfp-emails', 'lane', 'steps'])
        qc.invalidateQueries({ queryKey: [key] });
    },
  });
  const blocked = !reprocess.allowed;
  return (
    <span className="inline-flex flex-col items-end gap-1">
      <span className="inline-flex items-center gap-1.5">
        <Button
          busy={m.isPending}
          disabled={blocked || m.isSuccess}
          onClick={() => m.mutate()}
          title={blocked ? (reprocess.reason ?? undefined) : 'Read this reply again'}
          className={compact ? 'px-2 py-0.5 text-xs' : 'px-2.5 py-1 text-xs'}
        >
          ↻ Reprocess email
        </Button>
        <InfoTip label="About reprocessing">
          {blocked ? (
            <>
              <b>Not available now:</b> {reprocess.reason}
              <br />
              <br />
            </>
          ) : null}
          {ABOUT}
        </InfoTip>
      </span>
      {m.data && <span className="text-[11px] text-emerald-700">{m.data.message}</span>}
      {m.error && <ErrorBox error={m.error} />}
    </span>
  );
}

/**
 * The latest reply of one kind for an RFP, with its reprocess button: shown by the graph while the run is
 * at the pricing or shipper-reply stage.
 */
export function ReprocessLatestReply({
  rfpRef,
  kind,
}: {
  rfpRef: string;
  kind: Extract<RfpEmail['kind'], 'pricing_reply' | 'shipper_reply'>;
}) {
  // Same key as the RFP's email list, so both share one request.
  const q = useQuery({ queryKey: ['rfp-emails', rfpRef, null], queryFn: () => api.rfpEmails(rfpRef) });
  const last = [...(q.data?.emails ?? [])].reverse().find((e) => e.kind === kind && e.reprocess);
  if (!last?.reprocess) return null;
  return (
    <div className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-slate-200 bg-slate-50 px-3 py-2 text-xs">
      <span className="min-w-0 text-slate-600">
        Latest {kind === 'shipper_reply' ? 'shipper' : 'pricing'} reply:{' '}
        <b className="text-slate-800">{last.subject || '(no subject)'}</b> · {formatTime(last.at)}
      </span>
      <ReprocessButton emailId={last.id} reprocess={last.reprocess} />
    </div>
  );
}
