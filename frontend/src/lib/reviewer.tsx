import { createContext, useContext, useState, type ReactNode } from 'react';
import { REVIEWER_KEY } from './format';

/** The person making decisions; recorded with every checkpoint decision (design D3). */
const Ctx = createContext<{ reviewer: string; setReviewer: (v: string) => void }>({
  reviewer: 'RFP Response Team',
  setReviewer: () => {},
});

const DEFAULT_REVIEWER = 'RFP Response Team';

/** A display name only: letters, digits, spaces and name punctuation, at most 80 characters. Applied to what is typed and what is read back. */
function cleanName(v: string | null): string {
  return (v ?? '').replace(/[^\p{L}\p{M}\p{N} .,'&()@-]/gu, '').slice(0, 80);
}

export function ReviewerProvider({ children }: { children: ReactNode }) {
  const [reviewer, setState] = useState(
    () => cleanName(localStorage.getItem(REVIEWER_KEY)).trim() || DEFAULT_REVIEWER,
  );
  const setReviewer = (v: string) => {
    const name = cleanName(v);
    setState(name);
    if (name.trim())
      localStorage.setItem(REVIEWER_KEY, name.trim()); // NOSONAR: allow-listed display name, re-cleaned on read
    else localStorage.removeItem(REVIEWER_KEY);
  };
  return <Ctx.Provider value={{ reviewer, setReviewer }}>{children}</Ctx.Provider>;
}

// eslint-disable-next-line react-refresh/only-export-components
export const useReviewer = () => useContext(Ctx);
