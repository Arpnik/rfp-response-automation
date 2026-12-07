// Mirrors models/api/response/* and models/events/agent_step.py on the backend.

export type JsonMap = Record<string, unknown>;

export interface AgentStep {
  id: number | null;
  thread_ref: string | null;
  lane_ref: string | null;
  email_message_id: number | null;
  import_job_id: number | null;
  node: string;
  actor: 'agent' | 'human' | 'system';
  action: string;
  status: 'running' | 'waiting_for_human' | 'waiting_for_reply' | 'done' | 'error';
  source_ref: string;
  input_snapshot: JsonMap | null;
  reasoning: string;
  evidence: Evidence[];
  confidence: number | null;
  threshold: number | null;
  model: string | null;
  model_params: JsonMap | null;
  prompt_version: string | null;
  output: JsonMap | null;
  langfuse_trace_id: string | null;
  created_at: string | null;
}

export interface Evidence {
  source_id?: string;
  quote?: string;
  cell?: string | null;
  start?: number | null;
  end?: number | null;
}

export interface AppConfig {
  threshold: number;
  model: string;
  effort: string;
  app_email: string | null;
  pricing_email: string | null;
  email_configured: boolean;
  /** Uploads and email attachments over this size are refused or held for review. */
  max_file_mb: number;
  email_provider: string | null;
  llm_configured: boolean;
  langfuse_host: string | null;
  langfuse_trace_url: string | null;
  tracing: 'langfuse' | 'local';
  tracing_error: string | null;
  trace_log: string | null;
  dev_email_injection: boolean;
  flights_loaded: number;
  poll_seconds: number;
}

export interface Health {
  ok: boolean;
  poller: string;
  poller_error: string | null;
  last_poll: string | null;
}

export interface InboxSummary {
  id: number;
  message_id: string;
  from_address: string;
  from_name: string | null;
  subject: string;
  received_at: string | null;
  label: string | null;
  method: string | null;
  confidence: number | null;
  review_reason: string | null;
  thread_ref: string | null;
  has_attachments: boolean;
  processed: boolean;
}

export interface InboxList {
  items: InboxSummary[];
  counts: Record<string, number>;
  threshold: number;
}

export interface TriageView {
  label: string;
  method: string;
  rule: string | null;
  confidence: number | null;
  threshold_used: number;
  reasoning: string;
  evidence: Evidence[];
  review_reason: string | null;
  linked_reference: string | null;
  decided_by: string;
  is_current: boolean;
  created_at: string;
}

export interface ReferenceOption {
  ref: string;
  kind: string;
  rfp_ref: string | null;
  description: string;
}

export interface InboxItem {
  id: number;
  message_id: string;
  direction: string;
  from_address: string;
  from_name: string | null;
  to_address: string;
  subject: string;
  body_text: string;
  raw_headers: Record<string, string>;
  received_at: string | null;
  spf: string | null;
  dkim: string | null;
  dmarc: string | null;
  spam_verdict: string | null;
  thread_ref: string | null;
  /** Current label, and whether the workflow has read it (a reply can then be reprocessed). */
  label: string | null;
  processed: boolean;
  /** Set for received pricing and shipper replies. */
  reprocess: ReprocessView | null;
  attachments: Attachment[];
  triage: TriageView[];
  open_review_reasons: string[];
  threshold: number;
  reference_options: ReferenceOption[];
}

export interface ImportJob {
  id: number;
  dataset: 'rfp_lanes' | 'transit_table' | 'pricing_reply';
  source: string;
  file_name: string;
  file_hash: string;
  sheet_name: string | null;
  available_sheets: string[];
  headers: string[];
  sample_rows: unknown[][];
  mapping: Record<string, string | null>;
  mapping_methods: Record<string, string>;
  mapping_confidence: Record<string, number>;
  mapping_reasoning: Record<string, string>;
  canonical_fields: string[];
  threshold_used: number;
  status: 'needs_sheet' | 'needs_mapping_review' | 'mapped' | 'rejected';
  row_count: number;
  valid_row_count: number;
  validation_errors: { source_row: number; field: string | null; value: string | null; reason: string }[];
  created_at: string;
  rfp_ref: string | null;
  flights_loaded: number | null;
  /** Set when the lanes were read by Claude from text with no table. */
  source_text: string | null;
  extraction: {
    cannot_parse: boolean;
    reason: string;
    confidence: number;
    auto_accepted: boolean;
    /** A lane table plus lanes found only in the email or document text, merged for review. */
    merged?: boolean;
    table_lanes?: number;
    extra_lanes?: number;
    /** Per row of sample_rows: where the lane came from. */
    lane_sources?: ('table' | 'text')[];
  } | null;
}

export interface Rfp {
  id: number;
  rfp_ref: string;
  sender_address: string;
  sender_name: string | null;
  subject: string;
  status: string;
  waiting_on: string | null;
  current_checkpoint: string | null;
  received_at: string;
  lane_count: number;
  shipper_id: number | null;
  shipper_name: string | null;
  proposal_ref: string | null;
  pending_checkpoints: number;
}

export interface Checkpoint {
  id: number;
  rfp_ref: string;
  type: string;
  status: 'pending' | 'approved' | 'edited' | 'rejected' | 'skipped';
  payload: JsonMap;
  decision: JsonMap | null;
  decided_by: string | null;
  decided_at: string | null;
  notes: string | null;
  created_at: string;
  human_action: string;
}

export interface LaneSummary {
  id: number;
  seq: number;
  lane_ref: string | null;
  origin: string;
  destination: string;
  tons: number;
  max_transit_days: number;
  services: string[];
  requirements_notes: string | null;
  status: string;
  route: string | null;
  transit_days: number | null;
  services_unmet: string[];
  price_per_ton: number | null;
  price_state: 'none' | 'priced' | 'unclear';
}

export interface Proposal {
  id: number;
  proposal_ref: string;
  status: string;
  subject: string;
  body: string;
  sent_at: string | null;
  last_sent_at: string | null;
  last_reply_at: string | null;
  days_waiting: number | null;
  decided_at: string | null;
  decision: string | null;
  reason: string | null;
  lanes: {
    lane_ref: string;
    origin: string;
    destination: string;
    route: string | null;
    price_per_ton: number | null;
    currency: string | null;
    total_price: number | null;
    services_fulfilled: string[];
    services_not_fulfilled: string[];
    /** Set for a lane the proposal declines. */
    decline_reason?: string | null;
  }[];
  kickoff: { id: number; scheduled_for: string; attendees: string[]; ics_ref: string } | null;
}

export interface GraphStatus {
  rfp_ref: string;
  started: boolean;
  next?: string[];
  interrupts?: JsonMap[];
  finished?: boolean;
  outcome?: string | null;
}

export interface RfpDetail {
  rfp: Rfp;
  raw_text: string;
  lanes: LaneSummary[];
  checkpoints: Checkpoint[];
  proposal: Proposal | null;
  pricing: { requested: boolean; priced: number; missing: string[]; unclear: string[]; followups: number };
  import_job_id: number | null;
  attachments: Attachment[];
  graph: GraphStatus;
}

export interface RouteView {
  id: number;
  path: string;
  legs: { origin: string; destination: string; transit_days: number; services: string[] }[];
  total_transit_days: number;
  services_met: string[];
  services_unmet: string[];
  within_max_transit: boolean;
  selected: boolean;
  rule_applied: string;
  priority_setting: string;
  max_legs_setting: number;
  chosen_by: string;
}

export interface LaneDetail {
  id: number;
  seq: number;
  lane_ref: string | null;
  origin: string;
  destination: string;
  tons: number;
  max_transit_days: number;
  raw_requirements_text: string;
  parsed_requirements: string[];
  requirements_notes: string | null;
  requirements_method: string | null;
  requirements_confidence: number | null;
  keyword_services: string[] | null;
  ambiguous_phrases: string[];
  status: string;
  decline_reason: string | null;
  selected_route: RouteView | null;
  candidate_routes: RouteView[];
  prices: {
    price_per_ton: number | null;
    currency: string | null;
    unclear: boolean;
    unclear_reason: string | null;
    method: string;
    confidence: number | null;
    is_current: boolean;
    created_at: string;
  }[];
}

export interface RoutingSettings {
  priority: string;
  max_legs: number;
  auto_approve_route_plan: boolean;
  options: { value: string; label: string; enabled: boolean }[];
  changed_by: string | null;
  changed_at: string | null;
  history: { key: string; value: string; changed_by: string; changed_at: string }[];
}

export interface Shipper {
  id: number;
  name: string;
  company: string | null;
  status: string;
  approved_by: string | null;
  approved_at: string | null;
  addresses: { email: string; match_source: string }[];
}

export type WsEvent =
  | { type: 'agent_step'; step: AgentStep }
  | {
      type: 'inbox_change';
      change: { email_message_id: number; message_id: string; label: string | null; change: string };
    };

export type ProgressStatus =
  'pending' | 'running' | 'waiting_human' | 'waiting_reply' | 'done' | 'error' | 'stopped' | 'skipped';

export interface ProgressStage {
  key: string;
  label: string;
  status: ProgressStatus;
  summary: string | null;
  blocker: string | null;
  error: string | null;
  started_at: string | null;
  updated_at: string | null;
  step_count: number;
  loops: number;
  nodes: string[];
  checkpoint_ids: number[];
}

export interface ProgressNode {
  id: string;
  label: string;
  stage: string;
  status: ProgressStatus;
  visits: number;
  last_at: string | null;
  kind: 'task' | 'checkpoint' | 'wait' | 'end';
}

export interface ProgressEdge {
  source: string;
  target: string;
  label: string | null;
  taken: boolean;
}

export interface RfpProgress {
  rfp_ref: string;
  current_stage: string | null;
  current_node: string | null;
  finished: boolean;
  outcome: string | null;
  stages: ProgressStage[];
  nodes: ProgressNode[];
  edges: ProgressEdge[];
  /** How a finished run ended: who decided and why. */
  end?: EndView | null;
}

export interface EndView {
  verdict: 'approved' | 'rejected' | 'closed';
  label: string;
  title: string;
  by: string | null;
  reason: string | null;
  at: string | null;
}

export interface Attachment {
  id: number;
  file_name: string;
  content_type: string | null;
  import_job_id: number | null;
}

export interface AttachmentPreview {
  attachment_id: number;
  file_name: string;
  sheets: string[];
  sheet: string | null;
  headers: string[];
  rows: (string | number | boolean | null)[][];
  total_rows: number;
}

export interface TransitTable {
  import_job_id: number;
  file_name: string;
  sheet_name: string | null;
  uploaded_at: string;
  source_ref: string | null;
  flights: number;
  valid: boolean;
  flights_in_use: number;
  last_changed_by: string | null;
  last_changed_at: string | null;
}

export interface TransitTables {
  tables: TransitTable[];
  flights_in_graph: number;
  valid_tables: number;
}

export interface RfpEmail {
  id: number;
  direction: 'inbound' | 'outbound';
  kind: 'rfp' | 'pricing_request' | 'pricing_reply' | 'to_shipper' | 'shipper_reply' | 'other';
  from_address: string;
  from_name: string | null;
  to_address: string;
  subject: string;
  body_text: string;
  /** Outbound emails: the HTML version that was sent. */
  body_html?: string | null;
  at: string | null;
  /** Lanes the email names or priced; empty means it concerns the whole RFP. */
  lane_refs: string[];
  attachments: Attachment[];
  /** The workflow has read it; a reply can then be reprocessed. */
  processed: boolean;
  /** Set for received pricing and shipper replies. */
  reprocess: ReprocessView | null;
}

/** Whether a reply can be read again now, and if not, why. */
export interface ReprocessView {
  allowed: boolean;
  reason: string | null;
}
