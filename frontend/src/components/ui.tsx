import type { ButtonHTMLAttributes, ReactNode } from 'react';
import { humanize } from '../lib/format';

type Tone = 'slate' | 'blue' | 'green' | 'amber' | 'red' | 'violet';

const TONES: Record<Tone, string> = {
  slate: 'bg-slate-100 text-slate-700 ring-slate-200',
  blue: 'bg-blue-50 text-blue-700 ring-blue-200',
  green: 'bg-emerald-50 text-emerald-700 ring-emerald-200',
  amber: 'bg-amber-50 text-amber-800 ring-amber-300',
  red: 'bg-red-50 text-red-700 ring-red-200',
  violet: 'bg-violet-50 text-violet-700 ring-violet-200',
};

export function Badge({
  tone = 'slate',
  children,
  title,
}: {
  tone?: Tone;
  children: ReactNode;
  title?: string;
}) {
  return (
    <span
      title={title}
      className={`inline-flex items-center gap-1 whitespace-nowrap rounded-full px-2 py-0.5 text-xs font-medium ring-1 ring-inset ${TONES[tone]}`}
    >
      {children}
    </span>
  );
}

const STATUS_TONE: Record<string, Tone> = {
  // RFP
  received: 'slate',
  pending_review: 'amber',
  in_progress: 'blue',
  awaiting_pricing: 'violet',
  awaiting_shipper: 'violet',
  accepted: 'green',
  rejected: 'red',
  blocked: 'red',
  closed: 'slate',
  // lanes / proposals / checkpoints / imports
  parsed: 'slate',
  infeasible: 'red',
  routed: 'blue',
  declined: 'slate',
  priced: 'green',
  quoted: 'green',
  draft: 'slate',
  pending_approval: 'amber',
  sent: 'violet',
  accepted_not_stored: 'red',
  pending: 'amber',
  approved: 'green',
  edited: 'green',
  skipped: 'slate',
  needs_sheet: 'amber',
  needs_mapping_review: 'amber',
  mapped: 'green',
  // steps
  running: 'blue',
  waiting_for_human: 'amber',
  waiting_for_reply: 'violet',
  done: 'green',
  error: 'red',
  // labels
  rfp: 'blue',
  pricing_reply: 'violet',
  shipper_reply: 'green',
  other: 'slate',
  needs_review: 'amber',
};

export function StatusBadge({ status, label }: { status: string | null | undefined; label?: string }) {
  if (!status) return null;
  return <Badge tone={STATUS_TONE[status] ?? 'slate'}>{label ?? humanize(status)}</Badge>;
}

type Variant = 'primary' | 'secondary' | 'danger' | 'ghost';
const VARIANTS: Record<Variant, string> = {
  primary: 'bg-blue-600 text-white hover:bg-blue-700 disabled:bg-blue-300',
  secondary:
    'bg-white text-slate-700 ring-1 ring-inset ring-slate-300 hover:bg-slate-50 disabled:text-slate-400',
  danger: 'bg-white text-red-700 ring-1 ring-inset ring-red-300 hover:bg-red-50 disabled:text-red-300',
  ghost: 'text-slate-600 hover:bg-slate-100 disabled:text-slate-300',
};

export function Button({
  variant = 'secondary',
  busy,
  className = '',
  children,
  ...rest
}: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: Variant; busy?: boolean }) {
  return (
    <button
      {...rest}
      disabled={rest.disabled || busy}
      className={`inline-flex items-center justify-center gap-1.5 rounded-md px-3 py-1.5 text-sm font-medium transition disabled:cursor-not-allowed ${VARIANTS[variant]} ${className}`}
    >
      {busy && <Spinner />}
      {children}
    </button>
  );
}

export function Card({
  title,
  actions,
  children,
  className = '',
}: {
  title?: ReactNode;
  actions?: ReactNode;
  children: ReactNode;
  className?: string;
}) {
  return (
    <section className={`rounded-lg border border-slate-200 bg-white shadow-sm ${className}`}>
      {(title || actions) && (
        <header className="flex items-center justify-between gap-2 border-b border-slate-100 px-4 py-2.5">
          <h2 className="text-sm font-semibold text-slate-800">{title}</h2>
          <div className="flex items-center gap-2">{actions}</div>
        </header>
      )}
      <div className="p-4">{children}</div>
    </section>
  );
}

export function Spinner() {
  return (
    <span className="inline-block h-3.5 w-3.5 animate-spin rounded-full border-2 border-current border-t-transparent" />
  );
}

export function ErrorBox({ error }: { error: unknown }) {
  if (!error) return null;
  const msg = error instanceof Error ? error.message : String(error);
  return (
    <div className="rounded-md border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700">{msg}</div>
  );
}

export function Empty({ children }: { children: ReactNode }) {
  return <div className="py-8 text-center text-sm text-slate-500">{children}</div>;
}

export function Loading() {
  return (
    <div className="flex items-center gap-2 py-6 text-sm text-slate-500">
      <Spinner /> Loading…
    </div>
  );
}

/** A banner that says plainly what a person must do next (design: human intervention must be obvious). */
export function HumanActionBanner({ title, children }: { title: ReactNode; children?: ReactNode }) {
  return (
    <div className="flex items-start gap-3 rounded-lg border-2 border-amber-300 bg-amber-50 px-4 py-3">
      <span className="mt-0.5 rounded bg-amber-400 px-1.5 py-0.5 text-[10px] font-bold uppercase tracking-wide text-amber-950">
        Needs you
      </span>
      <div className="text-sm">
        <div className="font-semibold text-amber-950">{title}</div>
        {children && <div className="mt-0.5 text-amber-900">{children}</div>}
      </div>
    </div>
  );
}

export function Field({ label, hint, children }: { label: string; hint?: string; children: ReactNode }) {
  return (
    <label className="block text-sm">
      <span className="mb-1 block font-medium text-slate-700">{label}</span>
      {children}
      {hint && <span className="mt-1 block text-xs text-slate-500">{hint}</span>}
    </label>
  );
}

export const inputCls =
  'w-full rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-sm shadow-sm focus:border-blue-500 focus:outline-none focus:ring-1 focus:ring-blue-500';

export function Confidence({ value, threshold }: { value: number | null; threshold: number | null }) {
  if (value == null) return null;
  const low = threshold != null && value < threshold;
  return (
    <Badge
      tone={low ? 'amber' : 'green'}
      title={threshold != null ? `threshold ${threshold.toFixed(2)}` : undefined}
    >
      conf {value.toFixed(2)}
      {threshold != null && <span className="opacity-70">/ {threshold.toFixed(2)}</span>}
    </Badge>
  );
}

/** "Confidence: 92%", green at or above the threshold and red below it; the threshold itself is not shown. */
export function ConfidenceScore({ value, threshold }: { value: number | null; threshold: number | null }) {
  if (value == null) return null;
  const low = threshold != null && value < threshold;
  return (
    <span
      className={`shrink-0 cursor-help text-xs font-medium ${low ? 'text-red-600' : 'text-emerald-600'}`}
      title="Confidence score generated by the LLM"
    >
      Confidence: {Math.round(value * 100)}%
    </span>
  );
}

const ARROW_PATHS = {
  left: 'm15 6-6 6 6 6',
  right: 'm9 6 6 6-6 6',
  up: 'm6 15 6-6 6 6',
  down: 'm6 9 6 6 6-6',
} as const;

/** A round icon-only toggle; the arrow points the way the click will move things. */
export function ArrowCircleButton({
  direction,
  label,
  onClick,
  className = '',
}: {
  direction: keyof typeof ARROW_PATHS;
  label: string;
  onClick: () => void;
  className?: string;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      title={label}
      aria-label={label}
      className={`flex h-6 w-6 items-center justify-center rounded-full border border-slate-300 bg-white text-slate-600 shadow-sm hover:bg-slate-100 hover:text-slate-900 ${className}`}
    >
      <svg
        viewBox="0 0 24 24"
        fill="none"
        stroke="currentColor"
        strokeWidth={2.2}
        strokeLinecap="round"
        strokeLinejoin="round"
        className="h-3.5 w-3.5"
        aria-hidden
      >
        <path d={ARROW_PATHS[direction]} />
      </svg>
    </button>
  );
}

/** A circled "i" that shows its text on hover or keyboard focus. */
export function InfoTip({ children, label = 'More information' }: { children: ReactNode; label?: string }) {
  return (
    <span className="group relative inline-flex">
      <button
        type="button"
        aria-label={label}
        className="flex h-4 w-4 cursor-help items-center justify-center rounded-full border border-slate-400 font-serif text-[10px] leading-none font-bold text-slate-500 italic hover:border-slate-600 hover:text-slate-700 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-500"
      >
        i
      </button>
      <span
        role="tooltip"
        className="pointer-events-none invisible absolute top-6 right-0 z-50 w-80 rounded-md bg-slate-900 px-3 py-2 text-xs leading-relaxed font-normal text-slate-100 opacity-0 shadow-lg transition-opacity group-focus-within:visible group-focus-within:opacity-100 group-hover:visible group-hover:opacity-100"
      >
        {children}
      </span>
    </span>
  );
}

/** An on/off switch. */
export function Toggle({
  checked,
  onChange,
  label,
  disabled,
}: {
  checked: boolean;
  onChange: (v: boolean) => void;
  label: string;
  disabled?: boolean;
}) {
  return (
    <button
      type="button"
      role="switch"
      aria-checked={checked}
      aria-label={label}
      disabled={disabled}
      onClick={() => onChange(!checked)}
      className={`relative inline-flex h-5 w-9 shrink-0 items-center rounded-full transition-colors focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-500 disabled:opacity-50 ${
        checked ? 'bg-emerald-500' : 'bg-slate-300'
      }`}
    >
      <span
        className={`inline-block h-4 w-4 rounded-full bg-white shadow transition-transform ${
          checked ? 'translate-x-4' : 'translate-x-0.5'
        }`}
      />
    </button>
  );
}
