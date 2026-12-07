import { useQuery } from '@tanstack/react-query';
import { useState } from 'react';
import { api } from '../api/client';
import type { RfpEmail } from '../api/types';
import { formatTime } from '../lib/format';
import { Attachments } from './Attachments';
import { ReprocessButton } from './ReprocessButton';
import { Badge, Empty, ErrorBox, Loading } from './ui';

const KIND: Record<
  RfpEmail['kind'],
  { label: string; tone: 'slate' | 'blue' | 'violet' | 'green' | 'amber' }
> = {
  rfp: { label: 'RFP from shipper', tone: 'slate' },
  pricing_request: { label: 'To pricing team', tone: 'blue' },
  pricing_reply: { label: 'Pricing reply', tone: 'green' },
  to_shipper: { label: 'To shipper', tone: 'violet' },
  shipper_reply: { label: 'Shipper reply', tone: 'amber' },
  other: { label: 'Other', tone: 'slate' },
};

/**
 * The emails of one RFP, oldest first, each expandable to its full text. With `laneRef`, only that
 * lane's emails plus the ones about the whole RFP, tagged so it's clear which is which.
 */
export function RfpEmails({
  rfpRef,
  laneRef,
  kinds,
  emptyText = 'No emails yet.',
}: {
  rfpRef: string;
  laneRef?: string | null;
  kinds?: RfpEmail['kind'][];
  emptyText?: string;
}) {
  const q = useQuery({
    queryKey: ['rfp-emails', rfpRef, laneRef ?? null],
    queryFn: () => api.rfpEmails(rfpRef, laneRef),
    refetchInterval: 15_000, // replies arrive by email poll; keep the list current while it's open
  });
  if (q.isLoading) return <Loading />;
  if (q.error) return <ErrorBox error={q.error} />;
  const emails = (q.data?.emails ?? []).filter((e) => !kinds || kinds.includes(e.kind));
  if (!emails.length) return <Empty>{emptyText}</Empty>;
  return (
    <ul className="space-y-1.5">
      {emails.map((e) => (
        <EmailRow key={e.id} email={e} laneRef={laneRef} />
      ))}
    </ul>
  );
}

function EmailRow({ email: e, laneRef }: { email: RfpEmail; laneRef?: string | null }) {
  const [open, setOpen] = useState(false);
  const k = KIND[e.kind];
  const party = e.direction === 'inbound' ? `From ${e.from_name || e.from_address}` : `To ${e.to_address}`;
  return (
    <li className="overflow-hidden rounded-md border border-slate-200 bg-white text-xs">
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        aria-expanded={open}
        className="flex w-full items-start gap-2 px-2.5 py-1.5 text-left hover:bg-slate-50"
      >
        <span className="mt-0.5 text-slate-400" aria-hidden>
          {e.direction === 'inbound' ? '↘' : '↗'}
        </span>
        <span className="min-w-0 flex-1">
          <span className="flex flex-wrap items-center gap-1.5">
            <Badge tone={k.tone}>{k.label}</Badge>
            {laneRef &&
              (e.lane_refs.length ? <Badge tone="blue">This lane</Badge> : <Badge>Whole RFP</Badge>)}
            {e.attachments.length > 0 && <Badge>📎 {e.attachments.length}</Badge>}
            <span className="text-slate-400">{formatTime(e.at)}</span>
          </span>
          <span className="mt-0.5 block truncate font-medium text-slate-800">
            {e.subject || '(no subject)'}
          </span>
          <span className="block truncate text-slate-500">{party}</span>
        </span>
        <span className="text-slate-400" aria-hidden>
          {open ? '▾' : '▸'}
        </span>
      </button>
      {open && (
        <div className="border-t border-slate-100 px-2.5 py-2">
          {!laneRef && e.lane_refs.length > 0 && (
            <div className="mb-1 text-slate-500">Lanes: {e.lane_refs.join(', ')}</div>
          )}
          {e.body_html ? (
            <HtmlEmail html={e.body_html} title={e.subject} />
          ) : (
            <pre className="max-h-72 overflow-auto rounded bg-slate-50 p-2 font-sans text-xs whitespace-pre-wrap text-slate-700">
              {e.body_text || '—'}
            </pre>
          )}
          {e.attachments.length > 0 && (
            <div className="mt-2">
              <Attachments items={e.attachments} compact />
            </div>
          )}
          {e.reprocess && (
            <div className="mt-2 flex justify-end">
              <ReprocessButton emailId={e.id} reprocess={e.reprocess} compact />
            </div>
          )}
        </div>
      )}
    </li>
  );
}

/**
 * An HTML email as it was sent, tables included. Rendered in a sandboxed frame (no scripts, no access to
 * the app), so the email's markup and styles can't affect the page; the frame grows to fit its content.
 */
function HtmlEmail({ html, title }: { html: string; title: string }) {
  const [height, setHeight] = useState(240);
  return (
    <iframe
      title={`Email: ${title}`}
      sandbox="allow-same-origin"
      srcDoc={html}
      className="w-full rounded border border-slate-200 bg-white"
      style={{ height }}
      onLoad={(ev) => {
        const doc = ev.currentTarget.contentDocument;
        if (doc) setHeight(Math.min(doc.documentElement.scrollHeight + 4, 640));
      }}
    />
  );
}
