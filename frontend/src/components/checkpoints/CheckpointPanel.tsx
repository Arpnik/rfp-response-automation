import { useQuery } from '@tanstack/react-query';
import { Link } from 'react-router-dom';
import { api } from '../../api/client';
import type { Checkpoint } from '../../api/types';
import { formatTime, humanize } from '../../lib/format';
import { Badge, Card } from '../ui';
import { KickoffApproval } from './KickoffApproval';
import { LaneOverride } from './LaneOverride';
import { PricingReview } from './PricingReview';
import { QuoteApproval } from './QuoteApproval';
import { RequirementConfirmation } from './RequirementConfirmation';
import { RoutePlanApproval } from './RoutePlanApproval';
import { ShipperEmail } from './ShipperEmail';
import { ShipperReview } from './ShipperReview';

// Approving these sends an email (pricing request, quote, clarification, answer, or invite).
const SENDS_EMAIL = [
  'route_plan_approval',
  'quote_approval',
  'clarification_approval',
  'answer_shipper',
  'kickoff_approval',
];

/** The form for one pending checkpoint. Each one pauses the run until a person decides (design §12). */
export function CheckpointPanel({ cp, importJobId }: { cp: Checkpoint; importJobId: number | null }) {
  const config = useQuery({ queryKey: ['config'], queryFn: api.config });
  const noEmail = config.data && !config.data.email_configured && SENDS_EMAIL.includes(cp.type);
  return (
    <Card
      className="border-2 border-amber-300"
      title={
        <span className="flex items-center gap-2">
          <Badge tone="amber">Needs you</Badge>
          {cp.human_action}
        </span>
      }
      actions={<span className="text-xs text-slate-400">waiting since {formatTime(cp.created_at)}</span>}
    >
      {noEmail && (
        <div className="mb-3 rounded-md border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800">
          Email isn't configured (APP_EMAIL and APP_EMAIL_PASSWORD in .env), so approving will pause the run
          on an error at the email step. Set up the app mailbox, restart the backend, then use Retry.
        </div>
      )}
      <Form cp={cp} importJobId={importJobId} />
    </Card>
  );
}

function Form({ cp, importJobId }: { cp: Checkpoint; importJobId: number | null }) {
  switch (cp.type) {
    case 'shipper_review':
      return <ShipperReview cp={cp} />;
    case 'requirement_confirmation':
      return <RequirementConfirmation cp={cp} />;
    case 'lane_override':
      return <LaneOverride cp={cp} />;
    case 'route_plan_approval':
      return <RoutePlanApproval cp={cp} />;
    case 'pricing_review':
      return <PricingReview cp={cp} />;
    case 'quote_approval':
      return <QuoteApproval cp={cp} />;
    case 'clarification_approval':
    case 'answer_shipper':
      return <ShipperEmail cp={cp} />;
    case 'kickoff_approval':
      return <KickoffApproval cp={cp} />;
    case 'column_mapping_review':
      return (
        <p className="text-sm">
          The lane file needs review (its columns, or the lanes Claude read from text with no table).{' '}
          <Link
            className="text-blue-600 hover:underline"
            to={`/imports/${String(cp.payload.import_job_id ?? importJobId)}`}
          >
            Open the import ({String(cp.payload.file_name ?? '')}) →
          </Link>{' '}
          The run continues as soon as you confirm there.
        </p>
      );
    case 'transit_table_required':
      return (
        <p className="text-sm">
          No valid transit table is loaded, so no lane can be routed.{' '}
          <Link className="text-blue-600 hover:underline" to="/imports">
            Upload a transit table →
          </Link>{' '}
          or re-validate one in{' '}
          <Link className="text-blue-600 hover:underline" to="/settings">
            Settings
          </Link>
          . Every RFP waiting on it continues automatically.
        </p>
      );
    default:
      return <p className="text-sm text-slate-500">Unknown checkpoint type {humanize(cp.type)}.</p>;
  }
}
