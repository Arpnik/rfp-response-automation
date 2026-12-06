import { useQuery } from '@tanstack/react-query';
import { useState } from 'react';
import { Link } from 'react-router-dom';
import { API, api } from '../api/client';
import type { Attachment } from '../api/types';
import { ErrorBox, Loading } from './ui';

const TABLE_SUFFIXES = ['.csv', '.xlsx', '.xlsm', '.xls'];
// Must match INLINE_TYPES in backend/app/routes/inbox.py; anything else only downloads.
const INLINE_TYPES = [
  'application/pdf',
  'image/png',
  'image/jpeg',
  'image/gif',
  'image/webp',
  'text/plain',
  'text/csv',
];

function viewMode(a: Attachment): 'table' | 'tab' | null {
  const name = a.file_name.toLowerCase();
  if (TABLE_SUFFIXES.some((s) => name.endsWith(s))) return 'table';
  const ctype = (a.content_type ?? '').split(';')[0].trim().toLowerCase();
  return INLINE_TYPES.includes(ctype) ? 'tab' : null;
}

function fileIcon(a: Attachment): string {
  const name = a.file_name.toLowerCase();
  if (TABLE_SUFFIXES.some((s) => name.endsWith(s))) return '📊';
  if (name.endsWith('.pdf')) return '📄';
  if ((a.content_type ?? '').startsWith('image/')) return '🖼';
  return '📎';
}

/** An email's attachments: CSV/Excel preview in place, PDF/images open in a tab, everything downloads. */
export function Attachments({ items, compact = false }: { items: Attachment[]; compact?: boolean }) {
  const [open, setOpen] = useState<number | null>(null);
  if (!items.length) return null;
  return (
    <div className={compact ? 'space-y-1.5' : 'space-y-2'}>
      <ul className="flex flex-wrap gap-2">
        {items.map((a) => {
          const mode = viewMode(a);
          const active = open === a.id;
          return (
            <li
              key={a.id}
              className={`flex items-center gap-2 rounded-md border px-2 py-1 text-xs ${
                active ? 'border-blue-300 bg-blue-50' : 'border-slate-200 bg-white'
              }`}
            >
              <span className="max-w-[16rem] truncate font-medium text-slate-700" title={a.file_name}>
                {fileIcon(a)} {a.file_name}
              </span>
              {mode === 'table' && (
                <button
                  className="text-blue-600 hover:underline"
                  onClick={() => setOpen(active ? null : a.id)}
                >
                  {active ? 'Hide' : 'View'}
                </button>
              )}
              {mode === 'tab' && (
                <a
                  className="text-blue-600 hover:underline"
                  href={`${API}/attachments/${a.id}?inline=1`}
                  target="_blank"
                  rel="noreferrer"
                >
                  View ↗
                </a>
              )}
              <a className="text-blue-600 hover:underline" href={`${API}/attachments/${a.id}`} download>
                Download
              </a>
              {a.import_job_id && (
                <Link className="text-slate-500 hover:underline" to={`/imports/${a.import_job_id}`}>
                  import #{a.import_job_id}
                </Link>
              )}
            </li>
          );
        })}
      </ul>
      {open != null && <TablePreview id={open} />}
    </div>
  );
}

function TablePreview({ id }: { id: number }) {
  const [sheet, setSheet] = useState<string | null>(null);
  const q = useQuery({
    queryKey: ['attachment-preview', id, sheet],
    queryFn: () => api.attachmentPreview(id, sheet),
  });
  if (q.isLoading) return <Loading />;
  if (q.error) return <ErrorBox error={q.error} />;
  const p = q.data;
  if (!p) return null;
  return (
    <div className="overflow-hidden rounded-md border border-slate-200 bg-white">
      {p.sheets.length > 1 && (
        <div className="flex flex-wrap gap-1 border-b border-slate-200 bg-slate-50 px-2 pt-1.5">
          {p.sheets.map((s) => (
            <button
              key={s}
              onClick={() => setSheet(s)}
              className={`rounded-t px-2 py-1 text-xs ${
                s === p.sheet
                  ? 'border border-b-0 border-slate-200 bg-white font-medium text-slate-800'
                  : 'text-slate-500 hover:text-slate-800'
              }`}
            >
              {s}
            </button>
          ))}
        </div>
      )}
      <div className="max-h-80 overflow-auto">
        <table className="min-w-full text-xs">
          <thead className="sticky top-0 bg-slate-100 text-left text-slate-600">
            <tr>
              <th className="px-2 py-1 font-medium text-slate-400">#</th>
              {p.headers.map((h, i) => (
                <th key={i} className="whitespace-nowrap px-2 py-1 font-medium">
                  {h}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {p.rows.map((r, i) => (
              <tr key={i} className="border-t border-slate-100">
                <td className="px-2 py-1 text-slate-400">{i + 2}</td>
                {r.map((v, j) => (
                  <td key={j} className="max-w-xs truncate px-2 py-1 text-slate-700" title={String(v ?? '')}>
                    {v == null ? '' : String(v)}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="border-t border-slate-100 px-2 py-1 text-[11px] text-slate-500">
        {p.total_rows > p.rows.length
          ? `Showing the first ${p.rows.length} of ${p.total_rows} rows. Download the file to see all.`
          : `${p.total_rows} row${p.total_rows === 1 ? '' : 's'}`}
        {p.sheet && ` · sheet "${p.sheet}"`}
      </div>
    </div>
  );
}
