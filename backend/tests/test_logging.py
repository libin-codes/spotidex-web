import asyncio
import io
import json
import logging
import subprocess
from pathlib import Path
from typing import Any, Literal

import httpx
from fastapi import FastAPI

from app.config import Settings
from app.errors import register_exception_handlers
from app.logging import (
    ContextFilter,
    JsonFormatter,
    ReadableFormatter,
    bind_job_id,
    configure_logging,
    log_context,
    reset_job_id,
)
from app.main import create_app
from app.middleware import RequestContextMiddleware
from app.models import TrackModel
from app.services.downloader import TrackDownloader
from app.services.source_matcher import SourceMatcher
from tests.conftest import make_mock_spotify_transport


def _capture_logger(formatter: logging.Formatter) -> tuple[logging.Logger, io.StringIO]:
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(formatter)
    handler.addFilter(ContextFilter())

    test_logger = logging.getLogger(f"test.logging.{id(stream)}")
    test_logger.handlers.clear()
    test_logger.setLevel(logging.DEBUG)
    test_logger.propagate = False
    test_logger.addHandler(handler)
    return test_logger, stream


def test_json_formatter_emits_structured_json_with_request_and_job_ids() -> None:
    test_logger, stream = _capture_logger(JsonFormatter())

    with log_context(request_id="req-123", job_id="job-456"):
        test_logger.info("Track Task completed")

    payload = json.loads(stream.getvalue().strip())
    assert payload["level"] == "INFO"
    assert payload["message"] == "Track Task completed"
    assert payload["request_id"] == "req-123"
    assert payload["job_id"] == "job-456"
    assert "timestamp" in payload
    assert "logger" in payload


def test_readable_formatter_includes_correlation_ids() -> None:
    test_logger, stream = _capture_logger(ReadableFormatter())

    with log_context(request_id="req-abc", job_id="job-xyz"):
        test_logger.warning("Retrying Track Task")

    line = stream.getvalue().strip()
    assert "WARNING" in line
    assert "request_id=req-abc" in line
    assert "job_id=job-xyz" in line
    assert "Retrying Track Task" in line


def test_configure_logging_switches_formatter_by_settings_and_is_idempotent() -> None:
    root = logging.getLogger()
    original_handlers = list(root.handlers)
    original_level = root.level
    try:
        prod_settings = Settings(_env_file=None, app_env="production", log_level="WARNING")  # type: ignore[call-arg]
        configure_logging(prod_settings)
        configure_logging(prod_settings)

        spotidex_handlers = [h for h in root.handlers if getattr(h, "_spotidex_handler", False)]
        assert len(spotidex_handlers) == 1
        assert isinstance(spotidex_handlers[0].formatter, JsonFormatter)
        assert root.level == logging.WARNING

        dev_settings = Settings(_env_file=None, app_env="development", log_level="INFO")  # type: ignore[call-arg]
        configure_logging(dev_settings)

        spotidex_handlers = [h for h in root.handlers if getattr(h, "_spotidex_handler", False)]
        assert len(spotidex_handlers) == 1
        assert isinstance(spotidex_handlers[0].formatter, ReadableFormatter)
        assert root.level == logging.INFO
    finally:
        root.handlers = original_handlers
        root.setLevel(original_level)


async def test_request_context_middleware_echoes_request_id_and_correlates_logs() -> None:
    app = FastAPI()
    register_exception_handlers(app)
    app.add_middleware(RequestContextMiddleware)

    route_logger, stream = _capture_logger(JsonFormatter())

    @app.get("/ping")
    async def ping() -> dict[str, str]:
        route_logger.info("Handling ping")
        return {"ok": "true"}

    @app.get("/jobs/{job_id}")
    async def job_route(job_id: str) -> dict[str, str]:
        token = bind_job_id(job_id)
        try:
            route_logger.info("Inspecting Download Job")
            return {"job_id": job_id}
        finally:
            reset_job_id(token)

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        # 1. Generated request ID when header absent
        res1 = await client.get("/ping")
        assert res1.status_code == 200
        req_id_1 = res1.headers.get("x-request-id")
        assert req_id_1 is not None and len(req_id_1) >= 8

        # 2. Echoes valid caller-supplied request ID and binds job_id
        res2 = await client.get(
            "/jobs/job-999",
            headers={"X-Request-ID": "caller-req-42"},
        )
        assert res2.status_code == 200
        assert res2.headers["x-request-id"] == "caller-req-42"

        # 3. Rejects unsafe request ID containing control chars / excessive length
        res3 = await client.get("/ping", headers={"X-Request-ID": "bad\rid"})
        assert res3.status_code == 200
        assert res3.headers["x-request-id"] != "bad\rid"

    lines = [json.loads(line) for line in stream.getvalue().strip().splitlines()]
    assert len(lines) == 3
    assert lines[0]["request_id"] == req_id_1
    assert "job_id" not in lines[0]

    assert lines[1]["request_id"] == "caller-req-42"
    assert lines[1]["job_id"] == "job-999"

    # job_id must not leak into subsequent request
    assert lines[2]["request_id"] == res3.headers["x-request-id"]
    assert "job_id" not in lines[2]


async def test_unhandled_error_preserves_request_id_header_and_log_correlation() -> None:
    app = FastAPI()
    register_exception_handlers(app)
    app.add_middleware(RequestContextMiddleware)

    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(JsonFormatter())
    handler.addFilter(ContextFilter())
    error_logger = logging.getLogger("app.errors")
    error_logger.addHandler(handler)
    prev_level = error_logger.level
    error_logger.setLevel(logging.ERROR)

    @app.get("/crash")
    async def crash() -> dict[str, str]:
        raise RuntimeError("unexpected failure")

    try:
        transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            res = await client.get("/crash", headers={"X-Request-ID": "crash-req-77"})

        assert res.status_code == 500
        assert res.headers["x-request-id"] == "crash-req-77"
        assert res.json() == {"detail": "Internal server error", "code": "internal_error"}

        logged = [json.loads(line) for line in stream.getvalue().strip().splitlines()]
        assert len(logged) == 1
        assert logged[0]["request_id"] == "crash-req-77"
        assert "exception" in logged[0]
    finally:
        error_logger.removeHandler(handler)
        error_logger.setLevel(prev_level)


def _write_silent_mp3(path: Path) -> None:
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "anullsrc=r=44100:cl=mono",
            "-t",
            "0.1",
            "-q:a",
            "9",
            str(path),
        ],
        check=True,
        capture_output=True,
    )


async def test_worker_pool_and_downloader_preserve_request_id_and_job_id_log_context(
    tmp_path: Path,
) -> None:
    worker_logger, stream = _capture_logger(JsonFormatter())
    downloader_logger = logging.getLogger("app.services.downloader")
    downloader_handler = logging.StreamHandler(stream)
    downloader_handler.setFormatter(JsonFormatter())
    downloader_handler.addFilter(ContextFilter())
    downloader_logger.addHandler(downloader_handler)

    track_1 = TrackModel(
        spotify_id="CtxTrackOne00000000001",
        name="Context Track One",
        cover_url="https://i.scdn.co/image/missing1",
        artists=["Artist One"],
        album_name="Album One",
        year="2026",
        duration_seconds=180,
    )
    track_2 = TrackModel(
        spotify_id="CtxTrackTwo00000000002",
        name="Context Track Two",
        cover_url="https://i.scdn.co/image/missing2",
        artists=["Artist Two"],
        album_name="Album Two",
        year="2026",
        duration_seconds=180,
    )

    def _search(
        query: str,
        _search_filter: Literal["songs", "videos"],
        _limit: int,
    ) -> list[dict[str, Any]]:
        worker_logger.info("source_matcher_lookup:%s", query)
        return [
            {
                "videoId": "ctxVid12345",
                "title": query,
                "artists": [{"name": "Artist One" if "One" in query else "Artist Two"}],
                "duration_seconds": 180,
            }
        ]

    def _ytdlp(_url: str, ydl_opts: dict[str, Any]) -> None:
        worker_logger.info("ytdlp_running")
        work_dir = Path(str(ydl_opts["outtmpl"])).parent
        _write_silent_mp3(work_dir / "audio.mp3")

    async def _cover_art_503(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, content=b"unavailable")

    settings = Settings(
        _env_file=None,  # type: ignore[call-arg]
        client_id="test-id",
        client_secret="test-secret",
        temp_dir=tmp_path / "tmp",
        cache_db_path=tmp_path / "cache" / "cache.sqlite3",
    )
    downloader = TrackDownloader(
        source_matcher=SourceMatcher(search_fn=_search),
        cover_art_transport=httpx.MockTransport(_cover_art_503),
        ytdlp_runner=_ytdlp,
        settings=settings,
    )
    app = create_app(
        settings=settings,
        spotify_transport=make_mock_spotify_transport(tracks=[track_1, track_2]),
        track_downloader=downloader,
    )

    try:
        async with app.router.lifespan_context(app):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                res1 = await client.post(
                    "/download/track",
                    json={"spotify_id": track_1.spotify_id},
                    headers={"X-Request-ID": "req-worker-1"},
                )
                assert res1.status_code == 200
                job_id_1 = res1.json()["job_id"]

                res2 = await client.post(
                    "/download/track",
                    json={"spotify_id": track_2.spotify_id},
                    headers={"X-Request-ID": "req-worker-2"},
                )
                assert res2.status_code == 200
                job_id_2 = res2.json()["job_id"]

                for jid in (job_id_1, job_id_2):
                    for _ in range(100):
                        status_res = await client.get(f"/download/{jid}")
                        if status_res.json()["status"] == "completed":
                            break
                        await asyncio.sleep(0.02)
                    assert (await client.get(f"/download/{jid}")).json()["status"] == "completed"
    finally:
        await downloader.close()
        downloader_logger.removeHandler(downloader_handler)

    records = [json.loads(line) for line in stream.getvalue().strip().splitlines()]
    matcher_logs = [r for r in records if r["message"].startswith("source_matcher_lookup:")]
    ytdlp_logs = [r for r in records if r["message"] == "ytdlp_running"]
    cover_logs = [r for r in records if "Cover art fetch returned HTTP 503" in r["message"]]

    assert len(matcher_logs) == 2
    assert len(ytdlp_logs) == 2
    assert len(cover_logs) == 2

    expected_pairs = {("req-worker-1", job_id_1), ("req-worker-2", job_id_2)}
    assert {(r["request_id"], r.get("job_id")) for r in matcher_logs} == expected_pairs
    assert {(r["request_id"], r.get("job_id")) for r in ytdlp_logs} == expected_pairs
    assert {(r["request_id"], r.get("job_id")) for r in cover_logs} == expected_pairs
