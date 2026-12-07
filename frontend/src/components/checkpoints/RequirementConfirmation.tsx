import { useState } from 'react';
import { SERVICES, serviceLabel } from '../../lib/format';
import { Badge, Button } from '../ui';
import { Actions, Notes, type CheckpointProps } from './common';
import { useDecide } from './useDecide';

interface LaneItem {
  lane_id: number;
  lane_ref: string;
  text: string;
  proposed_services: string[];
  /** Who suggested each pre-ticked service: "Claude" and/or "keyword rules". */
  sources?: Record<string, string[]>;
  notes: string | null;
  problems: string[];
}

export function RequirementConfirmation({ cp }: CheckpointProps) {
  const lanes = (cp.payload.lanes ?? []) as LaneItem[];
  const [chosen, setChosen] = useState<Record<string, string[]>>(() =>
    Object.fromEntries(lanes.map((l) => [String(l.lane_id), l.proposed_services])),
  );
  const [notes, setNotes] = useState('');
  const decide = useDecide(cp);
  const edited = lanes.some((l) => chosen[l.lane_id].join() !== l.proposed_services.join());
  const toggle = (id: number, s: string) =>
    setChosen((c) => {
      const cur = c[String(id)];
      return { ...c, [id]: cur.includes(s) ? cur.filter((x) => x !== s) : [...cur, s] };
    });
  return (
    <div className="space-y-3 text-sm">
      <p>
        The model and the keyword check disagree, or the text is ambiguous. Confirm the services for each
        lane.
      </p>
      {lanes.map((l) => (
        <div key={l.lane_id} className="rounded-md border border-slate-200 p-3">
          <div className="mb-1 flex items-center gap-2">
            <span className="font-mono text-xs font-semibold">{l.lane_ref}</span>
            {l.problems.map((p) => (
              <Badge key={p} tone="amber">
                {p}
              </Badge>
            ))}
          </div>
          <blockquote className="mb-2 border-l-2 border-slate-300 pl-2 italic text-slate-600">
            {l.text}
          </blockquote>
          {l.notes && <p className="mb-2 text-xs text-slate-500">Notes: {l.notes}</p>}
          {l.proposed_services.length > 1 && (
            <p className="mb-1 text-xs text-slate-500">
              Every service Claude or the keyword rules found is ticked. Untick any that don't apply.
            </p>
          )}
          <div className="flex flex-wrap gap-x-4 gap-y-1">
            {SERVICES.map((s) => (
              <label key={s} className="flex items-center gap-1.5">
                <input
                  type="checkbox"
                  checked={chosen[l.lane_id].includes(s)}
                  onChange={() => toggle(l.lane_id, s)}
                />
                {serviceLabel(s)}
                {l.sources?.[s] && (
                  <span className="text-[10px] text-slate-400">({l.sources[s].join(' + ')})</span>
                )}
              </label>
            ))}
          </div>
        </div>
      ))}
      <Notes value={notes} onChange={setNotes} />
      <Actions error={decide.error}>
        <Button
          variant="primary"
          busy={decide.isPending}
          onClick={() =>
            decide.mutate({ status: edited ? 'edited' : 'approved', decision: { lanes: chosen }, notes })
          }
        >
          Confirm services
        </Button>
      </Actions>
    </div>
  );
}
