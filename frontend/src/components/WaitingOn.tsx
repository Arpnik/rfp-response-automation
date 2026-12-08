import type { Rfp } from '../api/types';
import { humanize } from '../lib/format';
import { Badge } from './ui';

const HUMAN_ACTION: Record<string, string> = {
  column_mapping_review: 'Confirm column mapping',
  shipper_review: 'Approve new sender',
  requirement_confirmation: 'Confirm services',
  lane_override: 'Decide infeasible lanes',
  route_plan_approval: 'Checkpoint 1: route plan',
  pricing_review: 'Enter missing prices',
  quote_approval: 'Checkpoint 2: quote',
  clarification_approval: 'Approve clarification',
  answer_shipper: "Answer shipper's question",
  kickoff_approval: 'Approve kickoff invite',
  transit_table_required: 'Upload transit table',
};

/** Who the RFP is waiting on, phrased as the next action. */
export function WaitingOn({ rfp }: { rfp: Pick<Rfp, 'status' | 'waiting_on' | 'current_checkpoint'> }) {
  if (rfp.status === 'closed' || rfp.status === 'rejected')
    return <span className="text-xs text-slate-400">—</span>;
  switch (rfp.waiting_on) {
    case 'human':
      return (
        <Badge tone="amber">
          ⚑ You: {HUMAN_ACTION[rfp.current_checkpoint ?? ''] ?? humanize(rfp.current_checkpoint)}
        </Badge>
      );
    case 'pricing':
      return <Badge tone="violet">✉ Pricing team</Badge>;
    case 'shipper':
      return <Badge tone="violet">✉ Shipper</Badge>;
    case 'error':
      return <Badge tone="red">Error — retry needed</Badge>;
    default:
      return <span className="text-xs text-slate-400">—</span>;
  }
}
