import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { api } from '../api/client';
import type { RoutingSettings, TransitTable } from '../api/types';
import { Badge, Button, Card, Empty, ErrorBox, Field, InfoTip, Loading, Toggle } from '../components/ui';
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
      <div className="flex items-center justify-between gap-4">
        <h1 className="text-lg font-semibold">Settings</h1>
        {q.data && <AutoModeToggle current={q.data} />}
      </div>
      {q.data ? <RoutingForm key={q.data.changed_at ?? 'x'} current={q.data} /> : <Loading />}
      <TransitTablesCard />
      {config.data && (
        <Card title="Environment (read-only, from .env)">
          <dl className="grid grid-cols-[200px_1fr] gap-y-1.5 text-sm">
            <dt className="text-slate-500">Model</dt>
            <dd>
              {config.data.model} · effort {config.data.effort}{' '}
              {!config.data.llm_configured && <Badge tone="red">ANTHROPIC_API_KEY missing</Badge>}
            </dd>
            <dt className="text-slate-500">LLM confidence threshold</dt>
            <dd>{config.data.threshold.toFixed(2)}</dd>
            <dt className="text-slate-500">App mailbox</dt>
            <dd>{config.data.app_email ?? <Badge tone="amber">not set</Badge>}</dd>
            <dt className="text-slate-500">Pricing team address</dt>
            <dd>{config.data.pricing_email ?? <Badge tone="amber">not set</Badge>}</dd>
            <dt className="text-slate-500">Email polling</dt>
            <dd>every {config.data.poll_seconds}s</dd>
            <dt className="text-slate-500">Langfuse</dt>
            <dd>{config.data.langfuse_host ? 'on' : 'off'}</dd>
            <dt className="text-slate-500">Simulator email injection</dt>
            <dd>{config.data.dev_email_injection ? 'on (dev)' : 'off'}</dd>
          </dl>
        </Card>
      )}
    </div>
  );
}

const MAX_LEGS = 15; // matches MAX_LEGS_LIMIT in models/config/user_settings.py

/** − / + counter for the leg limit, kept within 1..MAX_LEGS. */
function LegCounter({ value, onChange }: { value: number; onChange: (n: number) => void }) {
  const set = (n: number) => onChange(Math.min(MAX_LEGS, Math.max(1, n)));
  const btn =
    'flex h-9 w-9 items-center justify-center text-lg text-slate-600 hover:bg-slate-100 disabled:cursor-not-allowed disabled:text-slate-300 disabled:hover:bg-transparent';
  return (
    <div className="inline-flex items-stretch overflow-hidden rounded-md border border-slate-300 bg-white">
      <button
        type="button"
        className={btn}
        aria-label="Fewer legs"
        disabled={value <= 1}
        onClick={() => set(value - 1)}
      >
        −
      </button>
      <span
        className="flex w-12 items-center justify-center border-x border-slate-300 text-sm font-medium tabular-nums"
        aria-live="polite"
        aria-label={`Maximum legs: ${value}`}
      >
        {value}
      </span>
      <button
        type="button"
        className={btn}
        aria-label="More legs"
        disabled={value >= MAX_LEGS}
        onClick={() => set(value + 1)}
      >
        +
      </button>
    </div>
  );
}

/** Auto mode switch in the page header: saves as soon as it is flipped (the routing form keeps its own Save). */
function AutoModeToggle({ current }: { current: RoutingSettings }) {
  const { reviewer } = useReviewer();
  const qc = useQueryClient();
  const m = useMutation({
    mutationFn: (on: boolean) =>
      api.saveSettings({
        priority: current.priority,
        max_legs: current.max_legs,
        auto_approve_route_plan: on,
        changed_by: reviewer,
      }),
    onSuccess: (d) => qc.setQueryData(['settings'], d),
  });
  const on = m.isPending ? !!m.variables : current.auto_approve_route_plan;
  return (
    <div className="flex flex-col items-end gap-1">
      <div className="flex items-center gap-2 text-sm">
        <InfoTip label="What auto mode does">
          <b className="text-white">Auto mode</b> approves the route plan for you when every lane gets a route
          that meets all its requested services and its maximum transit time.
          <br />
          <br />
          When Claude is confident (at or above the threshold), it also skips two reviews: lanes read from a
          file with no table, and a lane's services when the text is ambiguous (every required and possible
          service is used).
          <br />
          <br />
          It never skips anything uncertain: low LLM confidence, an unclear or invalid price, a lane with no
          full route, or a new shipper still wait for a person. Every email to the shipper (quote, answers,
          clarifications, kickoff invite) always needs approval.
          <br />
          <br />
          Each automatic approval is logged as an <i>auto_approve</i> step.
        </InfoTip>
        <span className="font-medium text-slate-700">Auto mode</span>
        <Toggle checked={on} onChange={(v) => m.mutate(v)} label="Auto mode" disabled={m.isPending} />
        <span className={`w-7 text-xs font-medium ${on ? 'text-emerald-600' : 'text-slate-400'}`}>
          {on ? 'On' : 'Off'}
        </span>
      </div>
      <ErrorBox error={m.error} />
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
          hint={`From 1 (direct flights only) to ${MAX_LEGS}. More legs can find more routes.`}
        >
          <LegCounter value={maxLegs} onChange={setMaxLegs} />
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

/** Uploaded transit-table files: which ones feed the in-memory routing graph, and invalidating them. */
function TransitTablesCard() {
  const { reviewer } = useReviewer();
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ['transit-tables'], queryFn: api.transitTables });
  const m = useMutation({
    mutationFn: ({ id, valid }: { id: number; valid: boolean }) =>
      api.setTransitTableValid(id, valid, reviewer),
    onSuccess: (d) => {
      qc.setQueryData(['transit-tables'], d);
      qc.invalidateQueries({ queryKey: ['config'] });
    },
  });
  const toggle = (t: TransitTable) => {
    if (
      t.valid &&
      !window.confirm(
        `Invalidate "${t.file_name}"? Its ${t.flights} flights leave the routing graph. ` +
          'Routes already chosen stay as they are; new routing and re-plans will not use them.',
      )
    )
      return;
    m.mutate({ id: t.import_job_id, valid: !t.valid });
  };
  const d = q.data;
  return (
    <Card
      title="Transit tables"
      actions={
        d && (
          <span className="text-xs text-slate-500">
            Routing graph: <b>{d.flights_in_graph}</b> flights from <b>{d.valid_tables}</b> valid file
            {d.valid_tables === 1 ? '' : 's'}
          </span>
        )
      }
    >
      <p className="mb-3 text-xs text-slate-500">
        Every uploaded transit table adds its flights to the routing graph, which is kept in memory and
        rebuilt from the database when the app starts. If two valid files have a flight between the same two
        airports, the newest file's flights are used. Invalidating a file removes all of its flights from
        routing; re-validate it to bring them back. Routes already chosen for RFPs are not changed. Use{' '}
        <i>Re-plan</i> at the route plan checkpoint to pick up the change.
      </p>
      {q.isLoading && <Loading />}
      <ErrorBox error={q.error ?? m.error} />
      {d && d.tables.length === 0 && (
        <Empty>
          No transit table uploaded yet.{' '}
          <Link className="text-blue-600 hover:underline" to="/imports">
            Upload one on the Imports page →
          </Link>
        </Empty>
      )}
      {d && d.tables.length > 0 && (
        <table className="w-full text-sm">
          <thead className="text-left text-xs text-slate-500">
            <tr>
              <th className="pb-1.5 font-medium">File</th>
              <th className="pb-1.5 font-medium">Uploaded</th>
              <th className="pb-1.5 text-right font-medium">Flights</th>
              <th className="pb-1.5 text-right font-medium">In use</th>
              <th className="pb-1.5 pl-3 font-medium">Status</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {d.tables.map((t) => {
              const hidden = t.valid ? t.flights - t.flights_in_use : 0;
              return (
                <tr
                  key={t.import_job_id}
                  className={`border-t border-slate-100 ${t.valid ? '' : 'text-slate-400'}`}
                >
                  <td className="py-1.5 pr-2">
                    <Link className="text-blue-600 hover:underline" to={`/imports/${t.import_job_id}`}>
                      {t.file_name}
                    </Link>
                    {t.sheet_name && <span className="text-xs text-slate-400"> · {t.sheet_name}</span>}
                  </td>
                  <td className="pr-2 text-xs whitespace-nowrap">{formatTime(t.uploaded_at)}</td>
                  <td className="text-right">{t.flights}</td>
                  <td
                    className="text-right"
                    title={
                      hidden
                        ? `${hidden} flight(s) hidden by a newer file for the same airport pair`
                        : undefined
                    }
                  >
                    {t.valid ? t.flights_in_use : '—'}
                    {hidden > 0 && <span className="text-xs text-amber-600"> ({hidden} hidden)</span>}
                  </td>
                  <td className="pl-3">
                    <Badge tone={t.valid ? 'green' : 'slate'}>{t.valid ? 'Valid' : 'Invalidated'}</Badge>
                    {t.last_changed_by && (
                      <div className="text-[11px] text-slate-400">
                        by {t.last_changed_by} · {formatTime(t.last_changed_at)}
                      </div>
                    )}
                  </td>
                  <td className="text-right">
                    <Button
                      variant={t.valid ? 'danger' : 'secondary'}
                      className="px-2 py-0.5 text-xs"
                      busy={m.isPending && m.variables?.id === t.import_job_id}
                      onClick={() => toggle(t)}
                    >
                      {t.valid ? 'Invalidate' : 'Re-validate'}
                    </Button>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      )}
    </Card>
  );
}
