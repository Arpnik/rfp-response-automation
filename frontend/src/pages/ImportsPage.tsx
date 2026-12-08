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
  const config = useQuery({ queryKey: ['config'], queryFn: api.config });
  const maxMb = config.data?.max_file_mb ?? 25;
  const tooBig = !!file && file.size > maxMb * 1024 * 1024;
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
        <Field
          label="File"
          hint={`A table as CSV, Excel, Word (.docx), PDF, or delimited .txt, up to ${maxMb} MB. With several sheets or tables you'll pick one next. For RFP lanes, a file with no table (e.g. a letter) is read by Claude and you confirm the lanes.`}
        >
          <input
            type="file"
            accept=".csv,.txt,.xlsx,.xlsm,.xls,.docx,.pdf"
            className="block w-full text-sm file:mr-3 file:rounded-md file:border-0 file:bg-slate-100 file:px-3 file:py-1.5 file:text-sm"
            onChange={(e) => setFile(e.target.files?.[0] ?? null)}
          />
        </Field>
        {tooBig && (
          <p role="alert" className="text-xs font-medium text-red-600">
            This file is {(file.size / 1024 / 1024).toFixed(1)} MB; the limit is {maxMb} MB. Choose a smaller
            file.
          </p>
        )}
        <ErrorBox error={m.error} />
        <Button variant="primary" disabled={!file || tooBig} busy={m.isPending} onClick={() => m.mutate()}>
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
      {j.status === 'needs_mapping_review' && j.source_text != null && (
        <HumanActionBanner
          title={
            j.extraction?.merged
              ? 'Lanes found outside the table: check them'
              : j.extraction?.cannot_parse
                ? 'Claude could not read the lanes: enter them'
                : 'Check the lanes Claude read'
          }
        >
          {j.extraction?.merged
            ? `The table has ${j.extraction.table_lanes ?? 0} lane(s), and the email or attachment text names ${j.extraction.extra_lanes ?? 0} more (marked "from text"). Compare them with the text, fix or fill in anything missing, then confirm all of them.`
            : j.extraction?.cannot_parse
              ? "This file has no table and Claude couldn't find lanes in its text. Enter them from the text below, or reject the file."
              : 'This file has no table, so Claude read the lanes from its text. Compare them with the text, fix or fill in anything missing, then confirm.'}
        </HumanActionBanner>
      )}
      {j.status === 'needs_mapping_review' && j.source_text == null && (
        <HumanActionBanner
          title={j.headers.length ? 'Confirm or correct the column mapping' : 'No table found in this file'}
        >
          {j.headers.length
            ? 'Some columns were matched with low confidence, or a required field is missing.'
            : 'There are no columns to map. Reject the file below and upload a table instead.'}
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
        {j.source_text != null ? (
          <TextLanes key={j.status} job={j} />
        ) : j.status === 'needs_sheet' ? (
          <SheetChooser job={j} />
        ) : (
          j.headers.length > 0 && <MappingEditor key={j.status + j.sheet_name} job={j} />
        )}
        {j.status === 'needs_mapping_review' && j.headers.length === 0 && <NoTable job={j} />}
      </Card>
      {j.validation_errors.length > 0 && j.source_text == null && (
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

const LANE_COLUMNS: { field: string; label: string }[] = [
  { field: 'origin', label: 'Origin' },
  { field: 'destination', label: 'Dest.' },
  { field: 'tons', label: 'Tons' },
  { field: 'max_transit_days', label: 'Days' },
  { field: 'requirements_text', label: 'Special requirements' },
];

type LaneDraft = Record<string, string>;

/** Lanes Claude read from text with no table: the text beside an editable lane table to confirm or correct. */
function TextLanes({ job }: { job: ImportJob }) {
  const { reviewer } = useReviewer();
  const qc = useQueryClient();
  const editable = job.status === 'needs_mapping_review';
  const emptyLane = (): LaneDraft => Object.fromEntries(LANE_COLUMNS.map((c) => [c.field, '']));
  const [rows, setRows] = useState<LaneDraft[]>(() => {
    const read = job.sample_rows.map((r) =>
      Object.fromEntries(job.headers.map((h, i) => [h, r[i] == null ? '' : String(r[i] as string | number)])),
    );
    return read.length || !editable ? read : [emptyLane()]; // nothing read: start with one blank lane
  });
  const m = useMutation({
    mutationFn: (reject: boolean) =>
      api.mappingDecision(job.id, { reviewer, reject, rows: reject ? undefined : rows }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['imports'] }),
  });
  const set = (i: number, field: string, value: string) =>
    setRows((rs) => rs.map((r, j) => (j === i ? { ...r, [field]: value } : r)));
  const blank = (v: string | undefined) => !v || !v.trim();
  const x = job.extraction;
  return (
    <div className="mt-3 space-y-3 text-sm">
      {x && (
        <p
          className={`rounded-md border px-3 py-2 ${
            x.cannot_parse
              ? 'border-amber-300 bg-amber-50 text-amber-900'
              : 'border-slate-200 bg-slate-50 text-slate-700'
          }`}
        >
          <b>
            {x.cannot_parse
              ? 'Claude could not read the lanes. '
              : x.auto_accepted
                ? 'Used automatically (auto mode). '
                : 'Claude: '}
          </b>
          {x.reason} {!x.cannot_parse && <Confidence value={x.confidence} threshold={job.threshold_used} />}
        </p>
      )}
      <div className="space-y-3">
        <div>
          <div className="mb-1 text-xs font-medium text-slate-500">Text of {job.file_name}</div>
          <pre className="max-h-60 overflow-auto whitespace-pre-wrap rounded-md border border-slate-200 bg-slate-50 p-2 text-xs">
            {job.source_text || '(no text could be read from this file; open the original email or file)'}
          </pre>
        </div>
        <div>
          <div className="mb-1 flex items-baseline justify-between text-xs">
            <span className="font-medium text-slate-500">Lanes ({rows.length})</span>
            {editable && (
              <span className="text-slate-400">
                Click a cell to edit. Red cells are missing a required value.
              </span>
            )}
          </div>
          <div className="overflow-x-auto rounded-md border border-slate-300">
            <table className="w-full table-fixed border-collapse text-left text-xs">
              <colgroup>
                <col className="w-12" />
                <col className="w-[60px]" />
                <col className="w-[60px]" />
                <col className="w-[64px]" />
                <col className="w-[64px]" />
                <col />
                {editable && <col className="w-8" />}
              </colgroup>
              <thead className="bg-slate-100 text-slate-600">
                <tr>
                  <th className="border-b border-slate-300 px-2 py-1.5 text-center font-medium">#</th>
                  {LANE_COLUMNS.map((c) => (
                    <th
                      key={c.field}
                      className="whitespace-nowrap border-b border-l border-slate-300 px-2 py-1.5 font-medium"
                    >
                      {c.label}
                      {c.field !== 'requirements_text' && editable && (
                        <span className="text-red-500"> *</span>
                      )}
                    </th>
                  ))}
                  {editable && <th className="border-b border-l border-slate-300" />}
                </tr>
              </thead>
              <tbody>
                {rows.map((r, i) => (
                  <tr key={i} className="border-b border-slate-200 last:border-b-0 even:bg-slate-50/60">
                    <td className="px-2 py-1 text-center align-top text-slate-400">
                      {i + 1}
                      {x?.lane_sources?.[i] === 'text' && (
                        <span
                          title="Not in the table: read from the email or attachment text"
                          className="mt-0.5 block rounded bg-violet-100 px-0.5 text-[9px] leading-tight font-medium text-violet-700"
                        >
                          from text
                        </span>
                      )}
                    </td>
                    {LANE_COLUMNS.map((c) => {
                      const missing = blank(r[c.field]) && c.field !== 'requirements_text';
                      const numeric = c.field === 'tons' || c.field === 'max_transit_days';
                      const cell = `block w-full bg-transparent px-2 py-1.5 outline-none focus:bg-white focus:ring-2 focus:ring-inset focus:ring-blue-500 ${
                        numeric ? 'text-right tabular-nums' : ''
                      } ${c.field === 'origin' || c.field === 'destination' ? 'uppercase' : ''}`;
                      return (
                        <td
                          key={c.field}
                          className={`border-l border-slate-200 p-0 align-top ${editable && missing ? 'bg-red-50' : ''}`}
                        >
                          {!editable ? (
                            <div className={`${cell} whitespace-pre-wrap`}>{r[c.field]}</div>
                          ) : c.field === 'requirements_text' ? (
                            <textarea
                              aria-label={`Lane ${i + 1} ${c.label}`}
                              rows={1}
                              className={`${cell} resize-none [field-sizing:content]`}
                              value={r[c.field] ?? ''}
                              placeholder="none"
                              onChange={(e) => set(i, c.field, e.target.value)}
                            />
                          ) : (
                            <input
                              aria-label={`Lane ${i + 1} ${c.label}`}
                              inputMode={numeric ? 'decimal' : undefined}
                              maxLength={c.field === 'origin' || c.field === 'destination' ? 3 : undefined}
                              className={cell}
                              value={r[c.field] ?? ''}
                              onChange={(e) =>
                                set(
                                  i,
                                  c.field,
                                  c.field === 'origin' || c.field === 'destination'
                                    ? e.target.value.toUpperCase()
                                    : e.target.value,
                                )
                              }
                            />
                          )}
                        </td>
                      );
                    })}
                    {editable && (
                      <td className="border-l border-slate-200 text-center align-top">
                        <button
                          className="px-1 py-1.5 text-slate-400 hover:text-red-600"
                          aria-label={`Remove lane ${i + 1}`}
                          title="Remove lane"
                          onClick={() => setRows((rs) => rs.filter((_, j) => j !== i))}
                        >
                          ✕
                        </button>
                      </td>
                    )}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {editable && (
            <button
              className="mt-2 text-xs text-blue-600 hover:underline"
              onClick={() => setRows((rs) => [...rs, emptyLane()])}
            >
              + Add lane
            </button>
          )}
        </div>
      </div>
      {editable && (
        <>
          <ErrorBox error={m.error} />
          <div className="flex gap-2">
            <Button
              variant="primary"
              busy={m.isPending && m.variables === false}
              disabled={rows.length === 0}
              onClick={() => m.mutate(false)}
            >
              Confirm lanes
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

/** An import with nothing to map (e.g. a letter with no table): say so, and let the reviewer reject it. */
function NoTable({ job }: { job: ImportJob }) {
  const { reviewer } = useReviewer();
  const qc = useQueryClient();
  const m = useMutation({
    mutationFn: () => api.mappingDecision(job.id, { reviewer, mapping: null, reject: true }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['imports'] }),
  });
  return (
    <div className="mt-3 space-y-2 text-sm">
      <p className="rounded-md border border-amber-300 bg-amber-50 px-3 py-2 text-amber-900">
        No table was found in this file, so there are no columns to map. Reject it, then upload the lanes as a
        table (CSV, Excel, a delimited .txt, or a table in Word/PDF). A written request with no table goes in
        the <b>Shipper's request</b> box when you start the RFP.
      </p>
      <ErrorBox error={m.error} />
      <Button variant="danger" busy={m.isPending} onClick={() => m.mutate()}>
        Reject file
      </Button>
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
  const [request, setRequest] = useState(job.source_text ?? ''); // a letter's text is the shipper's request
  const m = useMutation({
    mutationFn: () =>
      api.startRfp({
        import_job_id: job.id,
        sender_address: sender,
        sender_name: name || undefined,
        subject,
        notes: request.trim() || undefined,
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
        <div className="sm:col-span-2">
          <Field
            label="Shipper's request (email text)"
            hint="Paste the shipper's email or request letter. It is read for each lane's special requirements when the file has no requirements column."
          >
            <textarea
              className={`${inputCls} min-h-28`}
              value={request}
              onChange={(e) => setRequest(e.target.value)}
              placeholder="e.g. MEX to CDG: dangerous goods on every leg. FRA to MEX: the pieces are oversized."
            />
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
