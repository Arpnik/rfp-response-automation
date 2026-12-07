import { useState } from 'react';
import { money, priceError, serviceLabel } from '../../lib/format';
import { Badge, Button, inputCls } from '../ui';
import { Actions, ConfirmButton, EmailEditor, Notes, type CheckpointProps } from './common';
import { textToHtml } from '../../lib/emailHtml';
import { useDecide } from './useDecide';

interface Fact {
  lane_id: number;
  lane_reference: string;
  origin: string;
  destination: string;
  tons: number;
  quoted: boolean;
  reason_not_served?: string;
  route?: string | null;
  transit_days?: number | null;
  max_transit_days?: number;
  services_fulfilled?: string[];
  services_not_fulfilled?: string[];
  price_per_ton?: number | null;
  currency?: string | null;
}

/** CHECKPOINT 2: the quote email goes to the shipper only after this approval (D7). */
export function QuoteApproval({ cp }: CheckpointProps) {
  const p = cp.payload as {
    proposal_ref: string;
    subject: string;
    body: string;
    /** The email as HTML, lane table included: what the reviewer edits (older checkpoints: none). */
    body_html?: string;
    lanes: Fact[];
    /** Code check of the draft against the stored facts (older checkpoints have none). */
    fact_problems?: string[];
  };
  const [subject, setSubject] = useState(p.subject);
  const [initialHtml] = useState(() => p.body_html || textToHtml(p.body));
  const [html, setHtml] = useState<string | null>(null); // null until the body is edited
  const [prices, setPrices] = useState<Record<string, string>>({});
  const [notes, setNotes] = useState('');
  const decide = useDecide(cp);
  const changedPrices = Object.fromEntries(
    Object.entries(prices).filter(([id, v]) => {
      const f = p.lanes.find((l) => String(l.lane_id) === id);
      return Number(v) > 0 && Number(v) !== f?.price_per_ton;
    }),
  );
  const priceEdits = Object.keys(changedPrices).length > 0;
  const errors = Object.fromEntries(Object.entries(prices).map(([id, v]) => [id, priceError(v)]));
  const invalid = p.lanes.filter((l) => errors[l.lane_id]);
  const textEdited = subject !== p.subject || html !== null;
  const editProblems = html === null ? [] : laneProblems(html, p.lanes);

  return (
    <div className="space-y-3 text-sm">
      <p>
        Proposal <b className="font-mono">{p.proposal_ref}</b>. Check each lane's route, services, and price,
        then the email text. Changing a price redrafts the email so the text matches.
      </p>
      {p.fact_problems && p.fact_problems.length > 0 && (
        <div
          role="alert"
          className="rounded-md border border-red-300 bg-red-50 px-3 py-2 text-xs text-red-800"
        >
          <b>The draft doesn't match the lane facts below.</b> Fix the text or click Redraft. You can still
          approve if the wording is intentional.
          <ul className="mt-1 list-disc pl-5">
            {p.fact_problems.map((x) => (
              <li key={x}>{x}</li>
            ))}
          </ul>
        </div>
      )}
      <div className="overflow-x-auto">
        <table className="w-full text-left text-xs">
          <thead className="text-slate-500">
            <tr>
              <th className="py-1">Lane</th>
              <th>Route</th>
              <th>Services met / not met</th>
              <th>Price / ton</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100 align-top">
            {p.lanes.map((l) => (
              <tr key={l.lane_id} className={l.quoted ? '' : 'text-slate-400'}>
                <td className="py-1.5 pr-2">
                  <div className="font-mono">{l.lane_reference}</div>
                  {l.origin} → {l.destination} · {l.tons} t
                </td>
                <td className="pr-2">
                  {l.quoted ? (
                    <>
                      <span className="font-mono">{l.route}</span>
                      <div>
                        {l.transit_days} / {l.max_transit_days} days
                      </div>
                    </>
                  ) : (
                    <Badge>Not served: {l.reason_not_served}</Badge>
                  )}
                </td>
                <td className="space-y-0.5 pr-2">
                  {l.services_fulfilled?.map((s) => (
                    <div key={s} className="text-emerald-700">
                      ✓ {serviceLabel(s)}
                    </div>
                  ))}
                  {l.services_not_fulfilled?.map((s) => (
                    <div key={s} className="text-red-700">
                      ✗ {serviceLabel(s)}
                    </div>
                  ))}
                </td>
                <td>
                  {l.quoted && (
                    <input
                      className={`${inputCls} w-28 py-0.5 ${errors[l.lane_id] ? 'border-red-500 ring-1 ring-red-500' : ''}`}
                      type="number"
                      min="0.01"
                      step="any"
                      aria-invalid={!!errors[l.lane_id]}
                      placeholder={money(l.price_per_ton, l.currency ?? 'USD')}
                      value={prices[l.lane_id] ?? l.price_per_ton ?? ''}
                      onChange={(e) => setPrices((x) => ({ ...x, [l.lane_id]: e.target.value }))}
                    />
                  )}
                  {errors[l.lane_id] && (
                    <div className="mt-0.5 font-medium text-red-600">⚠ {errors[l.lane_id]}</div>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <EmailEditor subject={subject} initialHtml={initialHtml} onSubject={setSubject} onHtml={setHtml} />
      {editProblems.length > 0 && (
        <div
          role="alert"
          className="rounded-md border border-amber-300 bg-amber-50 px-3 py-2 text-xs text-amber-900"
        >
          <b>Your edits no longer match the stored lanes.</b> To change a price, use the price fields above
          (the email is then redrafted to match). You can still approve if the wording is intentional.
          <ul className="mt-1 list-disc pl-5">
            {editProblems.map((x) => (
              <li key={x}>{x}</li>
            ))}
          </ul>
        </div>
      )}
      <Notes value={notes} onChange={setNotes} />
      {invalid.length > 0 && (
        <p className="text-xs font-medium text-red-600">
          Fix the invalid price on {invalid.map((l) => l.lane_reference).join(', ')}: it must be greater than
          0. Nothing can be approved or sent until then.
        </p>
      )}
      <Actions error={decide.error}>
        {priceEdits ? (
          <Button
            variant="primary"
            busy={decide.isPending}
            disabled={invalid.length > 0}
            onClick={() =>
              decide.mutate({
                status: 'edited',
                decision: { action: 'redraft', prices: changedPrices },
                notes,
              })
            }
          >
            Save prices and redraft
          </Button>
        ) : (
          <Button
            variant="primary"
            busy={decide.isPending}
            disabled={invalid.length > 0}
            onClick={() =>
              decide.mutate({
                status: textEdited ? 'edited' : 'approved',
                decision: {
                  action: 'approve',
                  ...(textEdited ? { subject, body_html: html ?? initialHtml } : {}),
                },
                notes,
              })
            }
          >
            Approve and send to shipper
          </Button>
        )}
        <Button
          disabled={priceEdits || invalid.length > 0}
          onClick={() => decide.mutate({ status: 'edited', decision: { action: 'redraft' }, notes })}
        >
          Redraft
        </Button>
        <ConfirmButton
          onConfirm={() => decide.mutate({ status: 'rejected', decision: { action: 'reject' }, notes })}
        >
          Reject quote (close RFP)
        </ConfirmButton>
      </Actions>
    </div>
  );
}

/** Price forms that count as stating the stored price (1240 → "1,240.00", "1240", "1,240"). */
function priceForms(price: number): string[] {
  const forms = [
    price.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 }),
    price.toFixed(2),
    String(price),
  ];
  if (Number.isInteger(price)) forms.push(price.toLocaleString('en-US'));
  return forms;
}

/**
 * A quick check of the edited email against the stored facts, live while typing: each lane's reference
 * is still there and each quoted lane's row still states its price. The backend's full check runs again
 * on approval and is kept in the audit trail.
 */
function laneProblems(html: string, lanes: Fact[]): string[] {
  const doc = new DOMParser().parseFromString(html, 'text/html');
  const text = doc.body.textContent ?? '';
  const rows = [...doc.querySelectorAll('tr')].map((r) => r.textContent ?? '');
  const problems: string[] = [];
  for (const l of lanes) {
    if (!text.includes(l.lane_reference)) {
      problems.push(`${l.lane_reference}: lane reference is no longer in the email.`);
      continue;
    }
    if (!l.quoted || l.price_per_ton == null) continue;
    const where = rows.find((r) => r.includes(l.lane_reference)) ?? text;
    if (!priceForms(l.price_per_ton).some((f) => where.includes(f)))
      problems.push(
        `${l.lane_reference}: price ${money(l.price_per_ton, l.currency ?? 'USD')}/ton is not stated.`,
      );
  }
  return problems;
}
