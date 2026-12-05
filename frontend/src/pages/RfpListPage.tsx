import { useQuery } from '@tanstack/react-query';
import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { api } from '../api/client';
import { WaitingOn } from '../components/WaitingOn';
import { Card, Empty, ErrorBox, Loading, StatusBadge } from '../components/ui';
import { humanize, relativeTime } from '../lib/format';
import { usePanel } from '../lib/panel';

export function RfpListPage() {
  const [status, setStatus] = useState('');
  const { setFocus } = usePanel();
  useEffect(() => setFocus(null), [setFocus]);
  const q = useQuery({ queryKey: ['rfps', status], queryFn: () => api.rfps(status || undefined) });
  const all = useQuery({ queryKey: ['rfps'], queryFn: () => api.rfps() });
  const counts = all.data?.counts ?? {};

  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-lg font-semibold">RFPs</h1>
        <p className="text-sm text-slate-500">
          One row per RFP thread. Amber means the run is paused until you act.
        </p>
      </div>
      <div className="flex flex-wrap gap-1.5">
        <Chip active={!status} onClick={() => setStatus('')} label={`All ${all.data?.items.length ?? ''}`} />
        {Object.entries(counts).map(([k, n]) => (
          <Chip key={k} active={status === k} onClick={() => setStatus(k)} label={`${humanize(k)} ${n}`} />
        ))}
      </div>
      <Card>
        {q.isLoading ? (
          <Loading />
        ) : q.error ? (
          <ErrorBox error={q.error} />
        ) : !q.data?.items.length ? (
          <Empty>No RFPs yet. They start from an RFP email or an uploaded lane file.</Empty>
        ) : (
          <table className="-m-4 w-[calc(100%+2rem)] text-left text-sm">
            <thead className="border-b border-slate-100 text-xs text-slate-500">
              <tr>
                <th className="px-4 py-2">RFP</th>
                <th>Shipper</th>
                <th>Status</th>
                <th>Waiting on</th>
                <th className="text-right">Lanes</th>
                <th className="px-4">Proposal</th>
                <th className="px-4">Received</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {q.data.items.map((r) => (
                <tr
                  key={r.id}
                  className={
                    r.waiting_on === 'human'
                      ? 'bg-amber-50/60'
                      : r.waiting_on === 'error'
                        ? 'bg-red-50/60'
                        : ''
                  }
                >
                  <td className="px-4 py-2">
                    <Link
                      to={`/rfps/${r.rfp_ref}`}
                      className="font-mono font-medium text-blue-700 hover:underline"
                    >
                      {r.rfp_ref}
                    </Link>
                    <div className="max-w-xs truncate text-xs text-slate-500">{r.subject}</div>
                  </td>
                  <td>
                    <div>{r.shipper_name ?? r.sender_name ?? '—'}</div>
                    <div className="text-xs text-slate-500">{r.sender_address}</div>
                  </td>
                  <td>
                    <StatusBadge status={r.status} />
                  </td>
                  <td>
                    <WaitingOn rfp={r} />
                  </td>
                  <td className="text-right">{r.lane_count}</td>
                  <td className="px-4 font-mono text-xs">{r.proposal_ref ?? '—'}</td>
                  <td className="px-4 text-xs text-slate-500">{relativeTime(r.received_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>
    </div>
  );
}

function Chip({ active, label, onClick }: { active: boolean; label: string; onClick: () => void }) {
  return (
    <button
      onClick={onClick}
      className={`rounded-full px-3 py-1 text-xs ring-1 ring-inset ${active ? 'bg-slate-800 text-white ring-slate-800' : 'bg-white text-slate-600 ring-slate-300 hover:bg-slate-50'}`}
    >
      {label}
    </button>
  );
}
