import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useEffect, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { api } from '../api/client';
import type { ImportJob } from '../api/types';
import {
  Badge,
  Button,
  Card,
  Confidence,
  Empty,
  ErrorBox,
  Field,
  HumanActionBanner,
  inputCls,
  Loading,
  StatusBadge,
} from '../components/ui';
import { formatTime, humanize } from '../lib/format';
import { usePanel } from '../lib/panel';
import { useReviewer } from '../lib/reviewer';
import { Combobox } from '../components/Combobox';

const DATASETS = [
  { value: 'transit_table', label: 'Transit table (flights)' },
  { value: 'rfp_lanes', label: 'RFP lanes (start a quote)' },
  { value: 'pricing_reply', label: 'Pricing reply sheet' },
];

const LIST_FILTERS = [
  { value: '', label: 'All' },
  { value: 'transit_table', label: 'Transit' },
  { value: 'rfp_lanes', label: 'RFP' },
] as const;

/** Where the file came from: attached to an email the app received, or uploaded on this page. */
function SourceBadge({ source }: { source: string }) {
  return source === 'email_attachment' ? (
    <Badge tone="violet">From email</Badge>
  ) : (
    <Badge tone="blue">Uploaded in UI</Badge>
  );
}

export function ImportsPage() {
  const { importId } = useParams();
  const { setFocus } = usePanel();
  useEffect(() => setFocus(null), [setFocus]);
  const list = useQuery({ queryKey: ['imports'], queryFn: api.imports });
  const [filter, setFilter] = useState<(typeof LIST_FILTERS)[number]['value']>('');
  const shown = list.data?.filter((j) => !filter || j.dataset === filter) ?? [];

  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-lg font-semibold">Imports</h1>
        <p className="text-sm text-slate-500">
          Upload a transit table, or an RFP lane sheet. Columns are matched to the app's fields; anything
          uncertain waits for your review. Each transit table is added to the routing graph alongside the
          earlier ones (for the same airport pair, the newest file wins); invalidate old ones in Settings.
        </p>
      </div>
      <div className="grid gap-4 xl:grid-cols-[minmax(0,2fr)_minmax(0,3fr)]">
        <div className="space-y-4">
          <UploadCard />
          <Card
            title="Recent imports"
            actions={
              <div className="flex rounded-full bg-slate-100 p-0.5 text-xs" role="tablist">
                {LIST_FILTERS.map((f) => (
                  <button
                    key={f.value}
                    type="button"
                    role="tab"
                    aria-selected={filter === f.value}
                    onClick={() => setFilter(f.value)}
                    className={`rounded-full px-2.5 py-0.5 transition-colors ${
                      filter === f.value
                        ? 'bg-white font-medium text-slate-900 shadow-sm'
                        : 'text-slate-500 hover:text-slate-800'
                    }`}
                  >
                    {f.label}{' '}
                    <span className="text-slate-400">
                      {list.data?.filter((j) => !f.value || j.dataset === f.value).length ?? 0}
                    </span>
                  </button>
                ))}
              </div>
            }
          >
            {list.isLoading ? (
              <Loading />
            ) : !shown.length ? (
              <Empty>{list.data?.length ? 'No imports of this kind yet.' : 'No imports yet.'}</Empty>
            ) : (
              <ul className="-m-4 divide-y divide-slate-100">
                {shown.map((j) => (
                  <li key={j.id}>
                    <Link
                      to={`/imports/${j.id}`}
                      className={`flex items-center justify-between gap-2 px-4 py-2 text-sm hover:bg-slate-50 ${String(j.id) === importId ? 'bg-blue-50' : ''}`}
                    >
                      <div className="min-w-0">
                        <div className="truncate font-medium">{j.file_name}</div>
                        <div className="text-xs text-slate-500">
                          #{j.id} · {humanize(j.dataset)} · {j.valid_row_count}/{j.row_count} rows ·{' '}
                          {formatTime(j.created_at)}
                        </div>
                      </div>
                      <div className="flex shrink-0 items-center gap-1.5">
                        <SourceBadge source={j.source} />
                        <StatusBadge status={j.status} />
                      </div>
                    </Link>
                  </li>
                ))}
              </ul>
            )}
          </Card>
        </div>
        {importId ? (
          <ImportDetail id={Number(importId)} />
        ) : (
          <Card>
            <Empty>Select an import to review it.</Empty>
          </Card>
        )}
      </div>
    </div>
  );
}

function UploadCard() {
  const { reviewer } = useReviewer();
  const qc = useQueryClient();
  const nav = useNavigate();
  const [file, setFile] = useState<File | null>(null);
  const [dataset, setDataset] = useState('transit_table');
  const m = useMutation({
    mutationFn: () => api.upload(file!, dataset, null, reviewer),
    onSuccess: (job) => {
      qc.invalidateQueries({ queryKey: ['imports'] });
      qc.invalidateQueries({ queryKey: ['config'] });
      nav(`/imports/${job.id}`);
    },
  });
  return (
    <Card title="Upload a file">
      <div className="space-y-3">
        <Field label="What is it?">
          <Combobox
            value={dataset}
            onChange={setDataset}
            options={DATASETS.map((d) => ({ value: d.value, label: d.label }))}
          />
        </Field>
        <Field label="File" hint="CSV or Excel. For a workbook with several sheets you'll pick one next.">
          <input
            type="file"
            accept=".csv,.xlsx,.xlsm,.xls"
            className="block w-full text-sm file:mr-3 file:rounded-md file:border-0 file:bg-slate-100 file:px-3 file:py-1.5 file:text-sm"
            onChange={(e) => setFile(e.target.files?.[0] ?? null)}
          />
        </Field>
        <ErrorBox error={m.error} />
        <Button variant="primary" disabled={!file} busy={m.isPending} onClick={() => m.mutate()}>
          Upload
        </Button>
      </div>
    </Card>
  );
}

function ImportDetail({ id }: { id: number }) {
  const q = useQuery({ queryKey: ['imports', id], queryFn: () => api.importJob(id) });
  if (q.isLoading)
    return (
      <Card>
        <Loading />
      </Card>
    );
  if (!q.data) return <ErrorBox error={q.error} />;
  const j = q.data;
  return (
    <div className="space-y-4">
      {j.status === 'needs_sheet' && <HumanActionBanner title="Pick the sheet that holds the table" />}
      {j.status === 'needs_mapping_review' && (
        <HumanActionBanner title="Confirm or correct the column mapping">
          Some columns were matched with low confidence, or a required field is missing.
        </HumanActionBanner>
      )}
      <Card
        title={
          <span className="flex items-center gap-2">
            {j.file_name} <StatusBadge status={j.status} />
          </span>
        }
        actions={
          j.rfp_ref ? (
            <Link className="text-xs text-blue-600 hover:underline" to={`/rfps/${j.rfp_ref}`}>
              Open {j.rfp_ref} →
            </Link>
          ) : null
        }
      >
        <div className="text-sm text-slate-600">
          {humanize(j.dataset)} · source {j.source}
          {j.sheet_name && ` · sheet "${j.sheet_name}"`} · {j.valid_row_count} of {j.row_count} rows valid
          {j.flights_loaded != null && ` · ${j.flights_loaded} flights added to the routing graph`}
        </div>
        {j.status === 'needs_sheet' ? (
          <SheetChooser job={j} />
        ) : (
          j.headers.length > 0 && <MappingEditor key={j.status + j.sheet_name} job={j} />
        )}
      </Card>
      {j.validation_errors.length > 0 && (
        <Card title={`Rows that failed validation (${j.validation_errors.length})`}>
          <table className="w-full text-left text-xs">
            <thead className="text-slate-500">
              <tr>
                <th className="py-1">Row</th>
                <th>Field</th>
                <th>Value</th>
                <th>Problem</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {j.validation_errors.slice(0, 50).map((e, i) => (
                <tr key={i}>
                  <td className="py-1">{e.source_row}</td>
                  <td>{e.field}</td>
                  <td className="font-mono">{e.value}</td>
                  <td>{e.reason}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
      )}
      {j.dataset === 'rfp_lanes' && j.status === 'mapped' && !j.rfp_ref && <StartRfp job={j} />}
    </div>
  );
}

function SheetChooser({ job }: { job: ImportJob }) {
  const { reviewer } = useReviewer();
  const qc = useQueryClient();
  const m = useMutation({
    mutationFn: (sheet: string) => api.mappingDecision(job.id, { reviewer, sheet }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['imports'] }),
  });
  return (
    <div className="mt-3 space-y-2">
      <div className="flex flex-wrap gap-2">
        {job.available_sheets.map((s) => (
          <Button key={s} busy={m.isPending && m.variables === s} onClick={() => m.mutate(s)}>
            {s}
          </Button>
        ))}
      </div>
      <ErrorBox error={m.error} />
    </div>
  );
}

function MappingEditor({ job }: { job: ImportJob }) {
  const { reviewer } = useReviewer();
  const qc = useQueryClient();
  const [mapping, setMapping] = useState<Record<string, string | null>>(() =>
    Object.fromEntries(job.headers.map((h) => [h, job.mapping[h] ?? null])),
  );
  const editable = job.status === 'needs_mapping_review';
  const m = useMutation({
    mutationFn: (reject: boolean) =>
      api.mappingDecision(job.id, { reviewer, mapping: reject ? null : mapping, reject }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['imports'] });
      qc.invalidateQueries({ queryKey: ['config'] });
      qc.invalidateQueries({ queryKey: ['rfps'] });
    },
  });
  const used = Object.values(mapping).filter(Boolean);
  const dupes = used.filter((v, i) => used.indexOf(v) !== i);
  return (
    <div className="mt-3 space-y-3">
      <div className="overflow-x-auto">
        <table className="w-full text-left text-sm">
          <thead className="text-xs text-slate-500">
            <tr>
              <th className="py-1.5 pr-3">Column in file</th>
              <th className="pr-3">App field</th>
              <th className="pr-3">How</th>
              <th>Why</th>
              <th className="pl-3">Sample</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100 align-top">
            {job.headers.map((h, col) => (
              <tr key={h}>
                <td className="py-1.5 pr-3 font-medium">{h}</td>
                <td className="pr-3">
                  {editable ? (
                    <Combobox
                      invalid={dupes.includes(mapping[h] ?? '')}
                      value={mapping[h] ?? ''}
                      onChange={(v) => setMapping({ ...mapping, [h]: v || null })}
                      aria-label={`Field for column ${h}`}
                      options={[
                        { value: '', label: '(ignore column)' },
                        ...job.canonical_fields.map((f) => ({ value: f, label: f })),
                      ]}
                    />
                  ) : (
                    <span className="font-mono text-xs">{job.mapping[h] ?? '—'}</span>
                  )}
                </td>
                <td className="whitespace-nowrap pr-3">
                  {job.mapping_methods[h] && <Badge>{job.mapping_methods[h]}</Badge>}{' '}
                  <Confidence value={job.mapping_confidence[h] ?? null} threshold={job.threshold_used} />
                </td>
                <td className="max-w-xs text-xs text-slate-500">{job.mapping_reasoning[h]}</td>
                <td className="max-w-[160px] truncate pl-3 text-xs text-slate-500">
                  {job.sample_rows
                    .slice(0, 2)
                    .map((r) => String(r[col] ?? ''))
                    .join(' | ')}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {editable && (
        <>
          {dupes.length > 0 && (
            <ErrorBox error={`Each field can be used once: ${[...new Set(dupes)].join(', ')}`} />
          )}
          <ErrorBox error={m.error} />
          <div className="flex gap-2">
            <Button
              variant="primary"
              busy={m.isPending && m.variables === false}
              disabled={dupes.length > 0}
              onClick={() => m.mutate(false)}
            >
              Confirm mapping
            </Button>
            <Button
              variant="danger"
              busy={m.isPending && m.variables === true}
              onClick={() => m.mutate(true)}
            >
              Reject file
            </Button>
          </div>
        </>
      )}
    </div>
  );
}

function StartRfp({ job }: { job: ImportJob }) {
  const nav = useNavigate();
  const [sender, setSender] = useState('');
  const [name, setName] = useState('');
  const [subject, setSubject] = useState(`RFP from ${job.file_name}`);
  const m = useMutation({
    mutationFn: () =>
      api.startRfp({
        import_job_id: job.id,
        sender_address: sender,
        sender_name: name || undefined,
        subject,
      }),
    onSuccess: (rfp) => nav(`/rfps/${rfp.rfp_ref}`),
  });
  return (
    <Card title="Start an RFP from this file">
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="Shipper email" hint="Quotes are only ever sent to an approved shipper address.">
          <input
            className={inputCls}
            type="email"
            value={sender}
            onChange={(e) => setSender(e.target.value)}
          />
        </Field>
        <Field label="Contact name">
          <input className={inputCls} value={name} onChange={(e) => setName(e.target.value)} />
        </Field>
        <div className="sm:col-span-2">
          <Field label="Subject">
            <input className={inputCls} value={subject} onChange={(e) => setSubject(e.target.value)} />
          </Field>
        </div>
      </div>
      <ErrorBox error={m.error} />
      <div className="mt-3">
        <Button
          variant="primary"
          disabled={!sender.includes('@')}
          busy={m.isPending}
          onClick={() => m.mutate()}
        >
          Start RFP
        </Button>
      </div>
    </Card>
  );
}
