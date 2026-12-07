import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useEffect, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { API, api } from '../api/client';
import type { LaneSummary, Proposal, RfpDetail } from '../api/types';
import { CheckpointPanel } from '../components/checkpoints/CheckpointPanel';
import {
  Badge,
  Button,
  Card,
  Confidence,
  Empty,
  ErrorBox,
  Field,
  HumanActionBanner,
  InfoTip,
  inputCls,
  Loading,
  StatusBadge,
} from '../components/ui';
import { DecisionTrail } from '../components/DecisionTrail';
import { RfpEmails } from '../components/RfpEmails';
import { Timeline } from '../components/Timeline';
import { RfpProgressCard } from '../components/progress/RfpProgressCard';
import { WaitingOn } from '../components/WaitingOn';
import { formatTime, humanize, money, serviceLabel, toLocalInput } from '../lib/format';
import { usePanel } from '../lib/panel';
import { useReviewer } from '../lib/reviewer';

export function RfpDetailPage() {
  const { rfpRef = '' } = useParams();
  const { setFocus, laneRef } = usePanel();
  useEffect(() => {
    setFocus(rfpRef);
    return () => setFocus(null);
  }, [rfpRef, setFocus]);
  const q = useQuery({ queryKey: ['rfp', rfpRef], queryFn: () => api.rfp(rfpRef) });

  if (q.isLoading) return <Loading />;
  if (!q.data) return <ErrorBox error={q.error} />;
  const d = q.data;
  const pending = d.checkpoints.filter((c) => c.status === 'pending');

  return (
    <div className="space-y-4">
      <Header d={d} />
      <RfpProgressCard detail={d} />
      {d.rfp.waiting_on === 'error' && <RetryBanner rfpRef={rfpRef} />}
      {pending.map((cp) => (
        <CheckpointPanel key={cp.id} cp={cp} importJobId={d.import_job_id} />
      ))}
      {pending.length === 0 && d.rfp.waiting_on === 'pricing' && <PricingWait d={d} />}
      {pending.length === 0 && d.rfp.waiting_on === 'shipper' && d.proposal && (
        <div className="rounded-lg border border-violet-200 bg-violet-50 px-4 py-3 text-sm text-violet-900">
          ✉ Waiting for the shipper's reply to <b className="font-mono">{d.proposal.proposal_ref}</b>
          {d.proposal.days_waiting != null && ` — ${d.proposal.days_waiting} day(s) so far`}. Replies are
          matched by the reference and the sender address.
        </div>
      )}
      <LanesCard d={d} selected={laneRef} />
      {d.proposal && <ProposalCard rfpRef={rfpRef} p={d.proposal} />}
      <DecisionTrail d={d} />
    </div>
  );
}

function Header({ d }: { d: RfpDetail }) {
  const r = d.rfp;
  return (
    <div className="flex flex-wrap items-start justify-between gap-3">
      <div>
        <div className="flex items-center gap-2">
          <Link to="/rfps" className="text-sm text-slate-500 hover:underline">
            RFPs
          </Link>
          <span className="text-slate-300">/</span>
          <h1 className="font-mono text-lg font-semibold">{r.rfp_ref}</h1>
          <StatusBadge status={r.status} />
          <WaitingOn rfp={r} />
          {d.graph.finished && (
            <Badge>run finished{d.graph.outcome ? `: ${humanize(d.graph.outcome)}` : ''}</Badge>
          )}
        </div>
        <p className="mt-0.5 text-sm text-slate-600">
          {r.subject} · from {r.sender_name ? `${r.sender_name} <${r.sender_address}>` : r.sender_address}
          {r.shipper_name && (
            <>
              {' '}
              · shipper <b>{r.shipper_name}</b>
            </>
          )}{' '}
          · received {formatTime(r.received_at)}
        </p>
      </div>
      {d.import_job_id && (
        <Link to={`/imports/${d.import_job_id}`} className="text-xs text-blue-600 hover:underline">
          Lane file (import #{d.import_job_id})
        </Link>
      )}
    </div>
  );
}

function RetryBanner({ rfpRef }: { rfpRef: string }) {
  const { reviewer } = useReviewer();
  const qc = useQueryClient();
  const m = useMutation({
    mutationFn: () => api.action(rfpRef, 'retry', reviewer),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['rfp', rfpRef] }),
  });
  return (
    <HumanActionBanner title="The run stopped on an error">
      See the red step in the orchestration panel for the cause (for example a Claude API or mail server
      error). Fix it, then retry from the last saved step.
      <div className="mt-2">
        <Button variant="primary" busy={m.isPending} onClick={() => m.mutate()}>
          Retry
        </Button>
      </div>
      <ErrorBox error={m.error} />
    </HumanActionBanner>
  );
}

function PricingWait({ d }: { d: RfpDetail }) {
  const { reviewer } = useReviewer();
  const qc = useQueryClient();
  const m = useMutation({
    mutationFn: (action: 'send_followup' | 'manual_prices') => api.action(d.rfp.rfp_ref, action, reviewer),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['rfp', d.rfp.rfp_ref] }),
  });
  const p = d.pricing;
  return (
    <Card title="Waiting for the pricing team" className="border-violet-200">
      <div className="space-y-2 text-sm">
        <p>
          One pricing request was sent for this RFP. Replies can come in parts; the latest price per lane
          wins. <b>{p.priced}</b> lane(s) priced
          {p.missing.length > 0 && (
            <>
              , <b>{p.missing.length}</b> missing
            </>
          )}
          {p.unclear.length > 0 && (
            <>
              , <b>{p.unclear.length}</b> unclear
            </>
          )}
          . Follow-ups sent: {p.followups}.
        </p>
        {(p.missing.length > 0 || p.unclear.length > 0) && (
          <div className="flex flex-wrap gap-1">
            {p.missing.map((r) => (
              <Badge key={r}>{r} missing</Badge>
            ))}
            {p.unclear.map((r) => (
              <Badge key={r} tone="amber">
                {r} unclear
              </Badge>
            ))}
          </div>
        )}
        <ErrorBox error={m.error} />
        <div className="flex flex-wrap gap-2">
          <Button
            busy={m.isPending && m.variables === 'send_followup'}
            onClick={() => m.mutate('send_followup')}
          >
            Send follow-up (missing lanes only)
          </Button>
          <Button
            busy={m.isPending && m.variables === 'manual_prices'}
            onClick={() => m.mutate('manual_prices')}
          >
            Enter prices myself
          </Button>
          <SimulatePricingReply rfpRef={d.rfp.rfp_ref} />
        </div>
      </div>
    </Card>
  );
}

/** Dev / demo only (DEV_EMAIL_INJECTION=true): play the pricing team and price every lane still open. */
function SimulatePricingReply({ rfpRef }: { rfpRef: string }) {
  const qc = useQueryClient();
  const config = useQuery({ queryKey: ['config'], queryFn: api.config });
  const m = useMutation({
    mutationFn: () => api.simulatePricingReply(rfpRef),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['rfp', rfpRef] }),
  });
  if (!config.data?.dev_email_injection) return null;
  return (
    <span className="inline-flex flex-wrap items-center gap-1.5">
      <Button busy={m.isPending} disabled={m.isSuccess} onClick={() => m.mutate()}>
        🧪 Simulate pricing reply
      </Button>
      <InfoTip label="About simulated pricing replies">
        Demo only. Plays the pricing team: replies with a made-up price per ton for every lane still missing
        or unclear, naming the special services each price includes. Sent from the pricing mailbox when its
        password is set (read on the next poll), otherwise injected straight into the app. Hidden when
        DEV_EMAIL_INJECTION=false.
      </InfoTip>
      {m.data && <span className="text-xs text-emerald-700">{m.data.message}</span>}
      {m.error && <ErrorBox error={m.error} />}
    </span>
  );
}

function LanesCard({ d, selected }: { d: RfpDetail; selected: string | null }) {
  const { setFocus } = usePanel();
  const pick = (l: LaneSummary) => setFocus(d.rfp.rfp_ref, selected === l.lane_ref ? null : l.lane_ref);
  return (
    <Card
      title={`Lanes (${d.lanes.length})`}
      actions={
        <span className="text-xs text-slate-400">
          click a lane for routes, prices and its own agent steps
        </span>
      }
    >
      {!d.lanes.length ? (
        <Empty>No lanes yet.</Empty>
      ) : (
        <div className="-m-4 overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead className="border-b border-slate-100 text-xs whitespace-nowrap text-slate-500">
              <tr>
                <th className="px-4 py-2">Lane</th>
                <th className="pr-3">Tons</th>
                <th className="pr-3">Services</th>
                <th className="pr-3">Route</th>
                <th className="pr-3">Days</th>
                <th className="min-w-[110px] pr-3 text-right">Price / ton</th>
                <th className="px-4">Status</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 align-top">
              {d.lanes.map((l) => (
                <tr
                  key={l.id}
                  onClick={() => pick(l)}
                  className={`cursor-pointer hover:bg-slate-50 ${selected === l.lane_ref ? 'bg-blue-50' : ''}`}
                >
                  <td className="px-4 py-2">
                    <div className="font-mono text-xs text-slate-500">{l.lane_ref}</div>
                    {l.origin} → {l.destination}
                  </td>
                  <td>{l.tons}</td>
                  <td className="max-w-[220px] text-xs">
                    {l.services.map(serviceLabel).join(', ') || '—'}
                    {l.requirements_notes && <div className="text-slate-500">{l.requirements_notes}</div>}
                  </td>
                  <td className="text-xs">
                    <span className="font-mono">{l.route ?? '—'}</span>
                    {l.services_unmet.map((s) => (
                      <div key={s} className="text-red-700">
                        ✗ {serviceLabel(s)}
                      </div>
                    ))}
                  </td>
                  <td className="text-xs">
                    {l.transit_days ?? '—'} / {l.max_transit_days}
                  </td>
                  <td className="pr-3 text-right whitespace-nowrap">
                    {l.price_state === 'unclear' ? (
                      <Badge tone="amber">unclear</Badge>
                    ) : (
                      money(l.price_per_ton)
                    )}
                  </td>
                  <td className="px-4">
                    <StatusBadge status={l.status} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {selected && <LaneDrawer rfpRef={d.rfp.rfp_ref} laneRef={selected} />}
    </Card>
  );
}

function LaneDrawer({ rfpRef, laneRef }: { rfpRef: string; laneRef: string }) {
  const q = useQuery({ queryKey: ['lane', rfpRef, laneRef], queryFn: () => api.lane(rfpRef, laneRef) });
  if (!q.data) return <div className="mt-6">{q.isLoading ? <Loading /> : <ErrorBox error={q.error} />}</div>;
  const l = q.data;
  return (
    <div className="mt-6 space-y-3 rounded-md border border-blue-200 bg-blue-50/40 p-3 text-sm">
      <div className="font-semibold">
        <span className="font-mono">{l.lane_ref}</span> {l.origin} → {l.destination} · {l.tons} t · max{' '}
        {l.max_transit_days} days
      </div>
      <div>
        <div className="text-xs font-medium text-slate-500">Requirements as written</div>
        <blockquote className="border-l-2 border-slate-300 pl-2 italic">
          {l.raw_requirements_text || '—'}
        </blockquote>
        <div className="mt-1 flex flex-wrap items-center gap-1.5">
          {l.parsed_requirements.map((s) => (
            <Badge key={s} tone="blue">
              {serviceLabel(s)}
            </Badge>
          ))}
          {l.requirements_method && <Badge>{l.requirements_method}</Badge>}
          <Confidence value={l.requirements_confidence} threshold={null} />
          {l.keyword_services && (
            <span className="text-xs text-slate-500">
              keyword check: {l.keyword_services.map(serviceLabel).join(', ') || 'none'}
            </span>
          )}
        </div>
        {l.requirements_notes && <p className="mt-1 text-xs text-slate-600">Notes: {l.requirements_notes}</p>}
      </div>
      <div>
        <div className="text-xs font-medium text-slate-500">
          Candidate routes ({l.candidate_routes.length})
        </div>
        <table className="mt-1 w-full text-left text-xs">
          <tbody className="divide-y divide-slate-100">
            {l.candidate_routes.slice(0, 10).map((r) => (
              <tr key={r.id} className={r.selected ? 'font-medium' : 'text-slate-600'}>
                <td className="py-1 font-mono">
                  {r.selected && '✓ '}
                  {r.path}
                </td>
                <td>{r.total_transit_days}d</td>
                <td>{r.within_max_transit ? '' : <Badge tone="red">over time</Badge>}</td>
                <td>
                  {r.services_unmet.map((s) => (
                    <Badge key={s} tone="amber">
                      no {serviceLabel(s)}
                    </Badge>
                  ))}
                </td>
                <td className="text-slate-400">
                  {r.selected && `chosen by ${r.chosen_by}; ${r.rule_applied}`}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {l.prices.length > 0 && (
        <div>
          <div className="text-xs font-medium text-slate-500">Prices received (latest wins)</div>
          <ul className="mt-1 space-y-0.5 text-xs">
            {l.prices.map((p, i) => (
              <li key={i} className={p.is_current ? '' : 'text-slate-400 line-through'}>
                {p.unclear ? (
                  <Badge tone="amber">unclear: {p.unclear_reason}</Badge>
                ) : (
                  money(p.price_per_ton, p.currency ?? 'USD')
                )}{' '}
                · {p.method}
                {p.confidence != null && ` · conf ${p.confidence.toFixed(2)}`} · {formatTime(p.created_at)}
              </li>
            ))}
          </ul>
        </div>
      )}
      <div className="grid gap-3 lg:grid-cols-2">
        <div>
          <div className="mb-1 text-xs font-medium text-slate-500">
            Agent steps for this lane (newest first)
          </div>
          <div className="max-h-96 overflow-y-auto">
            <Timeline filter={{ thread_ref: rfpRef, lane_ref: laneRef }} compact newestFirst />
          </div>
        </div>
        <div>
          <div className="mb-1 text-xs font-medium text-slate-500">Emails (this lane and the whole RFP)</div>
          <RfpEmails rfpRef={rfpRef} laneRef={laneRef} />
        </div>
      </div>
    </div>
  );
}

function ProposalCard({ rfpRef, p }: { rfpRef: string; p: Proposal }) {
  return (
    <Card
      title={
        <span className="flex items-center gap-2">
          Proposal <span className="font-mono">{p.proposal_ref}</span> <StatusBadge status={p.status} />
        </span>
      }
      actions={
        p.days_waiting != null ? (
          <Badge tone={p.days_waiting >= 3 ? 'amber' : 'violet'}>
            waiting {p.days_waiting} day(s) for the shipper
          </Badge>
        ) : null
      }
    >
      <div className="space-y-3 text-sm">
        <div className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-slate-500">
          <span>Sent {formatTime(p.sent_at)}</span>
          <span>Last message to shipper {formatTime(p.last_sent_at)}</span>
          <span>Last reply {formatTime(p.last_reply_at)}</span>
          {p.decided_at && <span>Decided {formatTime(p.decided_at)}</span>}
        </div>
        {p.decision && (
          <p>
            Shipper <b>{p.decision}</b>
            {p.status === 'rejected' && (p.reason ? <> because “{p.reason}”</> : <> (no reason given)</>)}
            {p.status === 'accepted' && p.reason && <> — “{p.reason}”</>}
          </p>
        )}
        {p.status === 'accepted_not_stored' && (
          <HumanActionBanner title="Accepted, but saving to the database failed">
            The acceptance is recorded on the proposal. Use Retry once the database is reachable.
          </HumanActionBanner>
        )}
        {p.lanes.length > 0 && (
          <table className="w-full text-left text-xs">
            <thead className="text-slate-500">
              <tr>
                <th className="py-1">Lane</th>
                <th>Route</th>
                <th>Met / not met</th>
                <th className="text-right">Price / t</th>
                <th className="text-right">Total</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {p.lanes.map((l) => (
                <tr key={l.lane_ref}>
                  <td className="py-1">
                    <span className="font-mono">{l.lane_ref}</span> {l.origin}→{l.destination}
                  </td>
                  <td className="font-mono">{l.route ?? '—'}</td>
                  <td>
                    {l.decline_reason && <span className="text-red-700">Declined: {l.decline_reason}</span>}
                    {l.services_fulfilled.map(serviceLabel).join(', ')}
                    {l.services_not_fulfilled.length > 0 && (
                      <span className="text-red-700">
                        {' '}
                        · not: {l.services_not_fulfilled.map(serviceLabel).join(', ')}
                      </span>
                    )}
                  </td>
                  <td className="text-right">{money(l.price_per_ton, l.currency ?? 'USD')}</td>
                  <td className="text-right">{money(l.total_price, l.currency ?? 'USD')}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        <details>
          <summary className="cursor-pointer text-xs font-medium text-slate-500">
            Email sent: {p.subject}
          </summary>
          <pre className="mt-1 max-h-64 overflow-auto whitespace-pre-wrap rounded bg-slate-50 p-2 font-sans">
            {p.body}
          </pre>
        </details>
        {p.kickoff && <Kickoff rfpRef={rfpRef} k={p.kickoff} />}
      </div>
    </Card>
  );
}

function Kickoff({ rfpRef, k }: { rfpRef: string; k: NonNullable<Proposal['kickoff']> }) {
  const { reviewer } = useReviewer();
  const qc = useQueryClient();
  const [when, setWhen] = useState(toLocalInput(k.scheduled_for));
  const m = useMutation({
    mutationFn: () => api.reschedule(rfpRef, new Date(when).toISOString(), reviewer),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['rfp', rfpRef] }),
  });
  return (
    <div className="rounded-md border border-emerald-200 bg-emerald-50 p-3">
      <div className="font-medium text-emerald-900">
        Kickoff meeting: {formatTime(k.scheduled_for)} · {k.attendees.join(', ')}
      </div>
      <div className="mt-2 flex flex-wrap items-end gap-2">
        <Field label="Reschedule (sends an updated invite)">
          <input
            type="datetime-local"
            className={`${inputCls} w-56`}
            value={when}
            onChange={(e) => setWhen(e.target.value)}
          />
        </Field>
        <Button
          busy={m.isPending}
          disabled={when === toLocalInput(k.scheduled_for)}
          onClick={() => m.mutate()}
        >
          Reschedule
        </Button>
        <a
          className="pb-1.5 text-xs text-blue-600 hover:underline"
          href={`${API}/rfps/${rfpRef}/kickoff.ics`}
        >
          Download .ics
        </a>
      </div>
      <ErrorBox error={m.error} />
    </div>
  );
}
