"""In-process guard: which conversations have a chat turn running in this worker.
The database lease (conversations.busy_until) covers other workers; this one answers fast and
also covers the moments before the lease is written."""

import threading
import time

_busy: dict[int, float] = {}  # conversation id -> monotonic expiry
_lock = threading.Lock()


def try_acquire(conversation_id: int, ttl: float) -> bool:
    now = time.monotonic()
    with _lock:
        if _busy.get(conversation_id, 0) > now:
            return False
        _busy[conversation_id] = now + ttl  # expires by itself if a stream is never started
        return True


def is_busy(conversation_id: int) -> bool:
    with _lock:
        return _busy.get(conversation_id, 0) > time.monotonic()


def release(conversation_id: int) -> None:
    with _lock:
        _busy.pop(conversation_id, None)
