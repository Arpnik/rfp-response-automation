import { useState } from 'react';
import { formatTime, toLocalInput } from '../../lib/format';
import { Button, Field, inputCls } from '../ui';
import { Actions, Notes, type CheckpointProps } from './common';
import { useDecide } from './useDecide';

export function KickoffApproval({ cp }: CheckpointProps) {
  const p = cp.payload as { scheduled_for: string; attendees: string[]; proposal_ref: string };
  const [when, setWhen] = useState(toLocalInput(p.scheduled_for));
  const [notes, setNotes] = useState('');
  const decide = useDecide(cp);
  const changed = when !== toLocalInput(p.scheduled_for);
  return (
    <div className="space-y-3 text-sm">
      <p>
        Proposal <b className="font-mono">{p.proposal_ref}</b> is accepted and stored. The kickoff is set for{' '}
        <b>{formatTime(p.scheduled_for)}</b> (2 days after acceptance, or the time the shipper proposed).
        Approve to email the calendar invite to {p.attendees.join(', ')}.
      </p>
      <Field label="Meeting time (your local time)">
        <input
          type="datetime-local"
          className={`${inputCls} w-60`}
          value={when}
          onChange={(e) => setWhen(e.target.value)}
        />
      </Field>
      <Notes value={notes} onChange={setNotes} />
      <Actions error={decide.error}>
        <Button
          variant="primary"
          busy={decide.isPending && decide.variables?.status !== 'skipped'}
          onClick={() =>
            decide.mutate({
              status: changed ? 'edited' : 'approved',
              decision: {
                action: 'approve',
                ...(changed ? { scheduled_for: new Date(when).toISOString() } : {}),
              },
              notes,
            })
          }
        >
          Send invite
        </Button>
        <Button
          busy={decide.isPending && decide.variables?.status === 'skipped'}
          onClick={() => decide.mutate({ status: 'skipped', decision: { action: 'skip' }, notes })}
        >
          Don't send
        </Button>
      </Actions>
    </div>
  );
}
