"""Shared HTTP helpers: a TTL cache and a polite per-host rate limiter."""
from __future__ import annotations

import threading
import time
from typing import Any, Callable

import requests

UA = {"User-Agent": "Mozilla/5.0 (SigmaTradingRobot; personal research)"}
_session = requests.Session()
_session.headers.update(UA)

_cache: dict[str, tuple[float, float, Any]] = {}   # key -> (stored at, ttl, value)
_cache_lock = threading.Lock()
_last_sweep = [0.0]
MAX_ENTRIES = 600          # hard cap - oldest entries go first if it's ever reached
SWEEP_EVERY = 60           # seconds between removals of expired entries


def _sweep(now: float) -> None:
    """Drop expired entries (called with the lock held). Without this, every key ever used stayed in
    memory forever - candle requests whose size grew each minute leaked ~90 MB an hour."""
    if now - _last_sweep[0] >= SWEEP_EVERY:
        _last_sweep[0] = now
        for k in [k for k, (t, ttl, _) in _cache.items() if now - t >= ttl]:
            del _cache[k]
    if len(_cache) > MAX_ENTRIES:
        for k in sorted(_cache, key=lambda k: _cache[k][0])[:len(_cache) - MAX_ENTRIES]:
            del _cache[k]


def cached(key: str, ttl: float, fn: Callable[[], Any]) -> Any:
    now = time.time()
    with _cache_lock:
        hit = _cache.get(key)
        if hit and now - hit[0] < ttl:
            return hit[2]
    val = fn()
    with _cache_lock:
        _cache[key] = (now, ttl, val)
        _sweep(now)
    return val


def cache_size() -> int:
    return len(_cache)


class RateLimiter:
    """Allows `per_minute` calls in any rolling 60 s window (blocking)."""

    def __init__(self, per_minute: int):
        self.per_minute = per_minute
        self.calls: list[float] = []
        self.lock = threading.Lock()

    def wait(self) -> None:
        with self.lock:
            while True:
                now = time.time()
                self.calls = [t for t in self.calls if now - t < 60]
                if len(self.calls) < self.per_minute:
                    self.calls.append(now)
                    return
                time.sleep(60 - (now - self.calls[0]) + 0.05)


def get_json(url: str, params: dict | None = None, timeout: float = 15, headers: dict | None = None) -> Any:
    r = _session.get(url, params=params, timeout=timeout, headers=headers)
    r.raise_for_status()
    return r.json()


def get_text(url: str, timeout: float = 15) -> str:
    r = _session.get(url, timeout=timeout)
    r.raise_for_status()
    return r.text
