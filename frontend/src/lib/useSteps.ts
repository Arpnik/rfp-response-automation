import { useQuery } from '@tanstack/react-query';
import { useMemo, useState } from 'react';
import { api } from '../api/client';
import type { AgentStep } from '../api/types';
import { mergeStep } from './format';
import { useLiveEvents } from './live';

export interface StepFilter {
  thread_ref?: string;
  lane_ref?: string;
  node?: string;
  status?: string;
}

function matches(s: AgentStep, f: StepFilter) {
  return (
    (!f.thread_ref || s.thread_ref === f.thread_ref) &&
    (!f.lane_ref || s.lane_ref === f.lane_ref) &&
    (!f.node || s.node === f.node) &&
    (!f.status || s.status === f.status)
  );
}

/** Steps for a filter: loaded once over HTTP, then kept live from the WebSocket. */
export function useSteps(filter: StepFilter, limit = 300) {
  const key = JSON.stringify(filter);
  const q = useQuery({
    queryKey: ['steps', key],
    queryFn: () => api.steps({ ...filter, limit: String(limit) }),
    staleTime: Infinity,
  });
  const [live, setLive] = useState<{ key: string; items: AgentStep[] }>({ key, items: [] });
  useLiveEvents((e) => {
    if (e.type === 'agent_step' && matches(e.step, filter)) {
      setLive((prev) => ({ key, items: mergeStep(prev.key === key ? prev.items : [], e.step) }));
    }
  });
  const items = useMemo(() => {
    let out = q.data?.items ?? [];
    for (const s of live.key === key ? live.items : []) out = mergeStep(out, s, limit);
    return out;
  }, [q.data, live, key, limit]);
  return { items, isLoading: q.isLoading, error: q.error };
}
