import type {
  AgentStep,
  AppConfig,
  AttachmentPreview,
  Checkpoint,
  Health,
  ImportJob,
  InboxItem,
  InboxList,
  LaneDetail,
  RfpEmail,
  Proposal,
  Rfp,
  RfpDetail,
  RfpProgress,
  RoutingSettings,
  Shipper,
  TransitTables,
} from './types';

export const API = '/api';

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message);
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(API + path, init);
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const body = await res.json();
      detail = typeof body.detail === 'string' ? body.detail : JSON.stringify(body.detail ?? body);
    } catch {
      /* not JSON */
    }
    throw new ApiError(res.status, detail);
  }
  return (await res.json()) as T;
}

const json = (method: string, body: unknown): RequestInit => ({
  method,
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify(body),
});

export const api = {
  health: () => request<Health>('/health'),
  config: () => request<AppConfig>('/config'),

  inbox: (label?: string) => request<InboxList>(`/inbox${label ? `?label=${label}` : ''}`),
  email: (id: number) => request<InboxItem>(`/inbox/${id}`),
  triage: (
    id: number,
    body: { label: string; reviewer: string; reference?: string | null; notes?: string | null },
  ) => request<{ email_id: number }>(`/inbox/${id}/triage`, json('POST', body)),
  reprocess: (id: number, reviewer: string) =>
    request<{ email_id: number; rfp_ref: string; runs_now: boolean; message: string }>(
      `/inbox/${id}/reprocess`,
      json('POST', { reviewer }),
    ),

  imports: () => request<ImportJob[]>('/imports'),
  importJob: (id: number) => request<ImportJob>(`/imports/${id}`),
  upload: (file: File, dataset: string, sheet: string | null, uploadedBy: string) => {
    const form = new FormData();
    form.append('file', file);
    form.append('dataset', dataset);
    if (sheet) form.append('sheet', sheet);
    form.append('uploaded_by', uploadedBy);
    return request<ImportJob>('/imports', { method: 'POST', body: form });
  },
  mappingDecision: (
    id: number,
    body: {
      reviewer: string;
      sheet?: string | null;
      mapping?: Record<string, string | null> | null;
      reject?: boolean;
      rows?: Record<string, unknown>[];
    },
  ) => request<ImportJob>(`/imports/${id}/mapping/decision`, json('POST', body)),

  rfps: (status?: string) =>
    request<{ items: Rfp[]; counts: Record<string, number> }>(`/rfps${status ? `?status=${status}` : ''}`),
  startRfp: (body: {
    import_job_id: number;
    sender_address: string;
    sender_name?: string;
    subject?: string;
    notes?: string;
  }) => request<Rfp>('/rfps', json('POST', body)),
  rfp: (ref: string) => request<RfpDetail>(`/rfps/${ref}`),
  progress: (ref: string) => request<RfpProgress>(`/rfps/${ref}/progress`),
  lane: (ref: string, laneRef: string) => request<LaneDetail>(`/rfps/${ref}/lanes/${laneRef}`),
  rfpEmails: (ref: string, laneRef?: string | null) =>
    request<{ emails: RfpEmail[] }>(
      `/rfps/${ref}/emails${laneRef ? `?lane_ref=${encodeURIComponent(laneRef)}` : ''}`,
    ),
  decide: (
    ref: string,
    cpId: number,
    body: { status: string; reviewer: string; decision: unknown; notes?: string },
  ) => request<Checkpoint>(`/rfps/${ref}/checkpoints/${cpId}/decision`, json('POST', body)),
  shipperDecision: (
    ref: string,
    body: {
      action: string;
      reviewer: string;
      shipper_id?: number;
      name?: string;
      company?: string;
      notes?: string;
    },
  ) => request<unknown>(`/rfps/${ref}/shipper/decision`, json('POST', body)),
  action: (ref: string, action: 'send_followup' | 'manual_prices' | 'retry', reviewer: string) =>
    request<unknown>(`/rfps/${ref}/actions`, json('POST', { action, reviewer })),
  simulatePricingReply: (ref: string) =>
    request<{ via: 'email' | 'inject'; lanes: number; message: string }>(
      `/dev/rfps/${ref}/simulate-pricing-reply`,
      json('POST', {}),
    ),
  reschedule: (ref: string, scheduled_for: string, reviewer: string) =>
    request<Proposal>(`/rfps/${ref}/kickoff`, json('PUT', { scheduled_for, reviewer })),

  steps: (params: Record<string, string | undefined>) => {
    const q = new URLSearchParams(Object.entries(params).filter(([, v]) => v) as [string, string][]);
    return request<{ items: AgentStep[] }>(`/steps?${q}`);
  },
  shippers: () => request<{ items: Shipper[] }>('/shippers'),
  settings: () => request<RoutingSettings>('/settings/route-priority'),
  saveSettings: (body: {
    priority: string;
    max_legs: number;
    auto_approve_route_plan?: boolean; // omitted: left as it is
    changed_by: string;
  }) => request<RoutingSettings>('/settings/route-priority', json('PUT', body)),
  transitTables: () => request<TransitTables>('/settings/transit-tables'),
  setTransitTableValid: (importId: number, valid: boolean, changedBy: string) =>
    request<TransitTables>(
      `/settings/transit-tables/${importId}`,
      json('POST', { valid, changed_by: changedBy }),
    ),

  attachmentPreview: (id: number, sheet?: string | null) =>
    request<AttachmentPreview>(
      `/attachments/${id}/preview${sheet ? `?sheet=${encodeURIComponent(sheet)}` : ''}`,
    ),
};
