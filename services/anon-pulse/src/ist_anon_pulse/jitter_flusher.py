"""Randomized 5-15 minute jitter batch flusher with graceful ASGI shutdown drain."""

from __future__ import annotations

import asyncio
import contextlib
import math
import secrets
from collections import deque
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ist_anon_pulse.config import settings
from ist_anon_pulse.db import AnonSessionFactory, anon_tx


@dataclass(frozen=True, slots=True)
class QueuedSubmission:
    """In-memory anonymized submission awaiting randomized jitter flush."""

    submission_id: UUID
    campus_code: str
    category: str
    body_text: str
    published_bucket: datetime
    deliver_at_epoch: float


def quantize_future_bucket(
    *,
    now_epoch: float,
    jitter_seconds: int,
    bucket_seconds: int,
) -> datetime:
    """Quantize delivery timestamp to a future 15-minute bucket to prevent timing correlation."""
    target = now_epoch + max(0, jitter_seconds)
    quantized = math.ceil(target / bucket_seconds) * bucket_seconds
    return datetime.fromtimestamp(quantized, tz=UTC)


class JitterFlusher:
    """Buffers anonymous submissions for 5-15m jitter and drains cleanly on shutdown."""

    def __init__(
        self,
        *,
        session_factory: async_sessionmaker[AsyncSession] = AnonSessionFactory,
        jitter_min_sec: int = settings.jitter_min_sec,
        jitter_max_sec: int = settings.jitter_max_sec,
        bucket_seconds: int = settings.bucket_seconds,
    ) -> None:
        self._session_factory = session_factory
        self._jitter_min_sec = jitter_min_sec
        self._jitter_max_sec = max(jitter_min_sec, jitter_max_sec)
        self._bucket_seconds = max(60, bucket_seconds)
        self._queue: deque[QueuedSubmission] = deque()
        self._lock = asyncio.Lock()
        self._stop_event = asyncio.Event()
        self._task: asyncio.Task[None] | None = None

    def start(self) -> None:
        if self._task is None or self._task.done():
            self._stop_event.clear()
            self._task = asyncio.create_task(self._run_loop())

    async def enqueue(
        self,
        *,
        submission_id: UUID,
        campus_code: str,
        category: str,
        body_text: str,
    ) -> datetime:
        """Queue submission with randomized 5-15m jitter and quantized published_bucket."""
        now_epoch = datetime.now(UTC).timestamp()
        span = self._jitter_max_sec - self._jitter_min_sec
        jitter = self._jitter_min_sec + (secrets.randbelow(span + 1) if span > 0 else 0)
        bucket = quantize_future_bucket(
            now_epoch=now_epoch,
            jitter_seconds=jitter,
            bucket_seconds=self._bucket_seconds,
        )
        item = QueuedSubmission(
            submission_id=submission_id,
            campus_code=campus_code,
            category=category,
            body_text=body_text,
            published_bucket=bucket,
            deliver_at_epoch=now_epoch + jitter,
        )
        async with self._lock:
            self._queue.append(item)
        return bucket

    async def _flush_items(self, items: list[QueuedSubmission]) -> None:
        if not items:
            return
        async with anon_tx(self._session_factory) as session:
            await session.execute(
                text(
                    """
                    INSERT INTO anon_vault.pulse_submissions (
                        id, campus_code, category, body_text, published_bucket
                    )
                    VALUES (:id, :campus_code, :category, :body_text, :bucket)
                    ON CONFLICT (id) DO NOTHING
                    """
                ),
                [
                    {
                        "id": it.submission_id,
                        "campus_code": it.campus_code,
                        "category": it.category,
                        "body_text": it.body_text,
                        "bucket": it.published_bucket,
                    }
                    for it in items
                ],
            )

    async def flush_due(self) -> int:
        """Flush all items whose jitter delay has elapsed."""
        now_epoch = datetime.now(UTC).timestamp()
        due: list[QueuedSubmission] = []
        async with self._lock:
            remaining: deque[QueuedSubmission] = deque()
            while self._queue:
                item = self._queue.popleft()
                if item.deliver_at_epoch <= now_epoch:
                    due.append(item)
                else:
                    remaining.append(item)
            self._queue = remaining

        if due:
            await self._flush_items(due)
        return len(due)

    async def drain_all(self) -> int:
        """Graceful ASGI shutdown drain: persist all queued items preserving quantized buckets."""
        async with self._lock:
            all_items = list(self._queue)
            self._queue.clear()

        if all_items:
            await self._flush_items(all_items)
        return len(all_items)

    async def stop_and_drain(self) -> int:
        """Stop background loop and flush all remaining queued whistleblower reports."""
        self._stop_event.set()
        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
            self._task = None
        return await self.drain_all()

    async def _run_loop(self) -> None:
        while not self._stop_event.is_set():
            with contextlib.suppress(Exception):
                await self.flush_due()
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._stop_event.wait(), timeout=2.0)
