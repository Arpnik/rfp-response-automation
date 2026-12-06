import type { AgentStep } from '../api/types';

export const SERVICE_LABELS: Record<string, string> = {
  FRAGILE_HANDLING: 'Fragile handling',
  DANGEROUS_GOODS: 'Dangerous goods',
  HIGH_VALUE_SECURITY: 'High-value security',
  OVERSIZED_CARGO: 'Oversized cargo',
  TEMPERATURE_CONTROLLED_2_8C: 'Temperature controlled (2-8 °C)',
  STANDARD_GENERAL_CARGO: 'Standard general cargo',
};
export const SERVICES = Object.keys(SERVICE_LABELS);

export const serviceLabel = (s: string) => SERVICE_LABELS[s] ?? s;

export const humanize = (s: string | null | undefined) =>
  (s ?? '').replace(/_/g, ' ').replace(/^\w/, (c) => c.toUpperCase());

export function formatTime(iso: string | null | undefined): string {
  if (!iso) return '—';
  const d = new Date(iso);
  return d.toLocaleString(undefined, { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' });
}

export function relativeTime(iso: string | null | undefined, now: Date = new Date()): string {
  if (!iso) return '';
  const secs = Math.round((now.getTime() - new Date(iso).getTime()) / 1000);
  if (secs < 60) return `${Math.max(secs, 0)}s ago`;
  if (secs < 3600) return `${Math.floor(secs / 60)}m ago`;
  if (secs < 86400) return `${Math.floor(secs / 3600)}h ago`;
  return `${Math.floor(secs / 86400)}d ago`;
}

export const money = (n: number | null | undefined, currency = 'USD') =>
  n == null ? '—' : `${n.toLocaleString(undefined, { maximumFractionDigits: 2 })} ${currency}`;

/** True when a step needs a person: a paused checkpoint or an error. */
export const needsHuman = (s: Pick<AgentStep, 'status'>) =>
  s.status === 'waiting_for_human' || s.status === 'error';

/** Below-threshold confidence is shown in amber so reviewers notice it. */
export function confidenceTone(conf: number | null, threshold: number | null): 'ok' | 'low' | 'none' {
  if (conf == null) return 'none';
  if (threshold == null) return 'ok';
  return conf >= threshold ? 'ok' : 'low';
}

/** Merge a live step into a list: replace by id, otherwise append; keep chronological order. */
export function mergeStep(list: AgentStep[], step: AgentStep, max = 500): AgentStep[] {
  if (step.id != null && list.some((s) => s.id === step.id)) {
    return list.map((s) => (s.id === step.id ? step : s));
  }
  const next = [...list, step];
  return next.length > max ? next.slice(next.length - max) : next;
}

export const REVIEWER_KEY = 'rfp.reviewer';

/** ISO timestamp -> value for <input type="datetime-local"> in the browser's time zone. */
export const toLocalInput = (iso: string) => {
  const d = new Date(iso);
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
};

/** Why a typed price per ton can't be used, or null when it's fine (empty means "not entered yet"). */
export function priceError(v: string | undefined): string | null {
  if (v == null || v.trim() === '') return null;
  const n = Number(v);
  if (!Number.isFinite(n)) return 'Not a number';
  if (n <= 0) return 'Price must be greater than 0';
  return null;
}
