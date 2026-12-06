import { useQuery } from '@tanstack/react-query';
import { useState, type ReactNode } from 'react';
import { NavLink, Outlet } from 'react-router-dom';
import { api } from '../api/client';
import { useReviewer } from '../lib/reviewer';
import { usePanel } from '../lib/panel';
import { OrchestrationPanel } from './OrchestrationPanel';
import { Badge } from './ui';

/** 24x24 outline icons (stroke = currentColor). */
const ICON_PATHS: Record<string, ReactNode> = {
  inbox: (
    <>
      <rect x="3" y="5" width="18" height="14" rx="2" />
      <path d="m3 7 9 6 9-6" />
    </>
  ),
  rfps: (
    <>
      <path d="m21 8-9-5-9 5v8l9 5 9-5V8Z" />
      <path d="m3 8 9 5 9-5M12 13v8" />
    </>
  ),
  imports: (
    <>
      <path d="M12 15V3m0 0L7 8m5-5 5 5" />
      <path d="M4 15v4a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-4" />
    </>
  ),
  shippers: (
    <>
      <path d="M3 21V7l6-4 6 4v14" />
      <path d="M15 11h6v10M3 21h18M7 10h4M7 14h4M7 18h4" />
    </>
  ),
  orchestration: (
    <>
      <rect x="9" y="3" width="6" height="5" rx="1" />
      <rect x="3" y="16" width="6" height="5" rx="1" />
      <rect x="15" y="16" width="6" height="5" rx="1" />
      <path d="M12 8v4M6 16v-2a2 2 0 0 1 2-2h8a2 2 0 0 1 2 2v2" />
    </>
  ),
  settings: (
    <>
      <circle cx="12" cy="12" r="3" />
      <path d="M19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.8-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1.1-1.5 1.7 1.7 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.8 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0 1.5-1.1 1.7 1.7 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.8.3H9a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.8V9a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1Z" />
    </>
  ),
  collapse: <path d="m15 6-6 6 6 6" />,
  expand: <path d="m9 6 6 6-6 6" />,
  user: (
    <>
      <circle cx="12" cy="8" r="4" />
      <path d="M4 21a8 8 0 0 1 16 0" />
    </>
  ),
};

function Icon({ name, className = 'h-5 w-5' }: { name: string; className?: string }) {
  return (
    <svg
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth={1.8}
      strokeLinecap="round"
      strokeLinejoin="round"
      className={`shrink-0 ${className}`}
      aria-hidden
    >
      {ICON_PATHS[name]}
    </svg>
  );
}

const NAV = [
  { to: '/inbox', label: 'Inbox', icon: 'inbox' },
  { to: '/rfps', label: 'RFPs', icon: 'rfps' },
  { to: '/imports', label: 'Imports', icon: 'imports' },
  { to: '/shippers', label: 'Shippers', icon: 'shippers' },
  { to: '/orchestration', label: 'Orchestration', icon: 'orchestration' },
  { to: '/settings', label: 'Settings', icon: 'settings' },
];

const NAV_KEY = 'airquote.nav.collapsed';

export function Layout() {
  const rfps = useQuery({ queryKey: ['rfps'], queryFn: () => api.rfps() });
  const inbox = useQuery({ queryKey: ['inbox'], queryFn: () => api.inbox() });
  const needsReview = inbox.data?.counts.needs_review ?? 0;
  const waiting = rfps.data?.items.reduce((n, r) => n + r.pending_checkpoints, 0) ?? 0;
  const errored = rfps.data?.items.filter((r) => r.waiting_on === 'error').length ?? 0;
  const { expanded } = usePanel();
  const [collapsed, setCollapsed] = useState(() => localStorage.getItem(NAV_KEY) === '1');
  const toggle = () =>
    setCollapsed((c) => {
      localStorage.setItem(NAV_KEY, c ? '0' : '1');
      return !c;
    });

  return (
    <div className="flex min-h-screen">
      <nav
        className={`sticky top-0 flex h-screen shrink-0 flex-col border-r border-slate-200 bg-slate-900 text-slate-300 transition-[width] duration-200 ${
          collapsed ? 'w-14' : 'w-48'
        }`}
      >
        <div className={`flex items-center gap-2.5 py-4 ${collapsed ? 'justify-center px-2' : 'px-4'}`}>
          <img
            src="/logo.webp"
            alt="AirQuote"
            title={collapsed ? 'AirQuote' : undefined}
            className="h-9 w-9 shrink-0 rounded-md bg-white object-contain p-0.5"
          />
          {!collapsed && (
            <div className="min-w-0">
              <div className="text-base leading-tight font-bold text-white">AirQuote</div>
              <div className="truncate text-[11px] text-slate-400">Air-freight RFP responses</div>
            </div>
          )}
        </div>
        <div className="flex-1 space-y-0.5 px-2">
          {NAV.map((n) => {
            const count = n.to === '/inbox' ? needsReview : n.to === '/rfps' ? waiting + errored : 0;
            return (
              <NavLink
                key={n.to}
                to={n.to}
                title={collapsed ? n.label + (count ? ` (${count} need a person)` : '') : undefined}
                className={({ isActive }) =>
                  `relative flex items-center gap-2.5 rounded-md py-1.5 text-sm ${
                    collapsed ? 'justify-center px-0' : 'px-3'
                  } ${isActive ? 'bg-slate-700 text-white' : 'hover:bg-slate-800 hover:text-white'}`
                }
              >
                <Icon name={n.icon} />
                {!collapsed && <span className="flex-1">{n.label}</span>}
                {count > 0 &&
                  (collapsed ? (
                    <span className="absolute top-0.5 right-1 h-2 w-2 rounded-full bg-amber-400" />
                  ) : (
                    <Count n={count} />
                  ))}
              </NavLink>
            );
          })}
        </div>
        {!collapsed && <ReviewerBox />}
        {collapsed && <ReviewerIcon />}
        <button
          onClick={toggle}
          title={collapsed ? 'Expand menu' : 'Collapse menu'}
          aria-label={collapsed ? 'Expand menu' : 'Collapse menu'}
          className={`flex items-center gap-2 border-t border-slate-800 py-2 text-xs text-slate-400 hover:bg-slate-800 hover:text-white ${
            collapsed ? 'justify-center' : 'px-4'
          }`}
        >
          <Icon name={collapsed ? 'expand' : 'collapse'} className="h-4 w-4" />
          {!collapsed && 'Collapse'}
        </button>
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

function ReviewerIcon() {
  const { reviewer } = useReviewer();
  return (
    <div
      className="flex justify-center border-t border-slate-800 py-2 text-slate-400"
      title={`Deciding as ${reviewer}`}
    >
      <Icon name="user" className="h-4 w-4" />
    </div>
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
