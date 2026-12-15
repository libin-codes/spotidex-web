import asyncio
import io
import json
import logging
import threading
from collections.abc import Callable
from pathlib import Path

import httpx

from app.config import Settings
from app.logging import ContextFilter, JsonFormatter
from app.main import create_app
from app.models import DownloadStatus, TrackModel
from app.services.downloader import _sanitize_filename_part
from tests.conftest import make_mock_spotify_transport, make_stub_downloader

FOUNDATION_TRACK_ID = "1111111111111111111111"


def _test_settings(tmp_path: Path, **overrides: object) -> Settings:
    base: dict[str, object] = {
        "client_id": "",
        "client_secret": "",
        "temp_dir": tmp_path / "tmp",
        "cache_db_path": tmp_path / "cache" / "cache.sqlite3",
        "cors_origins": ["https://spotidex.example.com"],
    }
    base.update(overrides)
    return Settings(_env_file=None, **base)  # type: ignore[arg-type]


class _ManualClock:
    def __init__(self, initial: float = 1000.0) -> None:
        self._now = initial

    def __call__(self) -> float:
        return self._now

    def advance(self, seconds: float) -> None:
        self._now += seconds


def _sample_track() -> TrackModel:
    return TrackModel(
        spotify_id=FOUNDATION_TRACK_ID,
        name="Foundation Song",
        cover_url="",
        artists=["Test Artist"],
        album_name="Test Album",
        year="2026",
        duration_seconds=120,
    )


def _instant_fake_download(
    track: TrackModel,
    output_dir: str,
    on_progress: Callable[[float], None],
) -> None:
    on_progress(97.0)
    safe_name = _sanitize_filename_part(track.name) or "track"
    safe_artist = _sanitize_filename_part(track.artists[0]) if track.artists else ""
    stem = f"{safe_name} - {safe_artist}" if safe_artist else safe_name
    (Path(output_dir) / f"{stem}.mp3").write_bytes(b"ID3" + b"\x00" * 1024)


async def test_create_app_performs_zero_io_and_defers_init_to_lifespan(tmp_path: Path) -> None:
    temp_dir = tmp_path / "tmp"
    temp_dir.mkdir()
    orphan_dir = temp_dir / "spotidex_orphan_1"
    orphan_dir.mkdir()
    unrelated_dir = temp_dir / "keep_me"
    unrelated_dir.mkdir()
    cache_dir = tmp_path / "nested" / "cache"

    settings = _test_settings(
        tmp_path,
        temp_dir=temp_dir,
        cache_db_path=cache_dir / "cache.sqlite3",
    )

    # Constructing the app must not perform IO or instantiate services
    app = create_app(settings=settings)
    assert orphan_dir.exists()
    assert not cache_dir.exists()
    assert getattr(app.state, "download_manager", None) is None
    assert getattr(app.state, "spotify_service", None) is None

    # Lifespan startup sweeps orphans, creates cache parent dir, and initializes services
    async with app.router.lifespan_context(app):
        assert not orphan_dir.exists()
        assert unrelated_dir.exists()
        assert cache_dir.is_dir()
        assert app.state.download_manager is not None
        assert app.state.spotify_service is None

    # Lifespan shutdown clears service references
    assert app.state.download_manager is None


async def test_lifespan_shutdown_cleans_active_job_dirs_and_tasks(
    tmp_path: Path,
) -> None:
    started = threading.Event()
    release = threading.Event()

    def _blocking_download(
        _track: TrackModel,
        _output_dir: str,
        _on_progress: Callable[[float], None],
    ) -> None:
        started.set()
        release.wait(timeout=5.0)

    track = _sample_track()
    app = create_app(
        settings=_test_settings(tmp_path, client_id="test-id", client_secret="test-secret"),
        spotify_transport=make_mock_spotify_transport(tracks=[track]),
        track_downloader=make_stub_downloader(_blocking_download),
    )

    job_dir_path: Path | None = None
    try:
        async with app.router.lifespan_context(app):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                res = await client.post("/download/track", json={"spotify_id": track.spotify_id})
                assert res.status_code == 200
                job_id = res.json()["job_id"]

                # Wait until download task has started running
                for _ in range(50):
                    if started.is_set():
                        break
                    await asyncio.sleep(0.02)
                assert started.is_set()

                temp_dirs = list((tmp_path / "tmp").glob("spotidex_*"))
                assert len(temp_dirs) == 1
                job_dir_path = temp_dirs[0]
                assert job_dir_path.is_dir()

                # Requesting file while in-progress returns structured 409 conflict
                conflict_res = await client.get(f"/download/{job_id}/file")
                assert conflict_res.status_code == 409
                assert conflict_res.json() == {
                    "detail": "Download Job not completed",
                    "code": "conflict",
                }
            release.set()
    finally:
        release.set()

    # Lifespan exit must clean up the active temp directory
    assert job_dir_path is not None
    assert not job_dir_path.exists()


async def test_multiple_app_instances_have_isolated_state(
    tmp_path: Path,
) -> None:
    track = _sample_track()
    app_a = create_app(
        settings=_test_settings(tmp_path / "a", client_id="test-id", client_secret="test-secret"),
        spotify_transport=make_mock_spotify_transport(tracks=[track]),
        track_downloader=make_stub_downloader(_instant_fake_download),
    )
    app_b = create_app(
        settings=_test_settings(tmp_path / "b", client_id="test-id", client_secret="test-secret"),
        spotify_transport=make_mock_spotify_transport(tracks=[track]),
        track_downloader=make_stub_downloader(_instant_fake_download),
    )

    async with app_a.router.lifespan_context(app_a), app_b.router.lifespan_context(app_b):
        client_a = httpx.AsyncClient(transport=httpx.ASGITransport(app=app_a), base_url="http://a")
        client_b = httpx.AsyncClient(transport=httpx.ASGITransport(app=app_b), base_url="http://b")
        async with client_a, client_b:
            res = await client_a.post("/download/track", json={"spotify_id": track.spotify_id})
            assert res.status_code == 200
            job_id = res.json()["job_id"]

            # App B must not share DownloadManager state with App A
            not_found = await client_b.get(f"/download/{job_id}/file")
            assert not_found.status_code == 404
            assert not_found.json() == {
                "detail": "Download Job not found",
                "code": "not_found",
            }


async def test_spotify_routes_return_503_when_credentials_not_configured(tmp_path: Path) -> None:
    app = create_app(settings=_test_settings(tmp_path, client_id="", client_secret=""))

    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            res = await client.get("/track/5ER4CebTR7M7JEV9XE5quI")

    assert res.status_code == 503
    assert res.json() == {
        "detail": "Spotify credentials are not configured",
        "code": "spotify_not_configured",
    }


async def test_cors_enforces_configured_allowlist(tmp_path: Path) -> None:
    app = create_app(
        settings=_test_settings(
            tmp_path,
            cors_origins=["https://allowed.example.com"],
        )
    )

    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            allowed = await client.get(
                "/health",
                headers={"Origin": "https://allowed.example.com"},
            )
            blocked = await client.get(
                "/health",
                headers={"Origin": "https://evil.example.com"},
            )

    assert allowed.status_code == 200
    assert allowed.headers.get("access-control-allow-origin") == "https://allowed.example.com"
    assert "X-Request-ID" in allowed.headers.get("access-control-expose-headers", "")
    assert "access-control-allow-origin" not in blocked.headers


async def test_download_job_logs_correlate_request_id_and_job_id_and_expired_artifact_410(
    tmp_path: Path,
) -> None:
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(JsonFormatter())
    handler.addFilter(ContextFilter())
    dm_logger = logging.getLogger("app.services.download_manager")
    dm_logger.addHandler(handler)
    prev_level = dm_logger.level
    dm_logger.setLevel(logging.INFO)

    clock = _ManualClock()
    track = _sample_track()
    app = create_app(
        settings=_test_settings(
            tmp_path,
            client_id="test-id",
            client_secret="test-secret",
            artifact_ttl_seconds=300,
        ),
        spotify_transport=make_mock_spotify_transport(tracks=[track]),
        track_downloader=make_stub_downloader(_instant_fake_download),
        clock=clock,
    )
    try:
        async with app.router.lifespan_context(app):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                post_res = await client.post(
                    "/download/track",
                    json={"spotify_id": track.spotify_id},
                    headers={"X-Request-ID": "dl-req-900"},
                )
                assert post_res.status_code == 200
                assert post_res.headers["x-request-id"] == "dl-req-900"
                job_id = post_res.json()["job_id"]

                # Wait for completion
                manager = app.state.download_manager
                for _ in range(50):
                    job = manager.get_job(job_id)
                    if job and job.status == DownloadStatus.COMPLETED:
                        break
                    await asyncio.sleep(0.02)

                # Advance monotonic clock past 5-minute TTL and check 410 structured response
                clock.advance(300.0)
                expired_res = await client.get(f"/download/{job_id}/file")
                assert expired_res.status_code == 410
                assert expired_res.json() == {
                    "detail": "Artifact expired",
                    "code": "artifact_expired",
                }
    finally:
        dm_logger.removeHandler(handler)
        dm_logger.setLevel(prev_level)

    records = [json.loads(line) for line in stream.getvalue().strip().splitlines()]
    assert any(r.get("request_id") == "dl-req-900" and r.get("job_id") == job_id for r in records)
    assert any(
        r.get("job_id") == job_id and "completed" in r.get("message", "").lower() for r in records
    )


async def test_lifespan_shutdown_removes_completed_artifacts_and_cancels_timers(
    tmp_path: Path,
) -> None:
    track = _sample_track()
    app = create_app(
        settings=_test_settings(
            tmp_path,
            client_id="test-id",
            client_secret="test-secret",
            artifact_ttl_seconds=300,
        ),
        spotify_transport=make_mock_spotify_transport(tracks=[track]),
        track_downloader=make_stub_downloader(_instant_fake_download),
    )
    job_dir_path: Path | None = None

    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            res = await client.post("/download/track", json={"spotify_id": track.spotify_id})
            assert res.status_code == 200
            job_id = res.json()["job_id"]

            manager = app.state.download_manager
            for _ in range(50):
                job = manager.get_job(job_id)
                if job and job.status == DownloadStatus.COMPLETED:
                    break
                await asyncio.sleep(0.02)

            temp_dirs = list((tmp_path / "tmp").glob("spotidex_*"))
            assert len(temp_dirs) == 1
            job_dir_path = temp_dirs[0]
            assert job_dir_path.is_dir()
            assert len(app.state.artifact_store.active_timer_tasks()) == 1

    assert job_dir_path is not None
    assert not job_dir_path.exists()
