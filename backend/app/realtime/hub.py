"""WebSocket hub (design §4.4): one channel per RFP ('rfp:<ref>'), 'inbox', and 'all' for the global panel.

The event bus calls publish() from worker threads; messages are handed to the event loop thread-safely.
"""

import asyncio
import json
from collections import defaultdict
from typing import Any

from fastapi import WebSocket


class Hub:
    def __init__(self) -> None:
        self.loop: asyncio.AbstractEventLoop | None = None
        self.channels: dict[str, set[asyncio.Queue]] = defaultdict(set)

    def bind(self, loop: asyncio.AbstractEventLoop) -> None:
        self.loop = loop

    def publish(self, channel: str, payload: dict[str, Any]) -> None:
        if self.loop is None:
            return
        data = json.dumps(payload, default=str)
        for ch in {channel, "all"}:
            for q in list(self.channels.get(ch, ())):
                self.loop.call_soon_threadsafe(q.put_nowait, data)

    async def serve(self, ws: WebSocket, channel: str) -> None:
        await ws.accept()
        q: asyncio.Queue = asyncio.Queue()
        self.channels[channel].add(q)
        try:
            while True:
                await ws.send_text(await q.get())
        except Exception:
            pass
        finally:
            self.channels[channel].discard(q)


hub = Hub()
