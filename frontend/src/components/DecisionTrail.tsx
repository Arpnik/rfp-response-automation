import type { Checkpoint, ProgressStatus, RfpDetail } from '../api/types';
import { humanize } from '../lib/format';
import { STATUS_LOOK } from './progress/status';
import { Card } from './ui';

/** Date and time in the browser's own time zone, with the zone shown (e.g. "Dec 6, 10:15 AM EST"). */
const localTime = (iso: string | null) =>
  iso
    ? new Date(iso).toLocaleString(undefined, {
        month: 'short',
        day: 'numeric',
        hour: '2-digit',
        minute: '2-digit',
        timeZoneName: 'short',
      })
    : '—';

/** A decision shown in the workflow-progress colours: approved or edited is done, rejected stops the RFP. */
const DECISION_STATUS: Record<string, ProgressStatus> = {
  approved: 'done',
  edited: 'done',
  rejected: 'stopped',
  skipped: 'skipped',
};

interface Next {
  who: string;
  what: string;
  status: ProgressStatus; // drives the colours, as in workflow progress
}

/** Who has to act next on this RFP: a person, the pricing team, the shipper, or the agent. */
function nextUp(d: RfpDetail, pending: Checkpoint[]): Next {
  const r = d.rfp;
  if (r.waiting_on === 'error')
    return {
      who: 'You',
      what: 'The run failed: fix the cause and click Retry',
      status: 'error',
    };
  if (pending.length)
    return {
      who: 'You',
      what: pending.map((c) => c.human_action).join(' · '),
      status: 'waiting_human',
    };
  if (r.waiting_on === 'pricing') {
    const missing = Array.isArray(d.pricing.missing) ? d.pricing.missing.length : null;
    return {
      who: 'Pricing team',
      what: `Reply with prices${missing ? ` (${missing} lane${missing > 1 ? 's' : ''} still missing)` : ''}`,
      status: 'waiting_reply',
    };
  }
  if (r.waiting_on === 'shipper')
    return {
      who: 'Shipper',
      what: `Accept, reject, or ask about ${d.proposal?.proposal_ref ?? 'the quote'}${
        d.proposal?.days_waiting != null ? ` (waiting ${d.proposal.days_waiting} day(s))` : ''
      }`,
      status: 'waiting_reply',
    };
  if (d.graph.finished)
    return {
      who: 'Nobody',
      what: `Finished: ${humanize(r.status)}`,
      status: 'done',
    };
  return { who: 'Agent', what: 'Working on the next step', status: 'running' };
}

/** Actions people have taken so far as a trail (o──o──o), ending in who has to decide next. */
export function DecisionTrail({ d }: { d: RfpDetail }) {
  const pending = d.checkpoints.filter((c) => c.status === 'pending');
  const decided = d.checkpoints
    .filter((c) => c.status !== 'pending')
    .sort((a, b) => (a.decided_at ?? '').localeCompare(b.decided_at ?? '') || a.id - b.id);
  const next = nextUp(d, pending);
  const finished = next.who === 'Nobody';
  const nextLook = STATUS_LOOK[next.status];

  return (
    <Card title="Actions taken by Human">
      <ol className="flex w-full overflow-x-auto pb-1">
        {decided.map((c) => {
          const look = STATUS_LOOK[DECISION_STATUS[c.status] ?? 'skipped'];
          return (
            <li key={c.id} className="min-w-[130px] flex-1">
              <div className="mb-1 h-4 pr-3 text-[11px] whitespace-nowrap text-slate-500">
                {localTime(c.decided_at)}
              </div>
              <div className="flex items-center">
                <span
                  className="h-4 w-4 shrink-0 rounded-full border-2"
                  style={{ backgroundColor: look.edge, borderColor: look.edge }}
                  title={c.status}
                />
                <span className="h-0.5 flex-1 bg-slate-400" />
              </div>
              <div className="mt-1.5 pr-3 text-xs">
                <div className="font-semibold text-slate-800">{humanize(c.type)}</div>
                <span
                  className={`mt-0.5 inline-flex items-center gap-1 rounded-full px-1.5 py-px font-medium capitalize ring-1 ring-inset ${look.pill}`}
                >
                  {look.icon} {c.status}
                </span>
                <div className="text-slate-500">{c.decided_by}</div>
                {c.notes && <div className="mt-0.5 italic text-slate-600">“{c.notes}”</div>}
              </div>
            </li>
          );
        })}
        <li className="min-w-[170px] flex-1">
          <div className="mb-1 h-4" />
          <div className="flex items-center">
            <span
              className={`h-4 w-4 shrink-0 rounded-full border-2 ${finished ? '' : 'animate-pulse border-dashed bg-white'}`}
              style={{ borderColor: nextLook.edge, ...(finished ? { backgroundColor: nextLook.edge } : {}) }}
            />
          </div>
          <div className={`mt-1.5 text-xs ${nextLook.text}`}>
            <span
              className={`mb-0.5 inline-flex items-center gap-1 rounded-full px-1.5 py-px font-medium ring-1 ring-inset ${nextLook.pill}`}
            >
              {nextLook.icon} {finished ? 'Complete' : nextLook.label}
            </span>
            <div className="font-semibold">{finished ? 'Complete' : `Next: ${next.who}`}</div>
            <div>{next.what}</div>
          </div>
        </li>
      </ol>
      {decided.length === 0 && <div className="mt-2 text-xs text-slate-500">No decisions recorded yet.</div>}
    </Card>
  );
}
