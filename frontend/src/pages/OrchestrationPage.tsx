import { useQuery } from '@tanstack/react-query';
import { useEffect, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { api } from '../api/client';
import { Timeline } from '../components/Timeline';
import { Card, Field, inputCls } from '../components/ui';
import { usePanel } from '../lib/panel';

const NODES = [
  'triage_email',
  'ingest',
  'discover_shipper',
  'parse_requirements',
  'plan_routes',
  'route_plan_approval',
  'create_lane_references',
  'send_pricing_requests',
  'await_pricing_replies',
  'parse_pricing_replies',
  'send_pricing_followup',
  'pricing_review',
  'create_proposal_reference',
  'draft_quote',
  'quote_approval',
  'send_quote',
  'await_shipper_reply',
  'classify_shipper_reply',
  'request_clarification',
  'answer_shipper',
  'record_rejection',
  'kickoff_and_persist',
  'kickoff_approval',
  'runner',
  'poller',
  'api',
  'settings',
];

/** Full-page Agent Orchestration view with RFP, lane, node and status filters (design §13). */
export function OrchestrationPage() {
  const { setFocus, setOpen } = usePanel();
  const [params, setParams] = useSearchParams();
  const config = useQuery({ queryKey: ['config'], queryFn: api.config });
  const rfps = useQuery({ queryKey: ['rfps'], queryFn: () => api.rfps() });
  const thread = params.get('rfp') ?? '';
  const lane = params.get('lane') ?? '';
  const node = params.get('node') ?? '';
  const status = params.get('status') ?? '';
  const [laneInput, setLaneInput] = useState(lane);

  useEffect(() => {
    setFocus(null);
    setOpen(false); // this page is the panel, full size
    return () => setOpen(true);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const set = (k: string, v: string) => {
    const next = new URLSearchParams(params);
    if (v) next.set(k, v);
    else next.delete(k);
    if (k === 'rfp') next.delete('lane');
    setParams(next);
  };

  const filter = {
    thread_ref: thread || undefined,
    lane_ref: lane || undefined,
    node: node || undefined,
    status: status || undefined,
  };
  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-lg font-semibold">Agent orchestration</h1>
        <p className="text-sm text-slate-500">
          Every step any agent, person, or the system took: the source it used, its reasoning and evidence,
          and its confidence against the threshold. Newest first; updates live.
        </p>
      </div>
      <Card>
        <div className="grid gap-3 sm:grid-cols-4">
          <Field label="RFP">
            <select className={inputCls} value={thread} onChange={(e) => set('rfp', e.target.value)}>
              <option value="">All</option>
              <option value="inbox">Inbox (triage)</option>
              {rfps.data?.items.map((r) => (
                <option key={r.rfp_ref} value={r.rfp_ref}>
                  {r.rfp_ref} — {r.sender_address}
                </option>
              ))}
            </select>
          </Field>
          <Field label="Lane reference">
            <input
              className={inputCls}
              placeholder={thread ? `${thread}-L01` : 'RFP-XXXX-L01'}
              value={laneInput}
              onChange={(e) => setLaneInput(e.target.value.toUpperCase())}
              onBlur={() => set('lane', laneInput)}
              onKeyDown={(e) => e.key === 'Enter' && set('lane', laneInput)}
            />
          </Field>
          <Field label="Node">
            <select className={inputCls} value={node} onChange={(e) => set('node', e.target.value)}>
              <option value="">All</option>
              {NODES.map((n) => (
                <option key={n}>{n}</option>
              ))}
            </select>
          </Field>
          <Field label="Status">
            <select className={inputCls} value={status} onChange={(e) => set('status', e.target.value)}>
              <option value="">All</option>
              <option value="waiting_for_human">Waiting for a person</option>
              <option value="waiting_for_reply">Waiting for a reply</option>
              <option value="running">Running</option>
              <option value="done">Done</option>
              <option value="error">Error</option>
            </select>
          </Field>
        </div>
      </Card>
      <Timeline
        key={JSON.stringify(filter)}
        filter={filter}
        traceUrl={config.data?.langfuse_trace_url}
        traceLog={config.data?.trace_log}
        newestFirst
      />
    </div>
  );
}
