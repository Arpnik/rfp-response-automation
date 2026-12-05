import { useState, type ReactNode } from 'react';
import type { Checkpoint } from '../../api/types';
import { Button, ErrorBox, Field, inputCls } from '../ui';

export interface CheckpointProps {
  cp: Checkpoint;
}

export function Notes({ value, onChange }: { value: string; onChange: (v: string) => void }) {
  return (
    <Field label="Note for the audit trail (optional)">
      <input className={inputCls} value={value} onChange={(e) => onChange(e.target.value)} />
    </Field>
  );
}

export function Actions({ children, error }: { children: ReactNode; error?: unknown }) {
  return (
    <div className="space-y-2 border-t border-slate-100 pt-3">
      <ErrorBox error={error} />
      <div className="flex flex-wrap gap-2">{children}</div>
    </div>
  );
}

/** A button that asks once before an irreversible choice (reject, block, close). */
export function ConfirmButton({
  children,
  onConfirm,
  busy,
}: {
  children: ReactNode;
  onConfirm: () => void;
  busy?: boolean;
}) {
  const [armed, setArmed] = useState(false);
  return armed ? (
    <span className="flex items-center gap-1">
      <Button variant="danger" busy={busy} onClick={onConfirm}>
        Confirm: {children}
      </Button>
      <Button variant="ghost" onClick={() => setArmed(false)}>
        Cancel
      </Button>
    </span>
  ) : (
    <Button variant="danger" onClick={() => setArmed(true)}>
      {children}
    </Button>
  );
}

export function EmailEditor({
  subject,
  body,
  onSubject,
  onBody,
}: {
  subject: string;
  body: string;
  onSubject: (v: string) => void;
  onBody: (v: string) => void;
}) {
  return (
    <div className="space-y-2">
      <Field label="Subject">
        <input className={inputCls} value={subject} onChange={(e) => onSubject(e.target.value)} />
      </Field>
      <Field label="Body">
        <textarea
          className={`${inputCls} h-64 font-mono text-xs`}
          value={body}
          onChange={(e) => onBody(e.target.value)}
        />
      </Field>
    </div>
  );
}
