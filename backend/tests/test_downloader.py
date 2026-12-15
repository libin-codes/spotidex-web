import asyncio
import logging
import subprocess
import threading
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any, Literal

import httpx
import pytest
from mutagen.id3 import ID3
from mutagen.mp3 import MP3
from yt_dlp.postprocessor.ffmpeg import FFmpegExtractAudioPP

from app.config import Settings
from app.main import create_app
from app.models import DownloadJobType, DownloadStatus, TrackModel
from app.services.artifact_store import ArtifactStore
from app.services.cache import SQLiteCacheStore
from app.services.download_manager import DownloadManager
from app.services.downloader import (
    AudioDownloadTimeoutError,
    AudioFilesizeExceededError,
    AudioSourceUnavailableError,
    CoverArtFetcher,
    PermanentAudioDownloadError,
    TrackDownloader,
    TransientAudioDownloadError,
    classify_download_error,
)
from app.services.source_matcher import SourceMatcher, SourceMatchNotFoundError
from tests.conftest import make_mock_spotify_transport

# Minimal valid image headers/bytes for magic-byte MIME detection
_JPEG_BYTES = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00\xff\xd9"
_PNG_BYTES = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR" + b"\x00" * 16
_WEBP_BYTES = b"RIFF\x24\x00\x00\x00WEBPVP8 " + b"\x00" * 16
_GIF_BYTES = b"GIF89a\x01\x00\x01\x00\x00\x00\x00;"


def _create_silent_mp3(path: Path) -> None:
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


@pytest.mark.parametrize(
    ("url", "payload", "expected_mime"),
    [
        ("https://i.scdn.co/image/abc123", _JPEG_BYTES, "image/jpeg"),
        ("https://mosaic.scdn.co/640/abc123", _PNG_BYTES, "image/png"),
        ("https://image-cdn-ak.spotifycdn.com/image/xyz", _WEBP_BYTES, "image/webp"),
        ("https://image-cdn-fa.spotifycdn.com/image/xyz", _GIF_BYTES, "image/gif"),
    ],
)
async def test_cover_art_fetcher_sniffs_real_mime_from_allowlisted_spotify_cdn(
    url: str,
    payload: bytes,
    expected_mime: str,
) -> None:
    seen_urls: list[str] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        seen_urls.append(str(request.url))
        # Deliberately send wrong Content-Type to verify magic-byte detection
        return httpx.Response(
            200,
            content=payload,
            headers={"content-type": "application/octet-stream"},
        )

    async with CoverArtFetcher(transport=httpx.MockTransport(handler)) as fetcher:
        result = await fetcher.fetch(url)

    assert result is not None
    assert result.data == payload
    assert result.mime == expected_mime
    assert seen_urls == [url]


@pytest.mark.parametrize(
    "disallowed_url",
    [
        "http://i.scdn.co/image/insecure",
        "https://evil.example.com/image.jpg",
        "https://i.scdn.co.evil.com/image.jpg",
        "https://127.0.0.1/secret",
        "https://169.254.169.254/latest/meta-data/",
        "https://[::1]/secret",
        "https://i.scdn.co:8443/image/custom-port",
        "https://user:pass@i.scdn.co/image/auth",
        "file:///etc/passwd",
        "not-a-url",
    ],
)
async def test_cover_art_fetcher_rejects_disallowed_urls_without_making_network_call(
    disallowed_url: str,
    caplog: pytest.LogCaptureFixture,
) -> None:
    called = False

    async def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal called
        called = True
        return httpx.Response(200, content=_JPEG_BYTES)

    with caplog.at_level(logging.WARNING):
        async with CoverArtFetcher(transport=httpx.MockTransport(handler)) as fetcher:
            result = await fetcher.fetch(disallowed_url)

    assert result is None
    assert called is False


async def test_cover_art_fetcher_blocks_redirects_to_untrusted_hosts_but_allows_spotify_cdn() -> (
    None
):
    requested_hosts: list[str] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        requested_hosts.append(request.url.host)
        if request.url.path == "/redirect-evil":
            return httpx.Response(
                302,
                headers={"location": "http://169.254.169.254/latest/meta-data/"},
            )
        if request.url.path == "/redirect-downgrade":
            return httpx.Response(
                302,
                headers={"location": "http://i.scdn.co/image/insecure"},
            )
        if request.url.path == "/redirect-loop":
            return httpx.Response(
                302,
                headers={"location": "https://i.scdn.co/redirect-loop"},
            )
        if request.url.path == "/redirect-cdn":
            return httpx.Response(
                302,
                headers={"location": "https://image-cdn-ak.spotifycdn.com/image/final"},
            )
        return httpx.Response(200, content=_PNG_BYTES)

    async with CoverArtFetcher(transport=httpx.MockTransport(handler)) as fetcher:
        evil_result = await fetcher.fetch("https://i.scdn.co/redirect-evil")
        assert evil_result is None
        assert "169.254.169.254" not in requested_hosts

        assert await fetcher.fetch("https://i.scdn.co/redirect-downgrade") is None
        assert await fetcher.fetch("https://i.scdn.co/redirect-loop") is None

        good_result = await fetcher.fetch("https://i.scdn.co/redirect-cdn")
        assert good_result is not None
        assert good_result.mime == "image/png"
        assert good_result.data == _PNG_BYTES


async def test_cover_art_fetcher_enforces_max_bytes_and_degrades_gracefully_on_errors(
    caplog: pytest.LogCaptureFixture,
) -> None:
    class _ChunkedOversizedStream(httpx.AsyncByteStream):
        async def __aiter__(self) -> AsyncIterator[bytes]:
            yield _JPEG_BYTES
            yield b"\x00" * 2048

    async def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/too-big-header":
            return httpx.Response(
                200,
                content=_JPEG_BYTES,
                headers={"content-length": "999999"},
            )
        if path == "/too-big-stream":
            return httpx.Response(200, stream=_ChunkedOversizedStream())
        if path == "/not-an-image":
            return httpx.Response(200, content=b"<html>Error</html>")
        if path == "/upstream-500":
            return httpx.Response(500, content=b"server error")
        if path == "/timeout":
            raise httpx.ReadTimeout("timed out")
        return httpx.Response(404)

    with caplog.at_level(logging.WARNING):
        async with CoverArtFetcher(
            transport=httpx.MockTransport(handler),
            max_bytes=1024,
        ) as fetcher:
            assert await fetcher.fetch("https://i.scdn.co/too-big-header") is None
            assert await fetcher.fetch("https://i.scdn.co/too-big-stream") is None
            assert await fetcher.fetch("https://i.scdn.co/not-an-image") is None
            assert await fetcher.fetch("https://i.scdn.co/upstream-500") is None
            assert await fetcher.fetch("https://i.scdn.co/timeout") is None
            assert await fetcher.fetch("") is None


def _make_track(**overrides: Any) -> TrackModel:
    defaults: dict[str, Any] = {
        "spotify_id": "5ER4CebTR7M7JEV9XE5quI",
        "name": "Midnight City",
        "cover_url": "https://i.scdn.co/image/cover1",
        "artists": ["M83", "Guest Artist"],
        "album_name": "Hurry Up, We're Dreaming",
        "year": "2011",
        "duration_seconds": 243,
        "track_number": 4,
        "album_artists": ["M83"],
    }
    defaults.update(overrides)
    return TrackModel(**defaults)


def _static_matcher(video_id: str = "dQw4w9WgXcQ") -> SourceMatcher:
    def fake_search(
        _query: str,
        _search_filter: Literal["songs", "videos"],
        _limit: int,
    ) -> list[dict[str, Any]]:
        return [
            {
                "videoId": video_id,
                "title": "Midnight City",
                "artists": [{"name": "M83"}],
                "duration_seconds": 243,
            }
        ]

    return SourceMatcher(search_fn=fake_search)


async def test_track_downloader_isolates_work_dir_embeds_complete_id3_and_cleans_up(
    tmp_path: Path,
) -> None:
    seen_work_dirs: list[Path] = []
    seen_urls: list[str] = []
    progress_updates: list[float] = []

    def fake_ytdlp(url: str, ydl_opts: dict[str, Any]) -> None:
        seen_urls.append(url)
        outtmpl = Path(str(ydl_opts["outtmpl"]))
        work_dir = outtmpl.parent
        seen_work_dirs.append(work_dir)

        # Must be isolated inside a subdir of output_dir, never writing directly to output_dir
        assert work_dir != tmp_path
        assert work_dir.parent == tmp_path

        # Simulate stray partial files left behind during extraction
        (work_dir / "audio.webm.part").write_bytes(b"partial-junk")
        (work_dir / "audio.ytdl").write_bytes(b"ytdl-meta")

        hook = ydl_opts["progress_hooks"][0]
        hook({"status": "downloading", "downloaded_bytes": 500, "total_bytes": 1000})
        hook({"status": "finished"})

        _create_silent_mp3(work_dir / "audio.mp3")

    async def cover_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=_PNG_BYTES)

    downloader = TrackDownloader(
        source_matcher=_static_matcher("goodVid1234"),
        cover_art_transport=httpx.MockTransport(cover_handler),
        ytdlp_runner=fake_ytdlp,
    )
    try:
        track = _make_track()
        output_path = await downloader.download(track, str(tmp_path), progress_updates.append)
    finally:
        await downloader.close()

    assert seen_urls == ["https://www.youtube.com/watch?v=goodVid1234"]
    assert progress_updates == [48.5, 97.0]
    assert output_path == tmp_path / "Midnight City - M83.mp3"
    assert output_path.is_file()

    # Isolated working dir (and stray .part/.ytdl files) must be completely removed
    assert not seen_work_dirs[0].exists()
    assert list(tmp_path.iterdir()) == [output_path]

    # Verify complete real mutagen ID3 tags
    audio = MP3(str(output_path), ID3=ID3)
    assert audio.tags is not None
    assert str(audio.tags.get("TIT2")) == "Midnight City"
    assert str(audio.tags.get("TPE1")) == "M83, Guest Artist"
    assert str(audio.tags.get("TALB")) == "Hurry Up, We're Dreaming"
    assert str(audio.tags.get("TPE2")) == "M83"
    assert str(audio.tags.get("TRCK")) == "4"
    assert str(audio.tags.get("TDRC")) == "2011"

    apics = audio.tags.getall("APIC")
    assert len(apics) == 1
    assert apics[0].mime == "image/png"
    assert apics[0].data == _PNG_BYTES


async def test_track_downloader_degrades_gracefully_on_cover_art_failure_and_tpe2_fallback(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    def fake_ytdlp(_url: str, ydl_opts: dict[str, Any]) -> None:
        work_dir = Path(str(ydl_opts["outtmpl"])).parent
        _create_silent_mp3(work_dir / "audio.mp3")

    async def failing_cover_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, content=b"unavailable")

    downloader = TrackDownloader(
        source_matcher=_static_matcher("goodVid1234"),
        cover_art_transport=httpx.MockTransport(failing_cover_handler),
        ytdlp_runner=fake_ytdlp,
    )
    try:
        track = _make_track(
            album_artists=[],
            track_number=None,
            cover_url="https://i.scdn.co/image/broken",
        )
        with caplog.at_level(logging.WARNING):
            output_path = await downloader.download(track, str(tmp_path), lambda _pct: None)
    finally:
        await downloader.close()

    assert output_path.is_file()
    audio = MP3(str(output_path), ID3=ID3)
    assert audio.tags is not None
    assert str(audio.tags.get("TIT2")) == "Midnight City"
    # TPE2 falls back to track.artists when album_artists is empty
    assert str(audio.tags.get("TPE2")) == "M83, Guest Artist"
    # TRCK omitted when track_number is None
    assert audio.tags.get("TRCK") is None
    # APIC omitted cleanly rather than failing the Track Task
    assert audio.tags.getall("APIC") == []


async def test_track_downloader_cleans_work_dir_on_failure_and_avoids_concurrent_collisions(
    tmp_path: Path,
) -> None:
    # 1. Failure leaves zero stray partial files or working directories in output_dir
    def failing_ytdlp(_url: str, ydl_opts: dict[str, Any]) -> None:
        work_dir = Path(str(ydl_opts["outtmpl"])).parent
        (work_dir / "audio.m4a.part").write_bytes(b"half-downloaded")
        raise RuntimeError("ERROR: Video unavailable")

    failing_downloader = TrackDownloader(
        source_matcher=_static_matcher("badVid12345"),
        ytdlp_runner=failing_ytdlp,
    )
    try:
        with pytest.raises(AudioSourceUnavailableError):
            await failing_downloader.download(_make_track(), str(tmp_path), lambda _pct: None)
    finally:
        await failing_downloader.close()

    assert list(tmp_path.iterdir()) == []

    # 2. Two concurrent Track Tasks with identical sanitized names never collide
    barrier = threading.Barrier(2)

    def concurrent_ytdlp(_url: str, ydl_opts: dict[str, Any]) -> None:
        work_dir = Path(str(ydl_opts["outtmpl"])).parent
        barrier.wait(timeout=3.0)
        _create_silent_mp3(work_dir / "audio.mp3")

    concurrent_downloader = TrackDownloader(
        source_matcher=_static_matcher("dupVid12345"),
        ytdlp_runner=concurrent_ytdlp,
    )
    try:
        t1 = _make_track(spotify_id="dup1", cover_url="")
        t2 = _make_track(spotify_id="dup2", cover_url="")
        paths = await asyncio.gather(
            concurrent_downloader.download(t1, str(tmp_path), lambda _pct: None),
            concurrent_downloader.download(t2, str(tmp_path), lambda _pct: None),
        )
    finally:
        await concurrent_downloader.close()

    assert sorted(p.name for p in paths) == [
        "Midnight City - M83 (2).mp3",
        "Midnight City - M83.mp3",
    ]
    assert sorted(p.name for p in tmp_path.iterdir()) == [
        "Midnight City - M83 (2).mp3",
        "Midnight City - M83.mp3",
    ]


@pytest.mark.parametrize(
    ("audio_bitrate", "expected_quality", "expected_ffmpeg_args"),
    [
        ("192", "192", ["-b:a", "192.0k"]),
        ("320", "320", ["-b:a", "320.0k"]),
        ("V2", "2", ["-q:a", "2.0"]),
        ("v0", "0", ["-q:a", "0.0"]),
    ],
)
async def test_track_downloader_passes_hardened_ytdlp_options_and_encoding_settings(
    tmp_path: Path,
    audio_bitrate: str,
    expected_quality: str,
    expected_ffmpeg_args: list[str],
) -> None:
    captured_opts: dict[str, Any] = {}
    cookies_path = tmp_path / "cookies.txt"
    cookies_path.write_text("# Netscape HTTP Cookie File\n")

    settings = Settings(
        _env_file=None,  # type: ignore[call-arg]
        audio_bitrate=audio_bitrate,
        ytdlp_socket_timeout_seconds=12.5,
        track_download_timeout_seconds=45.0,
        max_raw_audio_filesize_mb=25,
        ytdlp_proxy="socks5://127.0.0.1:1080",
        ytdlp_cookies_file=cookies_path,
        ytdlp_po_token="web+tok123",
        ytdlp_extractor_args="youtube:player_client=web,mweb",
    )

    def capturing_ytdlp(_url: str, ydl_opts: dict[str, Any]) -> None:
        captured_opts.update(ydl_opts)
        work_dir = Path(str(ydl_opts["outtmpl"])).parent
        _create_silent_mp3(work_dir / "audio.mp3")

    downloader = TrackDownloader(
        source_matcher=_static_matcher("optVid12345"),
        settings=settings,
        ytdlp_runner=capturing_ytdlp,
    )
    try:
        await downloader.download(_make_track(cover_url=""), str(tmp_path), lambda _pct: None)
    finally:
        await downloader.close()

    assert captured_opts["socket_timeout"] == 12.5
    assert captured_opts["max_filesize"] == 25 * 1024 * 1024
    assert captured_opts["proxy"] == "socks5://127.0.0.1:1080"
    assert captured_opts["cookiefile"] == str(cookies_path)
    assert captured_opts["noplaylist"] is True
    assert captured_opts["extractor_args"] == {
        "youtube": {
            "player_client": ["web", "mweb"],
            "po_token": ["web+tok123"],
        }
    }

    pp_conf = captured_opts["postprocessors"][0]
    assert pp_conf["key"] == "FFmpegExtractAudio"
    assert pp_conf["preferredcodec"] == "mp3"
    assert pp_conf["preferredquality"] == expected_quality

    # Verify yt-dlp translates preferredquality into the expected ffmpeg encoder args
    pp = FFmpegExtractAudioPP(
        preferredcodec=pp_conf["preferredcodec"],
        preferredquality=pp_conf["preferredquality"],
    )
    assert pp._quality_args("libmp3lame") == expected_ffmpeg_args


async def test_track_downloader_enforces_midstream_filesize_cap_and_operation_timeout(
    tmp_path: Path,
) -> None:
    settings = Settings(
        _env_file=None,  # type: ignore[call-arg]
        max_raw_audio_filesize_mb=1,
        track_download_timeout_seconds=0.1,
    )

    # 1. Mid-stream filesize exceeded via progress hook
    def oversized_stream_ytdlp(_url: str, ydl_opts: dict[str, Any]) -> None:
        hook = ydl_opts["progress_hooks"][0]
        hook({"status": "downloading", "downloaded_bytes": 2 * 1024 * 1024, "total_bytes": 0})

    dl_size = TrackDownloader(
        source_matcher=_static_matcher("bigVid12345"),
        settings=settings,
        ytdlp_runner=oversized_stream_ytdlp,
    )
    try:
        with pytest.raises(AudioFilesizeExceededError) as size_exc:
            await dl_size.download(_make_track(cover_url=""), str(tmp_path), lambda _pct: None)
        assert size_exc.value.retryable is False
        assert size_exc.value.user_message == "Audio file exceeds maximum size limit"
    finally:
        await dl_size.close()

    # 2. Silent yt-dlp max-filesize skip detected via logger
    def silent_max_filesize_ytdlp(_url: str, ydl_opts: dict[str, Any]) -> None:
        ydl_opts["logger"].info(
            "[download] File is larger than max-filesize (2000000 bytes > 1048576 bytes). Aborting."
        )

    dl_silent = TrackDownloader(
        source_matcher=_static_matcher("bigVid23456"),
        settings=settings,
        ytdlp_runner=silent_max_filesize_ytdlp,
    )
    try:
        with pytest.raises(AudioFilesizeExceededError):
            await dl_silent.download(_make_track(cover_url=""), str(tmp_path), lambda _pct: None)
    finally:
        await dl_silent.close()

    # 3. Operation timeout aborts stalled download
    release_stall = threading.Event()

    def stalling_ytdlp(_url: str, _ydl_opts: dict[str, Any]) -> None:
        release_stall.wait(timeout=3.0)

    dl_timeout = TrackDownloader(
        source_matcher=_static_matcher("slowVid1234"),
        settings=settings,
        ytdlp_runner=stalling_ytdlp,
    )
    try:
        with pytest.raises(AudioDownloadTimeoutError) as timeout_exc:
            await dl_timeout.download(_make_track(cover_url=""), str(tmp_path), lambda _pct: None)
        assert timeout_exc.value.retryable is True
        assert timeout_exc.value.user_message == "Audio download timed out"
    finally:
        release_stall.set()
        await dl_timeout.close()


@pytest.mark.parametrize(
    ("raw_exc", "expected_cls", "expected_retryable", "expected_user_msg"),
    [
        (
            RuntimeError("ERROR: [youtube] abc: Video unavailable"),
            AudioSourceUnavailableError,
            False,
            "Audio source unavailable",
        ),
        (
            RuntimeError("ERROR: Private video. Sign in if you've been granted access"),
            AudioSourceUnavailableError,
            False,
            "Audio source unavailable",
        ),
        (
            RuntimeError("ERROR: Sign in to confirm your age"),
            AudioSourceUnavailableError,
            False,
            "Audio source unavailable",
        ),
        (
            RuntimeError("ERROR: The uploader has not made this video available in your country"),
            AudioSourceUnavailableError,
            False,
            "Audio source unavailable",
        ),
        (
            ValueError("No YouTube match found for 'Missing'"),
            SourceMatchNotFoundError,
            False,
            "No matching audio source found",
        ),
        (
            RuntimeError("File is larger than max-filesize (60000000 > 52428800)"),
            AudioFilesizeExceededError,
            False,
            "Audio file exceeds maximum size limit",
        ),
        (
            TimeoutError("read timed out"),
            AudioDownloadTimeoutError,
            True,
            "Audio download timed out",
        ),
        (
            RuntimeError("ERROR: HTTP Error 429: Too Many Requests"),
            TransientAudioDownloadError,
            True,
            "Audio download failed",
        ),
        (
            RuntimeError("ERROR: HTTP Error 503: Service Unavailable"),
            TransientAudioDownloadError,
            True,
            "Audio download failed",
        ),
        (
            ConnectionResetError("Connection reset by peer"),
            TransientAudioDownloadError,
            True,
            "Audio download failed",
        ),
        (
            RuntimeError("ffmpeg exited with code 1 on /tmp/secret/path"),
            PermanentAudioDownloadError,
            False,
            "Audio download failed",
        ),
    ],
)
def test_classify_download_error_maps_transient_and_permanent_errors_safely(
    raw_exc: Exception,
    expected_cls: type[Exception],
    expected_retryable: bool,
    expected_user_msg: str,
) -> None:
    classified = classify_download_error(raw_exc)
    assert isinstance(classified, expected_cls)
    assert classified.retryable is expected_retryable
    assert classified.user_message == expected_user_msg


async def test_download_manager_retries_transient_errors_with_jittered_backoff_and_succeeds(
    tmp_path: Path,
) -> None:
    attempts = 0
    sleep_delays: list[float] = []
    jitter_values = iter([0.2, 0.8])

    async def fake_sleep(delay: float) -> None:
        sleep_delays.append(delay)

    def flaky_ytdlp(_url: str, ydl_opts: dict[str, Any]) -> None:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise TimeoutError("upstream socket read timed out")
        if attempts == 2:
            raise RuntimeError("ERROR: HTTP Error 503: Service Unavailable")
        work_dir = Path(str(ydl_opts["outtmpl"])).parent
        _create_silent_mp3(work_dir / "audio.mp3")

    downloader = TrackDownloader(
        source_matcher=_static_matcher("retryVid123"),
        ytdlp_runner=flaky_ytdlp,
    )
    manager = DownloadManager(
        artifact_store=ArtifactStore(temp_dir=tmp_path / "tmp"),
        track_downloader=downloader,
        max_retries=3,
        retry_base_delay_seconds=1.0,
        sleep_fn=fake_sleep,
        jitter_fn=lambda: next(jitter_values),
    )

    try:
        track = _make_track(cover_url="")
        job_id = manager.create_job(track.name, DownloadJobType.TRACK, [track])
        task = manager.start_download(job_id, [track])
        await task

        job = manager.get_job(job_id)
        assert job is not None
        assert job.status == DownloadStatus.COMPLETED
        assert job.completed == 1
        assert job.failed == 0
        assert attempts == 3
        # Exponential backoff with jitter: 1.0 * (0.5 + 0.2*0.5) = 0.6, 2.0 * (0.5 + 0.8*0.5) = 1.8
        assert len(sleep_delays) == 2
        assert sleep_delays[0] == pytest.approx(0.6)
        assert sleep_delays[1] == pytest.approx(1.8)
    finally:
        await manager.shutdown()
        await downloader.close()


async def test_download_manager_fails_fast_on_permanent_errors_and_sanitizes_client_errors(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    attempts = 0
    sleep_delays: list[float] = []

    async def fake_sleep(delay: float) -> None:
        sleep_delays.append(delay)

    def unavailable_ytdlp(_url: str, _ydl_opts: dict[str, Any]) -> None:
        nonlocal attempts
        attempts += 1
        raise RuntimeError(
            "ERROR: [youtube] secretVid99: Private video at https://proxy:pass@internal.host/path"
        )

    downloader = TrackDownloader(
        source_matcher=_static_matcher("secretVid99"),
        ytdlp_runner=unavailable_ytdlp,
    )
    manager = DownloadManager(
        artifact_store=ArtifactStore(temp_dir=tmp_path / "tmp"),
        track_downloader=downloader,
        max_retries=3,
        sleep_fn=fake_sleep,
    )

    try:
        track = _make_track(cover_url="")
        job_id = manager.create_job(track.name, DownloadJobType.TRACK, [track])

        seen_track_errors: list[str] = []
        with caplog.at_level(logging.ERROR):
            async with manager.subscribe_job(job_id) as sub:
                task = manager.start_download(job_id, [track])
                while (payload := await asyncio.wait_for(sub.get(), timeout=2.0)) is not None:
                    tracks_list = payload.get("tracks")
                    if isinstance(tracks_list, list):
                        for item in tracks_list:
                            if isinstance(item, dict) and isinstance(item.get("error"), str):
                                seen_track_errors.append(item["error"])
                await task

        # Permanent error fails fast on attempt 1 with zero retry sleeps
        assert attempts == 1
        assert sleep_delays == []
        # Client only ever sees sanitized human-readable error message
        assert seen_track_errors
        assert all(err == "Audio source unavailable" for err in seen_track_errors)
        assert all(
            "proxy:pass" not in err and "internal.host" not in err for err in seen_track_errors
        )
        # Raw exception details are logged server-side
        assert any(
            "proxy:pass" in record.getMessage() or record.exc_info for record in caplog.records
        )
    finally:
        await manager.shutdown()
        await downloader.close()


async def test_download_manager_marks_failed_with_sanitized_timeout_after_exhausting_retries(
    tmp_path: Path,
) -> None:
    attempts = 0
    sleep_delays: list[float] = []

    async def fake_sleep(delay: float) -> None:
        sleep_delays.append(delay)

    def always_timeout_ytdlp(_url: str, _ydl_opts: dict[str, Any]) -> None:
        nonlocal attempts
        attempts += 1
        raise TimeoutError("internal socket timeout to 10.0.0.5:443")

    downloader = TrackDownloader(
        source_matcher=_static_matcher("timeVid1234"),
        ytdlp_runner=always_timeout_ytdlp,
    )
    manager = DownloadManager(
        artifact_store=ArtifactStore(temp_dir=tmp_path / "tmp"),
        track_downloader=downloader,
        max_retries=3,
        retry_base_delay_seconds=1.0,
        sleep_fn=fake_sleep,
        jitter_fn=lambda: 1.0,
    )

    try:
        track = _make_track(cover_url="")
        job_id = manager.create_job(track.name, DownloadJobType.TRACK, [track])
        seen_errors: list[str] = []
        async with manager.subscribe_job(job_id) as sub:
            task = manager.start_download(job_id, [track])
            while (payload := await asyncio.wait_for(sub.get(), timeout=2.0)) is not None:
                tracks_list = payload.get("tracks")
                if isinstance(tracks_list, list):
                    for item in tracks_list:
                        if isinstance(item, dict) and isinstance(item.get("error"), str):
                            seen_errors.append(item["error"])
            await task

        job = manager.get_job(job_id)
        assert job is not None
        assert job.status == DownloadStatus.FAILED
        assert attempts == 3
        assert sleep_delays == [pytest.approx(1.0), pytest.approx(2.0)]
        assert seen_errors
        assert all(err == "Audio download timed out" for err in seen_errors)
        assert all("10.0.0.5" not in err for err in seen_errors)
    finally:
        await manager.shutdown()
        await downloader.close()


async def test_create_app_wires_source_match_cache_across_jobs_without_caching_audio(
    tmp_path: Path,
) -> None:
    search_calls = 0
    ytdlp_calls = 0

    def counting_search(
        _query: str,
        _search_filter: Literal["songs", "videos"],
        _limit: int,
    ) -> list[dict[str, Any]]:
        nonlocal search_calls
        search_calls += 1
        return [
            {
                "videoId": "cachedVid11",
                "title": "Midnight City",
                "artists": [{"name": "M83"}],
                "duration_seconds": 243,
            }
        ]

    def counting_ytdlp(url: str, ydl_opts: dict[str, Any]) -> None:
        nonlocal ytdlp_calls
        ytdlp_calls += 1
        assert url == "https://www.youtube.com/watch?v=cachedVid11"
        work_dir = Path(str(ydl_opts["outtmpl"])).parent
        _create_silent_mp3(work_dir / "audio.mp3")

    async def cover_handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=_JPEG_BYTES)

    track = _make_track()
    settings = Settings(
        _env_file=None,  # type: ignore[call-arg]
        client_id="offline-id",
        client_secret="offline-secret",  # type: ignore[arg-type]
        temp_dir=tmp_path / "tmp",
        cache_db_path=tmp_path / "cache" / "cache.sqlite3",
        audio_bitrate="V2",
    )
    cache = SQLiteCacheStore(settings.cache_db_path)
    matcher = SourceMatcher(
        cache=cache,
        cache_ttl_seconds=settings.cache_source_match_ttl_seconds,
        search_fn=counting_search,
    )
    downloader = TrackDownloader(
        source_matcher=matcher,
        cover_art_transport=httpx.MockTransport(cover_handler),
        settings=settings,
        ytdlp_runner=counting_ytdlp,
    )

    app = create_app(
        settings=settings,
        spotify_transport=make_mock_spotify_transport(tracks=[track]),
        cache_store=cache,
        source_matcher=matcher,
        track_downloader=downloader,
    )

    try:
        async with app.router.lifespan_context(app):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                # Run two separate Download Jobs for the same Track using ID-driven contract
                for _ in range(2):
                    post_res = await client.post(
                        "/download/track",
                        json={"spotify_id": track.spotify_id},
                    )
                    assert post_res.status_code == 200
                    job_id = post_res.json()["job_id"]

                    status_body: dict[str, Any] = {}
                    for _wait in range(50):
                        status_res = await client.get(f"/download/{job_id}")
                        status_body = status_res.json()
                        if status_body.get("status") == "completed":
                            break
                        await asyncio.sleep(0.02)
                    assert status_body.get("status") == "completed"

                    file_res = await client.get(f"/download/{job_id}/file")
                    assert file_res.status_code == 200
                    assert file_res.headers["content-type"] == "audio/mpeg"

                    saved_mp3 = tmp_path / f"served_{job_id}.mp3"
                    saved_mp3.write_bytes(file_res.content)
                    served_audio = MP3(str(saved_mp3), ID3=ID3)
                    assert served_audio.tags is not None
                    assert str(served_audio.tags.get("TIT2")) == track.name
                    assert str(served_audio.tags.get("TPE2")) == "M83"
                    assert str(served_audio.tags.get("TRCK")) == "4"
                    assert served_audio.tags.getall("APIC")[0].mime == "image/jpeg"

        # ADR-0001: Source Match cached once across jobs, audio freshly extracted each job
        assert search_calls == 1
        assert ytdlp_calls == 2
    finally:
        await downloader.close()
        await cache.close()
