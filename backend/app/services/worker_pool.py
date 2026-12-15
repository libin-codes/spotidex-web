import asyncio
import contextlib
import contextvars
from collections import deque
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

DEFAULT_MAX_GLOBAL_CONCURRENT_TRACKS = 4
DEFAULT_MAX_PER_JOB_CONCURRENT_TRACKS = 2


@dataclass(slots=True)
class _WorkItem[T]:
    job_id: str
    fn: Callable[[], Awaitable[T]]
    future: asyncio.Future[T]
    context: contextvars.Context
    cancelled: bool = False
    running_task: asyncio.Task[T] | None = None


@dataclass(slots=True)
class _JobQueue:
    job_id: str
    virtual_time: float
    seq: int
    pending: deque[_WorkItem[Any]] = field(default_factory=deque)
    in_flight: int = 0
    dispatched_count: int = 0


class TrackWorkerPool:
    """Global bounded Track Task worker pool with per-job fairness caps (ADR-0002)."""

    def __init__(
        self,
        *,
        max_global_concurrent_tracks: int = DEFAULT_MAX_GLOBAL_CONCURRENT_TRACKS,
        max_per_job_concurrent_tracks: int = DEFAULT_MAX_PER_JOB_CONCURRENT_TRACKS,
    ) -> None:
        if max_global_concurrent_tracks < 1:
            raise ValueError("max_global_concurrent_tracks must be at least 1")
        if max_per_job_concurrent_tracks < 1:
            raise ValueError("max_per_job_concurrent_tracks must be at least 1")
        if max_per_job_concurrent_tracks > max_global_concurrent_tracks:
            raise ValueError(
                "max_per_job_concurrent_tracks cannot exceed max_global_concurrent_tracks"
            )

        self._max_global = max_global_concurrent_tracks
        self._max_per_job = max_per_job_concurrent_tracks
        self._jobs: dict[str, _JobQueue] = {}
        self._in_flight_tasks: dict[str, set[asyncio.Task[Any]]] = {}
        self._workers: list[asyncio.Task[None]] = []
        self._wakeup: asyncio.Event | None = None
        self._global_in_flight = 0
        self._virtual_time = 0.0
        self._next_seq = 0
        self._started = False
        self._shutting_down = False

    @property
    def max_global_concurrent_tracks(self) -> int:
        return self._max_global

    @property
    def max_per_job_concurrent_tracks(self) -> int:
        return self._max_per_job

    @property
    def worker_tasks(self) -> tuple[asyncio.Task[None], ...]:
        return tuple(self._workers)

    def active_track_count(self) -> int:
        return self._global_in_flight

    def job_in_flight_count(self, job_id: str) -> int:
        queue = self._jobs.get(job_id)
        return queue.in_flight if queue is not None else 0

    def start(self) -> None:
        """Start the strongly referenced global worker tasks on the running event loop."""
        if self._started or self._shutting_down:
            return
        loop = asyncio.get_running_loop()
        self._wakeup = asyncio.Event()
        self._workers = [
            loop.create_task(
                self._worker_loop(),
                name=f"spotidex-track-worker-{idx}",
                context=contextvars.Context(),
            )
            for idx in range(self._max_global)
        ]
        self._started = True

    async def submit[T](self, job_id: str, fn: Callable[[], Awaitable[T]]) -> T:
        """Schedule a Track Task attempt fairly across active Download Jobs."""
        if self._shutting_down:
            raise asyncio.CancelledError

        if not self._started:
            self.start()

        loop = asyncio.get_running_loop()
        future: asyncio.Future[T] = loop.create_future()
        item: _WorkItem[T] = _WorkItem(
            job_id=job_id,
            fn=fn,
            future=future,
            context=contextvars.copy_context(),
        )

        queue = self._jobs.get(job_id)
        if queue is None:
            self._next_seq += 1
            queue = _JobQueue(
                job_id=job_id,
                virtual_time=self._virtual_time,
                seq=self._next_seq,
            )
            self._jobs[job_id] = queue

        queue.pending.append(item)
        self._signal()

        try:
            return await future
        except asyncio.CancelledError:
            item.cancelled = True
            if item.running_task is not None and not item.running_task.done():
                item.running_task.cancel()
            with contextlib.suppress(ValueError):
                queue.pending.remove(item)
            self._cleanup_queue_if_idle(job_id)
            raise

    def cancel_job(self, job_id: str) -> None:
        """Drop queued Track Tasks and cancel in-flight Track Tasks for a single Download Job."""
        queue = self._jobs.get(job_id)
        if queue is not None:
            while queue.pending:
                item = queue.pending.popleft()
                item.cancelled = True
                if not item.future.done():
                    item.future.cancel()

        for task in tuple(self._in_flight_tasks.get(job_id, ())):
            if not task.done():
                task.cancel()

        self._cleanup_queue_if_idle(job_id)
        self._signal()

    async def shutdown(self) -> None:
        """Cancel and await all global worker tasks and in-flight Track Tasks cleanly."""
        self._shutting_down = True

        for queue in list(self._jobs.values()):
            while queue.pending:
                item = queue.pending.popleft()
                item.cancelled = True
                if not item.future.done():
                    item.future.cancel()

        in_flight: list[asyncio.Task[Any]] = [
            task for tasks in self._in_flight_tasks.values() for task in tasks
        ]
        for task in in_flight:
            if not task.done():
                task.cancel()

        workers = list(self._workers)
        for worker in workers:
            if not worker.done():
                worker.cancel()

        self._signal()

        all_tasks: list[asyncio.Task[Any]] = [*workers, *in_flight]
        if all_tasks:
            await asyncio.gather(*all_tasks, return_exceptions=True)

        self._workers.clear()
        self._in_flight_tasks.clear()
        self._jobs.clear()
        self._global_in_flight = 0
        self._started = False
        self._wakeup = None

    def _signal(self) -> None:
        if self._wakeup is not None:
            self._wakeup.set()

    def _cleanup_queue_if_idle(self, job_id: str) -> None:
        queue = self._jobs.get(job_id)
        if queue is not None and not queue.pending and queue.in_flight == 0:
            self._jobs.pop(job_id, None)

    def _select_next_item(self) -> tuple[_JobQueue, _WorkItem[Any]] | None:
        for job_id, queue in list(self._jobs.items()):
            while queue.pending and (
                queue.pending[0].cancelled or queue.pending[0].future.cancelled()
            ):
                queue.pending.popleft()
            if not queue.pending and queue.in_flight == 0:
                self._jobs.pop(job_id, None)

        if self._global_in_flight >= self._max_global:
            return None

        eligible = [
            queue
            for queue in self._jobs.values()
            if queue.pending and queue.in_flight < self._max_per_job
        ]
        if not eligible:
            return None

        # GPS/WFQ fair key: fewest in-flight slots first, then lowest virtual service time,
        # then fewest dispatched tasks (so freshly arrived single-Track jobs start immediately
        # without starving long-running Collection jobs).
        chosen = min(
            eligible,
            key=lambda q: (q.in_flight, q.virtual_time, q.dispatched_count, q.seq),
        )
        item = chosen.pending.popleft()

        active_job_count = sum(1 for q in self._jobs.values() if q.pending or q.in_flight > 0)
        chosen.in_flight += 1
        chosen.dispatched_count += 1
        chosen.virtual_time = max(chosen.virtual_time, self._virtual_time) + 1.0
        self._virtual_time += 1.0 / max(1, active_job_count)
        self._global_in_flight += 1
        return chosen, item

    async def _worker_loop(self) -> None:
        assert self._wakeup is not None
        current_worker = asyncio.current_task()
        while not self._shutting_down:
            selected = self._select_next_item()
            if selected is None:
                self._wakeup.clear()
                if self._shutting_down:
                    break
                await self._wakeup.wait()
                continue

            queue, item = selected
            if item.cancelled or item.future.cancelled():
                queue.in_flight = max(0, queue.in_flight - 1)
                self._global_in_flight = max(0, self._global_in_flight - 1)
                self._cleanup_queue_if_idle(item.job_id)
                self._signal()
                continue

            async def _invoke(fn: Callable[[], Awaitable[Any]]) -> Any:
                return await fn()

            task: asyncio.Task[Any] = asyncio.create_task(
                _invoke(item.fn),
                context=item.context,
            )
            item.running_task = task
            self._in_flight_tasks.setdefault(item.job_id, set()).add(task)

            try:
                result = await task
            except asyncio.CancelledError:
                if not item.future.done():
                    item.future.cancel()
                if not task.done():
                    task.cancel()
                    with contextlib.suppress(BaseException):
                        await task
                if self._shutting_down or (
                    current_worker is not None and current_worker.cancelling() > 0
                ):
                    raise
            except Exception as exc:
                if not item.future.done():
                    item.future.set_exception(exc)
            else:
                if not item.future.done():
                    item.future.set_result(result)
            finally:
                item.running_task = None
                job_tasks = self._in_flight_tasks.get(item.job_id)
                if job_tasks is not None:
                    job_tasks.discard(task)
                    if not job_tasks:
                        self._in_flight_tasks.pop(item.job_id, None)
                queue.in_flight = max(0, queue.in_flight - 1)
                self._global_in_flight = max(0, self._global_in_flight - 1)
                self._cleanup_queue_if_idle(item.job_id)
                self._signal()
