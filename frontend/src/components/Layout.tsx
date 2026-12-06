import { useQuery } from '@tanstack/react-query';
import { NavLink, Outlet } from 'react-router-dom';
import { api } from '../api/client';
import { useReviewer } from '../lib/reviewer';
import { usePanel } from '../lib/panel';
import { OrchestrationPanel } from './OrchestrationPanel';
import { Badge } from './ui';

const NAV = [
  { to: '/inbox', label: 'Inbox' },
  { to: '/rfps', label: 'RFPs' },
  { to: '/imports', label: 'Imports' },
  { to: '/shippers', label: 'Shippers' },
  { to: '/orchestration', label: 'Orchestration' },
  { to: '/settings', label: 'Settings' },
];

export function Layout() {
  const rfps = useQuery({ queryKey: ['rfps'], queryFn: () => api.rfps() });
  const inbox = useQuery({ queryKey: ['inbox'], queryFn: () => api.inbox() });
  const needsReview = inbox.data?.counts.needs_review ?? 0;
  const waiting = rfps.data?.items.reduce((n, r) => n + r.pending_checkpoints, 0) ?? 0;
  const errored = rfps.data?.items.filter((r) => r.waiting_on === 'error').length ?? 0;
  const { expanded } = usePanel();

  return (
    <div className="flex min-h-screen">
      <nav className="sticky top-0 flex h-screen w-48 shrink-0 flex-col border-r border-slate-200 bg-slate-900 text-slate-300">
        <div className="flex items-center gap-2.5 px-4 py-4">
          <img
            src="/logo.webp"
            alt=""
            className="h-9 w-9 shrink-0 rounded-md bg-white object-contain p-0.5"
          />
          <div>
            <div className="text-base leading-tight font-bold text-white">AirQuote</div>
            <div className="text-[11px] text-slate-400">Air-freight RFP responses</div>
          </div>
        </div>
        <div className="flex-1 space-y-0.5 px-2">
          {NAV.map((n) => (
            <NavLink
              key={n.to}
              to={n.to}
              className={({ isActive }) =>
                `flex items-center justify-between rounded-md px-3 py-1.5 text-sm ${
                  isActive ? 'bg-slate-700 text-white' : 'hover:bg-slate-800 hover:text-white'
                }`
              }
            >
              {n.label}
              {n.to === '/inbox' && needsReview > 0 && <Count n={needsReview} />}
              {n.to === '/rfps' && waiting + errored > 0 && <Count n={waiting + errored} />}
            </NavLink>
          ))}
        </div>
        <ReviewerBox />
      </nav>
      <div className="flex min-w-0 flex-1 flex-col">
        <StatusBar needsReview={needsReview} waiting={waiting} errored={errored} />
        <main className={`min-w-0 flex-1 p-5 ${expanded ? '' : 'pb-14'}`}>
          <Outlet />
        </main>
      </div>
      <OrchestrationPanel />
    </div>
  );
}

function Count({ n }: { n: number }) {
  return (
    <span
      className="rounded-full bg-amber-400 px-1.5 text-[11px] font-bold text-amber-950"
      title="Needs a person"
    >
      {n}
    </span>
  );
}

function ReviewerBox() {
  const { reviewer, setReviewer } = useReviewer();
  return (
    <div className="border-t border-slate-800 p-3 text-xs">
      <div className="mb-1 text-slate-400">Deciding as</div>
      <input
        value={reviewer}
        onChange={(e) => setReviewer(e.target.value)}
        className="w-full rounded bg-slate-800 px-2 py-1 text-slate-100 focus:outline-none focus:ring-1 focus:ring-blue-500"
      />
    </div>
  );
}

function StatusBar({
  needsReview,
  waiting,
  errored,
}: {
  needsReview: number;
  waiting: number;
  errored: number;
}) {
  const config = useQuery({ queryKey: ['config'], queryFn: api.config });
  const health = useQuery({ queryKey: ['health'], queryFn: api.health, refetchInterval: 30000 });
  const c = config.data;
  const total = needsReview + waiting + errored;
  return (
    <div className="flex flex-wrap items-center gap-2 border-b border-slate-200 bg-white px-5 py-2 text-xs">
      {total > 0 ? (
        <Badge tone="amber">
          ⚑ {total} item{total > 1 ? 's' : ''} need a person
          {waiting > 0 && ` · ${waiting} checkpoint${waiting > 1 ? 's' : ''}`}
          {needsReview > 0 && ` · ${needsReview} email${needsReview > 1 ? 's' : ''} to review`}
          {errored > 0 && ` · ${errored} run error${errored > 1 ? 's' : ''}`}
        </Badge>
      ) : (
        <Badge tone="green">Nothing waiting on you</Badge>
      )}
      <span className="flex-1" />
      {c && (
        <>
          {!c.llm_configured && <Badge tone="red">No ANTHROPIC_API_KEY</Badge>}
          <Badge
            tone={health.data?.poller === 'running' ? 'green' : c.email_configured ? 'red' : 'slate'}
            title={[c.email_provider, health.data?.poller_error ?? health.data?.poller]
              .filter(Boolean)
              .join(' · ')}
          >
            Email poller: {health.data?.poller?.split(' ')[0] ?? '…'}
          </Badge>
          <Badge tone={c.flights_loaded ? 'green' : 'amber'}>
            {c.flights_loaded ? `${c.flights_loaded} flights` : 'No transit table'}
          </Badge>
        </>
      )}
    </div>
  );
}
