"""In-process event bus. The backend subscribes and pushes events over WebSocket (design §4.4)."""

import logging
from collections.abc import Callable
from typing import Any

log = logging.getLogger(__name__)

Listener = Callable[[str, dict[str, Any]], None]  # (channel, payload)
_listeners: list[Listener] = []


def subscribe(listener: Listener) -> None:
    _listeners.append(listener)


def unsubscribe(listener: Listener) -> None:
    if listener in _listeners:
        _listeners.remove(listener)


def publish(channel: str, payload: dict[str, Any]) -> None:
    """channel is 'rfp:<rfp_ref>' or 'inbox'."""
    for fn in list(_listeners):
        try:
            fn(channel, payload)
        except Exception as e:
            log.warning("event listener failed: %s", e)
