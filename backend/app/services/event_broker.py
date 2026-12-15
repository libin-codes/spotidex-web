import asyncio
import contextlib
from collections.abc import AsyncIterator
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from typing import Protocol, runtime_checkable

from app.errors import ServiceUnavailableError

EventPayload = dict[str, object]

DEFAULT_MAX_SUBSCRIBER_QUEUE_SIZE = 64
DEFAULT_MAX_SUBSCRIBERS_PER_JOB = 64


@runtime_checkable
class EventSubscription(Protocol):
    async def get(self) -> EventPayload | None: ...


@runtime_checkable
class EventBroker(Protocol):
    def subscribe(self, job_id: str) -> AbstractAsyncContextManager[EventSubscription]: ...

    def publish(self, job_id: str, payload: EventPayload) -> None: ...

    def close_job(self, job_id: str) -> None: ...

    def close_all(self) -> None: ...

    def subscriber_count(self, job_id: str) -> int: ...

    def tracked_job_count(self) -> int: ...


class _QueueSubscription:
    __slots__ = ("_queue",)

    def __init__(self, queue: asyncio.Queue[EventPayload | None]) -> None:
        self._queue = queue

    async def get(self) -> EventPayload | None:
        return await self._queue.get()


def _put_bounded(queue: asyncio.Queue[EventPayload | None], item: EventPayload | None) -> None:
    if queue.full():
        with contextlib.suppress(asyncio.QueueEmpty):
            queue.get_nowait()
    queue.put_nowait(item)


class InMemoryEventBroker:
    """Bounded in-process pub/sub broker for Download Job progress updates (ADR-0002)."""

    def __init__(
        self,
        *,
        max_queue_size: int = DEFAULT_MAX_SUBSCRIBER_QUEUE_SIZE,
        max_subscribers_per_job: int = DEFAULT_MAX_SUBSCRIBERS_PER_JOB,
    ) -> None:
        if max_queue_size < 2:
            raise ValueError("max_queue_size must be at least 2")
        if max_subscribers_per_job < 1:
            raise ValueError("max_subscribers_per_job must be at least 1")
        self._max_queue_size = max_queue_size
        self._max_subscribers_per_job = max_subscribers_per_job
        self._subscribers: dict[str, set[asyncio.Queue[EventPayload | None]]] = {}

    @asynccontextmanager
    async def subscribe(self, job_id: str) -> AsyncIterator[EventSubscription]:
        subscribers = self._subscribers.get(job_id)
        if subscribers is not None and len(subscribers) >= self._max_subscribers_per_job:
            raise ServiceUnavailableError(
                "Too many active subscribers for this Download Job",
                retry_after=5,
            )

        queue: asyncio.Queue[EventPayload | None] = asyncio.Queue(maxsize=self._max_queue_size)
        if subscribers is None:
            subscribers = set()
            self._subscribers[job_id] = subscribers
        subscribers.add(queue)
        try:
            yield _QueueSubscription(queue)
        finally:
            current = self._subscribers.get(job_id)
            if current is not None:
                current.discard(queue)
                if not current:
                    del self._subscribers[job_id]

    def publish(self, job_id: str, payload: EventPayload) -> None:
        subscribers = self._subscribers.get(job_id)
        if not subscribers:
            return
        for queue in tuple(subscribers):
            _put_bounded(queue, payload)

    def close_job(self, job_id: str) -> None:
        subscribers = self._subscribers.pop(job_id, None)
        if not subscribers:
            return
        for queue in tuple(subscribers):
            _put_bounded(queue, None)

    def close_all(self) -> None:
        all_subscribers = list(self._subscribers.values())
        self._subscribers.clear()
        for subscribers in all_subscribers:
            for queue in tuple(subscribers):
                _put_bounded(queue, None)

    def subscriber_count(self, job_id: str) -> int:
        subscribers = self._subscribers.get(job_id)
        return len(subscribers) if subscribers is not None else 0

    def tracked_job_count(self) -> int:
        return len(self._subscribers)
