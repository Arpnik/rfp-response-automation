import { createContext, useContext, useState, type ReactNode } from 'react';
import { REVIEWER_KEY } from './format';

/** The person making decisions; recorded with every checkpoint decision (design D3). */
const Ctx = createContext<{ reviewer: string; setReviewer: (v: string) => void }>({
  reviewer: 'RFP Response Team',
  setReviewer: () => {},
});

export function ReviewerProvider({ children }: { children: ReactNode }) {
  const [reviewer, setState] = useState(() => localStorage.getItem(REVIEWER_KEY) || 'RFP Response Team');
  const setReviewer = (v: string) => {
    setState(v);
    localStorage.setItem(REVIEWER_KEY, v);
  };
  return <Ctx.Provider value={{ reviewer, setReviewer }}>{children}</Ctx.Provider>;
}

// eslint-disable-next-line react-refresh/only-export-components
export const useReviewer = () => useContext(Ctx);
