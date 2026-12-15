import math
import time
from collections import OrderedDict, deque
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol, runtime_checkable

DEFAULT_RATE_LIMIT_MAX_ENTRIES = 10_000
_LAZY_PRUNE_BUDGET = 16


@dataclass(frozen=True, slots=True)
class RateLimitDecision:
    """Result of evaluating a single rate-limit bucket check."""

    allowed: bool
    limit: int
    remaining: int
    retry_after: int | None = None


@runtime_checkable
class RateLimiter(Protocol):
    """Protocol seam for per-IP rate limiting (ADR-0002)."""

    async def check(
        self,
        bucket: str,
        key: str,
        *,
        limit: int,
        window_seconds: float,
    ) -> RateLimitDecision: ...


@dataclass(slots=True)
class _WindowEntry:
    timestamps: deque[float]
    expires_at: float


class InMemorySlidingWindowRateLimiter:
    """Bounded in-process sliding-window per-IP rate limiter (ADR-0002)."""

    def __init__(
        self,
        *,
        max_entries: int = DEFAULT_RATE_LIMIT_MAX_ENTRIES,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if max_entries < 1:
            raise ValueError("max_entries must be at least 1")
        self._max_entries = max_entries
        self._clock = clock
        self._entries: OrderedDict[tuple[str, str], _WindowEntry] = OrderedDict()
        self._last_full_sweep_at: float | None = None

    def tracked_entry_count(self) -> int:
        return len(self._entries)

    def evict_expired(self) -> int:
        """Remove all entries whose sliding window has fully elapsed."""
        now = self._clock()
        expired_keys = [
            entry_key for entry_key, entry in self._entries.items() if now >= entry.expires_at
        ]
        for entry_key in expired_keys:
            del self._entries[entry_key]
        return len(expired_keys)

    def _prune_front_expired(self, now: float, *, max_steps: int = _LAZY_PRUNE_BUDGET) -> None:
        steps = 0
        while self._entries and steps < max_steps:
            oldest_key, oldest_entry = next(iter(self._entries.items()))
            if now >= oldest_entry.expires_at:
                del self._entries[oldest_key]
                steps += 1
            else:
                break

    def _ensure_capacity(self, now: float) -> None:
        if len(self._entries) < self._max_entries:
            return
        self._prune_front_expired(now, max_steps=_LAZY_PRUNE_BUDGET * 4)
        if len(self._entries) >= self._max_entries and (
            self._last_full_sweep_at is None or (now - self._last_full_sweep_at) >= 1.0
        ):
            self._last_full_sweep_at = now
            self.evict_expired()
        while len(self._entries) >= self._max_entries:
            self._entries.popitem(last=False)

    async def check(
        self,
        bucket: str,
        key: str,
        *,
        limit: int,
        window_seconds: float,
    ) -> RateLimitDecision:
        if limit < 1:
            raise ValueError("limit must be at least 1")
        if window_seconds <= 0:
            raise ValueError("window_seconds must be positive")

        now = self._clock()
        self._prune_front_expired(now)

        cutoff = now - window_seconds
        entry_key = (bucket, key)
        entry = self._entries.get(entry_key)

        if entry is not None:
            timestamps = entry.timestamps
            while timestamps and timestamps[0] <= cutoff:
                timestamps.popleft()

            if len(timestamps) >= limit:
                oldest = timestamps[0]
                retry_after = max(1, math.ceil((oldest + window_seconds) - now))
                entry.expires_at = max(entry.expires_at, timestamps[-1] + window_seconds)
                self._entries.move_to_end(entry_key)
                return RateLimitDecision(
                    allowed=False,
                    limit=limit,
                    remaining=0,
                    retry_after=retry_after,
                )

            timestamps.append(now)
            entry.expires_at = now + window_seconds
            self._entries.move_to_end(entry_key)
            return RateLimitDecision(
                allowed=True,
                limit=limit,
                remaining=max(0, limit - len(timestamps)),
                retry_after=None,
            )

        self._ensure_capacity(now)
        self._entries[entry_key] = _WindowEntry(
            timestamps=deque([now]),
            expires_at=now + window_seconds,
        )
        return RateLimitDecision(
            allowed=True,
            limit=limit,
            remaining=max(0, limit - 1),
            retry_after=None,
        )
