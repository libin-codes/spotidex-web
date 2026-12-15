import asyncio
import shutil
import tempfile
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

CLEANUP_DELAY = 300  # 5 minutes


class CleanupManager:
    _job_dirs: dict[str, str]
    _cleanup_timers: dict[str, asyncio.Task[None]]

    def __init__(
        self,
        *,
        temp_dir: Path | None = None,
        artifact_ttl_seconds: int = CLEANUP_DELAY,
    ) -> None:
        self._temp_dir = temp_dir
        self._artifact_ttl_seconds = artifact_ttl_seconds
        self._job_dirs = {}
        self._cleanup_timers = {}

    @property
    def base_dir(self) -> Path:
        return self._temp_dir if self._temp_dir is not None else Path(tempfile.gettempdir())

    def create_dir(self) -> str:
        base = self.base_dir
        base.mkdir(parents=True, exist_ok=True)
        return tempfile.mkdtemp(prefix="spotidex_", dir=str(base))

    def register(self, job_id: str, dir_path: str) -> None:
        self._job_dirs[job_id] = dir_path

    def get_dir(self, job_id: str) -> str | None:
        return self._job_dirs.get(job_id)

    def remove_dir(self, job_id: str) -> None:
        self.cancel_cleanup(job_id)
        job_dir = self._job_dirs.pop(job_id, None)
        if job_dir:
            shutil.rmtree(job_dir, ignore_errors=True)

    def schedule_cleanup(self, job_id: str) -> str:
        self.cancel_cleanup(job_id)
        self._cleanup_timers[job_id] = asyncio.create_task(self._run_cleanup(job_id))
        return (datetime.now(UTC) + timedelta(seconds=self._artifact_ttl_seconds)).isoformat()

    def cancel_cleanup(self, job_id: str) -> None:
        timer = self._cleanup_timers.pop(job_id, None)
        if timer is not None:
            timer.cancel()

    async def _run_cleanup(self, job_id: str) -> None:
        try:
            await asyncio.sleep(self._artifact_ttl_seconds)
            job_dir = self._job_dirs.pop(job_id, None)
            if job_dir:
                shutil.rmtree(job_dir, ignore_errors=True)
            self._cleanup_timers.pop(job_id, None)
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

        dirs = list(self._job_dirs.values())
        self._job_dirs.clear()
        for job_dir in dirs:
            shutil.rmtree(job_dir, ignore_errors=True)
