import type { KeyboardEvent } from 'react';
import { useEffect, useId, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { inputCls } from './ui';

export type ComboOption = {
  value: string;
  label: string;
  /** Extra text that is searched and shown dimmed after the label. */
  hint?: string;
};

/**
 * A text-searchable dropdown: a drop-in replacement for <select>.
 * Type to filter (matches label, hint and value, case-insensitive, every word must match);
 * arrow keys + Enter to pick, Escape to close.
 */
export function Combobox({
  options,
  value,
  onChange,
  placeholder = 'Choose…',
  className = '',
  invalid = false,
  autoOpen = false,
  onClose,
  'aria-label': ariaLabel,
}: {
  options: ComboOption[];
  value: string;
  onChange: (value: string) => void;
  placeholder?: string;
  className?: string;
  invalid?: boolean;
  /** Open (and focus) as soon as it mounts. */
  autoOpen?: boolean;
  /** Called when the list closes without a pick. */
  onClose?: () => void;
  'aria-label'?: string;
}) {
  const listId = useId();
  const wrapRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);
  const listRef = useRef<HTMLUListElement>(null);
  const [open, setOpen] = useState(autoOpen);
  const [query, setQuery] = useState('');
  const [active, setActive] = useState(0);
  const [rect, setRect] = useState<DOMRect | null>(null);

  const selected = options.find((o) => o.value === value);

  const filtered = useMemo(() => {
    const words = query.toLowerCase().split(/\s+/).filter(Boolean);
    if (!words.length) return options;
    return options.filter((o) => {
      const text = `${o.label} ${o.hint ?? ''} ${o.value}`.toLowerCase();
      return words.every((w) => text.includes(w));
    });
  }, [options, query]);

  // The list is position: fixed so it is never clipped by a scrolling table or card.
  useLayoutEffect(() => {
    if (!open) return;
    const place = () => wrapRef.current && setRect(wrapRef.current.getBoundingClientRect());
    place();
    window.addEventListener('resize', place);
    window.addEventListener('scroll', place, true);
    return () => {
      window.removeEventListener('resize', place);
      window.removeEventListener('scroll', place, true);
    };
  }, [open]);

  useEffect(() => {
    if (autoOpen) inputRef.current?.focus();
  }, [autoOpen]);

  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent) => {
      const t = e.target as Node;
      if (!wrapRef.current?.contains(t) && !listRef.current?.contains(t)) close();
    };
    document.addEventListener('mousedown', onDown);
    return () => document.removeEventListener('mousedown', onDown);
  });

  useEffect(() => {
    listRef.current?.querySelector<HTMLElement>(`[data-i="${active}"]`)?.scrollIntoView({ block: 'nearest' });
  }, [active]);

  function openList() {
    if (open) return;
    setQuery('');
    setActive(
      Math.max(
        0,
        options.findIndex((o) => o.value === value),
      ),
    );
    setOpen(true);
  }

  function close() {
    setOpen(false);
    setQuery('');
    onClose?.();
  }

  function pick(o: ComboOption) {
    setOpen(false);
    setQuery('');
    onChange(o.value);
    inputRef.current?.blur();
  }

  function onKeyDown(e: KeyboardEvent) {
    if (e.key === 'ArrowDown') {
      e.preventDefault();
      if (!open) return openList();
      setActive((i) => Math.min(filtered.length - 1, i + 1));
    } else if (e.key === 'ArrowUp') {
      e.preventDefault();
      setActive((i) => Math.max(0, i - 1));
    } else if (e.key === 'Enter') {
      if (open && filtered[active]) {
        e.preventDefault();
        pick(filtered[active]);
      }
    } else if (e.key === 'Escape') {
      if (open) {
        e.preventDefault();
        close();
        inputRef.current?.blur();
      }
    } else if (e.key === 'Tab') {
      if (open) close();
    }
  }

  const shown = selected ? `${selected.label}${selected.hint ? ` — ${selected.hint}` : ''}` : '';

  return (
    <div ref={wrapRef} className={`relative ${className}`}>
      <input
        ref={inputRef}
        role="combobox"
        aria-expanded={open}
        aria-controls={listId}
        aria-label={ariaLabel}
        className={`${inputCls} cursor-pointer pr-7 ${invalid ? 'border-red-400' : ''}`}
        placeholder={open ? 'Type to search…' : shown || placeholder}
        value={open ? query : shown}
        onFocus={openList}
        onClick={openList}
        onChange={(e) => {
          setQuery(e.target.value);
          setActive(0);
          if (!open) setOpen(true);
        }}
        onKeyDown={onKeyDown}
      />
      <svg
        viewBox="0 0 20 20"
        className="pointer-events-none absolute top-1/2 right-2 h-4 w-4 -translate-y-1/2 text-slate-400"
        fill="currentColor"
      >
        <path d="M5.3 7.3a1 1 0 0 1 1.4 0L10 10.6l3.3-3.3a1 1 0 1 1 1.4 1.4l-4 4a1 1 0 0 1-1.4 0l-4-4a1 1 0 0 1 0-1.4Z" />
      </svg>
      {open && rect && (
        <ul
          ref={listRef}
          id={listId}
          role="listbox"
          style={{ position: 'fixed', top: rect.bottom + 4, left: rect.left, minWidth: rect.width }}
          className="z-50 max-h-64 max-w-[32rem] overflow-auto rounded-md border border-slate-200 bg-white py-1 text-sm shadow-lg"
        >
          {filtered.length === 0 && <li className="px-3 py-1.5 text-slate-400">No matches</li>}
          {filtered.map((o, i) => (
            <li
              key={o.value}
              data-i={i}
              role="option"
              aria-selected={o.value === value}
              onMouseEnter={() => setActive(i)}
              onMouseDown={(e) => {
                e.preventDefault();
                pick(o);
              }}
              className={`cursor-pointer px-3 py-1.5 ${i === active ? 'bg-blue-50' : ''} ${
                o.value === value ? 'font-medium text-blue-700' : 'text-slate-700'
              }`}
            >
              {o.label}
              {o.hint && <span className="text-slate-400"> — {o.hint}</span>}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
