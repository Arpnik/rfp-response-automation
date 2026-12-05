import { useQueryClient } from '@tanstack/react-query';
import { createContext, useContext, useEffect, useRef, type ReactNode } from 'react';
import type { WsEvent } from '../api/types';
import { useChannel } from '../api/ws';

type Listener = (e: WsEvent) => void;
const Ctx = createContext<{ subscribe: (fn: Listener) => () => void }>({ subscribe: () => () => {} });

/**
 * One WebSocket to the backend's 'all' channel. Every event refreshes the affected queries
 * (batched), and components can subscribe for the raw events (the Orchestration panel does).
 */
export function LiveProvider({ children }: { children: ReactNode }) {
  const qc = useQueryClient();
  const listeners = useRef(new Set<Listener>());
  const pending = useRef(new Set<string>());
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);

  useEffect(() => () => clearTimeout(timer.current), []);

  const invalidate = (keys: string[]) => {
    keys.forEach((k) => pending.current.add(k));
    if (timer.current) return;
    timer.current = setTimeout(() => {
      timer.current = undefined;
      const batch = [...pending.current];
      pending.current.clear();
      batch.forEach((k) => qc.invalidateQueries({ queryKey: JSON.parse(k) }));
    }, 400);
  };

  useChannel('/steps/ws', (e) => {
    listeners.current.forEach((fn) => fn(e));
    if (e.type === 'agent_step') {
      const ref = e.step.thread_ref;
      const keys = [['rfps'], ['config'], ['imports']];
      if (ref && ref !== 'inbox') keys.push(['rfp', ref]);
      if (e.step.email_message_id || ref === 'inbox') keys.push(['inbox']);
      invalidate(keys.map((k) => JSON.stringify(k)));
    } else {
      invalidate([JSON.stringify(['inbox']), JSON.stringify(['email', e.change.email_message_id])]);
    }
  });

  const subscribe = (fn: Listener) => {
    listeners.current.add(fn);
    return () => {
      listeners.current.delete(fn);
    };
  };
  return <Ctx.Provider value={{ subscribe }}>{children}</Ctx.Provider>;
}

// eslint-disable-next-line react-refresh/only-export-components
export function useLiveEvents(fn: Listener) {
  const { subscribe } = useContext(Ctx);
  const ref = useRef(fn);
  useEffect(() => {
    ref.current = fn;
  });
  useEffect(() => subscribe((e) => ref.current(e)), [subscribe]);
}
