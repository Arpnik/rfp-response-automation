import type { ProgressStage } from '../../api/types';
import { LOOP_NOUN, STATUS_LOOK } from './status';

/** The default view: one card per stage, left to right. Header shows the stage; the body its status and summary. */
export function StagePipeline({
  stages,
  current,
  onSelect,
}: {
  stages: ProgressStage[];
  current: string | null;
  onSelect: (key: string) => void;
}) {
  return (
    <ol className="flex w-full flex-wrap items-stretch gap-y-2 pb-1">
      {stages.map((st, i) => {
        const look = STATUS_LOOK[st.status];
        return (
          <li key={st.key} className="flex min-w-[132px] max-w-[220px] flex-1 basis-[132px] items-stretch">
            {i > 0 && (
              <span
                aria-hidden
                className="flex w-4 shrink-0 items-center justify-center font-bold text-slate-900"
              >
                →
              </span>
            )}
            <button
              onClick={() => onSelect(st.key)}
              title={`${st.label}: ${look.label}${st.blocker ? ` — ${st.blocker}` : ''}${st.error ? ` — ${st.error}` : ''}`}
              className={`flex min-w-0 flex-1 flex-col overflow-hidden rounded-lg border-2 bg-white text-left transition hover:shadow-md ${look.box
                .split(' ')
                .filter((c) => c.startsWith('border') || c.startsWith('ring') || c === 'animate-pulse')
                .join(
                  ' ',
                )} ${st.key === current ? 'outline outline-2 outline-offset-2 outline-slate-500' : ''}`}
            >
              <span
                className={`flex items-start gap-1 px-2 py-1.5 text-xs leading-tight font-semibold ${look.head} ${look.text}`}
              >
                <span aria-hidden>{look.icon}</span>
                <span className="[overflow-wrap:anywhere]">{st.label}</span>
              </span>
              <span className="flex flex-1 flex-col gap-1 bg-white px-2 py-1.5">
                <span
                  className={`w-fit rounded-full px-1.5 py-0.5 text-[10px] font-semibold ring-1 ring-inset ${look.pill}`}
                >
                  {look.label}
                </span>
                {st.summary && (
                  <span className="break-words text-[11px] leading-snug text-slate-600">{st.summary}</span>
                )}
                {st.loops > 0 && (
                  <span className="w-fit rounded bg-slate-50 px-1 text-[10px] text-slate-600 ring-1 ring-slate-200">
                    ↻ {st.loops} {LOOP_NOUN[st.key] ?? 'loop'}
                    {st.loops > 1 ? 's' : ''}
                  </span>
                )}
              </span>
            </button>
          </li>
        );
      })}
    </ol>
  );
}
