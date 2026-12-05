import { useState } from 'react';
import { Badge, Button } from '../ui';
import { Actions, EmailEditor, Notes, type CheckpointProps } from './common';
import { useDecide } from './useDecide';

/** clarification_approval and answer_shipper: a drafted email to the shipper that needs approval. */
export function ShipperEmail({ cp }: CheckpointProps) {
  const p = cp.payload as {
    shipper_reply: string;
    problem?: string;
    question?: string;
    subject: string;
    body: string;
    classification?: { intent?: string; confidence?: number } | null;
  };
  const [subject, setSubject] = useState(p.subject);
  const [body, setBody] = useState(p.body);
  const [notes, setNotes] = useState('');
  const decide = useDecide(cp);
  const edited = subject !== p.subject || body !== p.body;
  const isAnswer = cp.type === 'answer_shipper';
  return (
    <div className="space-y-3 text-sm">
      {p.problem && (
        <p>
          The shipper's reply can't be processed: <b>{p.problem}</b>.{' '}
          {p.classification?.intent && <Badge>model read it as: {p.classification.intent}</Badge>}
        </p>
      )}
      {isAnswer && p.question && (
        <p>
          The shipper asked: <b>{p.question}</b>
        </p>
      )}
      <details open className="rounded-md bg-slate-50 p-2">
        <summary className="cursor-pointer text-xs font-medium text-slate-500">Shipper's email</summary>
        <pre className="mt-1 max-h-40 overflow-auto whitespace-pre-wrap font-sans text-slate-700">
          {p.shipper_reply}
        </pre>
      </details>
      <EmailEditor subject={subject} body={body} onSubject={setSubject} onBody={setBody} />
      <Notes value={notes} onChange={setNotes} />
      <Actions error={decide.error}>
        <Button
          variant="primary"
          busy={decide.isPending && decide.variables?.status !== 'skipped'}
          onClick={() =>
            decide.mutate({
              status: edited ? 'edited' : 'approved',
              decision: { action: 'approve', subject, body },
              notes,
            })
          }
        >
          {isAnswer ? 'Send answer' : 'Send clarification'}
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
