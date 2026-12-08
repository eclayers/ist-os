"""12s timeout + 5-errors/30s sliding-window circuit breaker for Vertex AI fallback."""

from __future__ import annotations

import asyncio
import time
from collections import deque
from collections.abc import Awaitable, Callable
from typing import TypeVar

from ist_api.core.config import settings

T = TypeVar("T")


class AICircuitOpenError(RuntimeError):
    """Raised immediately when the AI circuit breaker is open."""


class AICircuitBreaker:
    """Trips after `threshold` errors in `window_sec`, falling back to <100ms deterministic mode."""

    def __init__(
        self,
        *,
        threshold: int = 5,
        window_sec: float = 30.0,
        cooldown_sec: float = 30.0,
        timeout_sec: float = 12.0,
    ) -> None:
        self.threshold = threshold
        self.window_sec = window_sec
        self.cooldown_sec = cooldown_sec
        self.timeout_sec = timeout_sec
        self._failures: deque[float] = deque()
        self._open_until: float = 0.0

    def is_open(self) -> bool:
        now = time.monotonic()
        if self._open_until > now:
            return True
        if self._open_until > 0.0 and self._open_until <= now:
            self._open_until = 0.0
            self._failures.clear()
        return False

    def record_success(self) -> None:
        self._failures.clear()
        self._open_until = 0.0

    def record_failure(self) -> None:
        now = time.monotonic()
        cutoff = now - self.window_sec
        while self._failures and self._failures[0] < cutoff:
            self._failures.popleft()
        self._failures.append(now)
        if len(self._failures) >= self.threshold:
            self._open_until = now + self.cooldown_sec

    def reset(self) -> None:
        self._failures.clear()
        self._open_until = 0.0

    async def execute(self, fn: Callable[[], Awaitable[T]]) -> T:
        if self.is_open():
            raise AICircuitOpenError("AI circuit breaker is open; using deterministic fallback.")
        try:
            result = await asyncio.wait_for(fn(), timeout=self.timeout_sec)
        except Exception as exc:  # noqa: BLE001
            self.record_failure()
            raise AICircuitOpenError(f"AI call failed: {type(exc).__name__}") from exc
        self.record_success()
        return result


ai_circuit_breaker = AICircuitBreaker(
    threshold=settings.ai_circuit_breaker_threshold,
    window_sec=float(settings.ai_circuit_breaker_window_sec),
    cooldown_sec=float(settings.ai_circuit_breaker_window_sec),
    timeout_sec=settings.ai_timeout_sec,
)
