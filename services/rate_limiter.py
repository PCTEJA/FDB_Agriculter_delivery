"""
services/rate_limiter.py — Sliding-Window Rate Limiter
=======================================================
Respects RATE_LIMIT_ENABLED app config.
Set RATE_LIMIT_ENABLED=False in testing to skip all limits.
"""

import time
import threading
from collections import defaultdict, deque
from typing import Optional

# Flask import is lazy (inside functions) to avoid circular imports


class RateLimitExceeded(Exception):
    def __init__(self, retry_after: int):
        self.retry_after = retry_after
        super().__init__(
            f'Too many requests. Please wait {retry_after} seconds before trying again.'
        )


# ── In-memory sliding-window store ────────────────────────────────────────────
class _MemoryStore:
    def __init__(self):
        self._windows: dict = defaultdict(deque)
        self._lock = threading.Lock()

    def check_and_record(self, key: str, max_calls: int, window_seconds: int):
        now    = time.monotonic()
        cutoff = now - window_seconds
        with self._lock:
            window = self._windows[key]
            while window and window[0] < cutoff:
                window.popleft()
            if len(window) >= max_calls:
                oldest     = window[0]
                retry_after = int(oldest - cutoff) + 1
                raise RateLimitExceeded(retry_after)
            window.append(now)

    def reset(self, key: str):
        with self._lock:
            self._windows.pop(key, None)

    def reset_all(self):
        """Clear every counter — used between tests."""
        with self._lock:
            self._windows.clear()


_store = _MemoryStore()


# ── Public API ────────────────────────────────────────────────────────────────

def rate_limit(key: str, max_calls: int, window_seconds: int):
    """
    Enforce a sliding-window rate limit.
    Raises RateLimitExceeded on breach.
    No-op when RATE_LIMIT_ENABLED=False (used in tests).
    """
    # Check Flask app config — skip entirely if disabled
    try:
        from flask import current_app
        if not current_app.config.get('RATE_LIMIT_ENABLED', True):
            return
    except RuntimeError:
        # No application context (e.g., called outside Flask) — enforce normally
        pass

    _store.check_and_record(key, max_calls, window_seconds)


def reset_limit(key: str):
    """Manually clear a rate-limit counter (e.g. after successful login)."""
    _store.reset(key)


def reset_all_limits():
    """Reset every counter — called in conftest between tests."""
    _store.reset_all()


# ── Preset limits ─────────────────────────────────────────────────────────────
class Limits:
    LOGIN_MAX          = 5
    LOGIN_WINDOW       = 300
    OTP_RESEND_MAX     = 3
    OTP_RESEND_WINDOW  = 600
    REGISTER_MAX       = 10
    REGISTER_WINDOW    = 3600
    RESET_MAX          = 3
    RESET_WINDOW       = 3600
    REFRESH_MAX        = 30
    REFRESH_WINDOW     = 3600


def client_ip() -> str:
    from flask import request
    forwarded = request.headers.get('X-Forwarded-For', '')
    if forwarded:
        return forwarded.split(',')[0].strip()
    return request.remote_addr or '0.0.0.0'
