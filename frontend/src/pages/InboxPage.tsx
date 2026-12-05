import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useEffect, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { API, api } from '../api/client';
import type { InboxItem } from '../api/types';
import {
  Badge,
  Button,
  Card,
  Confidence,
  Empty,
  ErrorBox,
  Field,
  HumanActionBanner,
  inputCls,
  Loading,
  StatusBadge,
} from '../components/ui';
import { formatTime, humanize, relativeTime } from '../lib/format';
import { usePanel } from '../lib/panel';
import { useReviewer } from '../lib/reviewer';

const TABS = [
  { key: '', label: 'All' },
  { key: 'needs_review', label: 'Needs review' },
  { key: 'rfp', label: 'RFPs' },
  { key: 'pricing_reply', label: 'Pricing replies' },
  { key: 'shipper_reply', label: 'Shipper replies' },
  { key: 'other', label: 'Other' },
];

export function InboxPage() {
  const { emailId } = useParams();
  const [tab, setTab] = useState('');
  const { setFocus } = usePanel();
  useEffect(() => setFocus(null), [setFocus]);

  const list = useQuery({ queryKey: ['inbox', tab], queryFn: () => api.inbox(tab || undefined) });
  const counts = list.data?.counts ?? {};
  const total = Object.values(counts).reduce((a, b) => a + b, 0);

  return (
    <div className="space-y-4">
      <div className="flex items-end justify-between">
        <div>
          <h1 className="text-lg font-semibold">Inbox</h1>
          <p className="text-sm text-slate-500">
            Every email the app received, how it was labeled, and why. Emails labeled <b>needs review</b> wait
            for you.
          </p>
        </div>
      </div>
      <div className="flex flex-wrap gap-1 border-b border-slate-200">
        {TABS.map((t) => {
          const n = t.key ? (counts[t.key] ?? 0) : total;
          return (
            <button
              key={t.key}
              onClick={() => setTab(t.key)}
              className={`-mb-px border-b-2 px-3 py-1.5 text-sm ${
                tab === t.key
                  ? 'border-blue-600 font-medium text-blue-700'
                  : 'border-transparent text-slate-600 hover:text-slate-900'
              }`}
            >
              {t.label}{' '}
              <span
                className={
                  t.key === 'needs_review' && n > 0
                    ? 'rounded-full bg-amber-400 px-1.5 text-xs text-amber-950'
                    : 'text-xs text-slate-400'
                }
              >
                {n}
              </span>
            </button>
          );
        })}
      </div>
      <div className="grid gap-4 xl:grid-cols-[minmax(0,2fr)_minmax(0,3fr)]">
        <Card className="overflow-hidden">
          {list.isLoading ? (
            <Loading />
          ) : list.error ? (
            <ErrorBox error={list.error} />
          ) : !list.data?.items.length ? (
            <Empty>No emails here yet. Run the simulator or wait for the email poller.</Empty>
          ) : (
            <ul className="-m-4 divide-y divide-slate-100">
              {list.data.items.map((m) => (
                <li key={m.id}>
                  <Link
                    to={`/inbox/${m.id}`}
                    className={`block px-4 py-2.5 hover:bg-slate-50 ${String(m.id) === emailId ? 'bg-blue-50' : ''}`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="truncate text-sm font-medium">{m.from_name || m.from_address}</span>
                      <span className="shrink-0 text-xs text-slate-400">{relativeTime(m.received_at)}</span>
                    </div>
                    <div className="truncate text-sm text-slate-600">{m.subject || '(no subject)'}</div>
                    <div className="mt-1 flex flex-wrap items-center gap-1.5">
                      <StatusBadge status={m.label ?? 'received'} />
                      {m.method && <Badge>{m.method}</Badge>}
                      <Confidence value={m.confidence} threshold={list.data.threshold} />
                      {m.review_reason && <Badge tone="amber">{humanize(m.review_reason)}</Badge>}
                      {m.thread_ref && <Badge tone="violet">{m.thread_ref}</Badge>}
                      {m.has_attachments && <Badge>📎</Badge>}
                    </div>
                  </Link>
                </li>
              ))}
            </ul>
          )}
        </Card>
        {emailId ? (
          <EmailDetail id={Number(emailId)} />
        ) : (
          <Card>
            <Empty>Select an email to see its triage.</Empty>
          </Card>
        )}
      </div>
    </div>
  );
}

function EmailDetail({ id }: { id: number }) {
  const q = useQuery({ queryKey: ['email', id], queryFn: () => api.email(id) });
  if (q.isLoading)
    return (
      <Card>
        <Loading />
      </Card>
    );
  if (q.error || !q.data) return <ErrorBox error={q.error} />;
  const m = q.data;
  const current = m.triage.find((t) => t.is_current);
  const needsReview = current?.label === 'needs_review';
  return (
    <div className="space-y-4">
      {needsReview && (
        <HumanActionBanner title="Label this email and link it">
          {m.open_review_reasons.map(humanize).join(', ') || 'The agent was not sure.'} Choose what it is
          below. Replies must be linked to a lane, RFP, or proposal before the workflow uses them.
        </HumanActionBanner>
      )}
      <Card
        title={m.subject || '(no subject)'}
        actions={
          m.thread_ref && m.thread_ref !== 'inbox' ? (
            <Link className="text-xs text-blue-600 hover:underline" to={`/rfps/${m.thread_ref}`}>
              Open {m.thread_ref} →
            </Link>
          ) : null
        }
      >
        <dl className="mb-3 grid grid-cols-[90px_1fr] gap-x-3 gap-y-1 text-sm">
          <dt className="text-slate-500">From</dt>
          <dd>
            {m.from_name} &lt;{m.from_address}&gt;
          </dd>
          <dt className="text-slate-500">Received</dt>
          <dd>{formatTime(m.received_at)}</dd>
          <dt className="text-slate-500">Sender checks</dt>
          <dd className="flex flex-wrap gap-1.5">
            <AuthBadge name="SPF" v={m.spf} />
            <AuthBadge name="DKIM" v={m.dkim} />
            <AuthBadge name="DMARC" v={m.dmarc} />
            {m.spam_verdict && <Badge tone="red">Spam: {m.spam_verdict}</Badge>}
          </dd>
          <dt className="text-slate-500">Message-ID</dt>
          <dd className="truncate font-mono text-xs text-slate-500">{m.message_id}</dd>
        </dl>
        {m.attachments.length > 0 && (
          <div className="mb-3 flex flex-wrap gap-2">
            {m.attachments.map((a) => (
              <span key={a.id} className="flex items-center gap-1 text-sm">
                <a className="text-blue-600 hover:underline" href={`${API}/attachments/${a.id}`}>
                  📎 {a.file_name}
                </a>
                {a.import_job_id && (
                  <Link className="text-xs text-slate-500 hover:underline" to={`/imports/${a.import_job_id}`}>
                    (import #{a.import_job_id})
                  </Link>
                )}
              </span>
            ))}
          </div>
        )}
        <pre className="max-h-80 overflow-auto whitespace-pre-wrap rounded-md bg-slate-50 p-3 font-sans text-sm text-slate-700">
          {m.body_text}
        </pre>
      </Card>
      <Card title="Triage">
        <ol className="space-y-2">
          {m.triage.map((t, i) => (
            <li
              key={i}
              className={`rounded-md border p-2.5 text-sm ${t.is_current ? 'border-slate-300' : 'border-slate-100 opacity-60'}`}
            >
              <div className="flex flex-wrap items-center gap-1.5">
                <StatusBadge status={t.label} />
                <Badge>{t.method}</Badge>
                {t.rule && <Badge>rule: {t.rule}</Badge>}
                <Confidence value={t.confidence} threshold={t.threshold_used} />
                {t.linked_reference && <Badge tone="violet">{t.linked_reference}</Badge>}
                <span className="text-xs text-slate-400">
                  by {t.decided_by} · {formatTime(t.created_at)} {t.is_current ? '' : '(superseded)'}
                </span>
              </div>
              <p className="mt-1 text-slate-700">{t.reasoning}</p>
              {t.evidence.length > 0 && (
                <ul className="mt-1 space-y-0.5 text-xs text-slate-500">
                  {t.evidence.map((e, j) => (
                    <li key={j}>
                      <q className="italic">{e.quote}</q> {e.cell && `· ${e.cell}`}
                    </li>
                  ))}
                </ul>
              )}
            </li>
          ))}
        </ol>
      </Card>
      <ManualTriage email={m} highlight={needsReview} />
    </div>
  );
}

function AuthBadge({ name, v }: { name: string; v: string | null }) {
  if (!v) return <Badge>{name}: n/a</Badge>;
  return (
    <Badge tone={v === 'pass' ? 'green' : 'red'}>
      {name}: {v}
    </Badge>
  );
}

function ManualTriage({ email, highlight }: { email: InboxItem; highlight: boolean }) {
  const { reviewer } = useReviewer();
  const qc = useQueryClient();
  const nav = useNavigate();
  const [label, setLabel] = useState('');
  const [reference, setReference] = useState('');
  const [notes, setNotes] = useState('');
  const needsRef = label === 'pricing_reply' || label === 'shipper_reply';
  const options = email.reference_options.filter((o) =>
    label === 'pricing_reply'
      ? o.kind !== 'proposal'
      : label === 'shipper_reply'
        ? o.kind === 'proposal'
        : true,
  );
  const m = useMutation({
    mutationFn: () =>
      api.triage(email.id, { label, reviewer, reference: needsRef ? reference : null, notes: notes || null }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['inbox'] });
      qc.invalidateQueries({ queryKey: ['email', email.id] });
      qc.invalidateQueries({ queryKey: ['rfps'] });
      setLabel('');
      nav(`/inbox/${email.id}`);
    },
  });
  return (
    <Card title={highlight ? 'Your decision' : 'Relabel (optional)'}>
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="What is this email?">
          <select className={inputCls} value={label} onChange={(e) => setLabel(e.target.value)}>
            <option value="">Choose…</option>
            <option value="rfp">New RFP (start a quote)</option>
            <option value="pricing_reply">Pricing team reply</option>
            <option value="shipper_reply">Shipper reply to a proposal</option>
            <option value="other">Other (no action)</option>
          </select>
        </Field>
        {needsRef && (
          <Field label="Link to" hint="Only references the app created are listed.">
            <select className={inputCls} value={reference} onChange={(e) => setReference(e.target.value)}>
              <option value="">Choose a reference…</option>
              {options.map((o) => (
                <option key={o.ref} value={o.ref}>
                  {o.ref} — {o.description}
                </option>
              ))}
            </select>
          </Field>
        )}
        <div className="sm:col-span-2">
          <Field label="Note (kept in the audit trail)">
            <input className={inputCls} value={notes} onChange={(e) => setNotes(e.target.value)} />
          </Field>
        </div>
      </div>
      <ErrorBox error={m.error} />
      <div className="mt-3 flex justify-end">
        <Button
          variant="primary"
          busy={m.isPending}
          disabled={!label || (needsRef && !reference)}
          onClick={() => m.mutate()}
        >
          Save label{label === 'rfp' ? ' and start RFP' : needsRef ? ' and continue the workflow' : ''}
        </Button>
      </div>
    </Card>
  );
}
