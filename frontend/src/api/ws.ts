import { useEffect, useRef } from 'react';
import { API } from './client';
import type { WsEvent } from './types';

/** Subscribe to a backend WebSocket channel; reconnects with backoff. */
export function useChannel(path: string | null, onEvent: (e: WsEvent) => void) {
  const handler = useRef(onEvent);
  useEffect(() => {
    handler.current = onEvent;
  });

  useEffect(() => {
    if (!path) return;
    let ws: WebSocket | null = null;
    let closed = false;
    let delay = 1000;
    let timer: ReturnType<typeof setTimeout> | undefined;

    const connect = () => {
      const proto = window.location.protocol === 'https:' ? 'wss' : 'ws';
      ws = new WebSocket(`${proto}://${window.location.host}${API}${path}`);
      ws.onopen = () => {
        delay = 1000;
      };
      ws.onmessage = (m) => {
        try {
          handler.current(JSON.parse(m.data) as WsEvent);
        } catch {
          /* ignore malformed */
        }
      };
      ws.onclose = () => {
        if (closed) return;
        timer = setTimeout(connect, delay);
        delay = Math.min(delay * 2, 15000);
      };
    };
    connect();
    return () => {
      closed = true;
      clearTimeout(timer);
      ws?.close();
    };
  }, [path]);
}
