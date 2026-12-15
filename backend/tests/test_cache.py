import asyncio
import sqlite3
from pathlib import Path

import pytest

from app.services.cache import CacheStore, SQLiteCacheStore


class _FakeClock:
    def __init__(self, initial: float = 1_700_000_000.0) -> None:
        self.now = initial

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


async def test_sqlite_cache_auto_creates_parent_dir_uses_wal_and_persists_across_reopen(
    tmp_path: Path,
) -> None:
    db_path = tmp_path / "nested" / "ephemeral" / "cache.sqlite3"
    assert not db_path.parent.exists()

    store = SQLiteCacheStore(db_path=db_path, max_rows=100)
    assert isinstance(store, CacheStore)
    assert db_path.parent.is_dir()
    assert db_path.is_file()

    # Verify WAL journal mode on the file-backed SQLite database
    with sqlite3.connect(db_path) as conn:
        journal_mode = conn.execute("PRAGMA journal_mode;").fetchone()[0]
    assert str(journal_mode).lower() == "wal"

    assert await store.get("spotify:track:v1:missing") is None

    await store.set("spotify:track:v1:abc", '{"name": "Effullmee"}', ttl_seconds=600)
    assert await store.get("spotify:track:v1:abc") == '{"name": "Effullmee"}'

    await store.set("source_match:v1:abc", "dQw4w9WgXcQ", ttl_seconds=600)
    await store.delete("source_match:v1:abc")
    assert await store.get("source_match:v1:abc") is None

    await store.close()

    # Reopen from the same file to verify persistence across process restarts
    reopened = SQLiteCacheStore(db_path=db_path, max_rows=100)
    try:
        assert await reopened.get("spotify:track:v1:abc") == '{"name": "Effullmee"}'
        assert await reopened.get("source_match:v1:abc") is None
    finally:
        await reopened.close()


async def test_sqlite_cache_expires_entries_deterministically_with_clock(tmp_path: Path) -> None:
    clock = _FakeClock()
    store = SQLiteCacheStore(db_path=tmp_path / "ttl.sqlite3", max_rows=50, clock=clock)
    try:
        await store.set("k1", "v1", ttl_seconds=300)
        clock.advance(299.0)
        assert await store.get("k1") == "v1"

        # Exactly at expiry boundary, entry is expired
        clock.advance(1.0)
        assert await store.get("k1") is None

        # Zero or negative TTL deletes any existing entry and does not retain
        await store.set("k2", "v2", ttl_seconds=100)
        assert await store.get("k2") == "v2"
        await store.set("k2", "v2-updated", ttl_seconds=0)
        assert await store.get("k2") is None
    finally:
        await store.close()


async def test_sqlite_cache_evicts_expired_first_then_least_recently_used(tmp_path: Path) -> None:
    clock = _FakeClock()
    store = SQLiteCacheStore(db_path=tmp_path / "evict.sqlite3", max_rows=3, clock=clock)
    try:
        await store.set("short", "short-val", ttl_seconds=10)
        clock.advance(1.0)
        await store.set("keep-a", "a-val", ttl_seconds=1000)
        clock.advance(1.0)
        await store.set("keep-b", "b-val", ttl_seconds=1000)

        # Expire 'short', then insert 'keep-c': 'short' should be purged so live rows stay
        clock.advance(20.0)
        await store.set("keep-c", "c-val", ttl_seconds=1000)
        assert await store.get("short") is None
        assert await store.get("keep-a") == "a-val"
        assert await store.get("keep-b") == "b-val"
        assert await store.get("keep-c") == "c-val"

        # Touch keep-a and keep-c so keep-b becomes least recently used
        clock.advance(5.0)
        assert await store.get("keep-a") == "a-val"
        clock.advance(5.0)
        assert await store.get("keep-c") == "c-val"

        # Inserting a 4th live entry must evict keep-b (LRU) while keeping keep-a, keep-c, keep-d
        clock.advance(5.0)
        await store.set("keep-d", "d-val", ttl_seconds=1000)
        assert await store.get("keep-b") is None
        assert await store.get("keep-a") == "a-val"
        assert await store.get("keep-c") == "c-val"
        assert await store.get("keep-d") == "d-val"
    finally:
        await store.close()


async def test_sqlite_cache_handles_concurrent_reads_and_writes_cleanly(tmp_path: Path) -> None:
    store = SQLiteCacheStore(db_path=tmp_path / "concurrent.sqlite3", max_rows=100)
    try:

        async def _write_and_read(idx: int) -> str | None:
            key = f"item:{idx}"
            val = f"payload:{idx}"
            await store.set(key, val, ttl_seconds=600)
            return await store.get(key)

        results = await asyncio.gather(*[_write_and_read(i) for i in range(40)])
        assert results == [f"payload:{i}" for i in range(40)]
    finally:
        await store.close()
        # Closing twice is safe and idempotent
        await store.close()


def test_sqlite_cache_rejects_non_positive_max_rows(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="max_rows"):
        SQLiteCacheStore(db_path=tmp_path / "invalid.sqlite3", max_rows=0)
