import asyncio
import os
from pathlib import Path

import pytest

from app.errors import ArtifactExpiredError, NotFoundError
from app.models import TrackModel
from app.services.artifact_store import (
    ActiveArtifactTransfer,
    ArtifactMetadata,
    ArtifactStore,
    PreparedArtifact,
)


class _FakeClock:
    def __init__(self, initial: float = 1000.0) -> None:
        self._now = initial

    def __call__(self) -> float:
        return self._now

    def advance(self, seconds: float) -> None:
        self._now += seconds


def _make_track(
    spotify_id: str = "1111111111111111111111",
    name: str = "Café / Night",
    artist: str = "Artist One",
) -> TrackModel:
    return TrackModel(
        spotify_id=spotify_id,
        name=name,
        cover_url="",
        artists=[artist],
        album_name="Test Album",
        year="2026",
        duration_seconds=180,
    )


def test_sweep_orphans_removes_stale_spotidex_dirs_only_and_preserves_active_workspaces(
    tmp_path: Path,
) -> None:
    temp_root = tmp_path / "tmp"
    temp_root.mkdir()
    orphan_a = temp_root / "spotidex_old_1"
    orphan_b = temp_root / "spotidex_recent_2"
    pytest_dir = temp_root / "spotidex_test_keep"
    unrelated_dir = temp_root / "other_app"
    orphan_file = temp_root / "spotidex_not_a_dir"
    for d in (orphan_a, orphan_b, pytest_dir, unrelated_dir):
        d.mkdir()
    (orphan_a / "stale.mp3").write_bytes(b"old")
    orphan_file.write_text("file", encoding="utf-8")

    # Set deterministic mtimes for max_age_seconds check
    wall_now = 1_700_000_000.0
    os.utime(orphan_a, (wall_now - 600, wall_now - 600))
    os.utime(orphan_b, (wall_now - 30, wall_now - 30))

    store = ArtifactStore(
        temp_dir=temp_root,
        clock=_FakeClock(),
        wall_clock=lambda: wall_now,
    )
    active_ws = store.open_workspace("active-job")
    os.utime(active_ws, (wall_now - 900, wall_now - 900))

    # With max_age_seconds=300: only orphan_a (600s old) is swept; active_ws and orphan_b survive
    removed = store.sweep_orphans(max_age_seconds=300)
    assert removed == 1
    assert not orphan_a.exists()
    assert orphan_b.is_dir()
    assert active_ws.is_dir()
    assert pytest_dir.is_dir()
    assert unrelated_dir.is_dir()
    assert orphan_file.is_file()

    # Without max_age_seconds (startup sweep): remaining orphan_b is swept; active & excluded stay
    removed_all = store.sweep_orphans()
    assert removed_all == 1
    assert not orphan_b.exists()
    assert active_ws.is_dir()
    assert pytest_dir.is_dir()
    assert unrelated_dir.is_dir()
    assert orphan_file.is_file()

    store.discard("active-job")
    assert not active_ws.exists()


def test_workspace_staging_dirs_byte_accounting_and_discard(tmp_path: Path) -> None:
    store = ArtifactStore(temp_dir=tmp_path / "tmp", clock=_FakeClock())

    assert store.total_used_bytes() == 0

    ws = store.open_workspace("job-1")
    assert ws.is_dir()
    assert ws.parent == tmp_path / "tmp"
    assert ws.name.startswith("spotidex_")

    with pytest.raises(ValueError, match="already open"):
        store.open_workspace("job-1")

    stage_0 = store.open_track_staging_dir("job-1", 0)
    assert stage_0.is_dir()
    (stage_0 / "partial.tmp").write_bytes(b"x" * 120)
    assert store.total_used_bytes() == 120

    # Re-opening the same track staging dir on retry clears stale attempt files
    stage_0_retry = store.open_track_staging_dir("job-1", 0)
    assert stage_0_retry == stage_0
    assert list(stage_0_retry.iterdir()) == []
    assert store.total_used_bytes() == 0

    (stage_0_retry / "song.mp3").write_bytes(b"a" * 512)
    assert store.total_used_bytes() == 512

    store.discard("job-1")
    assert not ws.exists()
    assert store.total_used_bytes() == 0
    # Discard is safely idempotent
    store.discard("job-1")
    store.discard("never-existed")


async def test_finalize_track_read_only_inspect_and_monotonic_ttl_expiry(tmp_path: Path) -> None:
    clock = _FakeClock(initial=5000.0)
    expired_callbacks: list[str] = []
    store = ArtifactStore(
        temp_dir=tmp_path / "tmp",
        artifact_ttl_seconds=300.0,
        clock=clock,
    )

    try:
        # Unknown job raises NotFoundError
        with pytest.raises(NotFoundError):
            store.inspect("unknown-job")

        # Open but unfinalized workspace raises NotFoundError
        ws = store.open_workspace("track-job-1")
        with pytest.raises(NotFoundError):
            store.inspect("track-job-1")
        assert not store.is_expired("track-job-1")

        # Stage MP3 in per-track staging subdir and finalize
        stage = store.open_track_staging_dir("track-job-1", 0)
        staged_mp3 = stage / "raw.mp3"
        payload = b"ID3" + b"M" * 2048
        staged_mp3.write_bytes(payload)

        track = _make_track(name="Café / Night", artist="Artist One")
        meta = store.finalize_track(
            "track-job-1",
            track,
            staged_mp3,
            on_expired=expired_callbacks.append,
        )
        assert isinstance(meta, ArtifactMetadata)
        assert meta.filename == "Café Night - Artist One.mp3"
        assert meta.file_size == len(payload)
        assert meta.media_type == "audio/mpeg"
        assert meta.expires_at
        assert len(store.active_timer_tasks()) == 1
        # Staging subdir cleaned up; workspace contains finalized MP3 only
        assert not stage.exists()
        assert [p.name for p in ws.iterdir()] == ["Café Night - Artist One.mp3"]
        assert store.total_used_bytes() == len(payload)

        # Repeated read-only inspect calls never mutate expires_at or extend TTL
        clock.advance(150.0)
        inspected_1 = store.inspect("track-job-1")
        assert isinstance(inspected_1, PreparedArtifact)
        assert inspected_1.filename == "Café Night - Artist One.mp3"
        assert inspected_1.file_size == len(payload)
        assert inspected_1.media_type == "audio/mpeg"
        assert inspected_1.expires_at == meta.expires_at
        assert inspected_1.file_path.read_bytes() == payload
        assert inspected_1.stat_result.st_size == len(payload)
        assert store.active_transfer_count("track-job-1") == 0

        clock.advance(149.0)
        inspected_2 = store.inspect("track-job-1")
        assert inspected_2.expires_at == meta.expires_at
        assert not store.is_expired("track-job-1")

        # Crossing 300s TTL expires Artifact immediately without wall-clock sleeps
        clock.advance(1.0)
        with pytest.raises(ArtifactExpiredError):
            store.inspect("track-job-1")
        assert store.is_expired("track-job-1")
        assert not ws.exists()
        assert store.total_used_bytes() == 0
        assert expired_callbacks == ["track-job-1"]

        # Subsequent inspect stays ArtifactExpiredError and never double-fires callback
        with pytest.raises(ArtifactExpiredError):
            store.inspect("track-job-1")
        assert expired_callbacks == ["track-job-1"]
    finally:
        await store.shutdown()


async def test_finalize_track_directly_in_workspace_preserves_file_location(tmp_path: Path) -> None:
    clock = _FakeClock()
    store = ArtifactStore(temp_dir=tmp_path / "tmp", artifact_ttl_seconds=300.0, clock=clock)
    try:
        ws = store.open_workspace("direct-job")
        mp3 = ws / "custom.mp3"
        mp3.write_bytes(b"ID3-DIRECT")
        track = _make_track(name="Direct Hit", artist="Solo")

        meta = store.finalize_track("direct-job", track, mp3)
        assert meta.filename == "Direct Hit - Solo.mp3"
        assert meta.file_size == 10
        prepared = store.inspect("direct-job")
        assert prepared.file_path == mp3
        assert prepared.filename == "Direct Hit - Solo.mp3"
    finally:
        await store.shutdown()


async def test_finalize_collection_builds_deterministic_zip_disambiguates_and_cleans_staging(
    tmp_path: Path,
) -> None:
    import zipfile

    clock = _FakeClock()
    store = ArtifactStore(temp_dir=tmp_path / "tmp", artifact_ttl_seconds=300.0, clock=clock)
    try:
        ws = store.open_workspace("col-job-1")
        tracks = [
            _make_track("1111111111111111111101", name="Love / Hate", artist="Artist A"),
            _make_track("1111111111111111111102", name="Love / Hate", artist="Artist A (2)"),
            _make_track("1111111111111111111103", name="Love: Hate", artist="Artist A"),
            _make_track("1111111111111111111104", name="LOVE? HATE", artist="artist a"),
            _make_track("1111111111111111111105", name="Skipped Failed", artist="Artist Z"),
        ]
        # Populate staging dirs out of order (and omit index 4 to simulate partial failure)
        track_paths: dict[int, Path] = {}
        for idx in (3, 1, 2, 0):
            stage = store.open_track_staging_dir("col-job-1", idx)
            mp3 = stage / f"track_{idx}.mp3"
            mp3.write_bytes(f"ID3-TRACK-{idx}".encode())
            track_paths[idx] = mp3

        meta = await store.finalize_collection(
            "col-job-1",
            "Summer Vibes ☀",
            tracks,
            track_paths,
        )
        assert meta.filename == "Summer Vibes.zip"
        assert meta.media_type == "application/zip"
        assert meta.file_size > 0
        assert meta.expires_at
        assert len(store.active_timer_tasks()) == 1

        # All .track_* staging subdirs are removed; only _archive.zip remains
        assert [p.name for p in ws.iterdir()] == ["_archive.zip"]
        assert store.total_used_bytes() == meta.file_size

        prepared = store.inspect("col-job-1")
        assert prepared.filename == "Summer Vibes.zip"
        assert prepared.media_type == "application/zip"
        assert prepared.file_size == meta.file_size

        with zipfile.ZipFile(prepared.file_path, "r") as zf:
            assert zf.namelist() == [
                "Love Hate - Artist A.mp3",
                "Love Hate - Artist A (2).mp3",
                "Love Hate - Artist A (3).mp3",
                "LOVE HATE - artist a (4).mp3",
            ]
            assert zf.read("Love Hate - Artist A.mp3") == b"ID3-TRACK-0"
            assert zf.read("Love Hate - Artist A (2).mp3") == b"ID3-TRACK-1"
            assert zf.read("Love Hate - Artist A (3).mp3") == b"ID3-TRACK-2"
            assert zf.read("LOVE HATE - artist a (4).mp3") == b"ID3-TRACK-3"

        # Collection name made exclusively of punctuation falls back cleanly
        ws2 = store.open_workspace("col-job-2")
        s0 = store.open_track_staging_dir("col-job-2", 0)
        p0 = s0 / "only.mp3"
        p0.write_bytes(b"ID3-ONLY")
        meta2 = await store.finalize_collection("col-job-2", "!!! ???", [tracks[0]], {0: p0})
        assert meta2.filename == "spotidex-download.zip"
        assert (ws2 / "_archive.zip").is_file()

        # Empty track_paths raises FileNotFoundError
        store.open_workspace("col-job-empty")
        with pytest.raises(FileNotFoundError, match="No MP3 files"):
            await store.finalize_collection("col-job-empty", "Empty", [tracks[0]], {})
    finally:
        await store.shutdown()


async def test_acquire_transfer_refreshes_ttl_and_defers_expiry_until_last_release(
    tmp_path: Path,
) -> None:
    clock = _FakeClock(initial=10_000.0)
    expired_callbacks: list[str] = []
    store = ArtifactStore(
        temp_dir=tmp_path / "tmp",
        artifact_ttl_seconds=300.0,
        clock=clock,
    )
    try:
        ws = store.open_workspace("transfer-job")
        mp3 = ws / "stream.mp3"
        payload = b"ID3" + b"S" * 4096
        mp3.write_bytes(payload)
        track = _make_track(name="Stream Track", artist="DJ Lease")

        initial = store.finalize_track(
            "transfer-job",
            track,
            mp3,
            on_expired=expired_callbacks.append,
        )

        # Advance 200s (< 300s), acquire transfer -> refreshes TTL & expires_at by 200s
        clock.advance(200.0)
        lease_1 = store.acquire_transfer("transfer-job")
        assert isinstance(lease_1, ActiveArtifactTransfer)
        assert lease_1.file_path == mp3
        assert lease_1.filename == "Stream Track - DJ Lease.mp3"
        assert lease_1.file_size == len(payload)
        assert lease_1.media_type == "audio/mpeg"
        assert lease_1.expires_at > initial.expires_at
        assert store.active_transfer_count("transfer-job") == 1

        # Advance 150s (350s since finalize > original 300s, but only 150s since GET refresh!)
        clock.advance(150.0)
        inspected = store.inspect("transfer-job")
        assert inspected.expires_at == lease_1.expires_at
        assert not store.is_expired("transfer-job")

        # Acquire a second concurrent transfer -> refcount=2, refreshes TTL again
        lease_2 = store.acquire_transfer("transfer-job")
        assert store.active_transfer_count("transfer-job") == 2
        assert lease_2.expires_at > lease_1.expires_at

        # Advance past refreshed 300s TTL while BOTH transfers are active
        clock.advance(301.0)
        assert store.is_expired("transfer-job")
        # New HEAD / GET immediately get ArtifactExpiredError while files stay intact on disk!
        with pytest.raises(ArtifactExpiredError):
            store.inspect("transfer-job")
        with pytest.raises(ArtifactExpiredError):
            store.acquire_transfer("transfer-job")
        assert ws.is_dir()
        assert mp3.read_bytes() == payload
        assert store.total_used_bytes() == len(payload)
        assert expired_callbacks == []

        # Releasing lease_1 twice is idempotent; lease_2 still protects workspace
        lease_1.release()
        lease_1.release()
        assert store.active_transfer_count("transfer-job") == 1
        assert ws.is_dir()
        assert expired_callbacks == []

        # Releasing lease_2 drops refcount to 0 -> workspace deleted & on_expired fires ONCE
        lease_2.release()
        assert store.active_transfer_count("transfer-job") == 0
        assert not ws.exists()
        assert store.total_used_bytes() == 0
        assert expired_callbacks == ["transfer-job"]

        # Subsequent acquire_transfer raises ArtifactExpiredError (not NotFoundError)
        with pytest.raises(ArtifactExpiredError):
            store.acquire_transfer("transfer-job")
        assert expired_callbacks == ["transfer-job"]
    finally:
        await store.shutdown()


async def test_acquire_transfer_context_manager_and_proactive_background_timer_expiry(
    tmp_path: Path,
) -> None:
    clock = _FakeClock(initial=20_000.0)
    expired_callbacks: list[str] = []
    store = ArtifactStore(
        temp_dir=tmp_path / "tmp",
        artifact_ttl_seconds=300.0,
        clock=clock,
    )
    try:
        # Unknown job raises NotFoundError on acquire_transfer
        with pytest.raises(NotFoundError):
            store.acquire_transfer("missing-job")

        ws = store.open_workspace("timer-job")
        mp3 = ws / "bg.mp3"
        mp3.write_bytes(b"ID3-BG")
        track = _make_track(name="Background Expiry", artist="Clock")
        store.finalize_track("timer-job", track, mp3, on_expired=expired_callbacks.append)

        # Context manager acquires and releases cleanly
        with store.acquire_transfer("timer-job") as lease:
            assert store.active_transfer_count("timer-job") == 1
            assert lease.file_path.read_bytes() == b"ID3-BG"
        assert store.active_transfer_count("timer-job") == 0

        # Advancing clock past TTL lets the background timer expire proactively with NO inspect()
        clock.advance(300.0)
        for _ in range(50):
            if expired_callbacks:
                break
            await asyncio.sleep(0.005)
        assert expired_callbacks == ["timer-job"]
        assert not ws.exists()
        assert store.active_timer_tasks() == set()
        assert store.is_expired("timer-job")
    finally:
        await store.shutdown()


async def test_shutdown_cancels_all_timers_and_removes_workspaces_without_firing_expired_callbacks(
    tmp_path: Path,
) -> None:
    clock = _FakeClock()
    expired_callbacks: list[str] = []
    store = ArtifactStore(
        temp_dir=tmp_path / "tmp",
        artifact_ttl_seconds=300.0,
        clock=clock,
    )
    ws = store.open_workspace("shutdown-job")
    mp3 = ws / "shut.mp3"
    mp3.write_bytes(b"ID3-SHUT")
    store.finalize_track(
        "shutdown-job",
        _make_track(name="Shut", artist="Down"),
        mp3,
        on_expired=expired_callbacks.append,
    )
    timers = store.active_timer_tasks()
    assert len(timers) == 1
    assert ws.is_dir()

    await store.shutdown()
    assert all(task.done() for task in timers)
    assert store.active_timer_tasks() == set()
    assert not ws.exists()
    assert store.total_used_bytes() == 0
    assert expired_callbacks == []

    # Idempotent shutdown
    await store.shutdown()


async def test_edge_cases_missing_disk_file_release_past_deadline_and_validation(
    tmp_path: Path,
) -> None:
    with pytest.raises(ValueError, match="artifact_ttl_seconds"):
        ArtifactStore(artifact_ttl_seconds=0)
    with pytest.raises(ValueError, match="timer_poll_interval_seconds"):
        ArtifactStore(timer_poll_interval_seconds=-1.0)

    clock = _FakeClock(initial=30_000.0)
    expired_callbacks: list[str] = []
    store = ArtifactStore(
        temp_dir=tmp_path / "tmp",
        artifact_ttl_seconds=300.0,
        clock=clock,
        on_expired=expired_callbacks.append,
    )
    try:
        # 1. Vanished on-disk Artifact transitions cleanly to ArtifactExpiredError
        ws1 = store.open_workspace("vanished-job")
        mp3_1 = ws1 / "gone.mp3"
        mp3_1.write_bytes(b"ID3-GONE")
        store.finalize_track("vanished-job", _make_track(name="Gone", artist="A"), mp3_1)
        mp3_1.unlink()
        with pytest.raises(ArtifactExpiredError):
            store.inspect("vanished-job")
        assert store.is_expired("vanished-job")
        assert not ws1.exists()
        assert expired_callbacks == ["vanished-job"]

        # 2. Release past deadline cleans up immediately even if timer hasn't ticked yet
        ws2 = store.open_workspace("fast-release-job")
        mp3_2 = ws2 / "fast.mp3"
        mp3_2.write_bytes(b"ID3-FAST")
        store.finalize_track("fast-release-job", _make_track(name="Fast", artist="B"), mp3_2)
        lease = store.acquire_transfer("fast-release-job")
        clock.advance(305.0)
        # Immediately release without waiting for background timer or calling inspect()
        lease.release()
        assert not ws2.exists()
        assert store.is_expired("fast-release-job")
        assert expired_callbacks == ["vanished-job", "fast-release-job"]

        # 3. Missing workspace or missing MP3 raises FileNotFoundError
        with pytest.raises(FileNotFoundError):
            store.finalize_track("no-ws", _make_track(), tmp_path / "missing.mp3")
        store.open_workspace("empty-ws")
        with pytest.raises(FileNotFoundError):
            store.finalize_track("empty-ws", _make_track(), tmp_path / "missing.mp3")
    finally:
        await store.shutdown()


async def test_background_timer_marks_deferred_expiry_during_active_transfer(
    tmp_path: Path,
) -> None:
    clock = _FakeClock(initial=40_000.0)
    expired_callbacks: list[str] = []
    store = ArtifactStore(
        temp_dir=tmp_path / "tmp",
        artifact_ttl_seconds=300.0,
        clock=clock,
        on_expired=expired_callbacks.append,
    )
    try:
        ws = store.open_workspace("deferred-bg-job")
        mp3 = ws / "bg.mp3"
        mp3.write_bytes(b"ID3-DEFERRED")
        store.finalize_track("deferred-bg-job", _make_track(name="BG", artist="Stream"), mp3)

        lease = store.acquire_transfer("deferred-bg-job")
        assert len(store.active_timer_tasks()) == 1

        # Advance past TTL and let the background timer task fire proactively while lease is held
        clock.advance(301.0)
        for _ in range(50):
            if not store.active_timer_tasks():
                break
            await asyncio.sleep(0.005)

        # Timer exited after marking expired; workspace remains protected until release()
        assert store.active_timer_tasks() == set()
        assert ws.is_dir()
        assert expired_callbacks == []
        with pytest.raises(ArtifactExpiredError):
            store.inspect("deferred-bg-job")

        lease.release()
        assert not ws.exists()
        assert expired_callbacks == ["deferred-bg-job"]
    finally:
        await store.shutdown()
