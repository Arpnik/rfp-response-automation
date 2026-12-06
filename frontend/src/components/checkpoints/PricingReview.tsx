import { useState } from 'react';
import { money, priceError } from '../../lib/format';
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
  raw_text: string | null;
}

export function PricingReview({ cp }: CheckpointProps) {
  const lanes = (cp.payload.lanes ?? []) as LaneItem[];
  const [prices, setPrices] = useState<Record<string, string>>({});
  const [currency, setCurrency] = useState<Record<string, string>>({});
  const [decline, setDecline] = useState<number[]>([]);
  const [notes, setNotes] = useState('');
  const decide = useDecide(cp);
  const errors = Object.fromEntries(
    lanes.map((l) => [l.lane_id, decline.includes(l.lane_id) ? null : priceError(prices[l.lane_id])]),
  );
  const invalid = lanes.filter((l) => errors[l.lane_id]);
  const unresolved = lanes.filter((l) => !decline.includes(l.lane_id) && !(Number(prices[l.lane_id]) > 0));
  return (
    <div className="space-y-3 text-sm">
      <p>
        These lanes have no usable price after {String(cp.payload.followups_sent ?? 0)} follow-up(s). Enter a
        price per ton from the pricing team, or decline the lane.
      </p>
      {lanes.map((l) => (
        <div key={l.lane_id} className="rounded-md border border-slate-200 p-3">
          <div className="mb-1 flex flex-wrap items-center gap-2">
            <span className="font-mono text-xs font-semibold">{l.lane_ref}</span>
            {l.origin} → {l.destination}
            <Badge tone={l.state === 'unclear' ? 'amber' : 'slate'}>{l.state}</Badge>
            {l.price_per_ton != null && (
              <span className="text-xs text-slate-500">
                last: {money(l.price_per_ton, l.currency ?? 'USD')}
              </span>
            )}
          </div>
          {l.reason && <p className="text-xs text-slate-600">{l.reason}</p>}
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
        </div>
      ))}
      <Notes value={notes} onChange={setNotes} />
      <Actions error={decide.error}>
        <Button
          variant="primary"
          busy={decide.isPending}
          disabled={unresolved.length > 0}
          onClick={() =>
            decide.mutate({
              status: 'edited',
              decision: {
                prices: Object.fromEntries(
                  Object.entries(prices)
                    .filter(([id, v]) => Number(v) > 0 && !decline.includes(Number(id)))
                    .map(([id, v]) => [id, { price_per_ton: Number(v), currency: currency[id] || 'USD' }]),
                ),
                decline,
              },
              notes,
            })
          }
        >
          Save prices and draft the quote
        </Button>
        {invalid.length > 0 ? (
          <span className="self-center text-xs font-medium text-red-600">
            Fix the invalid price on {invalid.map((l) => l.lane_ref).join(', ')}: it must be greater than 0.
          </span>
        ) : (
          unresolved.length > 0 && (
            <span className="self-center text-xs text-slate-500">
              {unresolved.length} lane(s) still need a price or a decline.
            </span>
          )
        )}
      </Actions>
    </div>
  );
}
