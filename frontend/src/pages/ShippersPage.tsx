import { useQuery } from '@tanstack/react-query';
import { useEffect } from 'react';
import { api } from '../api/client';
import { Badge, Card, Empty, Loading, StatusBadge } from '../components/ui';
import { formatTime, humanize } from '../lib/format';
import { usePanel } from '../lib/panel';

export function ShippersPage() {
  const { setFocus } = usePanel();
  useEffect(() => setFocus(null), [setFocus]);
  const q = useQuery({ queryKey: ['shippers'], queryFn: api.shippers });
  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-lg font-semibold">Shippers</h1>
        <p className="text-sm text-slate-500">
          Quotes go only to addresses approved here. New senders are approved, linked, or blocked from their
          RFP.
        </p>
      </div>
      <Card>
        {q.isLoading ? (
          <Loading />
        ) : !q.data?.items.length ? (
          <Empty>No shippers yet.</Empty>
        ) : (
          <table className="-m-4 w-[calc(100%+2rem)] text-left text-sm">
            <thead className="border-b border-slate-100 text-xs text-slate-500">
              <tr>
                <th className="px-4 py-2">Name</th>
                <th>Status</th>
                <th>Addresses</th>
                <th className="px-4">Approved</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {q.data.items.map((s) => (
                <tr key={s.id}>
                  <td className="px-4 py-2">
                    <div className="font-medium">{s.name}</div>
                    {s.company && <div className="text-xs text-slate-500">{s.company}</div>}
                  </td>
                  <td>
                    <StatusBadge
                      status={s.status === 'active' ? 'approved' : s.status}
                      label={humanize(s.status)}
                    />
                  </td>
                  <td className="space-x-1">
                    {s.addresses.map((a) => (
                      <Badge key={a.email} title={a.match_source}>
                        {a.email}
                      </Badge>
                    ))}
                  </td>
                  <td className="px-4 text-xs text-slate-500">
                    {s.approved_by ? `${s.approved_by} · ${formatTime(s.approved_at)}` : '—'}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>
    </div>
  );
}
