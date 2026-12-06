import { createContext, useCallback, useContext, useState, type ReactNode } from 'react';

/**
 * The Orchestration panel: what it is focused on (the RFP being viewed and, optionally, one lane), and
 * whether it is expanded on the right or collapsed to a summary bar at the bottom (remembered).
 */
interface PanelState {
  rfpRef: string | null;
  laneRef: string | null;
  setFocus: (rfpRef: string | null, laneRef?: string | null) => void;
  expanded: boolean;
  setExpanded: (v: boolean) => void;
}

const KEY = 'rfp.panel';

const Ctx = createContext<PanelState>({
  rfpRef: null,
  laneRef: null,
  setFocus: () => {},
  expanded: true,
  setExpanded: () => {},
});

export function PanelProvider({ children }: { children: ReactNode }) {
  const [rfpRef, setRfp] = useState<string | null>(null);
  const [laneRef, setLane] = useState<string | null>(null);
  // 'closed' was the old value for the hidden panel; treat it as collapsed.
  const [expanded, setExpandedState] = useState(
    () => !['collapsed', 'closed'].includes(localStorage.getItem(KEY) ?? ''),
  );
  // Stable across renders: pages call setFocus from effects that list it as a dependency. A new function
  // on every render re-ran those effects after each change, which reset the focus (and dropped a picked lane).
  const setFocus = useCallback((r: string | null, l: string | null = null) => {
    setRfp(r);
    setLane(l);
  }, []);
  const setExpanded = useCallback((v: boolean) => {
    setExpandedState(v);
    localStorage.setItem(KEY, v ? 'expanded' : 'collapsed');
  }, []);
  return <Ctx.Provider value={{ rfpRef, laneRef, setFocus, expanded, setExpanded }}>{children}</Ctx.Provider>;
}

// eslint-disable-next-line react-refresh/only-export-components
export const usePanel = () => useContext(Ctx);
