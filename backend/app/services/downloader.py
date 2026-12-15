import asyncio
import contextlib
import logging
import os
import re
import shutil
import socket
import tempfile
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast
from urllib.parse import urljoin, urlparse

import httpx
import yt_dlp
from mutagen.id3 import APIC, ID3, TALB, TDRC, TIT2, TPE1, TPE2, TRCK
from mutagen.mp3 import MP3

from app.config import Settings
from app.models import TrackModel
from app.services.source_matcher import (
    SourceMatcher,
    SourceMatchNotFoundError,
    TrackDownloadError,
)

logger = logging.getLogger(__name__)

MAX_CONCURRENT = 5
MAX_RETRIES = 3

DEFAULT_AUDIO_BITRATE = "192"
DEFAULT_YTDLP_SOCKET_TIMEOUT_SECONDS = 15.0
DEFAULT_TRACK_DOWNLOAD_TIMEOUT_SECONDS = 180.0
DEFAULT_MAX_RAW_AUDIO_FILESIZE_MB = 50
DEFAULT_COVER_ART_TIMEOUT_SECONDS = 10.0
DEFAULT_COVER_ART_MAX_BYTES = 5 * 1024 * 1024
_MAX_COVER_ART_REDIRECTS = 3
_COVER_ART_CHUNK_SIZE = 16 * 1024

SPOTIFY_COVER_ART_ALLOWED_HOSTS: frozenset[str] = frozenset(
    {
        "i.scdn.co",
        "mosaic.scdn.co",
        "image-cdn-ak.spotifycdn.com",
        "image-cdn-fa.spotifycdn.com",
        "seeded-session-images.scdn.co",
        "lineup-images.scdn.co",
        "daily-mix.scdn.co",
        "newjams-images.scdn.co",
        "thisis-images.scdn.co",
        "thisis-images.spotifycdn.com",
        "wrapped-images.spotifycdn.com",
        "charts-images.scdn.co",
        "blend-playlist-covers.spotifycdn.com",
        "pickasso.spotifycdn.com",
        "lexicon-assets.spotifycdn.com",
        "t.scdn.co",
    }
)

_FILESIZE_PATTERNS: tuple[str, ...] = (
    "max-filesize",
    "max_filesize",
    "larger than max",
    "file is larger than",
    "exceeds maximum size",
)
_NO_MATCH_PATTERNS: tuple[str, ...] = (
    "no youtube match",
    "no matching audio source",
    "no acceptable youtube source match",
    "no match found",
)
_UNAVAILABLE_PATTERNS: tuple[str, ...] = (
    "video unavailable",
    "this video is unavailable",
    "private video",
    "sign in to confirm your age",
    "age-restricted",
    "age restricted",
    "not available in your country",
    "geo-restricted",
    "blocked it in your country",
    "uploader has not made this video available",
    "copyright",
    "removed by the uploader",
    "video has been removed",
    "account associated with this video has been terminated",
    "members-only",
    "join this channel",
    "requires payment",
    "this live event",
    "premieres in",
    "drm",
    "http error 404",
    "http error 410",
    "404: not found",
    "410: gone",
    "unsupported url",
    "is not a valid url",
    "incomplete youtube id",
    "requested format is not available",
)
_TIMEOUT_PATTERNS: tuple[str, ...] = (
    "timed out",
    "timeout",
    "http error 408",
    "http error 504",
    "504 gateway",
)
_TRANSIENT_PATTERNS: tuple[str, ...] = (
    "http error 429",
    "too many requests",
    "rate limit",
    "http error 500",
    "http error 502",
    "http error 503",
    "500 internal",
    "502 bad gateway",
    "503 service unavailable",
    "service unavailable",
    "bad gateway",
    "http error 403",
    "connection reset",
    "connection refused",
    "connection aborted",
    "connectionerror",
    "connection error",
    "temporary failure in name resolution",
    "name or service not known",
    "nodename nor servname",
    "network is unreachable",
    "remote end closed",
    "incomplete read",
    "incompleteread",
    "broken pipe",
    "ssl",
    "eof occurred",
    "unable to download webpage",
    "unable to download api page",
    "unable to download video data",
)

YtdlpRunner = Callable[[str, dict[str, Any]], None]


class AudioSourceUnavailableError(TrackDownloadError):
    """Raised when the matched audio source cannot be accessed (private, removed, blocked)."""

    retryable = False
    default_user_message = "Audio source unavailable"


class AudioFilesizeExceededError(TrackDownloadError):
    """Raised when the raw upstream audio exceeds the configured filesize cap."""

    retryable = False
    default_user_message = "Audio file exceeds maximum size limit"


class AudioDownloadTimeoutError(TrackDownloadError):
    """Raised when audio extraction times out."""

    retryable = True
    default_user_message = "Audio download timed out"


class TransientAudioDownloadError(TrackDownloadError):
    """Raised on retryable upstream/network audio extraction errors."""

    retryable = True
    default_user_message = "Audio download failed"


class PermanentAudioDownloadError(TrackDownloadError):
    """Raised on non-retryable audio extraction/transcoding errors."""

    retryable = False
    default_user_message = "Audio download failed"


class _TrackCancelledError(Exception):
    """Internal control-flow signal raised inside yt-dlp hooks when a Track Task is cancelled."""


@dataclass(frozen=True, slots=True)
class CoverArt:
    data: bytes
    mime: str


def classify_download_error(exc: Exception) -> TrackDownloadError:
    """Classify an upstream exception into a structured, client-safe TrackDownloadError."""
    if isinstance(exc, TrackDownloadError):
        return exc

    if isinstance(exc, (TimeoutError, socket.timeout, httpx.TimeoutException)):
        return AudioDownloadTimeoutError(str(exc))

    msg = str(exc).lower()

    if any(pattern in msg for pattern in _FILESIZE_PATTERNS):
        return AudioFilesizeExceededError(str(exc))

    if any(pattern in msg for pattern in _NO_MATCH_PATTERNS):
        return SourceMatchNotFoundError(str(exc))

    if any(pattern in msg for pattern in _UNAVAILABLE_PATTERNS):
        return AudioSourceUnavailableError(str(exc))

    if any(pattern in msg for pattern in _TIMEOUT_PATTERNS):
        return AudioDownloadTimeoutError(str(exc))

    if isinstance(exc, (ConnectionError, httpx.TransportError)) or any(
        pattern in msg for pattern in _TRANSIENT_PATTERNS
    ):
        return TransientAudioDownloadError(str(exc))

    return PermanentAudioDownloadError(str(exc))


def _sanitize_filename_part(value: str) -> str:
    cleaned = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', " ", value)
    return re.sub(r"\s+", " ", cleaned).strip(" .")


def _build_track_stem(track: TrackModel) -> str:
    safe_name = _sanitize_filename_part(track.name) or "track"
    safe_artist = _sanitize_filename_part(track.artists[0]) if track.artists else ""
    return f"{safe_name} - {safe_artist}" if safe_artist else safe_name


build_track_stem = _build_track_stem


def detect_image_mime(data: bytes) -> str | None:
    """Sniff image MIME type from magic bytes; returns None if unrecognized."""
    if len(data) < 4:
        return None
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if data.startswith(b"BM"):
        return "image/bmp"
    if len(data) >= 12 and data[4:8] == b"ftyp" and data[8:12] in (b"avif", b"avis"):
        return "image/avif"
    return None


def is_allowed_cover_art_url(url: str) -> bool:
    """Validate that a cover art URL uses HTTPS on an allowlisted Spotify CDN host."""
    try:
        parsed = urlparse(url.strip())
    except ValueError:
        return False

    if parsed.scheme.lower() != "https":
        return False
    if parsed.username is not None or parsed.password is not None:
        return False
    try:
        port = parsed.port
    except ValueError:
        return False
    if port is not None and port != 443:
        return False

    hostname = (parsed.hostname or "").lower().rstrip(".")
    return hostname in SPOTIFY_COVER_ART_ALLOWED_HOSTS


def _parse_content_length(headers: Mapping[str, str]) -> int | None:
    raw = headers.get("content-length")
    if raw is None:
        return None
    try:
        val = int(raw.strip())
    except ValueError:
        return None
    return val if val >= 0 else None


class CoverArtFetcher:
    """Async Spotify-CDN-allowlisted cover art fetcher with streaming size cap & MIME sniffing."""

    def __init__(
        self,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        timeout_seconds: float = DEFAULT_COVER_ART_TIMEOUT_SECONDS,
        max_bytes: int = DEFAULT_COVER_ART_MAX_BYTES,
    ) -> None:
        self._max_bytes = max_bytes
        timeout = httpx.Timeout(timeout_seconds, connect=min(5.0, timeout_seconds))
        limits = httpx.Limits(max_connections=20, max_keepalive_connections=10)
        self._client = httpx.AsyncClient(
            transport=transport,
            timeout=timeout,
            limits=limits,
            follow_redirects=False,
        )

    async def close(self) -> None:
        await self._client.aclose()

    async def __aenter__(self) -> CoverArtFetcher:
        return self

    async def __aexit__(self, *_exc: object) -> None:
        await self.close()

    async def fetch(self, url: str) -> CoverArt | None:
        """Fetch and validate cover art; degrades gracefully to None with a warning on any error."""
        cleaned_url = url.strip()
        if not cleaned_url:
            return None

        if not is_allowed_cover_art_url(cleaned_url):
            logger.warning("Rejected non-allowlisted cover art URL: %s", cleaned_url)
            return None

        current_url = cleaned_url
        try:
            for _hop in range(_MAX_COVER_ART_REDIRECTS + 1):
                async with self._client.stream("GET", current_url) as response:
                    if response.status_code in (301, 302, 303, 307, 308):
                        location = response.headers.get("location")
                        if not location:
                            logger.warning("Cover art redirect missing Location header")
                            return None
                        next_url = urljoin(current_url, location)
                        if not is_allowed_cover_art_url(next_url):
                            logger.warning(
                                "Blocked cover art redirect to non-allowlisted URL: %s",
                                next_url,
                            )
                            return None
                        current_url = next_url
                        continue

                    if response.status_code != 200:
                        logger.warning(
                            "Cover art fetch returned HTTP %d for %s",
                            response.status_code,
                            current_url,
                        )
                        return None

                    content_length = _parse_content_length(response.headers)
                    if content_length is not None and content_length > self._max_bytes:
                        logger.warning(
                            "Cover art rejected: Content-Length %d exceeds limit %d",
                            content_length,
                            self._max_bytes,
                        )
                        return None

                    buf = bytearray()
                    async for chunk in response.aiter_bytes(_COVER_ART_CHUNK_SIZE):
                        buf.extend(chunk)
                        if len(buf) > self._max_bytes:
                            logger.warning(
                                "Cover art rejected: streamed payload exceeded limit %d bytes",
                                self._max_bytes,
                            )
                            return None

                    data = bytes(buf)
                    mime = detect_image_mime(data)
                    if mime is None:
                        logger.warning("Cover art rejected: unrecognized image magic bytes")
                        return None
                    return CoverArt(data=data, mime=mime)

            logger.warning("Cover art rejected: exceeded max redirect hops")
            return None
        except httpx.HTTPError, OSError:
            logger.warning("Cover art fetch failed for %s", current_url, exc_info=True)
            return None


def fetch_cover_art_sync(
    url: str,
    *,
    transport: httpx.BaseTransport | None = None,
    timeout_seconds: float = DEFAULT_COVER_ART_TIMEOUT_SECONDS,
    max_bytes: int = DEFAULT_COVER_ART_MAX_BYTES,
) -> CoverArt | None:
    """Synchronous allowlisted Spotify-CDN cover art fetch for sync convenience callers."""
    cleaned_url = url.strip()
    if not cleaned_url:
        return None
    if not is_allowed_cover_art_url(cleaned_url):
        logger.warning("Rejected non-allowlisted cover art URL: %s", cleaned_url)
        return None

    timeout = httpx.Timeout(timeout_seconds, connect=min(5.0, timeout_seconds))
    current_url = cleaned_url
    try:
        with httpx.Client(
            transport=transport,
            timeout=timeout,
            follow_redirects=False,
        ) as client:
            for _hop in range(_MAX_COVER_ART_REDIRECTS + 1):
                with client.stream("GET", current_url) as response:
                    if response.status_code in (301, 302, 303, 307, 308):
                        location = response.headers.get("location")
                        if not location:
                            logger.warning("Cover art redirect missing Location header")
                            return None
                        next_url = urljoin(current_url, location)
                        if not is_allowed_cover_art_url(next_url):
                            logger.warning(
                                "Blocked cover art redirect to non-allowlisted URL: %s",
                                next_url,
                            )
                            return None
                        current_url = next_url
                        continue

                    if response.status_code != 200:
                        logger.warning(
                            "Cover art fetch returned HTTP %d for %s",
                            response.status_code,
                            current_url,
                        )
                        return None

                    content_length = _parse_content_length(response.headers)
                    if content_length is not None and content_length > max_bytes:
                        logger.warning(
                            "Cover art rejected: Content-Length %d exceeds limit %d",
                            content_length,
                            max_bytes,
                        )
                        return None

                    buf = bytearray()
                    for chunk in response.iter_bytes(_COVER_ART_CHUNK_SIZE):
                        buf.extend(chunk)
                        if len(buf) > max_bytes:
                            logger.warning(
                                "Cover art rejected: streamed payload exceeded limit %d bytes",
                                max_bytes,
                            )
                            return None

                    data = bytes(buf)
                    mime = detect_image_mime(data)
                    if mime is None:
                        logger.warning("Cover art rejected: unrecognized image magic bytes")
                        return None
                    return CoverArt(data=data, mime=mime)

            logger.warning("Cover art rejected: exceeded max redirect hops")
            return None
    except httpx.HTTPError, OSError:
        logger.warning("Cover art fetch failed for %s", current_url, exc_info=True)
        return None


def _resolve_preferred_quality(audio_bitrate: str) -> str:
    cleaned = audio_bitrate.strip()
    if cleaned.lower().endswith("k"):
        cleaned = cleaned[:-1]
    if len(cleaned) == 2 and cleaned[0] in ("v", "V") and cleaned[1].isdigit():
        # yt-dlp FFmpegExtractAudio maps numeric 0..10 to ffmpeg -q:a 0..10 for libmp3lame
        return cleaned[1]
    return cleaned or DEFAULT_AUDIO_BITRATE


def parse_extractor_args(
    raw_extractor_args: str | None,
    po_token: str | None = None,
) -> dict[str, dict[str, list[str]]]:
    """Parse yt-dlp CLI extractor_args syntax and optional PO token into ydl_opts dict format."""
    parsed: dict[str, dict[str, list[str]]] = {}

    if raw_extractor_args and raw_extractor_args.strip():
        for spec in raw_extractor_args.strip().split():
            if ":" not in spec:
                continue
            ie_key_raw, args_raw = spec.split(":", 1)
            ie_key = ie_key_raw.strip().lower()
            if not ie_key or not args_raw.strip():
                continue
            ie_bucket = parsed.setdefault(ie_key, {})
            for arg in args_raw.split(";"):
                if not arg.strip():
                    continue
                if "=" in arg:
                    key_raw, vals_raw = arg.split("=", 1)
                    values = [
                        val.replace(r"\,", ",").strip()
                        for val in re.split(r"(?<!\\),", vals_raw)
                        if val.strip()
                    ]
                else:
                    key_raw = arg
                    values = [""]
                arg_key = key_raw.strip().lower().replace("-", "_")
                if arg_key:
                    ie_bucket[arg_key] = values

    if po_token and po_token.strip():
        cleaned_token = po_token.strip()
        yt_bucket = parsed.setdefault("youtube", {})
        existing_tokens = yt_bucket.setdefault("po_token", [])
        if cleaned_token not in existing_tokens:
            existing_tokens.append(cleaned_token)

    return parsed


class _YtdlpLogger:
    """Lightweight yt-dlp logger that suppresses stdout noise and flags max-filesize aborts."""

    def __init__(self) -> None:
        self.filesize_exceeded = False

    def debug(self, msg: str) -> None:
        if "larger than max-filesize" in msg.lower():
            self.filesize_exceeded = True

    def info(self, msg: str) -> None:
        if "larger than max-filesize" in msg.lower():
            self.filesize_exceeded = True

    def warning(self, msg: str) -> None:
        if "larger than max-filesize" in msg.lower():
            self.filesize_exceeded = True
        logger.debug("yt-dlp warning: %s", msg)

    def error(self, msg: str) -> None:
        if "larger than max-filesize" in msg.lower():
            self.filesize_exceeded = True
        logger.debug("yt-dlp error: %s", msg)


def build_ytdlp_options(
    *,
    work_dir: str,
    progress_hook: Callable[[Mapping[str, Any]], None],
    ytdlp_logger: _YtdlpLogger,
    audio_bitrate: str = DEFAULT_AUDIO_BITRATE,
    socket_timeout_seconds: float = DEFAULT_YTDLP_SOCKET_TIMEOUT_SECONDS,
    max_raw_audio_filesize_mb: int = DEFAULT_MAX_RAW_AUDIO_FILESIZE_MB,
    proxy: str | None = None,
    cookies_file: Path | str | None = None,
    po_token: str | None = None,
    extractor_args: str | None = None,
) -> dict[str, Any]:
    """Construct hardened yt-dlp options from runtime settings."""
    max_raw_bytes = max_raw_audio_filesize_mb * 1024 * 1024
    ydl_opts: dict[str, Any] = {
        "format": "bestaudio/best",
        "postprocessors": [
            {
                "key": "FFmpegExtractAudio",
                "preferredcodec": "mp3",
                "preferredquality": _resolve_preferred_quality(audio_bitrate),
            },
        ],
        "outtmpl": os.path.join(work_dir, "audio.%(ext)s"),
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "socket_timeout": socket_timeout_seconds,
        "max_filesize": max_raw_bytes,
        "retries": 1,
        "fragment_retries": 1,
        "extractor_retries": 1,
        "logger": ytdlp_logger,
        "progress_hooks": [progress_hook],
    }

    if proxy:
        ydl_opts["proxy"] = proxy

    if cookies_file is not None:
        ydl_opts["cookiefile"] = str(cookies_file)

    parsed_extractor_args = parse_extractor_args(extractor_args, po_token)
    if parsed_extractor_args:
        ydl_opts["extractor_args"] = parsed_extractor_args

    return ydl_opts


def _default_ytdlp_runner(url: str, ydl_opts: dict[str, Any]) -> None:
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:  # pyright: ignore[reportArgumentType]
        ydl.download([url])


def _find_produced_mp3(work_dir: Path) -> Path | None:
    expected = work_dir / "audio.mp3"
    if expected.is_file():
        return expected
    candidates = sorted(work_dir.glob("*.mp3"))
    return candidates[0] if candidates else None


def _place_mp3_atomically(source_mp3: Path, output_dir: Path, stem: str) -> Path:
    """Move a finished MP3 from its isolated working dir into output_dir without collisions."""
    suffix = 1
    while True:
        filename = f"{stem}.mp3" if suffix == 1 else f"{stem} ({suffix}).mp3"
        target = output_dir / filename
        try:
            fd = os.open(target, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
            os.close(fd)
        except FileExistsError:
            suffix += 1
            continue

        try:
            os.replace(source_mp3, target)
            return target
        except Exception:
            with contextlib.suppress(OSError):
                target.unlink()
            raise


def embed_metadata(
    mp3_path: Path | str,
    track: TrackModel,
    cover_art: CoverArt | None = None,
) -> None:
    """Embed complete ID3v2 tags and optional sniffed cover artwork into an MP3 file."""
    audio = MP3(str(mp3_path), ID3=ID3)

    if audio.tags is None:
        audio.add_tags()

    tags = audio.tags
    assert tags is not None

    tags.setall("TIT2", [TIT2(encoding=3, text=[track.name])])

    artists_text = ", ".join(a for a in track.artists if a)
    if artists_text:
        tags.setall("TPE1", [TPE1(encoding=3, text=[artists_text])])

    if track.album_name:
        tags.setall("TALB", [TALB(encoding=3, text=[track.album_name])])

    album_artists_text = ", ".join(a for a in track.album_artists if a) or artists_text
    if album_artists_text:
        tags.setall("TPE2", [TPE2(encoding=3, text=[album_artists_text])])

    if track.track_number is not None and track.track_number > 0:
        tags.setall("TRCK", [TRCK(encoding=3, text=[str(track.track_number)])])

    if track.year:
        tags.setall("TDRC", [TDRC(encoding=3, text=[track.year])])

    if cover_art is not None:
        tags.setall(
            "APIC",
            [
                APIC(
                    encoding=3,
                    mime=cover_art.mime,
                    type=3,
                    desc="Cover",
                    data=cover_art.data,
                )
            ],
        )

    audio.save()


class TrackDownloader:
    """Hardened per-Track audio acquisition, transcoding, and ID3 tagging pipeline."""

    def __init__(
        self,
        *,
        source_matcher: SourceMatcher | None = None,
        cover_art_fetcher: CoverArtFetcher | None = None,
        cover_art_transport: httpx.AsyncBaseTransport | None = None,
        settings: Settings | None = None,
        ytdlp_runner: YtdlpRunner | None = None,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self._source_matcher = source_matcher if source_matcher is not None else SourceMatcher()
        self._settings = settings
        self._ytdlp_runner: YtdlpRunner = (
            ytdlp_runner if ytdlp_runner is not None else _default_ytdlp_runner
        )
        self._clock: Callable[[], float] = clock if clock is not None else time.monotonic

        if cover_art_fetcher is not None:
            self._cover_art_fetcher = cover_art_fetcher
            self._owns_cover_art_fetcher = False
        else:
            self._cover_art_fetcher = CoverArtFetcher(
                transport=cover_art_transport,
                timeout_seconds=(
                    settings.cover_art_timeout_seconds
                    if settings is not None
                    else DEFAULT_COVER_ART_TIMEOUT_SECONDS
                ),
                max_bytes=(
                    settings.cover_art_max_bytes
                    if settings is not None
                    else DEFAULT_COVER_ART_MAX_BYTES
                ),
            )
            self._owns_cover_art_fetcher = True

    @property
    def source_matcher(self) -> SourceMatcher:
        return self._source_matcher

    async def close(self) -> None:
        if self._owns_cover_art_fetcher:
            await self._cover_art_fetcher.close()

    def _audio_bitrate(self) -> str:
        return self._settings.audio_bitrate if self._settings is not None else DEFAULT_AUDIO_BITRATE

    def _socket_timeout_seconds(self) -> float:
        return (
            self._settings.ytdlp_socket_timeout_seconds
            if self._settings is not None
            else DEFAULT_YTDLP_SOCKET_TIMEOUT_SECONDS
        )

    def _track_timeout_seconds(self) -> float:
        return (
            self._settings.track_download_timeout_seconds
            if self._settings is not None
            else DEFAULT_TRACK_DOWNLOAD_TIMEOUT_SECONDS
        )

    def _max_raw_filesize_mb(self) -> int:
        return (
            self._settings.max_raw_audio_filesize_mb
            if self._settings is not None
            else DEFAULT_MAX_RAW_AUDIO_FILESIZE_MB
        )

    async def download(
        self,
        track: TrackModel,
        output_dir: str,
        on_progress: Callable[[float], None],
        *,
        cancel_event: threading.Event | None = None,
    ) -> Path:
        """Download, transcode, ID3-tag, and atomically place a single Track MP3."""
        if cancel_event is not None and cancel_event.is_set():
            raise asyncio.CancelledError

        youtube_id = await self._source_matcher.resolve(track)
        if cancel_event is not None and cancel_event.is_set():
            raise asyncio.CancelledError

        url = f"https://www.youtube.com/watch?v={youtube_id}"
        output_dir_path = Path(output_dir)
        work_dir_str = tempfile.mkdtemp(prefix=".work_", dir=str(output_dir_path))
        work_dir = Path(work_dir_str)

        max_raw_bytes = self._max_raw_filesize_mb() * 1024 * 1024
        track_timeout = self._track_timeout_seconds()
        attempt_abort = threading.Event()
        deadline = self._clock() + track_timeout
        ytdlp_logger = _YtdlpLogger()

        def progress_hook(d: Mapping[str, Any]) -> None:
            if (cancel_event is not None and cancel_event.is_set()) or attempt_abort.is_set():
                raise _TrackCancelledError("Track Task aborted")
            if self._clock() > deadline:
                raise AudioDownloadTimeoutError("Track download exceeded operation timeout")

            status = d.get("status")
            if status == "downloading":
                downloaded = float(cast("int | float", d.get("downloaded_bytes", 0) or 0))
                total_raw = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
                total = float(cast("int | float", total_raw))
                if downloaded > max_raw_bytes or total > max_raw_bytes:
                    raise AudioFilesizeExceededError(
                        f"Raw audio exceeded max filesize limit of {max_raw_bytes} bytes"
                    )
                if total > 0:
                    on_progress(min(97.0, downloaded / total * 97.0))
            elif status == "finished":
                on_progress(97.0)

        ydl_opts = build_ytdlp_options(
            work_dir=work_dir_str,
            progress_hook=progress_hook,
            ytdlp_logger=ytdlp_logger,
            audio_bitrate=self._audio_bitrate(),
            socket_timeout_seconds=self._socket_timeout_seconds(),
            max_raw_audio_filesize_mb=self._max_raw_filesize_mb(),
            proxy=self._settings.ytdlp_proxy if self._settings is not None else None,
            cookies_file=(
                self._settings.ytdlp_cookies_file if self._settings is not None else None
            ),
            po_token=self._settings.ytdlp_po_token if self._settings is not None else None,
            extractor_args=(
                self._settings.ytdlp_extractor_args if self._settings is not None else None
            ),
        )

        try:
            try:
                await asyncio.wait_for(
                    asyncio.to_thread(self._ytdlp_runner, url, ydl_opts),
                    timeout=track_timeout,
                )
            except asyncio.CancelledError:
                attempt_abort.set()
                raise
            except _TrackCancelledError:
                if cancel_event is not None and cancel_event.is_set():
                    raise asyncio.CancelledError from None
                raise AudioDownloadTimeoutError("Track download timed out") from None
            except TimeoutError as exc:
                attempt_abort.set()
                raise AudioDownloadTimeoutError("Track download timed out") from exc
            except Exception as exc:
                raise classify_download_error(exc) from exc

            if cancel_event is not None and cancel_event.is_set():
                raise asyncio.CancelledError

            work_mp3 = _find_produced_mp3(work_dir)
            if work_mp3 is None:
                if ytdlp_logger.filesize_exceeded:
                    raise AudioFilesizeExceededError(
                        "yt-dlp aborted download because file exceeded max_filesize"
                    )
                raise PermanentAudioDownloadError("Audio extraction did not produce an MP3 file")

            cover_art = await self._cover_art_fetcher.fetch(track.cover_url)
            if cancel_event is not None and cancel_event.is_set():
                raise asyncio.CancelledError

            try:
                await asyncio.to_thread(embed_metadata, work_mp3, track, cover_art)
            except Exception as exc:
                raise PermanentAudioDownloadError(f"Failed to embed ID3 metadata: {exc}") from exc

            stem = _build_track_stem(track)
            return await asyncio.to_thread(_place_mp3_atomically, work_mp3, output_dir_path, stem)
        finally:
            attempt_abort.set()
            shutil.rmtree(work_dir_str, ignore_errors=True)


def download_track(
    track: TrackModel,
    output_dir: str,
    on_progress: Callable[[float], None],
    *,
    settings: Settings | None = None,
) -> Path:
    """Synchronous convenience wrapper around the hardened single-Track download pipeline."""
    matcher = SourceMatcher()
    youtube_id = matcher.match_sync(track)
    url = f"https://www.youtube.com/watch?v={youtube_id}"

    output_dir_path = Path(output_dir)
    work_dir_str = tempfile.mkdtemp(prefix=".work_", dir=str(output_dir_path))
    work_dir = Path(work_dir_str)

    max_raw_mb = (
        settings.max_raw_audio_filesize_mb
        if settings is not None
        else DEFAULT_MAX_RAW_AUDIO_FILESIZE_MB
    )
    max_raw_bytes = max_raw_mb * 1024 * 1024
    track_timeout = (
        settings.track_download_timeout_seconds
        if settings is not None
        else DEFAULT_TRACK_DOWNLOAD_TIMEOUT_SECONDS
    )
    deadline = time.monotonic() + track_timeout
    ytdlp_logger = _YtdlpLogger()

    def progress_hook(d: Mapping[str, Any]) -> None:
        if time.monotonic() > deadline:
            raise AudioDownloadTimeoutError("Track download exceeded operation timeout")
        if d.get("status") == "downloading":
            downloaded = float(cast("int | float", d.get("downloaded_bytes", 0) or 0))
            total_raw = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
            total = float(cast("int | float", total_raw))
            if downloaded > max_raw_bytes or total > max_raw_bytes:
                raise AudioFilesizeExceededError(
                    f"Raw audio exceeded max filesize limit of {max_raw_bytes} bytes"
                )
            if total > 0:
                on_progress(min(97.0, downloaded / total * 97.0))
        elif d.get("status") == "finished":
            on_progress(97.0)

    ydl_opts = build_ytdlp_options(
        work_dir=work_dir_str,
        progress_hook=progress_hook,
        ytdlp_logger=ytdlp_logger,
        audio_bitrate=settings.audio_bitrate if settings is not None else DEFAULT_AUDIO_BITRATE,
        socket_timeout_seconds=(
            settings.ytdlp_socket_timeout_seconds
            if settings is not None
            else DEFAULT_YTDLP_SOCKET_TIMEOUT_SECONDS
        ),
        max_raw_audio_filesize_mb=max_raw_mb,
        proxy=settings.ytdlp_proxy if settings is not None else None,
        cookies_file=settings.ytdlp_cookies_file if settings is not None else None,
        po_token=settings.ytdlp_po_token if settings is not None else None,
        extractor_args=settings.ytdlp_extractor_args if settings is not None else None,
    )

    try:
        try:
            _default_ytdlp_runner(url, ydl_opts)
        except Exception as exc:
            raise classify_download_error(exc) from exc

        work_mp3 = _find_produced_mp3(work_dir)
        if work_mp3 is None:
            if ytdlp_logger.filesize_exceeded:
                raise AudioFilesizeExceededError(
                    "yt-dlp aborted download because file exceeded max_filesize"
                )
            raise PermanentAudioDownloadError("Audio extraction did not produce an MP3 file")

        cover_art = fetch_cover_art_sync(
            track.cover_url,
            timeout_seconds=(
                settings.cover_art_timeout_seconds
                if settings is not None
                else DEFAULT_COVER_ART_TIMEOUT_SECONDS
            ),
            max_bytes=(
                settings.cover_art_max_bytes
                if settings is not None
                else DEFAULT_COVER_ART_MAX_BYTES
            ),
        )
        embed_metadata(work_mp3, track, cover_art)
        return _place_mp3_atomically(work_mp3, output_dir_path, _build_track_stem(track))
    finally:
        shutil.rmtree(work_dir_str, ignore_errors=True)
