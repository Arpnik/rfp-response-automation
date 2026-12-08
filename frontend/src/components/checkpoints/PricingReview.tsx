import { useState } from 'react';
import type { Attachment } from '../../api/types';
import { money, priceError } from '../../lib/format';
import { Attachments } from '../Attachments';
import { Badge, Button, inputCls } from '../ui';
import { Actions, Notes, type CheckpointProps } from './common';
import { useDecide } from './useDecide';

interface LaneItem {
  lane_id: number;
  lane_ref: string;
  origin: string;
  destination: string;
  state: 'missing' | 'unclear';
  price_per_ton: number | null;
  currency: string | null;
  reason: string | null;
  email_id: number | null;
  raw_text: string | null;
}

interface ReplyEmail {
  id: number;
  subject: string;
  from_address: string;
  received_at: string | null;
  body_text: string;
  attachments: Attachment[];
}

/** Claude's reading of an unclear price, as a starting value the reviewer checks (only a usable number). */
function claudePrice(l: LaneItem): string | null {
  return l.state === 'unclear' && l.price_per_ton != null && l.price_per_ton > 0
    ? String(l.price_per_ton)
    : null;
}

/** The pricing reply Claude read, with its attachments shown as on the Inbox and Emails pages. */
function ReplyView({ email }: { email: ReplyEmail }) {
  return (
    <details className="mt-2 rounded-md border border-slate-200 bg-slate-50 text-xs">
      <summary className="cursor-pointer px-2 py-1.5 text-slate-700">
        Pricing reply: <span className="font-medium">{email.subject}</span>
        {email.attachments.length > 0 && (
          <span className="text-slate-500"> · {email.attachments.length} attachment(s)</span>
        )}
      </summary>
      <div className="space-y-2 border-t border-slate-200 bg-white p-2">
        <p className="text-slate-500">
          From {email.from_address}
          {email.received_at && ` · ${new Date(email.received_at).toLocaleString()}`}
        </p>
        {email.body_text && (
          <pre className="max-h-48 overflow-auto whitespace-pre-wrap rounded bg-slate-50 p-2">
            {email.body_text}
          </pre>
        )}
        <Attachments items={email.attachments} compact />
      </div>
    </details>
  );
}

export function PricingReview({ cp }: CheckpointProps) {
  const lanes = (cp.payload.lanes ?? []) as LaneItem[];
  const emails = (cp.payload.emails ?? {}) as Record<string, ReplyEmail>;
  // Unclear lanes start with Claude's reading, for the reviewer to check, correct, or clear.
  const [prices, setPrices] = useState<Record<string, string>>(() =>
    Object.fromEntries(lanes.flatMap((l) => (claudePrice(l) ? [[l.lane_id, claudePrice(l) as string]] : []))),
  );
  const [currency, setCurrency] = useState<Record<string, string>>(() =>
    Object.fromEntries(lanes.flatMap((l) => (claudePrice(l) && l.currency ? [[l.lane_id, l.currency]] : []))),
  );
  const [decline, setDecline] = useState<number[]>([]);
  const [notes, setNotes] = useState('');
  const decide = useDecide(cp);
  const errors = Object.fromEntries(
    lanes.map((l) => [l.lane_id, decline.includes(l.lane_id) ? null : priceError(prices[l.lane_id])]),
  );
  const invalid = lanes.filter((l) => errors[l.lane_id]);
  const resolved = lanes.filter((l) => decline.includes(l.lane_id) || Number(prices[l.lane_id]) > 0);
  const open = lanes.length - resolved.length;
  const save = (keepWaiting: boolean) =>
    decide.mutate({
      status: 'edited',
      decision: {
        prices: keepWaiting
          ? {}
          : Object.fromEntries(
              Object.entries(prices)
                .filter(([id, v]) => Number(v) > 0 && !decline.includes(Number(id)))
                .map(([id, v]) => [id, { price_per_ton: Number(v), currency: currency[id] || 'USD' }]),
            ),
        decline: keepWaiting ? [] : decline,
      },
      notes,
    });
  return (
    <div className="space-y-3 text-sm">
      <p>
        These lanes have a missing or unclear price ({String(cp.payload.followups_sent ?? 0)} follow-up(s)
        sent). Where Claude read a price it wasn't sure of, that price is filled in for you to check against
        the reply and its attachments: keep it, correct it, or clear it. You don't have to do every lane:
        lanes you leave empty stay open and the RFP goes back to waiting for the pricing team. Use{' '}
        <b>Enter prices myself</b> later to fill them in.
      </p>
      {lanes.map((l) => (
        <div key={l.lane_id} className="rounded-md border border-slate-200 p-3">
          <div className="mb-1 flex flex-wrap items-center gap-2">
            <span className="font-mono text-xs font-semibold">{l.lane_ref}</span>
            {l.origin} → {l.destination}
            <Badge tone={l.state === 'unclear' ? 'amber' : 'slate'}>{l.state}</Badge>
            {l.price_per_ton != null && (
              <span className="text-xs text-slate-500">
                Claude read: {money(l.price_per_ton, l.currency ?? 'USD')}
              </span>
            )}
          </div>
          {l.reason && <p className="text-xs text-slate-600">{l.reason}</p>}
          {l.email_id != null && emails[String(l.email_id)] && (
            <ReplyView email={emails[String(l.email_id)]} />
          )}
          {l.raw_text && (
            <pre className="my-1 max-h-24 overflow-auto whitespace-pre-wrap rounded bg-slate-50 p-2 text-xs">
              {l.raw_text}
            </pre>
          )}
          <div className="mt-2 flex flex-wrap items-center gap-2">
            <input
              className={`${inputCls} w-32 ${errors[l.lane_id] ? 'border-red-500 ring-1 ring-red-500' : ''}`}
              type="number"
              min="0.01"
              step="any"
              aria-invalid={!!errors[l.lane_id]}
              placeholder="price / ton"
              disabled={decline.includes(l.lane_id)}
              value={prices[l.lane_id] ?? ''}
              onChange={(e) => setPrices((p) => ({ ...p, [l.lane_id]: e.target.value }))}
            />
            <input
              className={`${inputCls} w-20`}
              placeholder="USD"
              disabled={decline.includes(l.lane_id)}
              value={currency[l.lane_id] ?? ''}
              onChange={(e) => setCurrency((c) => ({ ...c, [l.lane_id]: e.target.value.toUpperCase() }))}
            />
            <label className="flex items-center gap-1.5">
              <input
                type="checkbox"
                checked={decline.includes(l.lane_id)}
                onChange={(e) =>
                  setDecline((d) => (e.target.checked ? [...d, l.lane_id] : d.filter((x) => x !== l.lane_id)))
                }
              />
              Decline lane
            </label>
          </div>
          {errors[l.lane_id] && (
            <p className="mt-1 text-xs font-medium text-red-600">⚠ {errors[l.lane_id]}</p>
          )}
          {!decline.includes(l.lane_id) && claudePrice(l) && prices[l.lane_id] === claudePrice(l) && (
            <p className="mt-1 text-xs text-amber-700">
              Filled in from Claude&apos;s reading. Check it against the reply before saving.
            </p>
          )}
        </div>
      ))}
      <Notes value={notes} onChange={setNotes} />
      <Actions error={decide.error}>
        <Button
          variant="primary"
          busy={decide.isPending}
          disabled={resolved.length === 0 || invalid.length > 0}
          onClick={() => save(false)}
        >
          {open === 0
            ? 'Save prices and draft the quote'
            : `Save ${resolved.length} lane(s), keep waiting for ${open}`}
        </Button>
        <Button busy={decide.isPending} onClick={() => save(true)}>
          Keep waiting (save nothing)
        </Button>
        {invalid.length > 0 ? (
          <span className="self-center text-xs font-medium text-red-600">
            Fix the invalid price on {invalid.map((l) => l.lane_ref).join(', ')}: it must be greater than 0.
          </span>
        ) : (
          open > 0 &&
          resolved.length > 0 && (
            <span className="self-center text-xs text-slate-500">
              {lanes
                .filter((l) => !resolved.includes(l))
                .map((l) => l.lane_ref)
                .join(', ')}{' '}
              stay open until the pricing team replies or you enter them.
            </span>
          )
        )}
      </Actions>
    </div>
  );
}
