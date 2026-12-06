import { useQuery } from '@tanstack/react-query';
import { useState } from 'react';
import { Link } from 'react-router-dom';
import { api } from '../../api/client';
import { humanize, serviceLabel } from '../../lib/format';
import { Badge, Button } from '../ui';
import { Actions, ConfirmButton, Notes, type CheckpointProps } from './common';
import { useDecide } from './useDecide';
import { Combobox } from '../Combobox';

interface LaneItem {
  lane_id: number;
  lane_ref: string;
  origin: string;
  destination: string;
  status: string;
  services: string[];
  route_id: number | null;
  path: string | null;
  total_transit_days: number | null;
  services_unmet: string[];
  decline_reason: string | null;
}

/** CHECKPOINT 1: nothing is sent to the pricing team until the route plan is approved (D7). */
export function RoutePlanApproval({ cp }: CheckpointProps) {
  const lanes = (cp.payload.lanes ?? []) as LaneItem[];
  const [routes, setRoutes] = useState<Record<string, number>>({});
  const [decline, setDecline] = useState<number[]>([]);
  const [notes, setNotes] = useState('');
  const decide = useDecide(cp);
  const routed = lanes.filter((l) => l.route_id && !decline.includes(l.lane_id));
  const edited = Object.keys(routes).length > 0 || decline.length > 0;

  return (
    <div className="space-y-3 text-sm">
      <p>
        Planned with priority <b>{humanize(String(cp.payload.priority))}</b>, up to{' '}
        <b>{String(cp.payload.max_legs)}</b> leg(s). Approving sends one pricing request for the{' '}
        {routed.length} routed lane(s) to the pricing team.
      </p>
      <div className="overflow-x-auto">
        <table className="w-full text-left">
          <thead className="text-xs text-slate-500">
            <tr>
              <th className="py-1">Lane</th>
              <th>Services</th>
              <th>Route</th>
              <th>Days</th>
              <th>Decline</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100 align-top">
            {lanes.map((l) => (
              <tr
                key={l.lane_id}
                className={decline.includes(l.lane_id) || !l.route_id ? 'text-slate-400' : ''}
              >
                <td className="py-1.5 pr-2">
                  <div className="font-mono text-xs">{l.lane_ref}</div>
                  {l.origin} → {l.destination}
                </td>
                <td className="pr-2 text-xs">{l.services.map(serviceLabel).join(', ') || '—'}</td>
                <td className="pr-2">
                  {l.route_id ? (
                    <RoutePicker
                      rfpRef={cp.rfp_ref}
                      lane={l}
                      value={routes[l.lane_id] ?? l.route_id}
                      onChange={(id) => setRoutes((r) => ({ ...r, [l.lane_id]: id }))}
                    />
                  ) : (
                    <span className="text-xs">Declined: {l.decline_reason}</span>
                  )}
                  {l.services_unmet.length > 0 && (
                    <div className="mt-0.5 flex flex-wrap gap-1">
                      {l.services_unmet.map((s) => (
                        <Badge key={s} tone="amber">
                          no {serviceLabel(s)}
                        </Badge>
                      ))}
                    </div>
                  )}
                </td>
                <td className="pr-2">{l.total_transit_days ?? '—'}</td>
                <td>
                  {l.route_id && (
                    <input
                      type="checkbox"
                      checked={decline.includes(l.lane_id)}
                      onChange={(e) =>
                        setDecline((d) =>
                          e.target.checked ? [...d, l.lane_id] : d.filter((x) => x !== l.lane_id),
                        )
                      }
                    />
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <Notes value={notes} onChange={setNotes} />
      <Actions error={decide.error}>
        <Button
          variant="primary"
          busy={decide.isPending && decide.variables?.status !== 'rejected'}
          disabled={routed.length === 0}
          onClick={() =>
            decide.mutate({
              status: edited ? 'edited' : 'approved',
              decision: { action: 'approve', routes, decline },
              notes,
            })
          }
        >
          Approve and request prices
        </Button>
        <Button onClick={() => decide.mutate({ status: 'edited', decision: { action: 'replan' }, notes })}>
          Re-plan with current settings
        </Button>
        <ConfirmButton
          busy={decide.isPending && decide.variables?.status === 'rejected'}
          onConfirm={() => decide.mutate({ status: 'rejected', decision: { action: 'reject' }, notes })}
        >
          Close RFP
        </ConfirmButton>
        <Link to="/settings" className="self-center text-xs text-blue-600 hover:underline">
          Routing settings
        </Link>
      </Actions>
    </div>
  );
}

function RoutePicker({
  rfpRef,
  lane,
  value,
  onChange,
}: {
  rfpRef: string;
  lane: LaneItem;
  value: number;
  onChange: (id: number) => void;
}) {
  const [editing, setEditing] = useState(false);
  const q = useQuery({
    queryKey: ['lane', rfpRef, lane.lane_ref],
    queryFn: () => api.lane(rfpRef, lane.lane_ref),
    enabled: editing,
  });
  if (!editing) {
    const changed = value !== lane.route_id;
    const path = changed ? q.data?.candidate_routes.find((r) => r.id === value)?.path : lane.path;
    return (
      <span className="flex items-center gap-2">
        <span className="font-mono">{path}</span>
        {changed && <Badge tone="blue">changed</Badge>}
        <button className="text-xs text-blue-600 hover:underline" onClick={() => setEditing(true)}>
          change
        </button>
      </span>
    );
  }
  return (
    <Combobox
      autoOpen
      value={String(value)}
      onChange={(v) => {
        onChange(Number(v));
        setEditing(false);
      }}
      onClose={() => setEditing(false)}
      placeholder={q.data ? 'Search routes…' : 'Loading…'}
      options={(q.data?.candidate_routes ?? []).map((r) => ({
        value: String(r.id),
        label: `${r.path} · ${r.total_transit_days}d`,
        hint:
          [
            r.services_unmet.length ? `missing ${r.services_unmet.length} service(s)` : '',
            r.within_max_transit ? '' : 'over time',
          ]
            .filter(Boolean)
            .join(' · ') || undefined,
      }))}
    />
  );
}
