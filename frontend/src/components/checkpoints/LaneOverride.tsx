import { useState } from 'react';
import { serviceLabel } from '../../lib/format';
import { Badge, Button, inputCls } from '../ui';
import { Actions, Notes, type CheckpointProps } from './common';
import { useDecide } from './useDecide';

interface Partial {
  route_id: number | null;
  path: string;
  total_transit_days: number;
  services_unmet: string[];
  within_max_transit: boolean;
}
interface LaneItem {
  lane_id: number;
  lane_ref: string;
  origin: string;
  destination: string;
  max_transit_days: number;
  services: string[];
  reason: string;
  nearest_partial: Partial[];
}
type Choice = { action: 'decline' | 'accept_partial'; route_id?: number; reason?: string };

export function LaneOverride({ cp }: CheckpointProps) {
  const lanes = (cp.payload.lanes ?? []) as LaneItem[];
  const [choices, setChoices] = useState<Record<string, Choice>>(() =>
    Object.fromEntries(
      lanes.map((l) => [String(l.lane_id), { action: 'decline', reason: l.reason } as Choice]),
    ),
  );
  const [notes, setNotes] = useState('');
  const decide = useDecide(cp);
  const set = (id: number, c: Choice) => setChoices((x) => ({ ...x, [id]: c }));
  return (
    <div className="space-y-3 text-sm">
      <p>
        No route meets every requirement for these lanes. Decline each lane (it will be listed as "not served"
        in the quote), or accept the nearest partial route and say so in the quote.
      </p>
      {lanes.map((l) => {
        const c = choices[l.lane_id];
        return (
          <div key={l.lane_id} className="rounded-md border border-slate-200 p-3">
            <div className="mb-1 font-medium">
              <span className="font-mono text-xs">{l.lane_ref}</span> {l.origin} → {l.destination}{' '}
              <span className="text-xs text-slate-500">
                max {l.max_transit_days} days ·{' '}
                {l.services.map(serviceLabel).join(', ') || 'no special services'}
              </span>
            </div>
            <p className="mb-2 text-red-700">{l.reason}</p>
            <div className="space-y-1">
              <label className="flex items-center gap-2">
                <input
                  type="radio"
                  checked={c.action === 'decline'}
                  onChange={() => set(l.lane_id, { action: 'decline', reason: l.reason })}
                />
                Decline this lane
                {c.action === 'decline' && (
                  <input
                    className={`${inputCls} ml-2 max-w-md py-0.5`}
                    value={c.reason ?? ''}
                    onChange={(e) => set(l.lane_id, { action: 'decline', reason: e.target.value })}
                  />
                )}
              </label>
              {l.nearest_partial
                .filter((r) => r.route_id)
                .map((r) => (
                  <label key={r.route_id} className="flex flex-wrap items-center gap-2">
                    <input
                      type="radio"
                      checked={c.action === 'accept_partial' && c.route_id === r.route_id}
                      onChange={() => set(l.lane_id, { action: 'accept_partial', route_id: r.route_id! })}
                    />
                    Use <span className="font-mono">{r.path}</span> ({r.total_transit_days} days)
                    {!r.within_max_transit && <Badge tone="red">over time limit</Badge>}
                    {r.services_unmet.map((s) => (
                      <Badge key={s} tone="amber">
                        no {serviceLabel(s)}
                      </Badge>
                    ))}
                  </label>
                ))}
            </div>
          </div>
        );
      })}
      <Notes value={notes} onChange={setNotes} />
      <Actions error={decide.error}>
        <Button
          variant="primary"
          busy={decide.isPending}
          onClick={() =>
            decide.mutate({
              status: Object.values(choices).some((c) => c.action === 'accept_partial')
                ? 'edited'
                : 'approved',
              decision: { lanes: choices },
              notes,
            })
          }
        >
          Save lane decisions
        </Button>
      </Actions>
    </div>
  );
}
