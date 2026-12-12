"""In-process run events. One agent process shares this map between publishers and subscribers."""

import asyncio
import threading

HEARTBEAT_SECONDS = 15

_lock = threading.Lock()
_subscribers: dict[str, set[asyncio.Queue]] = {}
_loop: asyncio.AbstractEventLoop | None = None


def bind_loop(loop: asyncio.AbstractEventLoop | None) -> None:
    global _loop
    _loop = loop


def subscribe(session_id: str) -> asyncio.Queue:
    queue: asyncio.Queue = asyncio.Queue()
    with _lock:
        _subscribers.setdefault(session_id, set()).add(queue)
    return queue


def unsubscribe(session_id: str, queue: asyncio.Queue) -> None:
    with _lock:
        group = _subscribers.get(session_id)
        if not group:
            return
        group.discard(queue)
        if not group:
            _subscribers.pop(session_id, None)


def subscriber_count(session_id: str) -> int:
    with _lock:
        return len(_subscribers.get(session_id, ()))


def publish(session_id: str, event: str, payload: dict) -> None:
    with _lock:
        queues = list(_subscribers.get(session_id, ()))
        loop = _loop
    if loop is None or not loop.is_running():
        return
    for queue in queues:
        loop.call_soon_threadsafe(queue.put_nowait, (event, payload))
