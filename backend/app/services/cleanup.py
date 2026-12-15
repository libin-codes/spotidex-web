import asyncio
import os
import shutil
import tempfile
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

CLEANUP_DELAY = 300  # 5 minutes


def _dir_size_bytes(path: Path) -> int:
    total = 0
    stack: list[Path] = [path]
    while stack:
        current = stack.pop()
        try:
            with os.scandir(current) as entries:
                for entry in entries:
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            stack.append(Path(entry.path))
                        elif entry.is_file(follow_symlinks=False):
                            total += entry.stat(follow_symlinks=False).st_size
                    except OSError:
                        continue
        except OSError:
            continue
    return total


class CleanupManager:
    _job_dirs: dict[str, str]
    _cleanup_timers: dict[str, asyncio.Task[None]]
    _active_transfers: dict[str, int]
    _deferred_expiration: dict[str, Callable[[str], None] | None]

    def __init__(
        self,
        *,
        temp_dir: Path | None = None,
        artifact_ttl_seconds: float = CLEANUP_DELAY,
        on_expired: Callable[[str], None] | None = None,
    ) -> None:
        self._temp_dir = temp_dir
        self._artifact_ttl_seconds = artifact_ttl_seconds
        self._on_expired = on_expired
        self._job_dirs = {}
        self._cleanup_timers = {}
        self._active_transfers = {}
        self._deferred_expiration = {}

    @property
    def base_dir(self) -> Path:
        return self._temp_dir if self._temp_dir is not None else Path(tempfile.gettempdir())

    def active_timer_tasks(self) -> tuple[asyncio.Task[None], ...]:
        return tuple(self._cleanup_timers.values())

    def create_dir(self) -> str:
        base = self.base_dir
        base.mkdir(parents=True, exist_ok=True)
        return tempfile.mkdtemp(prefix="spotidex_", dir=str(base))

    def register(self, job_id: str, dir_path: str) -> None:
        self._job_dirs[job_id] = dir_path
        self._deferred_expiration.pop(job_id, None)

    def get_dir(self, job_id: str) -> str | None:
        return self._job_dirs.get(job_id)

    def is_expired(self, job_id: str) -> bool:
        return job_id not in self._job_dirs or job_id in self._deferred_expiration

    def active_transfer_count(self, job_id: str) -> int:
        return self._active_transfers.get(job_id, 0)

    def begin_transfer(self, job_id: str) -> bool:
        """Acquire a transfer reference for an active, non-expired Artifact."""
        if self.is_expired(job_id):
            return False
        self._active_transfers[job_id] = self._active_transfers.get(job_id, 0) + 1
        return True

    def end_transfer(self, job_id: str) -> None:
        """Release a transfer reference and finalize deferred expiration once refcount hits 0."""
        remaining = self._active_transfers.get(job_id, 0) - 1
        if remaining > 0:
            self._active_transfers[job_id] = remaining
            return
        self._active_transfers.pop(job_id, None)
        if job_id in self._deferred_expiration:
            on_expired = self._deferred_expiration.pop(job_id)
            self._delete_job_dir_now(job_id, on_expired=on_expired)

    def total_temp_bytes(self) -> int:
        """Compute total bytes currently occupied across active registered temp directories."""
        total = 0
        for job_dir in tuple(self._job_dirs.values()):
            total += _dir_size_bytes(Path(job_dir))
        return total

    def remove_dir(self, job_id: str) -> None:
        self.cancel_cleanup(job_id)
        self._deferred_expiration.pop(job_id, None)
        self._active_transfers.pop(job_id, None)
        job_dir = self._job_dirs.pop(job_id, None)
        if job_dir:
            shutil.rmtree(job_dir, ignore_errors=True)

    def schedule_cleanup(
        self,
        job_id: str,
        *,
        on_expired: Callable[[str], None] | None = None,
    ) -> str:
        self.cancel_cleanup(job_id)
        callback = on_expired if on_expired is not None else self._on_expired
        self._cleanup_timers[job_id] = asyncio.create_task(self._run_cleanup(job_id, callback))
        return (datetime.now(UTC) + timedelta(seconds=self._artifact_ttl_seconds)).isoformat()

    def cancel_cleanup(self, job_id: str) -> None:
        timer = self._cleanup_timers.pop(job_id, None)
        if timer is not None:
            timer.cancel()

    def _delete_job_dir_now(
        self,
        job_id: str,
        *,
        on_expired: Callable[[str], None] | None,
    ) -> None:
        job_dir = self._job_dirs.pop(job_id, None)
        if job_dir:
            shutil.rmtree(job_dir, ignore_errors=True)
        if on_expired is not None:
            on_expired(job_id)

    async def _run_cleanup(
        self,
        job_id: str,
        on_expired: Callable[[str], None] | None,
    ) -> None:
        current_task = asyncio.current_task()
        try:
            await asyncio.sleep(self._artifact_ttl_seconds)
            if self._cleanup_timers.get(job_id) is not current_task:
                return
            self._cleanup_timers.pop(job_id, None)
            if self._active_transfers.get(job_id, 0) > 0:
                self._deferred_expiration[job_id] = on_expired
                return
            self._delete_job_dir_now(job_id, on_expired=on_expired)
        except asyncio.CancelledError:
            pass

    def cleanup_orphans(self, *, max_age_seconds: float | None = None) -> int:
        base = self.base_dir
        if not base.is_dir():
            return 0
        removed = 0
        now = time.time()
        for entry in base.glob("spotidex_*"):
            if not entry.is_dir() or entry.name.startswith("spotidex_test_"):
                continue
            if max_age_seconds is not None and (now - entry.stat().st_mtime) <= max_age_seconds:
                continue
            shutil.rmtree(entry, ignore_errors=True)
            removed += 1
        return removed

    async def shutdown(self) -> None:
        timers = list(self._cleanup_timers.values())
        self._cleanup_timers.clear()
        for timer in timers:
            timer.cancel()
        if timers:
            await asyncio.gather(*timers, return_exceptions=True)

        self._deferred_expiration.clear()
        self._active_transfers.clear()
        dirs = list(self._job_dirs.values())
        self._job_dirs.clear()
        for job_dir in dirs:
            shutil.rmtree(job_dir, ignore_errors=True)
