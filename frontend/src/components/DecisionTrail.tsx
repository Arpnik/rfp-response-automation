import type { Checkpoint, RfpDetail } from '../api/types';
import { formatTime, humanize } from '../lib/format';
import { Card } from './ui';

const DOT: Record<string, string> = {
  approved: 'bg-emerald-500 border-emerald-600',
  edited: 'bg-blue-500 border-blue-600',
  rejected: 'bg-red-500 border-red-600',
  skipped: 'bg-slate-400 border-slate-500',
};

interface Next {
  who: string;
  what: string;
  tone: string; // circle and text colours
}

/** Who has to act next on this RFP: a person, the pricing team, the shipper, or the agent. */
function nextUp(d: RfpDetail, pending: Checkpoint[]): Next {
  const r = d.rfp;
  if (r.waiting_on === 'error')
    return {
      who: 'You',
      what: 'The run failed: fix the cause and click Retry',
      tone: 'border-red-500 text-red-700',
    };
  if (pending.length)
    return {
      who: 'You',
      what: pending.map((c) => c.human_action).join(' · '),
      tone: 'border-amber-500 text-amber-800',
    };
  if (r.waiting_on === 'pricing') {
    const missing = Array.isArray(d.pricing.missing) ? d.pricing.missing.length : null;
    return {
      who: 'Pricing team',
      what: `Reply with prices${missing ? ` (${missing} lane${missing > 1 ? 's' : ''} still missing)` : ''}`,
      tone: 'border-violet-500 text-violet-800',
    };
  }
  if (r.waiting_on === 'shipper')
    return {
      who: 'Shipper',
      what: `Accept, reject, or ask about ${d.proposal?.proposal_ref ?? 'the quote'}${
        d.proposal?.days_waiting != null ? ` (waiting ${d.proposal.days_waiting} day(s))` : ''
      }`,
      tone: 'border-violet-500 text-violet-800',
    };
  if (d.graph.finished)
    return {
      who: 'Nobody',
      what: `Finished: ${humanize(r.status)}`,
      tone: 'border-slate-700 text-slate-800',
    };
  return { who: 'Agent', what: 'Working on the next step', tone: 'border-blue-500 text-blue-700' };
}

/** Decisions made so far as a trail (o──o──o), ending in who has to decide next. */
export function DecisionTrail({ d }: { d: RfpDetail }) {
  const pending = d.checkpoints.filter((c) => c.status === 'pending');
  const decided = d.checkpoints
    .filter((c) => c.status !== 'pending')
    .sort((a, b) => (a.decided_at ?? '').localeCompare(b.decided_at ?? '') || a.id - b.id);
  const next = nextUp(d, pending);
  const finished = next.who === 'Nobody';

  return (
    <Card title="Decisions so far">
      <ol className="flex w-full overflow-x-auto pb-1">
        {decided.map((c) => (
          <li key={c.id} className="min-w-[150px] flex-1">
            <div className="flex items-center">
              <span
                className={`h-4 w-4 shrink-0 rounded-full border-2 ${DOT[c.status] ?? DOT.skipped}`}
                title={c.status}
              />
              <span className="h-0.5 flex-1 bg-slate-400" />
            </div>
            <div className="mt-1.5 pr-3 text-xs">
              <div className="font-semibold text-slate-800">{humanize(c.type)}</div>
              <div className="capitalize text-slate-600">{c.status}</div>
              <div className="text-slate-500">
                {c.decided_by} · {formatTime(c.decided_at)}
              </div>
              {c.notes && <div className="mt-0.5 italic text-slate-600">“{c.notes}”</div>}
            </div>
          </li>
        ))}
        <li className="min-w-[200px] flex-1">
          <div className="flex items-center">
            <span
              className={`h-4 w-4 shrink-0 rounded-full border-2 ${
                finished
                  ? 'border-slate-700 bg-slate-700'
                  : `${next.tone} animate-pulse border-dashed bg-white`
              }`}
            />
          </div>
          <div className={`mt-1.5 text-xs ${next.tone.split(' ').find((c) => c.startsWith('text-'))}`}>
            <div className="font-semibold">{finished ? 'Complete' : `Next: ${next.who}`}</div>
            <div>{next.what}</div>
          </div>
        </li>
      </ol>
      {decided.length === 0 && <div className="mt-2 text-xs text-slate-500">No decisions recorded yet.</div>}
    </Card>
  );
}
