import asyncio
import sqlite3
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Protocol, runtime_checkable


@runtime_checkable
class CacheStore(Protocol):
    """Protocol seam for TTL metadata and Source Match caching (ADR-0001 / ADR-0002)."""

    async def get(self, key: str) -> str | None: ...

    async def set(self, key: str, value: str, ttl_seconds: int) -> None: ...

    async def delete(self, key: str) -> None: ...

    async def close(self) -> None: ...


class SQLiteCacheStore:
    """Thread-safe SQLite WAL TTL cache with bounded LRU eviction."""

    def __init__(
        self,
        db_path: Path | str,
        *,
        max_rows: int = 50_000,
        clock: Callable[[], float] = time.time,
    ) -> None:
        if max_rows < 1:
            raise ValueError("max_rows must be at least 1")

        self._db_path = Path(db_path) if str(db_path) != ":memory:" else None
        self._max_rows = max_rows
        self._clock = clock
        self._lock = threading.Lock()
        self._closed = False

        if self._db_path is not None:
            self._db_path.parent.mkdir(parents=True, exist_ok=True)
            conn_target = str(self._db_path)
        else:
            conn_target = ":memory:"

        self._conn = sqlite3.connect(conn_target, check_same_thread=False)
        self._configure_database()

    def _configure_database(self) -> None:
        with self._lock:
            self._conn.execute("PRAGMA journal_mode=WAL;")
            self._conn.execute("PRAGMA synchronous=NORMAL;")
            self._conn.execute("PRAGMA busy_timeout=5000;")
            self._conn.execute("PRAGMA temp_store=MEMORY;")
            with self._conn:
                self._conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS cache_entries (
                        key TEXT PRIMARY KEY,
                        value TEXT NOT NULL,
                        expires_at REAL NOT NULL,
                        updated_at REAL NOT NULL,
                        last_accessed_at REAL NOT NULL
                    );
                    """
                )
                self._conn.execute(
                    """
                    CREATE INDEX IF NOT EXISTS idx_cache_entries_expires_at
                        ON cache_entries (expires_at);
                    """
                )
                self._conn.execute(
                    """
                    CREATE INDEX IF NOT EXISTS idx_cache_entries_last_accessed_at
                        ON cache_entries (last_accessed_at);
                    """
                )

    def _get_sync(self, key: str) -> str | None:
        with self._lock:
            if self._closed:
                return None
            row = self._conn.execute(
                "SELECT value, expires_at FROM cache_entries WHERE key = ?;",
                (key,),
            ).fetchone()
            if row is None:
                return None
            value, expires_at = str(row[0]), float(row[1])
            now = self._clock()
            if expires_at <= now:
                with self._conn:
                    self._conn.execute("DELETE FROM cache_entries WHERE key = ?;", (key,))
                return None
            with self._conn:
                self._conn.execute(
                    "UPDATE cache_entries SET last_accessed_at = ? WHERE key = ?;",
                    (now, key),
                )
            return value

    def _set_sync(self, key: str, value: str, ttl_seconds: int) -> None:
        with self._lock:
            if self._closed:
                return
            if ttl_seconds <= 0:
                with self._conn:
                    self._conn.execute("DELETE FROM cache_entries WHERE key = ?;", (key,))
                return
            now = self._clock()
            expires_at = now + ttl_seconds
            with self._conn:
                self._conn.execute(
                    """
                    INSERT OR REPLACE INTO cache_entries
                        (key, value, expires_at, updated_at, last_accessed_at)
                    VALUES (?, ?, ?, ?, ?);
                    """,
                    (key, value, expires_at, now, now),
                )
                count_row = self._conn.execute("SELECT COUNT(*) FROM cache_entries;").fetchone()
                total_rows = int(count_row[0]) if count_row is not None else 0
                if total_rows > self._max_rows:
                    self._conn.execute(
                        "DELETE FROM cache_entries WHERE expires_at <= ?;",
                        (now,),
                    )
                    count_row = self._conn.execute("SELECT COUNT(*) FROM cache_entries;").fetchone()
                    total_rows = int(count_row[0]) if count_row is not None else 0
                    if total_rows > self._max_rows:
                        overflow = total_rows - self._max_rows
                        self._conn.execute(
                            """
                            DELETE FROM cache_entries
                            WHERE key IN (
                                SELECT key FROM cache_entries
                                ORDER BY last_accessed_at ASC, rowid ASC
                                LIMIT ?
                            );
                            """,
                            (overflow,),
                        )

    def _delete_sync(self, key: str) -> None:
        with self._lock:
            if self._closed:
                return
            with self._conn:
                self._conn.execute("DELETE FROM cache_entries WHERE key = ?;", (key,))

    def _close_sync(self) -> None:
        with self._lock:
            if self._closed:
                return
            self._closed = True
            self._conn.close()

    async def get(self, key: str) -> str | None:
        return await asyncio.to_thread(self._get_sync, key)

    async def set(self, key: str, value: str, ttl_seconds: int) -> None:
        await asyncio.to_thread(self._set_sync, key, value, ttl_seconds)

    async def delete(self, key: str) -> None:
        await asyncio.to_thread(self._delete_sync, key)

    async def close(self) -> None:
        await asyncio.to_thread(self._close_sync)
