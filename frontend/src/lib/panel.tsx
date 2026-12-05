import { createContext, useContext, useState, type ReactNode } from 'react';

/** What the docked Orchestration panel is focused on: the RFP being viewed and, optionally, one lane. */
interface PanelState {
  rfpRef: string | null;
  laneRef: string | null;
  setFocus: (rfpRef: string | null, laneRef?: string | null) => void;
  open: boolean;
  setOpen: (v: boolean) => void;
}

const Ctx = createContext<PanelState>({
  rfpRef: null,
  laneRef: null,
  setFocus: () => {},
  open: true,
  setOpen: () => {},
});

export function PanelProvider({ children }: { children: ReactNode }) {
  const [rfpRef, setRfp] = useState<string | null>(null);
  const [laneRef, setLane] = useState<string | null>(null);
  const [open, setOpenState] = useState(() => localStorage.getItem('rfp.panel') !== 'closed');
  const setFocus = (r: string | null, l: string | null = null) => {
    setRfp(r);
    setLane(l);
  };
  const setOpen = (v: boolean) => {
    setOpenState(v);
    localStorage.setItem('rfp.panel', v ? 'open' : 'closed');
  };
  return <Ctx.Provider value={{ rfpRef, laneRef, setFocus, open, setOpen }}>{children}</Ctx.Provider>;
}

// eslint-disable-next-line react-refresh/only-export-components
export const usePanel = () => useContext(Ctx);
