"""In-memory audio for prep briefs. Regenerating a brief drops its audio."""

import threading
from collections import OrderedDict

_LIMIT = 50
_lock = threading.Lock()
_cache: OrderedDict[str, bytes] = OrderedDict()


def get(brief_id: str) -> bytes | None:
    with _lock:
        audio = _cache.get(brief_id)
        if audio is None:
            return None
        _cache.move_to_end(brief_id)
        return audio


def put(brief_id: str, audio: bytes) -> None:
    with _lock:
        _cache[brief_id] = audio
        _cache.move_to_end(brief_id)
        while len(_cache) > _LIMIT:
            _cache.popitem(last=False)


def drop(brief_id: str) -> None:
    with _lock:
        _cache.pop(brief_id, None)


def clear() -> None:
    with _lock:
        _cache.clear()
