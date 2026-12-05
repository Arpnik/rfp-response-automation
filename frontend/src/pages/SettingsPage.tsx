import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useEffect, useState } from 'react';
import { api } from '../api/client';
import type { RoutingSettings } from '../api/types';
import { Badge, Button, Card, ErrorBox, Field, inputCls, Loading } from '../components/ui';
import { formatTime } from '../lib/format';
import { usePanel } from '../lib/panel';
import { useReviewer } from '../lib/reviewer';

export function SettingsPage() {
  const { setFocus } = usePanel();
  useEffect(() => setFocus(null), [setFocus]);
  const q = useQuery({ queryKey: ['settings'], queryFn: api.settings });
  const config = useQuery({ queryKey: ['config'], queryFn: api.config });
  return (
    <div className="max-w-3xl space-y-4">
      <h1 className="text-lg font-semibold">Settings</h1>
      {q.data ? <RoutingForm key={q.data.changed_at ?? 'x'} current={q.data} /> : <Loading />}
      {config.data && (
        <Card title="Environment (read-only, from .env)">
          <dl className="grid grid-cols-[200px_1fr] gap-y-1.5 text-sm">
            <dt className="text-slate-500">Model</dt>
            <dd>
              {config.data.model} · effort {config.data.effort}{' '}
              {!config.data.llm_configured && <Badge tone="red">ANTHROPIC_API_KEY missing</Badge>}
            </dd>
            <dt className="text-slate-500">Auto-use confidence threshold</dt>
            <dd>{config.data.threshold.toFixed(2)}</dd>
            <dt className="text-slate-500">App mailbox</dt>
            <dd>{config.data.app_email ?? <Badge tone="amber">not set</Badge>}</dd>
            <dt className="text-slate-500">Pricing team address</dt>
            <dd>{config.data.pricing_email ?? <Badge tone="amber">not set</Badge>}</dd>
            <dt className="text-slate-500">Email polling</dt>
            <dd>every {config.data.poll_seconds}s</dd>
            <dt className="text-slate-500">Langfuse</dt>
            <dd>{config.data.langfuse_host ?? 'off'}</dd>
            <dt className="text-slate-500">Simulator email injection</dt>
            <dd>{config.data.dev_email_injection ? 'on (dev)' : 'off'}</dd>
          </dl>
        </Card>
      )}
    </div>
  );
}

function RoutingForm({ current }: { current: RoutingSettings }) {
  const { reviewer } = useReviewer();
  const qc = useQueryClient();
  const [priority, setPriority] = useState(current.priority);
  const [maxLegs, setMaxLegs] = useState(current.max_legs);
  const m = useMutation({
    mutationFn: () => api.saveSettings({ priority, max_legs: maxLegs, changed_by: reviewer }),
    onSuccess: (d) => qc.setQueryData(['settings'], d),
  });
  const dirty = priority !== current.priority || maxLegs !== current.max_legs;
  return (
    <Card title="Routing">
      <div className="space-y-4">
        <Field
          label="Route priority"
          hint="Applies the next time routes are planned (new RFPs, or 'Re-plan' at Checkpoint 1)."
        >
          <div className="space-y-1.5">
            {current.options.map((o) => (
              <label key={o.value} className={`flex items-center gap-2 ${o.enabled ? '' : 'text-slate-400'}`}>
                <input
                  type="radio"
                  name="priority"
                  disabled={!o.enabled}
                  checked={priority === o.value}
                  onChange={() => setPriority(o.value)}
                />
                {o.label}
                {!o.enabled && <span className="text-xs">(needs cost data)</span>}
              </label>
            ))}
          </div>
        </Field>
        <Field
          label="Maximum legs per route"
          hint="1 = direct flights only. More legs find more routes but can be slower."
        >
          <select
            className={`${inputCls} w-24`}
            value={maxLegs}
            onChange={(e) => setMaxLegs(Number(e.target.value))}
          >
            {[1, 2, 3, 4].map((n) => (
              <option key={n}>{n}</option>
            ))}
          </select>
        </Field>
        <ErrorBox error={m.error} />
        <div className="flex items-center gap-3">
          <Button variant="primary" disabled={!dirty} busy={m.isPending} onClick={() => m.mutate()}>
            Save
          </Button>
          {current.changed_by && (
            <span className="text-xs text-slate-500">
              Last changed by {current.changed_by} · {formatTime(current.changed_at)}
            </span>
          )}
        </div>
        {current.history.length > 0 && (
          <details className="text-xs text-slate-500">
            <summary className="cursor-pointer">History</summary>
            <ul className="mt-1 space-y-0.5">
              {current.history.map((h, i) => (
                <li key={i}>
                  {formatTime(h.changed_at)} · {h.changed_by} set {h.key} = {h.value}
                </li>
              ))}
            </ul>
          </details>
        )}
      </div>
    </Card>
  );
}
