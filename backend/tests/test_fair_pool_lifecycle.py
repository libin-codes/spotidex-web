import asyncio
import threading
from collections.abc import Callable
from pathlib import Path

import httpx
import pytest

from app.config import Settings
from app.main import create_app
from app.models import (
    AlbumModel,
    DownloadJob,
    DownloadJobType,
    DownloadStatus,
    PlaylistModel,
    TrackDownloadStatus,
    TrackModel,
)
from app.services.downloader import _sanitize_filename_part
from app.services.job_store import InMemoryJobRepository
from tests.conftest import make_mock_spotify_transport


def _offline_settings(tmp_path: Path, **overrides: object) -> Settings:
    base: dict[str, object] = {
        "client_id": "test-client-id",
        "client_secret": "test-client-secret",
        "temp_dir": tmp_path / "tmp",
        "cache_db_path": tmp_path / "cache" / "cache.sqlite3",
    }
    base.update(overrides)
    return Settings(_env_file=None, **base)  # type: ignore[arg-type]


def _write_fake_mp3(track: TrackModel, output_dir: str, payload: bytes | None = None) -> Path:
    safe_name = _sanitize_filename_part(track.name) or "track"
    safe_artist = _sanitize_filename_part(track.artists[0]) if track.artists else ""
    stem = f"{safe_name} - {safe_artist}" if safe_artist else safe_name
    mp3_path = Path(output_dir) / f"{stem}.mp3"
    mp3_path.write_bytes(payload if payload is not None else b"ID3" + b"\x00" * 1024)
    return mp3_path


def _make_track(
    index: int,
    *,
    name: str | None = None,
    artist: str = "Artist One",
) -> TrackModel:
    return TrackModel(
        spotify_id=f"TrackId{index:015d}",
        name=name if name is not None else f"Track {index}",
        cover_url="",
        artists=[artist],
        album_name="Test Album",
        year="2026",
        duration_seconds=180,
    )


def _make_playlist(index: int, tracks: list[TrackModel], name: str | None = None) -> PlaylistModel:
    return PlaylistModel(
        spotify_id=f"PlaylistId{index:012d}",
        name=name if name is not None else f"Playlist {index}",
        cover_url="",
        creator="Tester",
        length=len(tracks),
        tracks=tracks,
        duration_seconds=sum(t.duration_seconds for t in tracks),
    )


def _make_album(index: int, tracks: list[TrackModel], name: str | None = None) -> AlbumModel:
    return AlbumModel(
        spotify_id=f"AlbumId{index:015d}",
        name=name if name is not None else f"Album {index}",
        cover_url="",
        artists=["Album Artist"],
        length=len(tracks),
        tracks=tracks,
        duration_seconds=sum(t.duration_seconds for t in tracks),
    )


async def _wait_for_status(
    client: httpx.AsyncClient,
    job_id: str,
    expected: set[str],
    *,
    timeout: float = 3.0,
) -> dict[str, object]:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    last_body: dict[str, object] = {}
    while loop.time() < deadline:
        res = await client.get(f"/download/{job_id}")
        if res.status_code == 200:
            last_body = res.json()
            if str(last_body.get("status")) in expected:
                return last_body
        await asyncio.sleep(0.01)
    raise AssertionError(
        f"Download Job {job_id} did not reach {expected}; last status={last_body.get('status')}"
    )


def test_overall_progress_accounts_smoothly_for_completed_and_failed_tracks(
    tmp_path: Path,
) -> None:
    _ = tmp_path
    repo = InMemoryJobRepository()
    tracks = [_make_track(i) for i in range(4)]
    job = repo.create("Partial Fail Playlist", DownloadJobType.PLAYLIST, tracks)
    job_id = job.job_id

    observed: list[float] = []

    def record(updated: DownloadJob | None) -> float:
        assert updated is not None
        progress = float(updated.overall_progress)
        observed.append(progress)
        return progress

    record(repo.set_status(job_id, DownloadStatus.DOWNLOADING))

    # Track 0 downloads and completes -> 23.75%
    record(repo.update_track_progress(job_id, 0, TrackDownloadStatus.DOWNLOADING, 50.0))
    p_after_t0 = record(repo.mark_track_completed(job_id, 0))
    assert p_after_t0 == 23.75

    # Track 1 reaches 80% -> 42.75%, then fails -> must NOT jump backward, must advance to 47.5%
    p_t1_mid = record(repo.update_track_progress(job_id, 1, TrackDownloadStatus.DOWNLOADING, 80.0))
    assert p_t1_mid == 42.75

    failed_snap = repo.mark_track_failed(job_id, 1, "Audio source unavailable")
    p_after_t1_fail = record(failed_snap)
    assert p_after_t1_fail == 47.5
    assert failed_snap is not None
    assert failed_snap.tracks[1].status == TrackDownloadStatus.FAILED
    assert failed_snap.tracks[1].percent == 0.0

    # Track 2 starts, hits 60%, retries transiently back to 0% -> overall must NOT jump backward
    p_t2_mid = record(repo.update_track_progress(job_id, 2, TrackDownloadStatus.DOWNLOADING, 60.0))
    p_t2_retry = record(repo.update_track_progress(job_id, 2, TrackDownloadStatus.DOWNLOADING, 0.0))
    assert p_t2_retry >= p_t2_mid
    p_after_t2 = record(repo.mark_track_completed(job_id, 2))
    assert p_after_t2 == 71.25

    # Track 3 completes -> reaches full 95.0% downloading ceiling despite Track 1 having failed
    p_after_t3 = record(repo.mark_track_completed(job_id, 3))
    assert p_after_t3 == 95.0

    # Packaging -> 97.0%, Completed -> 100.0%
    assert record(repo.set_status(job_id, DownloadStatus.PACKAGING)) == 97.0
    assert record(repo.set_status(job_id, DownloadStatus.COMPLETED)) == 100.0

    # Strictly non-decreasing across the entire lifecycle
    assert observed == sorted(observed)


async def test_global_active_job_cap_returns_503_with_retry_after_and_recovers_after_completion(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    gate_track_1 = threading.Event()
    gate_track_2 = threading.Event()
    started_ids: set[str] = set()
    started_lock = threading.Lock()

    t1 = _make_track(1, name="Alpha")
    t2 = _make_track(2, name="Beta")
    t3 = _make_track(3, name="Gamma")
    playlist = _make_playlist(1, [t3])
    album = _make_album(1, [t3])

    def _gated_download(
        track: TrackModel,
        output_dir: str,
        on_progress: Callable[[float], None],
    ) -> None:
        with started_lock:
            started_ids.add(track.spotify_id)
        on_progress(50.0)
        if track.spotify_id == t1.spotify_id:
            gate_track_1.wait(timeout=5.0)
        elif track.spotify_id == t2.spotify_id:
            gate_track_2.wait(timeout=5.0)
        _write_fake_mp3(track, output_dir)

    monkeypatch.setattr("app.services.download_manager.download_track", _gated_download)

    app = create_app(
        settings=_offline_settings(tmp_path, max_active_jobs=2, max_active_jobs_per_ip=2),
        spotify_transport=make_mock_spotify_transport(
            tracks=[t1, t2, t3],
            playlists=[playlist],
            albums=[album],
        ),
    )

    try:
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test"
            ) as client,
        ):
            r1 = await client.post("/download/track", json={"spotify_id": t1.spotify_id})
            r2 = await client.post("/download/track", json={"spotify_id": t2.spotify_id})
            assert r1.status_code == 200
            assert r2.status_code == 200
            job_1 = r1.json()["job_id"]
            job_2 = r2.json()["job_id"]

            # All three download creation endpoints reject with 503 + Retry-After when saturated
            for endpoint, payload in (
                ("/download/track", {"spotify_id": t3.spotify_id}),
                ("/download/playlist", {"spotify_id": playlist.spotify_id}),
                ("/download/album", {"spotify_id": album.spotify_id}),
            ):
                saturated = await client.post(endpoint, json=payload)
                assert saturated.status_code == 503
                assert int(saturated.headers["retry-after"]) >= 1
                body = saturated.json()
                assert body["code"] == "service_unavailable"
                assert isinstance(body["retry_after"], int) and body["retry_after"] >= 1
                assert isinstance(body["detail"], str) and body["detail"]

            # Completing job 1 frees an active slot even while its completed Artifact stays live
            gate_track_1.set()
            await _wait_for_status(client, job_1, {DownloadStatus.COMPLETED.value})
            assert (await client.head(f"/download/{job_1}/file")).status_code == 200

            r3 = await client.post("/download/track", json={"spotify_id": t3.spotify_id})
            assert r3.status_code == 200
            job_3 = r3.json()["job_id"]
            await _wait_for_status(client, job_3, {DownloadStatus.COMPLETED.value})

            # Cancelling job 2 also frees capacity cleanly
            cancel_res = await client.delete(f"/download/{job_2}")
            assert cancel_res.status_code == 200
            assert app.state.download_manager.active_job_count() == 0
    finally:
        gate_track_1.set()
        gate_track_2.set()


async def test_global_and_per_job_concurrency_caps_are_enforced_across_concurrent_jobs(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    lock = threading.Lock()
    active_global = 0
    peak_global = 0
    active_by_group: dict[str, int] = {}
    peak_by_group: dict[str, int] = {}

    playlists: list[PlaylistModel] = []
    track_to_group: dict[str, str] = {}
    all_tracks: list[TrackModel] = []
    for p_idx in range(3):
        group_name = f"group-{p_idx}"
        group_tracks = [
            _make_track(p_idx * 10 + t_idx, name=f"P{p_idx} Track {t_idx}") for t_idx in range(4)
        ]
        for t in group_tracks:
            track_to_group[t.spotify_id] = group_name
        all_tracks.extend(group_tracks)
        playlists.append(_make_playlist(p_idx + 1, group_tracks, name=f"Playlist {p_idx}"))

    def _measured_download(
        track: TrackModel,
        output_dir: str,
        on_progress: Callable[[float], None],
    ) -> None:
        nonlocal active_global, peak_global
        group = track_to_group[track.spotify_id]
        with lock:
            active_global += 1
            peak_global = max(peak_global, active_global)
            active_by_group[group] = active_by_group.get(group, 0) + 1
            peak_by_group[group] = max(peak_by_group.get(group, 0), active_by_group[group])
        try:
            on_progress(50.0)
            threading.Event().wait(0.04)
            _write_fake_mp3(track, output_dir)
        finally:
            with lock:
                active_global -= 1
                active_by_group[group] -= 1

    monkeypatch.setattr("app.services.download_manager.download_track", _measured_download)

    app = create_app(
        settings=_offline_settings(
            tmp_path,
            max_global_concurrent_tracks=4,
            max_per_job_concurrent_tracks=2,
            max_active_jobs=10,
            max_active_jobs_per_ip=10,
        ),
        spotify_transport=make_mock_spotify_transport(tracks=all_tracks, playlists=playlists),
    )

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client,
    ):
        responses = await asyncio.gather(
            *[
                client.post("/download/playlist", json={"spotify_id": pl.spotify_id})
                for pl in playlists
            ]
        )
        assert all(r.status_code == 200 for r in responses)
        job_ids = [r.json()["job_id"] for r in responses]

        results = await asyncio.gather(
            *[_wait_for_status(client, jid, {DownloadStatus.COMPLETED.value}) for jid in job_ids]
        )
        assert all(r["completed"] == 4 for r in results)

    assert 1 <= peak_global <= 4
    assert peak_global >= 3  # Actually utilizes global pool concurrency across jobs
    assert len(peak_by_group) == 3
    for group_peak in peak_by_group.values():
        assert 1 <= group_peak <= 2


async def test_single_track_job_makes_prompt_progress_alongside_saturated_large_playlists(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    playlist_a_tracks = [_make_track(100 + i, name=f"A Track {i}") for i in range(8)]
    playlist_b_tracks = [_make_track(200 + i, name=f"B Track {i}") for i in range(8)]
    single_track = _make_track(999, name="Urgent Single")

    playlist_a = _make_playlist(10, playlist_a_tracks, name="Large Playlist A")
    playlist_b = _make_playlist(11, playlist_b_tracks, name="Large Playlist B")

    lock = threading.Lock()
    in_flight_ids: list[str] = []
    started_order: list[str] = []
    four_slots_filled = threading.Event()
    release_first_slot = threading.Event()
    release_all_playlists = threading.Event()
    first_playlist_track_id: str | None = None

    def _fairness_download(
        track: TrackModel,
        output_dir: str,
        on_progress: Callable[[float], None],
    ) -> None:
        nonlocal first_playlist_track_id
        on_progress(25.0)
        with lock:
            started_order.append(track.spotify_id)
            in_flight_ids.append(track.spotify_id)
            if track.spotify_id != single_track.spotify_id and first_playlist_track_id is None:
                first_playlist_track_id = track.spotify_id
            if len(in_flight_ids) == 4:
                four_slots_filled.set()

        if track.spotify_id == single_track.spotify_id:
            _write_fake_mp3(track, output_dir)
            return

        if track.spotify_id == first_playlist_track_id:
            release_first_slot.wait(timeout=5.0)
        else:
            release_all_playlists.wait(timeout=5.0)
        _write_fake_mp3(track, output_dir)

    monkeypatch.setattr("app.services.download_manager.download_track", _fairness_download)

    app = create_app(
        settings=_offline_settings(
            tmp_path,
            max_global_concurrent_tracks=4,
            max_per_job_concurrent_tracks=2,
            max_active_jobs=10,
            max_active_jobs_per_ip=10,
        ),
        spotify_transport=make_mock_spotify_transport(
            tracks=[*playlist_a_tracks, *playlist_b_tracks, single_track],
            playlists=[playlist_a, playlist_b],
        ),
    )

    try:
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test"
            ) as client,
        ):
            res_a = await client.post(
                "/download/playlist", json={"spotify_id": playlist_a.spotify_id}
            )
            res_b = await client.post(
                "/download/playlist", json={"spotify_id": playlist_b.spotify_id}
            )
            assert res_a.status_code == 200
            assert res_b.status_code == 200
            job_a = res_a.json()["job_id"]
            job_b = res_b.json()["job_id"]

            # Wait until all 4 global slots are saturated (2 from A, 2 from B)
            for _ in range(100):
                if four_slots_filled.is_set():
                    break
                await asyncio.sleep(0.01)
            assert four_slots_filled.is_set()

            # Submit single-Track job while 12 playlist tracks are waiting behind 4 busy slots
            res_c = await client.post(
                "/download/track", json={"spotify_id": single_track.spotify_id}
            )
            assert res_c.status_code == 200
            job_c = res_c.json()["job_id"]

            # Let event loop enqueue C's Track Task into the global pool before releasing 1 slot
            await asyncio.sleep(0.02)
            release_first_slot.set()

            # Single-Track job MUST claim the very first freed slot and finish promptly
            # while the two large Playlists are still blocked!
            completed_c = await _wait_for_status(
                client,
                job_c,
                {DownloadStatus.COMPLETED.value},
                timeout=2.0,
            )
            assert completed_c["status"] == DownloadStatus.COMPLETED.value
            assert started_order[4] == single_track.spotify_id

            # Release remaining playlist tracks and confirm both Playlists finish cleanly
            release_all_playlists.set()
            done_a, done_b = await asyncio.gather(
                _wait_for_status(client, job_a, {DownloadStatus.COMPLETED.value}),
                _wait_for_status(client, job_b, {DownloadStatus.COMPLETED.value}),
            )
            assert done_a["completed"] == 8
            assert done_b["completed"] == 8
    finally:
        release_first_slot.set()
        release_all_playlists.set()


async def test_retry_backoff_releases_global_worker_slot_for_other_jobs(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.services.cleanup import CleanupManager
    from app.services.download_manager import DownloadManager

    flaky_track = _make_track(501, name="Flaky Song")
    fast_track = _make_track(502, name="Fast Song")
    flaky_attempts = 0
    backoff_entered = asyncio.Event()
    release_backoff = asyncio.Event()

    async def _gated_sleep(_delay: float) -> None:
        backoff_entered.set()
        await release_backoff.wait()

    def _fake_download(
        track: TrackModel,
        output_dir: str,
        on_progress: Callable[[float], None],
    ) -> None:
        nonlocal flaky_attempts
        if track.spotify_id == flaky_track.spotify_id:
            flaky_attempts += 1
            if flaky_attempts == 1:
                raise TimeoutError("transient upstream timeout")
        on_progress(97.0)
        _write_fake_mp3(track, output_dir)

    monkeypatch.setattr("app.services.download_manager.download_track", _fake_download)

    settings = _offline_settings(
        tmp_path,
        max_global_concurrent_tracks=1,
        max_per_job_concurrent_tracks=1,
    )
    manager = DownloadManager(
        cleanup=CleanupManager(temp_dir=tmp_path / "tmp"),
        settings=settings,
        sleep_fn=_gated_sleep,
    )
    app = create_app(
        settings=settings,
        download_manager=manager,
        spotify_transport=make_mock_spotify_transport(tracks=[flaky_track, fast_track]),
    )

    try:
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test"
            ) as client,
        ):
            r_flaky = await client.post(
                "/download/track", json={"spotify_id": flaky_track.spotify_id}
            )
            assert r_flaky.status_code == 200
            flaky_job_id = r_flaky.json()["job_id"]

            await asyncio.wait_for(backoff_entered.wait(), timeout=2.0)

            # Even with max_global=1, fast_track completes while flaky_track sleeps in backoff
            r_fast = await client.post(
                "/download/track", json={"spotify_id": fast_track.spotify_id}
            )
            assert r_fast.status_code == 200
            fast_job_id = r_fast.json()["job_id"]
            fast_done = await _wait_for_status(
                client, fast_job_id, {DownloadStatus.COMPLETED.value}, timeout=2.0
            )
            assert fast_done["status"] == DownloadStatus.COMPLETED.value

            release_backoff.set()
            flaky_done = await _wait_for_status(
                client, flaky_job_id, {DownloadStatus.COMPLETED.value}, timeout=2.0
            )
            assert flaky_done["status"] == DownloadStatus.COMPLETED.value
            assert flaky_attempts == 2
    finally:
        release_backoff.set()


class _ManualClock:
    def __init__(self, initial: float = 1000.0) -> None:
        self._now = initial

    def __call__(self) -> float:
        return self._now

    def advance(self, seconds: float) -> None:
        self._now += seconds


async def test_abandoned_in_progress_job_auto_cancels_after_grace_window_and_cleans_temp_dir(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = _ManualClock()
    started_tracks: list[str] = []
    first_started = threading.Event()
    first_exited = threading.Event()
    release_first = threading.Event()

    tracks = [_make_track(700 + i, name=f"Abandoned Track {i}") for i in range(4)]
    playlist = _make_playlist(70, tracks, name="Abandoned Playlist")

    def _gated_download(
        track: TrackModel,
        output_dir: str,
        on_progress: Callable[[float], None],
    ) -> None:
        started_tracks.append(track.spotify_id)
        on_progress(20.0)
        first_started.set()
        try:
            release_first.wait(timeout=5.0)
            _write_fake_mp3(track, output_dir)
        except OSError:
            pass
        finally:
            first_exited.set()

    monkeypatch.setattr("app.services.download_manager.download_track", _gated_download)

    app = create_app(
        settings=_offline_settings(
            tmp_path,
            max_per_job_concurrent_tracks=1,
            abandonment_grace_seconds=120,
        ),
        spotify_transport=make_mock_spotify_transport(tracks=tracks, playlists=[playlist]),
        clock=clock,
    )

    try:
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test"
            ) as client,
        ):
            post_res = await client.post(
                "/download/playlist",
                json={"spotify_id": playlist.spotify_id},
            )
            assert post_res.status_code == 200
            job_id = post_res.json()["job_id"]

            for _ in range(100):
                if first_started.is_set():
                    break
                await asyncio.sleep(0.01)
            assert first_started.is_set()

            manager = app.state.download_manager
            job_dir_str = manager.get_job_dir(job_id)
            assert job_dir_str is not None
            job_dir = Path(job_dir_str)
            assert job_dir.is_dir()

            # Before grace window elapses (119s < 120s), job MUST remain downloading
            clock.advance(119.0)
            await asyncio.sleep(0.06)
            mid_job = manager.get_job(job_id)
            assert mid_job is not None
            assert mid_job.status == DownloadStatus.DOWNLOADING
            assert job_dir.is_dir()

            # Crossing 120s grace window with zero observers triggers automatic cancellation
            clock.advance(2.0)
            cancelled = None
            for _ in range(100):
                current = manager.get_job(job_id)
                if current is not None and current.status == DownloadStatus.CANCELLED:
                    cancelled = current
                    break
                await asyncio.sleep(0.01)
            assert cancelled is not None
            assert cancelled.status == DownloadStatus.CANCELLED

            # Temp dir removed, remaining Track Tasks never start, /file returns 409 Conflict
            release_first.set()
            for _ in range(100):
                if first_exited.is_set():
                    break
                await asyncio.sleep(0.01)
            assert first_exited.is_set()
            assert started_tracks == [tracks[0].spotify_id]
            assert not job_dir.exists()

            file_res = await client.get(f"/download/{job_id}/file")
            assert file_res.status_code == 409
            assert file_res.json()["code"] == "conflict"
    finally:
        release_first.set()


def test_http_polls_and_websocket_observers_prevent_abandonment_and_completed_jobs_unaffected(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import time as time_mod

    from starlette.testclient import TestClient

    clock = _ManualClock()
    started = threading.Event()
    release = threading.Event()
    in_flight_track = _make_track(710, name="Observed Track")
    quick_track = _make_track(711, name="Quick Completed Track")

    def _mode_download(
        track: TrackModel,
        output_dir: str,
        on_progress: Callable[[float], None],
    ) -> None:
        on_progress(50.0)
        if track.spotify_id == in_flight_track.spotify_id:
            started.set()
            try:
                release.wait(timeout=5.0)
                _write_fake_mp3(track, output_dir)
            except OSError:
                pass
            return
        _write_fake_mp3(track, output_dir)

    monkeypatch.setattr("app.services.download_manager.download_track", _mode_download)

    app = create_app(
        settings=_offline_settings(
            tmp_path,
            abandonment_grace_seconds=120,
            artifact_ttl_seconds=300,
        ),
        spotify_transport=make_mock_spotify_transport(tracks=[in_flight_track, quick_track]),
        clock=clock,
    )

    with TestClient(app) as client:
        try:
            # 1. Completed job must NEVER be cancelled by the abandonment guard
            quick_res = client.post("/download/track", json={"spotify_id": quick_track.spotify_id})
            assert quick_res.status_code == 200
            quick_job_id = quick_res.json()["job_id"]
            deadline = time_mod.monotonic() + 2.0
            while time_mod.monotonic() < deadline:
                snap = app.state.download_manager.get_job(quick_job_id)
                if snap is not None and snap.status == DownloadStatus.COMPLETED:
                    break
                time_mod.sleep(0.01)

            # 2. In-flight job kept alive by HTTP status polls
            post_res = client.post(
                "/download/track", json={"spotify_id": in_flight_track.spotify_id}
            )
            assert post_res.status_code == 200
            job_id = post_res.json()["job_id"]
            assert started.wait(timeout=2.0)

            clock.advance(90.0)
            poll_res = client.get(f"/download/{job_id}")
            assert poll_res.status_code == 200
            assert poll_res.json()["status"] == "downloading"

            # Advance another 90s (180s total, 90s since HTTP poll) -> still alive
            clock.advance(90.0)
            time_mod.sleep(0.06)
            mid_job = app.state.download_manager.get_job(job_id)
            assert mid_job is not None and mid_job.status == DownloadStatus.DOWNLOADING

            # 3. Active WebSocket subscriber keeps job alive well past grace window (300s)
            with client.websocket_connect(f"/download/{job_id}/status") as ws:
                snap = ws.receive_json()
                assert snap["status"] == "downloading"
                clock.advance(300.0)
                time_mod.sleep(0.06)
                still_alive = app.state.download_manager.get_job(job_id)
                assert still_alive is not None and still_alive.status == DownloadStatus.DOWNLOADING

            # Wait for WS disconnect cleanup
            deadline = time_mod.monotonic() + 2.0
            while (
                time_mod.monotonic() < deadline
                and app.state.event_broker.subscriber_count(job_id) > 0
            ):
                time_mod.sleep(0.01)

            # 4. Disconnecting WS grants a fresh 120s mobile-backgrounding grace window
            clock.advance(100.0)
            time_mod.sleep(0.06)
            grace_job = app.state.download_manager.get_job(job_id)
            assert grace_job is not None and grace_job.status == DownloadStatus.DOWNLOADING

            # Completed job is STILL completed and downloadable after >500s of clock advance!
            assert client.head(f"/download/{quick_job_id}/file").status_code == 200

            # 5. Exceeding grace window after WS disconnect auto-cancels the in-flight job
            clock.advance(25.0)
            deadline = time_mod.monotonic() + 2.0
            cancelled_job = None
            while time_mod.monotonic() < deadline:
                cur = app.state.download_manager.get_job(job_id)
                if cur is not None and cur.status == DownloadStatus.CANCELLED:
                    cancelled_job = cur
                    break
                time_mod.sleep(0.01)
            assert cancelled_job is not None
            assert cancelled_job.status == DownloadStatus.CANCELLED
        finally:
            release.set()


async def test_graceful_shutdown_cancels_all_tracked_background_tasks_and_sweeps_temp_dirs(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    temp_root = tmp_path / "tmp"
    temp_root.mkdir(parents=True)
    orphan_a = temp_root / "spotidex_orphan_fresh"
    orphan_b = temp_root / "spotidex_orphan_nested"
    orphan_a.mkdir()
    orphan_b.mkdir()
    (orphan_b / "stale.mp3").write_bytes(b"stale")
    unrelated = temp_root / "unrelated_dir"
    unrelated.mkdir()

    started_active = threading.Event()
    release_active = threading.Event()
    quick_track = _make_track(801, name="Done Before Shutdown")
    slow_tracks = [_make_track(810 + i, name=f"InFlight {i}") for i in range(4)]
    slow_playlist = _make_playlist(80, slow_tracks, name="Active At Shutdown")

    def _mode_download(
        track: TrackModel,
        output_dir: str,
        on_progress: Callable[[float], None],
    ) -> None:
        on_progress(30.0)
        if track.spotify_id == quick_track.spotify_id:
            _write_fake_mp3(track, output_dir)
            return
        started_active.set()
        try:
            release_active.wait(timeout=5.0)
            _write_fake_mp3(track, output_dir)
        except OSError:
            pass

    monkeypatch.setattr("app.services.download_manager.download_track", _mode_download)

    app = create_app(
        settings=_offline_settings(
            tmp_path,
            temp_dir=temp_root,
            max_global_concurrent_tracks=4,
            max_per_job_concurrent_tracks=2,
            artifact_ttl_seconds=300,
        ),
        spotify_transport=make_mock_spotify_transport(
            tracks=[quick_track, *slow_tracks],
            playlists=[slow_playlist],
        ),
    )

    tracked_tasks: list[asyncio.Task[object]] = []
    active_job_dirs: list[Path] = []
    try:
        async with app.router.lifespan_context(app):
            # Startup swept ALL orphaned spotidex_* dirs while preserving unrelated dirs
            assert not orphan_a.exists()
            assert not orphan_b.exists()
            assert unrelated.is_dir()

            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                # 1. Completed job (leaves live Artifact + cleanup timer)
                r_quick = await client.post(
                    "/download/track", json={"spotify_id": quick_track.spotify_id}
                )
                assert r_quick.status_code == 200
                quick_job_id = r_quick.json()["job_id"]
                await _wait_for_status(client, quick_job_id, {DownloadStatus.COMPLETED.value})

                # 2. In-progress Collection job (occupies worker pool + job task)
                r_slow = await client.post(
                    "/download/playlist", json={"spotify_id": slow_playlist.spotify_id}
                )
                assert r_slow.status_code == 200
                slow_job_id = r_slow.json()["job_id"]

                for _ in range(100):
                    if started_active.is_set():
                        break
                    await asyncio.sleep(0.01)
                assert started_active.is_set()

                manager = app.state.download_manager
                for jid in (quick_job_id, slow_job_id):
                    jdir = manager.get_job_dir(jid)
                    assert jdir is not None
                    active_job_dirs.append(Path(jdir))

                # Capture all running background tasks managed by DownloadManager
                tracked_tasks.extend(manager.worker_pool.worker_tasks)
                tracked_tasks.extend(manager.active_background_tasks())
                assert len(tracked_tasks) >= 5  # 4 global workers + abandonment watcher + job task
                assert any(not t.done() for t in tracked_tasks)
            release_active.set()
    finally:
        release_active.set()

    # After lifespan shutdown: every tracked background task is done and ALL job temp dirs are gone
    assert all(task.done() for task in tracked_tasks)
    for job_dir in active_job_dirs:
        assert not job_dir.exists()
    assert list(temp_root.glob("spotidex_*")) == []
    assert unrelated.is_dir()


async def test_collection_zip_disambiguates_duplicate_sanitized_filenames_deterministically(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import io
    import zipfile

    tracks = [
        _make_track(900, name="Love / Hate", artist="Artist A"),
        _make_track(901, name="Love / Hate", artist="Artist A (2)"),
        _make_track(902, name="Love: Hate", artist="Artist A"),
        _make_track(903, name="LOVE? HATE", artist="artist a"),
    ]
    playlist = _make_playlist(90, tracks, name="Duplicate Names Mix")
    payloads = {t.spotify_id: f"ID3-PAYLOAD-{idx}".encode() for idx, t in enumerate(tracks)}

    track_2_done = threading.Event()

    def _out_of_order_download(
        track: TrackModel,
        output_dir: str,
        on_progress: Callable[[float], None],
    ) -> None:
        on_progress(50.0)
        # Force Track 0 to finish AFTER Track 2 to prove ZIP naming is strictly Track-order
        if track.spotify_id == tracks[0].spotify_id:
            track_2_done.wait(timeout=2.0)
        _write_fake_mp3(track, output_dir, payload=payloads[track.spotify_id])
        on_progress(97.0)
        if track.spotify_id == tracks[2].spotify_id:
            track_2_done.set()

    monkeypatch.setattr("app.services.download_manager.download_track", _out_of_order_download)

    app = create_app(
        settings=_offline_settings(
            tmp_path,
            max_global_concurrent_tracks=4,
            max_per_job_concurrent_tracks=4,
        ),
        spotify_transport=make_mock_spotify_transport(tracks=tracks, playlists=[playlist]),
    )

    try:
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test"
            ) as client,
        ):
            post_res = await client.post(
                "/download/playlist", json={"spotify_id": playlist.spotify_id}
            )
            assert post_res.status_code == 200
            job_id = post_res.json()["job_id"]

            done = await _wait_for_status(client, job_id, {DownloadStatus.COMPLETED.value})
            assert done["completed"] == 4
            assert done["filename"] == "Duplicate Names Mix.zip"

            file_res = await client.get(f"/download/{job_id}/file")
            assert file_res.status_code == 200
            assert file_res.headers["content-type"] == "application/zip"

            with zipfile.ZipFile(io.BytesIO(file_res.content), "r") as zf:
                assert zf.namelist() == [
                    "Love Hate - Artist A.mp3",
                    "Love Hate - Artist A (2).mp3",
                    "Love Hate - Artist A (3).mp3",
                    "LOVE HATE - artist a (4).mp3",
                ]
                assert zf.read("Love Hate - Artist A.mp3") == payloads[tracks[0].spotify_id]
                assert zf.read("Love Hate - Artist A (2).mp3") == payloads[tracks[1].spotify_id]
                assert zf.read("Love Hate - Artist A (3).mp3") == payloads[tracks[2].spotify_id]
                assert zf.read("LOVE HATE - artist a (4).mp3") == payloads[tracks[3].spotify_id]

            # Per-track staging subdirectories are cleaned up after atomic ZIP creation
            job_dir = Path(app.state.download_manager.get_job_dir(job_id) or "")
            assert [p.name for p in job_dir.iterdir()] == ["_archive.zip"]
    finally:
        track_2_done.set()


async def test_partial_failure_collection_progresses_smoothly_and_still_produces_zip_artifact(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import io
    import zipfile

    tracks = [
        _make_track(920, name="Broken Track", artist="Artist A"),
        _make_track(921, name="Survivor", artist="Artist B"),
    ]
    playlist = _make_playlist(92, tracks, name="Partial Recovery")

    def _partial_fail_download(
        track: TrackModel,
        output_dir: str,
        on_progress: Callable[[float], None],
    ) -> None:
        if track.spotify_id == tracks[0].spotify_id:
            on_progress(60.0)
            raise ValueError("No YouTube match found for Broken Track")
        on_progress(97.0)
        _write_fake_mp3(track, output_dir, payload=b"ID3-SURVIVOR")

    monkeypatch.setattr("app.services.download_manager.download_track", _partial_fail_download)

    app = create_app(
        settings=_offline_settings(tmp_path, max_per_job_concurrent_tracks=1),
        spotify_transport=make_mock_spotify_transport(tracks=tracks, playlists=[playlist]),
    )

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client,
    ):
        post_res = await client.post("/download/playlist", json={"spotify_id": playlist.spotify_id})
        assert post_res.status_code == 200
        job_id = post_res.json()["job_id"]

        seen_progress: list[float] = []
        async with app.state.download_manager.subscribe_job(job_id) as sub:
            while (frame := await asyncio.wait_for(sub.get(), timeout=3.0)) is not None:
                seen_progress.append(float(frame["overall_progress"]))  # type: ignore[arg-type]

        # Overall progress never stepped backward even when Track 0 failed at 60%
        assert seen_progress == sorted(seen_progress)

        done = await _wait_for_status(client, job_id, {DownloadStatus.COMPLETED.value})
        assert done["completed"] == 1
        assert done["failed"] == 1
        assert done["overall_progress"] == 100.0
        assert done["filename"] == "Partial Recovery.zip"

        file_res = await client.get(f"/download/{job_id}/file")
        assert file_res.status_code == 200
        assert file_res.headers["content-type"] == "application/zip"
        with zipfile.ZipFile(io.BytesIO(file_res.content), "r") as zf:
            assert zf.namelist() == ["Survivor - Artist B.mp3"]
            assert zf.read("Survivor - Artist B.mp3") == b"ID3-SURVIVOR"


async def test_head_is_strictly_read_only_while_get_refreshes_artifact_ttl(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.services.cleanup import CleanupManager
    from app.services.download_manager import DownloadManager

    t1 = _make_track(940, name="Head ReadOnly Track")
    t2 = _make_track(941, name="Get Refresh Track")
    t_busy = _make_track(942, name="In Flight Track")
    busy_started = threading.Event()
    busy_release = threading.Event()

    def _download(
        track: TrackModel,
        output_dir: str,
        on_progress: Callable[[float], None],
    ) -> None:
        on_progress(50.0)
        if track.spotify_id == t_busy.spotify_id:
            busy_started.set()
            try:
                busy_release.wait(timeout=5.0)
                _write_fake_mp3(track, output_dir)
            except OSError:
                pass
            return
        _write_fake_mp3(track, output_dir, payload=b"ID3" + b"X" * 2048)

    monkeypatch.setattr("app.services.download_manager.download_track", _download)

    settings = _offline_settings(tmp_path)
    cleanup = CleanupManager(temp_dir=tmp_path / "tmp", artifact_ttl_seconds=0.14)
    manager = DownloadManager(
        cleanup=cleanup,
        settings=settings,
        tombstone_ttl_seconds=30.0,
    )
    app = create_app(
        settings=settings,
        download_manager=manager,
        spotify_transport=make_mock_spotify_transport(tracks=[t1, t2, t_busy]),
    )

    try:
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test"
            ) as client,
        ):
            # 1. HEAD returns 404 on unknown job and 409 on in-progress job
            assert (await client.head("/download/missing-job/file")).status_code == 404

            busy_res = await client.post("/download/track", json={"spotify_id": t_busy.spotify_id})
            busy_job_id = busy_res.json()["job_id"]
            for _ in range(100):
                if busy_started.is_set():
                    break
                await asyncio.sleep(0.01)
            assert (await client.head(f"/download/{busy_job_id}/file")).status_code == 409
            await client.delete(f"/download/{busy_job_id}")
            busy_release.set()

            # 2. Repeated HEAD requests must NEVER mutate expires_at or extend the TTL
            r1 = await client.post("/download/track", json={"spotify_id": t1.spotify_id})
            job_1 = r1.json()["job_id"]
            done_1 = await _wait_for_status(client, job_1, {DownloadStatus.COMPLETED.value})
            initial_expires_1 = done_1["expires_at"]
            assert isinstance(initial_expires_1, str)

            # total_temp_bytes reports live Artifact size on disk
            assert cleanup.total_temp_bytes() == 2051

            await asyncio.sleep(0.05)
            head_1 = await client.head(f"/download/{job_1}/file")
            assert head_1.status_code == 200
            assert head_1.content == b""
            assert head_1.headers["content-type"] == "audio/mpeg"
            assert head_1.headers["content-length"] == "2051"
            assert "attachment;" in head_1.headers["content-disposition"]
            assert head_1.headers["x-content-type-options"] == "nosniff"
            assert head_1.headers["cache-control"] == "private, no-store"
            assert manager.get_job(job_1) is not None
            assert manager.get_job(job_1).expires_at == initial_expires_1  # type: ignore[union-attr]

            await asyncio.sleep(0.05)
            head_2 = await client.head(f"/download/{job_1}/file")
            assert head_2.status_code == 200
            assert manager.get_job(job_1).expires_at == initial_expires_1  # type: ignore[union-attr]

            # Wait past original 0.14s TTL: HEAD did NOT extend it -> now 410 Gone
            await asyncio.sleep(0.08)
            expired_head = await client.head(f"/download/{job_1}/file")
            assert expired_head.status_code == 410
            assert cleanup.total_temp_bytes() == 0

            # 3. GET refreshes expires_at and extends the Artifact TTL
            r2 = await client.post("/download/track", json={"spotify_id": t2.spotify_id})
            job_2 = r2.json()["job_id"]
            done_2 = await _wait_for_status(client, job_2, {DownloadStatus.COMPLETED.value})
            initial_expires_2 = str(done_2["expires_at"])

            await asyncio.sleep(0.08)
            get_res = await client.get(f"/download/{job_2}/file")
            assert get_res.status_code == 200
            assert len(get_res.content) == 2051
            refreshed_job_2 = manager.get_job(job_2)
            assert refreshed_job_2 is not None and refreshed_job_2.expires_at is not None
            assert refreshed_job_2.expires_at > initial_expires_2

            # At 0.17s total (> original 0.14s TTL, < 0.14s since GET), Artifact is STILL live!
            await asyncio.sleep(0.09)
            still_alive = await client.head(f"/download/{job_2}/file")
            assert still_alive.status_code == 200
    finally:
        busy_release.set()


async def _run_pausing_asgi_file_get(
    app: object,
    job_id: str,
    *,
    first_chunk_seen: asyncio.Event,
    resume_event: asyncio.Event,
    disconnect_after_pause: bool = False,
) -> tuple[int, bytes]:
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": f"/download/{job_id}/file",
        "raw_path": f"/download/{job_id}/file".encode(),
        "query_string": b"",
        "headers": [(b"host", b"test")],
        "client": ("127.0.0.1", 12345),
        "server": ("test", 80),
    }
    status_code = 0
    chunks: list[bytes] = []
    paused_once = False

    async def receive() -> dict[str, object]:
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message: dict[str, object]) -> None:
        nonlocal status_code, paused_once
        msg_type = message["type"]
        if msg_type == "http.response.start":
            status_code = int(message["status"])  # type: ignore[arg-type]
        elif msg_type == "http.response.body":
            body = bytes(message.get("body", b""))  # type: ignore[arg-type]
            if body:
                chunks.append(body)
            if not paused_once and bool(message.get("more_body", False)):
                paused_once = True
                first_chunk_seen.set()
                await resume_event.wait()
                if disconnect_after_pause:
                    raise ConnectionResetError("Simulated client disconnect mid-stream")

    await app(scope, receive, send)  # type: ignore[operator]
    return status_code, b"".join(chunks)


async def test_mid_stream_transfer_refcounting_defers_cleanup_until_all_streams_end_or_disconnect(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.services.cleanup import CleanupManager
    from app.services.download_manager import DownloadManager

    # Multi-chunk MP3 payload (> 192 KiB -> multiple 64 KiB chunks in Starlette FileResponse)
    large_payload = b"ID3" + (b"SPOTIDEX" * 32_768)
    t_slow = _make_track(950, name="Slow Mobile Stream")
    t_drop = _make_track(951, name="Dropped Mobile Stream")

    def _large_download(
        track: TrackModel,
        output_dir: str,
        on_progress: Callable[[float], None],
    ) -> None:
        on_progress(97.0)
        _write_fake_mp3(track, output_dir, payload=large_payload)

    monkeypatch.setattr("app.services.download_manager.download_track", _large_download)

    settings = _offline_settings(tmp_path)
    cleanup = CleanupManager(temp_dir=tmp_path / "tmp", artifact_ttl_seconds=0.06)
    manager = DownloadManager(
        cleanup=cleanup,
        settings=settings,
        tombstone_ttl_seconds=30.0,
    )
    app = create_app(
        settings=settings,
        download_manager=manager,
        spotify_transport=make_mock_spotify_transport(tracks=[t_slow, t_drop]),
    )

    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client,
    ):
        # --- Scenario A: Two concurrent transfers survive TTL expiry, clean up when last ends ---
        r1 = await client.post("/download/track", json={"spotify_id": t_slow.spotify_id})
        job_1 = r1.json()["job_id"]
        await _wait_for_status(client, job_1, {DownloadStatus.COMPLETED.value})

        dir_1_str = manager.get_job_dir(job_1)
        assert dir_1_str is not None
        dir_1 = Path(dir_1_str)
        assert dir_1.is_dir()

        s1_paused, s1_resume = asyncio.Event(), asyncio.Event()
        s2_paused, s2_resume = asyncio.Event(), asyncio.Event()

        t1_task = asyncio.create_task(
            _run_pausing_asgi_file_get(
                app, job_1, first_chunk_seen=s1_paused, resume_event=s1_resume
            )
        )
        t2_task = asyncio.create_task(
            _run_pausing_asgi_file_get(
                app, job_1, first_chunk_seen=s2_paused, resume_event=s2_resume
            )
        )
        await asyncio.wait_for(asyncio.gather(s1_paused.wait(), s2_paused.wait()), timeout=2.0)
        assert cleanup.active_transfer_count(job_1) == 2

        # Wait past the 0.06s Artifact TTL while BOTH transfers are paused mid-stream
        await asyncio.sleep(0.12)
        assert dir_1.is_dir()
        assert cleanup.active_transfer_count(job_1) == 2
        # New requests see 410 Gone once TTL expired, while in-flight streams stay protected
        assert (await client.head(f"/download/{job_1}/file")).status_code == 410
        assert (await client.get(f"/download/{job_1}/file")).status_code == 410

        # Finish Transfer 1 -> Transfer 2 still holds refcount=1, so file stays on disk!
        s1_resume.set()
        code_1, body_1 = await asyncio.wait_for(t1_task, timeout=2.0)
        assert code_1 == 200
        assert body_1 == large_payload
        assert cleanup.active_transfer_count(job_1) == 1
        assert dir_1.is_dir()

        # Finish Transfer 2 -> refcount drops to 0, deferred deletion removes dir immediately!
        s2_resume.set()
        code_2, body_2 = await asyncio.wait_for(t2_task, timeout=2.0)
        assert code_2 == 200
        assert body_2 == large_payload
        assert cleanup.active_transfer_count(job_1) == 0
        assert not dir_1.exists()
        assert manager.get_job_dir(job_1) is None

        # Job entered tombstone: /file returns 410, status returns compacted tombstone
        assert (await client.get(f"/download/{job_1}/file")).status_code == 410
        tombstone_res = await client.get(f"/download/{job_1}")
        assert tombstone_res.status_code == 200
        assert tombstone_res.json()["tracks"] == []

        # --- Scenario B: Client disconnects mid-stream after TTL expiry -> zero refcount leak ---
        r2 = await client.post("/download/track", json={"spotify_id": t_drop.spotify_id})
        job_2 = r2.json()["job_id"]
        await _wait_for_status(client, job_2, {DownloadStatus.COMPLETED.value})

        dir_2_str = manager.get_job_dir(job_2)
        assert dir_2_str is not None
        dir_2 = Path(dir_2_str)

        drop_paused, drop_resume = asyncio.Event(), asyncio.Event()
        drop_task = asyncio.create_task(
            _run_pausing_asgi_file_get(
                app,
                job_2,
                first_chunk_seen=drop_paused,
                resume_event=drop_resume,
                disconnect_after_pause=True,
            )
        )
        await asyncio.wait_for(drop_paused.wait(), timeout=2.0)
        assert cleanup.active_transfer_count(job_2) == 1

        # Wait past TTL while paused, then disconnect mid-stream
        await asyncio.sleep(0.12)
        assert dir_2.is_dir()
        drop_resume.set()
        with pytest.raises(ConnectionResetError):
            await asyncio.wait_for(drop_task, timeout=2.0)

        assert cleanup.active_transfer_count(job_2) == 0
        assert not dir_2.exists()
        assert cleanup.total_temp_bytes() == 0
        assert (await client.get(f"/download/{job_2}/file")).status_code == 410


async def test_single_slot_pool_interleaves_competing_playlists_and_prioritizes_new_single_track(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    playlist_a_tracks = [_make_track(960 + i, name=f"A-{i}") for i in range(4)]
    playlist_b_tracks = [_make_track(970 + i, name=f"B-{i}") for i in range(4)]
    single_track = _make_track(980, name="Express Single")

    playlist_a = _make_playlist(96, playlist_a_tracks, name="Series A")
    playlist_b = _make_playlist(97, playlist_b_tracks, name="Series B")

    first_started = threading.Event()
    release_first = threading.Event()
    execution_order: list[str] = []
    order_lock = threading.Lock()

    def _ordered_download(
        track: TrackModel,
        output_dir: str,
        on_progress: Callable[[float], None],
    ) -> None:
        with order_lock:
            is_very_first = not execution_order
            execution_order.append(track.spotify_id)
        if is_very_first:
            first_started.set()
            release_first.wait(timeout=5.0)
        on_progress(97.0)
        _write_fake_mp3(track, output_dir)

    monkeypatch.setattr("app.services.download_manager.download_track", _ordered_download)

    app = create_app(
        settings=_offline_settings(
            tmp_path,
            max_global_concurrent_tracks=1,
            max_per_job_concurrent_tracks=1,
            max_active_jobs_per_ip=10,
        ),
        spotify_transport=make_mock_spotify_transport(
            tracks=[*playlist_a_tracks, *playlist_b_tracks, single_track],
            playlists=[playlist_a, playlist_b],
        ),
    )

    try:
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test"
            ) as client,
        ):
            r_a = await client.post(
                "/download/playlist", json={"spotify_id": playlist_a.spotify_id}
            )
            assert r_a.status_code == 200
            job_a = r_a.json()["job_id"]

            for _ in range(100):
                if first_started.is_set():
                    break
                await asyncio.sleep(0.01)
            assert first_started.is_set()

            r_b = await client.post(
                "/download/playlist", json={"spotify_id": playlist_b.spotify_id}
            )
            r_c = await client.post("/download/track", json={"spotify_id": single_track.spotify_id})
            assert r_b.status_code == 200
            assert r_c.status_code == 200
            job_b = r_b.json()["job_id"]
            job_c = r_c.json()["job_id"]

            await asyncio.sleep(0.02)
            release_first.set()

            await asyncio.gather(
                _wait_for_status(client, job_a, {DownloadStatus.COMPLETED.value}),
                _wait_for_status(client, job_b, {DownloadStatus.COMPLETED.value}),
                _wait_for_status(client, job_c, {DownloadStatus.COMPLETED.value}),
            )

            # Single-track job runs within the first 3 dispatches (never stuck behind all 8 tracks)
            assert execution_order.index(single_track.spotify_id) <= 2

            # Playlist A and B interleave rather than A monopolizing all 4 tracks before B starts
            a_indices = [execution_order.index(t.spotify_id) for t in playlist_a_tracks]
            b_indices = [execution_order.index(t.spotify_id) for t in playlist_b_tracks]
            assert b_indices[0] < a_indices[1]
            assert a_indices[1] < b_indices[2]
    finally:
        release_first.set()


async def test_real_track_downloader_preserves_distinct_id3_tags_for_duplicate_titles_in_zip(
    tmp_path: Path,
) -> None:
    import io
    import zipfile
    from typing import Any, Literal

    from mutagen.id3 import ID3
    from mutagen.mp3 import MP3

    from app.services.downloader import TrackDownloader
    from app.services.source_matcher import SourceMatcher

    # Minimal valid silent MPEG1 Layer3 frame so mutagen can read/write real ID3v2 tags offline
    mpeg_frame = b"\xff\xfb\x90\x00" + (b"\x00" * 413)
    minimal_mp3 = mpeg_frame * 2

    tracks = [
        TrackModel(
            spotify_id="DupRealTrack0000000001",
            name="Same / Title",
            cover_url="",
            artists=["Same Artist"],
            album_name="Same Album",
            album_artists=["Same Artist"],
            track_number=1,
            year="2026",
            duration_seconds=180,
        ),
        TrackModel(
            spotify_id="DupRealTrack0000000002",
            name="Same: Title",
            cover_url="",
            artists=["Same Artist"],
            album_name="Same Album",
            album_artists=["Same Artist"],
            track_number=2,
            year="2026",
            duration_seconds=180,
        ),
    ]
    album = _make_album(99, tracks, name="Duplicate ID3 Album")

    def fake_search(
        _query: str,
        _search_filter: Literal["songs", "videos"],
        _limit: int,
    ) -> list[dict[str, Any]]:
        return [
            {
                "videoId": "dupVideo001",
                "title": "Same Title",
                "artists": [{"name": "Same Artist"}],
                "duration_seconds": 180,
            }
        ]

    def fake_ytdlp(_url: str, ydl_opts: dict[str, Any]) -> None:
        work_dir = Path(str(ydl_opts["outtmpl"])).parent
        (work_dir / "audio.mp3").write_bytes(minimal_mp3)

    matcher = SourceMatcher(search_fn=fake_search)
    downloader = TrackDownloader(source_matcher=matcher, ytdlp_runner=fake_ytdlp)
    app = create_app(
        settings=_offline_settings(tmp_path),
        spotify_transport=make_mock_spotify_transport(tracks=tracks, albums=[album]),
        source_matcher=matcher,
        track_downloader=downloader,
    )

    try:
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test"
            ) as client,
        ):
            res = await client.post("/download/album", json={"spotify_id": album.spotify_id})
            assert res.status_code == 200
            job_id = res.json()["job_id"]
            await _wait_for_status(client, job_id, {DownloadStatus.COMPLETED.value})

            file_res = await client.get(f"/download/{job_id}/file")
            assert file_res.status_code == 200
            assert file_res.headers["content-type"] == "application/zip"

            with zipfile.ZipFile(io.BytesIO(file_res.content), "r") as zf:
                assert zf.namelist() == [
                    "Same Title - Same Artist.mp3",
                    "Same Title - Same Artist (2).mp3",
                ]
                for entry_name, expected_trck, expected_title in (
                    ("Same Title - Same Artist.mp3", "1", "Same / Title"),
                    ("Same Title - Same Artist (2).mp3", "2", "Same: Title"),
                ):
                    extracted = tmp_path / entry_name
                    extracted.write_bytes(zf.read(entry_name))
                    audio = MP3(str(extracted), ID3=ID3)
                    assert audio.tags is not None
                    assert str(audio.tags.get("TRCK")) == expected_trck
                    assert str(audio.tags.get("TIT2")) == expected_title
    finally:
        await downloader.close()
