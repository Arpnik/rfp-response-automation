import type { ProgressStatus } from '../../api/types';

/** One look per status, shared by the pipeline, the flowchart, and the drawer. */
export const STATUS_LOOK: Record<
  ProgressStatus,
  { box: string; icon: string; label: string; text: string; edge: string; head: string; pill: string }
> = {
  pending: {
    head: 'bg-slate-100',
    pill: 'bg-slate-100 text-slate-500 ring-slate-200',
    box: 'border-slate-200 bg-white',
    icon: '○',
    label: 'Not started',
    text: 'text-slate-600',
    edge: '#cbd5e1',
  },
  running: {
    head: 'bg-blue-100',
    pill: 'bg-blue-100 text-blue-800 ring-blue-300',
    box: 'border-blue-500 bg-blue-50 ring-2 ring-blue-200 animate-pulse',
    icon: '◐',
    label: 'Running',
    text: 'text-blue-700',
    edge: '#3b82f6',
  },
  waiting_human: {
    head: 'bg-amber-100',
    pill: 'bg-amber-100 text-amber-900 ring-amber-300',
    box: 'border-amber-500 bg-amber-50 ring-2 ring-amber-200',
    icon: '⚑',
    label: 'Needs you',
    text: 'text-amber-800',
    edge: '#f59e0b',
  },
  waiting_reply: {
    head: 'bg-violet-100',
    pill: 'bg-violet-100 text-violet-800 ring-violet-300',
    box: 'border-violet-400 bg-violet-50',
    icon: '✉',
    label: 'Waiting for reply',
    text: 'text-violet-800',
    edge: '#8b5cf6',
  },
  done: {
    head: 'bg-emerald-100',
    pill: 'bg-emerald-100 text-emerald-800 ring-emerald-300',
    box: 'border-emerald-300 bg-emerald-50',
    icon: '✓',
    label: 'Done',
    text: 'text-emerald-800',
    edge: '#10b981',
  },
  error: {
    head: 'bg-red-100',
    pill: 'bg-red-100 text-red-800 ring-red-300',
    box: 'border-red-500 bg-red-50 ring-2 ring-red-200',
    icon: '✕',
    label: 'Failed',
    text: 'text-red-700',
    edge: '#ef4444',
  },
  stopped: {
    head: 'bg-slate-200',
    pill: 'bg-slate-200 text-slate-800 ring-slate-400',
    box: 'border-slate-500 bg-slate-100',
    icon: '■',
    label: 'Stopped here',
    text: 'text-slate-700',
    edge: '#64748b',
  },
  skipped: {
    head: 'bg-slate-50',
    pill: 'bg-slate-50 text-slate-400 ring-slate-200',
    box: 'border-dashed border-slate-200 bg-slate-50',
    icon: '–',
    label: 'Skipped',
    text: 'text-slate-500',
    edge: '#e2e8f0',
  },
};

export const LOOP_NOUN: Record<string, string> = { pricing: 'follow-up', shipper_reply: 'reply' };
