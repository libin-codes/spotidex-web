import asyncio
import difflib
import logging
import re
import threading
import unicodedata
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any, Literal

from ytmusicapi import YTMusic

from app.models import TrackModel
from app.services.cache import CacheStore

logger = logging.getLogger(__name__)

DEFAULT_SOURCE_MATCH_TTL_SECONDS = 604_800  # 7 days
DEFAULT_MAX_CANDIDATES = 5
SOURCE_MATCH_CACHE_KEY_PREFIX = "source_match:v1:"
YOUTUBE_VIDEO_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")

_STRONG_SONG_SCORE_THRESHOLD = 0.65
_STRONG_SONG_TITLE_MIN = 0.45
_STRONG_SONG_ARTIST_MIN = 0.40
_MIN_ACCEPTABLE_SCORE = 0.50
_MIN_ACCEPTABLE_TITLE = 0.40
_MIN_ACCEPTABLE_ARTIST = 0.35

_NOISE_BRACKET_RE = re.compile(
    r"[\(\[\{]\s*(?:"
    r"official\s+(?:music\s+)?(?:video|audio|visualizer|lyric\s+video)|"
    r"official|audio|music\s+video|video|lyric\s+video|lyrics|visualizer|"
    r"hq|hd|4k|remaster(?:ed)?(?:\s+\d{4})?|explicit|clean|"
    r"(?:feat\.?|ft\.?|featuring)\s+[^\)\]\}]+"
    r")\s*[\)\]\}]",
    re.IGNORECASE,
)
_TRAILING_REMASTER_RE = re.compile(
    r"\s*[-–—]\s*(?:\d{4}\s+)?remaster(?:ed)?(?:\s+version)?\s*$",
    re.IGNORECASE,
)
_CHANNEL_SUFFIX_RE = re.compile(r"(?:\s*-\s*topic|\s*vevo|\s+official)$", re.IGNORECASE)
_NON_ALNUM_RE = re.compile(r"[^a-z0-9]+")

_MODERATE_VERSION_MODIFIERS: tuple[str, ...] = (
    "remix",
    "live",
    "acoustic",
    "instrumental",
    "cover",
    "nightcore",
    "sped up",
    "slowed",
    "reverb",
    "8d",
    "mashup",
    "piano version",
    "guitar cover",
    "bass boosted",
    "extended",
)
_SEVERE_VERSION_MODIFIERS: tuple[str, ...] = (
    "karaoke",
    "1 hour",
    "10 hours",
    "hour loop",
    "loop",
    "parody",
    "reaction",
    "tutorial",
    "teaser",
    "trailer",
    "snippet",
    "preview",
)

SearchFilter = Literal["songs", "videos"]
SearchCallable = Callable[[str, SearchFilter, int], list[dict[str, Any]]]

_ytmusic_init_lock = threading.Lock()


class TrackDownloadError(Exception):
    """Domain error for Track Task execution carrying a client-safe error message."""

    retryable: bool = False
    default_user_message: str = "Audio download failed"

    def __init__(
        self,
        message: str | None = None,
        *,
        user_message: str | None = None,
        retryable: bool | None = None,
    ) -> None:
        self.user_message: str = (
            user_message if user_message is not None else self.default_user_message
        )
        if retryable is not None:
            self.retryable = retryable
        super().__init__(message if message is not None else self.user_message)


class SourceMatchNotFoundError(TrackDownloadError):
    """Raised when no acceptable YouTube Source Match exists for a Track."""

    retryable = False
    default_user_message = "No matching audio source found"


class SourceMatchTransientError(TrackDownloadError):
    """Raised when the Source Matcher hits a transient upstream/network error."""

    retryable = True
    default_user_message = "Audio download failed"


@dataclass(frozen=True, slots=True)
class ScoredCandidate:
    video_id: str
    score: float
    title_similarity: float
    artist_similarity: float
    duration_similarity: float
    source_filter: SearchFilter
    has_version_mismatch: bool = False


def default_ytmusic_search(
    query: str,
    search_filter: SearchFilter,
    limit: int,
) -> list[dict[str, Any]]:
    """Thread-safe YouTube Music search using an isolated per-call YTMusic session."""
    with _ytmusic_init_lock:
        ytmusic = YTMusic()
    try:
        results = ytmusic.search(query, filter=search_filter, limit=limit)
        return list(results) if isinstance(results, list) else []
    finally:
        session = getattr(ytmusic, "_session", None)
        if session is not None:
            session.close()


def _strip_accents(value: str) -> str:
    decomposed = unicodedata.normalize("NFKD", value)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def _normalize_text(value: str) -> str:
    text = _strip_accents(value).casefold()
    text = text.replace("&", " and ")
    return _NON_ALNUM_RE.sub(" ", text).strip()


def _clean_title(value: str) -> str:
    cleaned = _NOISE_BRACKET_RE.sub(" ", value)
    cleaned = _TRAILING_REMASTER_RE.sub("", cleaned)
    return _normalize_text(cleaned)


def _clean_artist_name(value: str) -> str:
    cleaned = _CHANNEL_SUFFIX_RE.sub("", value.strip())
    return _normalize_text(cleaned)


def _parse_duration_seconds(candidate: Mapping[str, Any]) -> int | None:
    raw_seconds = candidate.get("duration_seconds")
    if isinstance(raw_seconds, (int, float)) and not isinstance(raw_seconds, bool):
        if raw_seconds > 0:
            return int(round(raw_seconds))
        return None

    raw_duration = candidate.get("duration")
    if not isinstance(raw_duration, str):
        return None

    parts = raw_duration.strip().split(":")
    if not (2 <= len(parts) <= 3):
        return None
    try:
        nums = [int(p) for p in parts]
    except ValueError:
        return None
    if any(n < 0 for n in nums):
        return None

    total = nums[0] * 60 + nums[1] if len(nums) == 2 else nums[0] * 3600 + nums[1] * 60 + nums[2]
    return total if total > 0 else None


def _extract_candidate_artists(candidate: Mapping[str, Any]) -> list[str]:
    names: list[str] = []
    raw_artists = candidate.get("artists")
    if isinstance(raw_artists, list):
        for entry in raw_artists:
            if isinstance(entry, Mapping):
                name = entry.get("name")
                if isinstance(name, str) and name.strip():
                    names.append(name.strip())
            elif isinstance(entry, str) and entry.strip():
                names.append(entry.strip())

    raw_single = candidate.get("artist")
    if not names and isinstance(raw_single, str) and raw_single.strip():
        names.append(raw_single.strip())

    return names


def _string_similarity(a: str, b: str) -> float:
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    seq_ratio = difflib.SequenceMatcher(None, a, b).ratio()
    tokens_a = set(a.split())
    tokens_b = set(b.split())
    if not tokens_a or not tokens_b:
        return seq_ratio
    intersection = len(tokens_a & tokens_b)
    union = len(tokens_a | tokens_b)
    jaccard = intersection / union
    containment = intersection / min(len(tokens_a), len(tokens_b))
    # Favor high token containment only when lengths aren't wildly mismatched
    len_ratio = min(len(a), len(b)) / max(len(a), len(b))
    blended_containment = containment * (0.5 + 0.5 * len_ratio)
    return max(seq_ratio, 0.55 * jaccard + 0.45 * seq_ratio, blended_containment * 0.95)


def _compute_duration_score(
    target_seconds: int,
    candidate_seconds: int | None,
    *,
    source_filter: SearchFilter,
) -> float | None:
    """Return duration proximity score in [0, 1], or None to hard-reject egregious mismatches."""
    if target_seconds <= 0:
        return 0.5
    if candidate_seconds is None:
        return 0.25

    diff = abs(candidate_seconds - target_seconds)
    if target_seconds <= 30:
        min_allowed = max(3.0, target_seconds * 0.4)
        max_diff = (
            max(10.0, target_seconds * 0.50)
            if source_filter == "songs"
            else max(15.0, target_seconds * 0.65)
        )
        if candidate_seconds < min_allowed or diff > max_diff:
            return None
    else:
        max_diff = (
            min(45.0, max(15.0, target_seconds * 0.22))
            if source_filter == "songs"
            else min(75.0, max(25.0, target_seconds * 0.35))
        )
        if target_seconds >= 45 and (
            candidate_seconds < target_seconds * 0.50 or candidate_seconds > target_seconds * 1.75
        ):
            return None
        if diff > max_diff:
            return None

    return max(0.0, 1.0 - (diff / max_diff))


def _contains_phrase(normalized_text: str, phrase: str) -> bool:
    return bool(re.search(rf"\b{re.escape(phrase)}\b", normalized_text))


def _version_modifier_penalty(track: TrackModel, candidate_raw_title: str) -> float:
    cand_norm = _normalize_text(candidate_raw_title)
    track_context = _normalize_text(f"{track.name} {track.album_name}")

    penalty = 0.0
    for modifier in _SEVERE_VERSION_MODIFIERS:
        if _contains_phrase(cand_norm, modifier) and not _contains_phrase(track_context, modifier):
            penalty += 0.45

    for modifier in _MODERATE_VERSION_MODIFIERS:
        if _contains_phrase(cand_norm, modifier) and not _contains_phrase(track_context, modifier):
            penalty += 0.22

    return min(penalty, 0.70)


def _score_candidate(
    track: TrackModel,
    candidate: Mapping[str, Any],
    *,
    source_filter: SearchFilter,
) -> ScoredCandidate | None:
    raw_video_id = candidate.get("videoId")
    if not isinstance(raw_video_id, str) or not YOUTUBE_VIDEO_ID_RE.fullmatch(raw_video_id):
        return None

    raw_title = candidate.get("title")
    if not isinstance(raw_title, str) or not raw_title.strip():
        return None

    candidate_duration = _parse_duration_seconds(candidate)
    duration_score = _compute_duration_score(
        track.duration_seconds,
        candidate_duration,
        source_filter=source_filter,
    )
    if duration_score is None:
        return None

    norm_track_title = _clean_title(track.name)
    norm_cand_title = _clean_title(raw_title)

    # Reject duration-missing candidates whose title explicitly looks like a loop/preview
    if candidate_duration is None:
        cand_raw_norm = _normalize_text(raw_title)
        track_raw_norm = _normalize_text(track.name)
        for severe in _SEVERE_VERSION_MODIFIERS:
            if _contains_phrase(cand_raw_norm, severe) and not _contains_phrase(
                track_raw_norm, severe
            ):
                return None

    candidate_artists = [_clean_artist_name(a) for a in _extract_candidate_artists(candidate)]
    candidate_artists = [a for a in candidate_artists if a]
    track_artists = [_clean_artist_name(a) for a in track.artists if a.strip()]
    track_artists = [a for a in track_artists if a]

    # Handle YouTube video titles formatted as "Artist - Song Title"
    title_candidates_to_compare = [norm_cand_title]
    inferred_artist_from_title: str | None = None
    if " - " in raw_title:
        prefix, _, remainder = raw_title.partition(" - ")
        cleaned_prefix = _clean_artist_name(prefix)
        cleaned_remainder = _clean_title(remainder)
        if cleaned_remainder:
            title_candidates_to_compare.append(cleaned_remainder)
        if cleaned_prefix:
            inferred_artist_from_title = cleaned_prefix

    title_sim = max(
        (_string_similarity(norm_track_title, cand_t) for cand_t in title_candidates_to_compare),
        default=0.0,
    )

    if not track_artists:
        artist_sim = 0.5
    else:
        primary_artist = track_artists[0]
        artist_pool = list(candidate_artists)
        if inferred_artist_from_title:
            artist_pool.append(inferred_artist_from_title)

        primary_best = max(
            (_string_similarity(primary_artist, cand_a) for cand_a in artist_pool),
            default=0.0,
        )
        # Check if primary artist name appears directly in normalized candidate title
        if primary_artist and _contains_phrase(norm_cand_title, primary_artist):
            primary_best = max(primary_best, 0.85)

        if len(track_artists) > 1 and artist_pool:
            secondary_scores = [
                max(_string_similarity(extra_artist, cand_a) for cand_a in artist_pool)
                for extra_artist in track_artists[1:]
            ]
            secondary_avg = sum(secondary_scores) / len(secondary_scores)
            artist_sim = 0.80 * primary_best + 0.20 * secondary_avg
        else:
            artist_sim = primary_best

    penalty = _version_modifier_penalty(track, raw_title)

    official_bonus = 0.0
    if candidate.get("videoType") == "MUSIC_VIDEO_TYPE_ATV":
        official_bonus = 0.04
    elif source_filter == "songs" or candidate.get("resultType") == "song":
        official_bonus = 0.02

    total_score = (
        0.40 * duration_score + 0.35 * title_sim + 0.25 * artist_sim + official_bonus - penalty
    )

    return ScoredCandidate(
        video_id=raw_video_id,
        score=total_score,
        title_similarity=title_sim,
        artist_similarity=artist_sim,
        duration_similarity=duration_score,
        source_filter=source_filter,
        has_version_mismatch=penalty > 0.0,
    )


def _is_acceptable(candidate: ScoredCandidate, *, has_track_artists: bool) -> bool:
    if candidate.score < _MIN_ACCEPTABLE_SCORE:
        return False
    if candidate.title_similarity < _MIN_ACCEPTABLE_TITLE:
        return False
    return not (has_track_artists and candidate.artist_similarity < _MIN_ACCEPTABLE_ARTIST)


def _is_strong_song_match(candidate: ScoredCandidate, *, has_track_artists: bool) -> bool:
    if candidate.has_version_mismatch:
        return False
    if candidate.score < _STRONG_SONG_SCORE_THRESHOLD:
        return False
    if candidate.title_similarity < _STRONG_SONG_TITLE_MIN:
        return False
    return not (has_track_artists and candidate.artist_similarity < _STRONG_SONG_ARTIST_MIN)


class SourceMatcher:
    """Thread-safe scored YouTube Source Matcher backed by an optional TTL CacheStore."""

    def __init__(
        self,
        *,
        cache: CacheStore | None = None,
        cache_ttl_seconds: int = DEFAULT_SOURCE_MATCH_TTL_SECONDS,
        search_fn: SearchCallable | None = None,
        max_candidates: int = DEFAULT_MAX_CANDIDATES,
    ) -> None:
        if max_candidates < 1:
            raise ValueError("max_candidates must be at least 1")
        self._cache = cache
        self._cache_ttl_seconds = cache_ttl_seconds
        self._search_fn: SearchCallable = (
            search_fn if search_fn is not None else default_ytmusic_search
        )
        self._max_candidates = max_candidates

    def _build_query(self, track: TrackModel) -> str:
        if track.artists:
            return f"{track.name} {track.artists[0]}".strip()
        return track.name.strip()

    def _cache_key(self, spotify_id: str) -> str:
        return f"{SOURCE_MATCH_CACHE_KEY_PREFIX}{spotify_id}"

    def _run_search(self, query: str, search_filter: SearchFilter) -> list[dict[str, Any]]:
        try:
            results = self._search_fn(query, search_filter, self._max_candidates)
        except TrackDownloadError:
            raise
        except TimeoutError as exc:
            raise SourceMatchTransientError(
                f"YouTube Music {search_filter} search timed out: {exc}",
                user_message="Audio download timed out",
                retryable=True,
            ) from exc
        except Exception as exc:
            msg = str(exc).lower()
            if "timed out" in msg or "timeout" in msg:
                raise SourceMatchTransientError(
                    f"YouTube Music {search_filter} search timed out: {exc}",
                    user_message="Audio download timed out",
                    retryable=True,
                ) from exc
            raise SourceMatchTransientError(
                f"YouTube Music {search_filter} search failed: {exc}",
                user_message="Audio download failed",
                retryable=True,
            ) from exc
        return list(results[: self._max_candidates])

    def _best_scored(
        self,
        track: TrackModel,
        candidates: list[dict[str, Any]],
        *,
        source_filter: SearchFilter,
    ) -> ScoredCandidate | None:
        scored = [
            result
            for item in candidates
            if isinstance(item, Mapping)
            and (result := _score_candidate(track, item, source_filter=source_filter)) is not None
        ]
        if not scored:
            return None
        return max(scored, key=lambda c: c.score)

    def match_sync(self, track: TrackModel) -> str:
        """Synchronously search and score YouTube candidates without using the async cache."""
        query = self._build_query(track)
        if not query:
            raise SourceMatchNotFoundError("Cannot match Track with empty title")

        has_artists = any(a.strip() for a in track.artists)
        song_candidates = self._run_search(query, "songs")
        best_song = self._best_scored(track, song_candidates, source_filter="songs")

        if best_song is not None and _is_strong_song_match(
            best_song, has_track_artists=has_artists
        ):
            return best_song.video_id

        acceptable_song = (
            best_song
            if best_song is not None and _is_acceptable(best_song, has_track_artists=has_artists)
            else None
        )

        try:
            video_candidates = self._run_search(query, "videos")
        except SourceMatchTransientError:
            if acceptable_song is not None:
                logger.warning(
                    "Video fallback search failed transiently for %s; using acceptable song match",
                    track.spotify_id,
                    exc_info=True,
                )
                return acceptable_song.video_id
            raise

        best_video = self._best_scored(track, video_candidates, source_filter="videos")

        acceptable: list[ScoredCandidate] = []
        if acceptable_song is not None:
            acceptable.append(acceptable_song)
        if best_video is not None and _is_acceptable(best_video, has_track_artists=has_artists):
            acceptable.append(best_video)

        if not acceptable:
            raise SourceMatchNotFoundError(
                f"No acceptable YouTube Source Match found for Track '{track.name}' "
                f"(spotify_id={track.spotify_id})"
            )

        winner = max(acceptable, key=lambda c: c.score)
        return winner.video_id

    async def resolve(self, track: TrackModel) -> str:
        """Resolve a Spotify Track to a YouTube video ID, using CacheStore when configured."""
        spotify_id = track.spotify_id.strip()
        cache_key = self._cache_key(spotify_id) if spotify_id else None

        if self._cache is not None and cache_key is not None:
            try:
                cached = await self._cache.get(cache_key)
            except Exception:
                logger.warning("Source Match cache read failed for %s", spotify_id, exc_info=True)
                cached = None

            if cached is not None:
                candidate_id = cached.strip()
                if YOUTUBE_VIDEO_ID_RE.fullmatch(candidate_id):
                    return candidate_id
                logger.warning("Ignoring corrupt cached Source Match for %s", spotify_id)

        video_id = await asyncio.to_thread(self.match_sync, track)

        if self._cache is not None and cache_key is not None:
            try:
                await self._cache.set(cache_key, video_id, self._cache_ttl_seconds)
            except Exception:
                logger.warning("Source Match cache write failed for %s", spotify_id, exc_info=True)

        return video_id
