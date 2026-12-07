import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useState } from 'react';
import { api } from '../../api/client';
import { useReviewer } from '../../lib/reviewer';
import { Badge, Button, Field, inputCls } from '../ui';
import { Actions, ConfirmButton, Notes, type CheckpointProps } from './common';
import { Combobox } from '../Combobox';

interface Payload {
  sender: string;
  domain: string;
  name: string | null;
  company: string | null;
  suggested_shipper_id: number | null;
  suggested_shipper_name: string | null;
  lanes: { origin: string; destination: string; tons: number }[];
  signals: Record<string, string | null>;
  warnings: string[];
}

export function ShipperReview({ cp }: CheckpointProps) {
  const p = cp.payload as unknown as Payload;
  const { reviewer } = useReviewer();
  const qc = useQueryClient();
  const shippers = useQuery({ queryKey: ['shippers'], queryFn: api.shippers });
  const [name, setName] = useState(p.name ?? '');
  const [company, setCompany] = useState(p.company ?? '');
  const [linkTo, setLinkTo] = useState(p.suggested_shipper_id ? String(p.suggested_shipper_id) : '');
  const [notes, setNotes] = useState('');
  const m = useMutation({
    mutationFn: (action: 'approve' | 'link' | 'block') =>
      api.shipperDecision(cp.rfp_ref, {
        action,
        reviewer,
        name: name || undefined,
        company: company || undefined,
        shipper_id: action === 'link' ? Number(linkTo) : undefined,
        notes: notes || undefined,
      }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['rfp', cp.rfp_ref] });
      qc.invalidateQueries({ queryKey: ['shippers'] });
    },
  });
  const active = shippers.data?.items.filter((s) => s.status === 'active') ?? [];
  // A shipper picked in the dropdown means "link to it"; none picked means "create a new shipper".
  const linked = active.find((s) => String(s.id) === linkTo);
  const approveAction = linked ? 'link' : 'approve';
  return (
    <div className="space-y-3 text-sm">
      <p>
        <b>{p.sender}</b> is not an approved shipper. Nothing is processed or sent until you decide.
      </p>
      <div className="flex flex-wrap gap-1.5">
        {Object.entries(p.signals).map(([k, v]) => (
          <Badge key={k} tone={!v ? 'slate' : v === 'pass' ? 'green' : 'red'}>
            {k.toUpperCase()}: {v ?? 'n/a'}
          </Badge>
        ))}
      </div>
      {p.warnings.length > 0 && (
        <ul className="list-inside list-disc rounded-md bg-red-50 px-3 py-2 text-red-800">
          {p.warnings.map((w) => (
            <li key={w}>{w}</li>
          ))}
        </ul>
      )}
      {p.suggested_shipper_name && (
        <p className="rounded-md bg-blue-50 px-3 py-2 text-blue-900">
          Same domain as existing shipper <b>{p.suggested_shipper_name}</b> ({p.domain}). You may want to link
          it.
        </p>
      )}
      <p className="text-slate-600">
        {p.lanes.length} lane(s):{' '}
        {p.lanes
          .slice(0, 6)
          .map((l) => `${l.origin}→${l.destination}`)
          .join(', ')}
        {p.lanes.length > 6 && ' …'}
      </p>
      <div className="grid gap-3 sm:grid-cols-3">
        <Field label="Contact name">
          <input
            className={`${inputCls} disabled:bg-slate-100 disabled:text-slate-400`}
            value={name}
            disabled={!!linked}
            onChange={(e) => setName(e.target.value)}
          />
        </Field>
        <Field label="Company">
          <input
            className={`${inputCls} disabled:bg-slate-100 disabled:text-slate-400`}
            value={company}
            disabled={!!linked}
            onChange={(e) => setCompany(e.target.value)}
          />
        </Field>
        <Field label="…or link to existing shipper">
          <Combobox
            value={String(linkTo)}
            onChange={setLinkTo}
            placeholder="Search shippers…"
            options={[
              { value: '', label: '—' },
              ...active.map((s) => ({ value: String(s.id), label: s.name })),
            ]}
          />
        </Field>
      </div>
      <Notes value={notes} onChange={setNotes} />
      <Actions error={m.error}>
        <Button
          variant="primary"
          busy={m.isPending && m.variables === approveAction}
          onClick={() => m.mutate(approveAction)}
        >
          {linked ? `Approve and link to ${linked.name}` : 'Approve as new shipper'}
        </Button>
        <ConfirmButton busy={m.isPending && m.variables === 'block'} onConfirm={() => m.mutate('block')}>
          Block sender
        </ConfirmButton>
      </Actions>
    </div>
  );
}
