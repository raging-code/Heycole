"""Part 23: load a big model once per process, however many parts of Cole ask for it.

    model = get_shared(("whisper", dir, device, compute, threads), lambda: WhisperModel(...))

Two callers asking for the same key at the same moment do not load it twice: the second waits for the first.
A loader that raises caches nothing (the next caller tries again and gets the readable error itself).
"""
from __future__ import annotations

import os
import threading
from typing import Any, Callable, Dict, Hashable

_MODELS: Dict[Hashable, Any] = {}
_LOCKS: Dict[Hashable, threading.Lock] = {}
_GUARD = threading.Lock()


def get_shared(key: Hashable, loader: Callable[[], Any]) -> Any:
    with _GUARD:
        lock = _LOCKS.setdefault(key, threading.Lock())
    with lock:
        if key not in _MODELS:
            _MODELS[key] = loader()
        return _MODELS[key]


def clear() -> None:
    """Forget every loaded model (tests)."""
    with _GUARD:
        _MODELS.clear()


def auto_threads(floor: int = 2, cap: int = 8) -> int:
    """About one thread per physical core: half the logical CPUs, kept between floor and cap."""
    n = os.cpu_count() or 4
    return max(int(floor), min(int(cap), n // 2))
