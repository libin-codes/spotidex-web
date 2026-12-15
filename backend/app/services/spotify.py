import asyncio
import base64
import logging
import math
import re
import time
from collections.abc import Callable
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any
from urllib.parse import urlparse

import httpx
from pydantic import TypeAdapter, ValidationError

from app.errors import (
    BadRequestError,
    NotFoundError,
    RateLimitExceededError,
    ServiceUnavailableError,
    UpstreamError,
    UpstreamTimeoutError,
)
from app.models import (
    AlbumModel,
    AlbumSearchResult,
    PlaylistModel,
    PlaylistSearchResult,
    SearchResults,
    TrackModel,
)
from app.services.cache import CacheStore

logger = logging.getLogger(__name__)

SPOTIFY_TOKEN_URL = "https://accounts.spotify.com/api/token"
SPOTIFY_API_BASE_URL = "https://api.spotify.com/v1"
_SPOTIFY_API_ORIGIN = urlparse(SPOTIFY_API_BASE_URL)
SPOTIFY_ID_RE = re.compile(r"^[A-Za-z0-9]{22}$")
MAX_SEARCH_QUERY_LENGTH = 200
DEFAULT_RATE_LIMIT_RETRY_AFTER = 5
_TRACK_LIST_ADAPTER = TypeAdapter(list[TrackModel])


def is_valid_spotify_id(value: str) -> bool:
    return bool(SPOTIFY_ID_RE.fullmatch(value))


def validate_spotify_id(spotify_id: str, resource: str = "Spotify") -> str:
    if not is_valid_spotify_id(spotify_id):
        raise BadRequestError(
            f"Invalid {resource} Spotify ID",
            code="invalid_spotify_id",
        )
    return spotify_id


def validate_search_query(query: str) -> str:
    cleaned = query.strip()
    if not cleaned:
        raise BadRequestError(
            "Search query must not be empty",
            code="invalid_search_query",
        )
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in cleaned):
        raise BadRequestError(
            "Search query contains invalid control characters",
            code="invalid_search_query",
        )
    if len(cleaned) > MAX_SEARCH_QUERY_LENGTH:
        raise BadRequestError(
            f"Search query must be {MAX_SEARCH_QUERY_LENGTH} characters or fewer",
            code="invalid_search_query",
        )
    return cleaned


def _validate_search_limit(limit: int) -> int:
    if limit < 1 or limit > 50:
        raise BadRequestError(
            "Search limit must be between 1 and 50",
            code="invalid_search_query",
        )
    return limit


def _parse_retry_after(
    header_value: str | None,
    *,
    default: int | None = None,
) -> int | None:
    if header_value is None:
        return default
    raw = header_value.strip()
    if not raw:
        return default
    try:
        seconds = float(raw)
        return max(1, math.ceil(seconds))
    except ValueError:
        pass
    try:
        parsed_dt = parsedate_to_datetime(raw)
        if parsed_dt.tzinfo is None:
            parsed_dt = parsed_dt.replace(tzinfo=UTC)
        delta = (parsed_dt - datetime.now(UTC)).total_seconds()
        return max(1, math.ceil(delta))
    except TypeError, ValueError, OverflowError:
        return default


def _parse_json_object(response: httpx.Response, *, context: str) -> dict[str, Any]:
    try:
        data = response.json()
    except ValueError as exc:
        raise UpstreamError(
            f"Spotify returned an invalid {context} response",
            code="spotify_invalid_response",
        ) from exc
    if not isinstance(data, dict):
        raise UpstreamError(
            f"Spotify returned an invalid {context} response",
            code="spotify_invalid_response",
        )
    return data


def _is_trusted_spotify_api_url(url: str) -> bool:
    parsed = urlparse(url)
    return (
        parsed.scheme == _SPOTIFY_API_ORIGIN.scheme
        and parsed.netloc == _SPOTIFY_API_ORIGIN.netloc
        and parsed.path.startswith("/v1/")
    )


def _extract_paging_object(container: dict[str, Any]) -> dict[str, Any]:
    for field in ("items", "tracks"):
        candidate = container.get(field)
        if isinstance(candidate, dict) and isinstance(candidate.get("items"), list):
            return candidate
    for field in ("items", "tracks"):
        candidate = container.get(field)
        if isinstance(candidate, dict):
            return candidate
    return {}


def _is_valid_track_payload(raw_track: Any) -> bool:
    if not isinstance(raw_track, dict):
        return False
    if raw_track.get("is_local") is True:
        return False
    item_type = raw_track.get("type")
    if item_type is not None and item_type != "track":
        return False
    track_id = raw_track.get("id")
    return isinstance(track_id, str) and bool(track_id.strip())


def _safe_str(value: Any) -> str:
    return value if isinstance(value, str) else ""


def _as_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _as_list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _safe_non_negative_int(value: Any) -> int:
    if isinstance(value, bool) or value is None:
        return 0
    try:
        return max(0, int(value))
    except TypeError, ValueError:
        return 0


def _extract_cover_url(images: Any) -> str:
    if isinstance(images, list) and images and isinstance(images[0], dict):
        url = images[0].get("url")
        if isinstance(url, str):
            return url
    return ""


def _extract_artist_names(artists: Any) -> list[str]:
    if not isinstance(artists, list):
        return []
    names: list[str] = []
    for artist in artists:
        if isinstance(artist, dict):
            name = artist.get("name")
            if isinstance(name, str) and name:
                names.append(name)
    return names


def _extract_track_number(raw: Any) -> int | None:
    if isinstance(raw, int) and not isinstance(raw, bool) and raw > 0:
        return raw
    return None


class SpotifyService:
    """Native async Spotify Web API metadata client."""

    def __init__(
        self,
        client_id: str,
        client_secret: str,
        *,
        cache: CacheStore | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        timeout_seconds: float = 10.0,
        max_collection_browse_tracks: int = 500,
        track_ttl_seconds: int = 86400,
        collection_ttl_seconds: int = 3600,
        search_ttl_seconds: int = 300,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self._client_id = client_id
        self._client_secret = client_secret
        self._cache = cache
        self._max_collection_browse_tracks = max_collection_browse_tracks
        self._track_ttl_seconds = track_ttl_seconds
        self._collection_ttl_seconds = collection_ttl_seconds
        self._search_ttl_seconds = search_ttl_seconds
        self._clock: Callable[[], float] = clock if clock is not None else time.monotonic

        timeout = httpx.Timeout(timeout_seconds, connect=min(5.0, timeout_seconds))
        limits = httpx.Limits(max_connections=20, max_keepalive_connections=10)
        self._client = httpx.AsyncClient(
            timeout=timeout,
            limits=limits,
            transport=transport,
            headers={"Accept": "application/json"},
        )
        self._access_token: str | None = None
        self._token_expires_at: float = 0.0
        self._token_lock = asyncio.Lock()

    async def close(self) -> None:
        await self._client.aclose()

    async def __aenter__(self) -> SpotifyService:
        return self

    async def __aexit__(self, *_exc: object) -> None:
        await self.close()

    async def _fetch_access_token(self) -> str:
        raw_creds = f"{self._client_id}:{self._client_secret}".encode()
        basic_auth = base64.b64encode(raw_creds).decode("ascii")
        try:
            response = await self._client.post(
                SPOTIFY_TOKEN_URL,
                headers={
                    "Authorization": f"Basic {basic_auth}",
                    "Content-Type": "application/x-www-form-urlencoded",
                },
                data={"grant_type": "client_credentials"},
            )
        except httpx.TimeoutException as exc:
            raise UpstreamTimeoutError(
                "Spotify authentication request timed out",
                code="spotify_timeout",
            ) from exc
        except httpx.HTTPError as exc:
            raise ServiceUnavailableError(
                "Unable to reach Spotify authentication service",
                code="spotify_unreachable",
            ) from exc

        if response.status_code == 429:
            retry_after = _parse_retry_after(
                response.headers.get("retry-after"),
                default=DEFAULT_RATE_LIMIT_RETRY_AFTER,
            )
            raise RateLimitExceededError(
                "Spotify rate limit exceeded; please retry shortly",
                code="spotify_rate_limited",
                retry_after=retry_after,
            )
        if response.status_code == 503:
            retry_after = _parse_retry_after(response.headers.get("retry-after"))
            raise ServiceUnavailableError(
                "Spotify authentication service is temporarily unavailable",
                code="spotify_unavailable",
                retry_after=retry_after,
            )
        if response.status_code == 504:
            raise UpstreamTimeoutError(
                "Spotify authentication request timed out",
                code="spotify_timeout",
            )
        if response.status_code != 200:
            raise UpstreamError("Spotify authentication failed", code="spotify_auth_error")

        payload = _parse_json_object(response, context="authentication")
        access_token = payload.get("access_token")
        if not isinstance(access_token, str) or not access_token:
            raise UpstreamError("Spotify authentication failed", code="spotify_auth_error")
        raw_expires = payload.get("expires_in")
        try:
            expires_in = float(raw_expires) if raw_expires is not None else 3600.0
        except TypeError, ValueError:
            expires_in = 3600.0
        if expires_in <= 0:
            expires_in = 3600.0
        skew = min(30.0, max(0.0, expires_in * 0.1))
        self._access_token = access_token
        self._token_expires_at = self._clock() + max(1.0, expires_in - skew)
        return access_token

    async def _get_access_token(
        self,
        *,
        force_refresh: bool = False,
        failed_token: str | None = None,
    ) -> str:
        if (
            not force_refresh
            and self._access_token is not None
            and self._clock() < self._token_expires_at
        ):
            return self._access_token

        async with self._token_lock:
            now = self._clock()
            if (
                self._access_token is not None
                and now < self._token_expires_at
                and (
                    not force_refresh
                    or (failed_token is not None and self._access_token != failed_token)
                )
            ):
                return self._access_token
            return await self._fetch_access_token()

    async def _send_api_get(
        self,
        url: str,
        *,
        params: dict[str, str] | None,
        token: str,
    ) -> httpx.Response:
        try:
            return await self._client.get(
                url,
                params=params,
                headers={"Authorization": f"Bearer {token}"},
            )
        except httpx.TimeoutException as exc:
            raise UpstreamTimeoutError(
                "Spotify request timed out",
                code="spotify_timeout",
            ) from exc
        except httpx.HTTPError as exc:
            raise ServiceUnavailableError(
                "Unable to reach Spotify API",
                code="spotify_unreachable",
            ) from exc

    async def _api_get(
        self,
        url: str,
        *,
        params: dict[str, str] | None = None,
        resource_label: str = "Spotify resource",
    ) -> dict[str, Any]:
        token = await self._get_access_token()
        response = await self._send_api_get(url, params=params, token=token)
        if response.status_code == 401:
            token = await self._get_access_token(force_refresh=True, failed_token=token)
            response = await self._send_api_get(url, params=params, token=token)
            if response.status_code == 401:
                raise UpstreamError("Spotify authentication failed", code="spotify_auth_error")

        status = response.status_code
        if status == 200:
            return _parse_json_object(response, context=resource_label)
        if status == 400:
            raise BadRequestError("Spotify rejected the request", code="spotify_bad_request")
        if status == 403:
            raise UpstreamError(
                "Spotify denied access to the requested resource",
                code="spotify_forbidden",
            )
        if status == 404:
            raise NotFoundError(f"{resource_label} not found", code="spotify_not_found")
        if status == 429:
            retry_after = _parse_retry_after(
                response.headers.get("retry-after"),
                default=DEFAULT_RATE_LIMIT_RETRY_AFTER,
            )
            raise RateLimitExceededError(
                "Spotify rate limit exceeded; please retry shortly",
                code="spotify_rate_limited",
                retry_after=retry_after,
            )
        if status == 503:
            retry_after = _parse_retry_after(response.headers.get("retry-after"))
            raise ServiceUnavailableError(
                "Spotify is temporarily unavailable",
                code="spotify_unavailable",
                retry_after=retry_after,
            )
        if status == 504:
            raise UpstreamTimeoutError(
                "Spotify upstream timed out",
                code="spotify_timeout",
            )
        raise UpstreamError(
            "Spotify returned an upstream error",
            code="spotify_upstream_error",
        )

    def _build_track(self, track: dict[str, Any]) -> TrackModel:
        duration_ms = _safe_non_negative_int(track.get("duration_ms"))
        album = _as_dict(track.get("album"))
        release_date = _safe_str(album.get("release_date"))
        return TrackModel(
            spotify_id=_safe_str(track.get("id")),
            name=_safe_str(track.get("name")),
            cover_url=_extract_cover_url(album.get("images")),
            artists=_extract_artist_names(track.get("artists")),
            album_name=_safe_str(album.get("name")),
            year=release_date[:4] if release_date else "",
            duration_seconds=duration_ms // 1000,
            track_number=_extract_track_number(track.get("track_number")),
            album_artists=_extract_artist_names(album.get("artists")),
        )

    async def _cache_get(self, key: str) -> str | None:
        if self._cache is None:
            return None
        try:
            return await self._cache.get(key)
        except Exception:
            logger.warning("Cache read failed for key=%s; falling back to Spotify API", key)
            return None

    async def _cache_set(self, key: str, value: str, ttl_seconds: int) -> None:
        if self._cache is None:
            return
        try:
            await self._cache.set(key, value, ttl_seconds)
        except Exception:
            logger.warning("Cache write failed for key=%s; continuing without caching", key)

    async def _cache_delete(self, key: str) -> None:
        if self._cache is None:
            return
        try:
            await self._cache.delete(key)
        except Exception:
            logger.warning("Cache delete failed for key=%s", key)

    async def get_track(self, track_id: str) -> TrackModel:
        validated_id = validate_spotify_id(track_id, resource="Track")
        cache_key = f"spotify:track:v1:{validated_id}"
        cached = await self._cache_get(cache_key)
        if cached is not None:
            try:
                return TrackModel.model_validate_json(cached)
            except ValidationError:
                logger.warning("Corrupt cached Track entry for %s; refetching", validated_id)
                await self._cache_delete(cache_key)

        payload = await self._api_get(
            f"{SPOTIFY_API_BASE_URL}/tracks/{validated_id}",
            resource_label="Track",
        )
        if not _is_valid_track_payload(payload):
            raise UpstreamError(
                "Spotify returned an invalid Track response",
                code="spotify_invalid_response",
            )
        model = self._build_track(payload)
        await self._cache_set(cache_key, model.model_dump_json(), self._track_ttl_seconds)
        return model

    def _build_playlist_search_result(self, playlist: dict[str, Any]) -> PlaylistSearchResult:
        owner = _as_dict(playlist.get("owner"))
        creator = _safe_str(owner.get("display_name")) or _safe_str(owner.get("id"))
        paging = _extract_paging_object(playlist)
        total_tracks = _safe_non_negative_int(paging.get("total"))
        return PlaylistSearchResult(
            spotify_id=_safe_str(playlist.get("id")),
            name=_safe_str(playlist.get("name")),
            cover_url=_extract_cover_url(playlist.get("images")),
            creator=creator,
            total_tracks=total_tracks,
        )

    def _build_album_search_result(self, album: dict[str, Any]) -> AlbumSearchResult:
        tracks_obj = _as_dict(album.get("tracks"))
        total_tracks = _safe_non_negative_int(album.get("total_tracks") or tracks_obj.get("total"))
        return AlbumSearchResult(
            spotify_id=_safe_str(album.get("id")),
            name=_safe_str(album.get("name")),
            cover_url=_extract_cover_url(album.get("images")),
            artists=_extract_artist_names(album.get("artists")),
            total_tracks=total_tracks,
        )

    async def search_tracks(self, query: str, limit: int = 8) -> list[TrackModel]:
        cleaned_query = validate_search_query(query)
        validated_limit = _validate_search_limit(limit)
        cache_key = f"spotify:search:tracks:v1:{validated_limit}:{cleaned_query.casefold()}"
        cached = await self._cache_get(cache_key)
        if cached is not None:
            try:
                return _TRACK_LIST_ADAPTER.validate_json(cached)
            except ValidationError:
                logger.warning("Corrupt cached Track search entry; refetching")
                await self._cache_delete(cache_key)

        results = await self._api_get(
            f"{SPOTIFY_API_BASE_URL}/search",
            params={"q": cleaned_query, "type": "track", "limit": str(validated_limit)},
            resource_label="Search",
        )
        tracks_obj = _as_dict(results.get("tracks"))
        raw_tracks = _as_list(tracks_obj.get("items"))
        tracks = [self._build_track(t) for t in raw_tracks if _is_valid_track_payload(t)]
        await self._cache_set(
            cache_key,
            _TRACK_LIST_ADAPTER.dump_json(tracks).decode("utf-8"),
            self._search_ttl_seconds,
        )
        return tracks

    async def search(self, query: str, limit: int = 8) -> SearchResults:
        cleaned_query = validate_search_query(query)
        validated_limit = _validate_search_limit(limit)
        cache_key = f"spotify:search:all:v1:{validated_limit}:{cleaned_query.casefold()}"
        cached = await self._cache_get(cache_key)
        if cached is not None:
            try:
                return SearchResults.model_validate_json(cached)
            except ValidationError:
                logger.warning("Corrupt cached search entry; refetching")
                await self._cache_delete(cache_key)

        results = await self._api_get(
            f"{SPOTIFY_API_BASE_URL}/search",
            params={
                "q": cleaned_query,
                "type": "track,playlist,album",
                "limit": str(validated_limit),
            },
            resource_label="Search",
        )
        tracks_obj = _as_dict(results.get("tracks"))
        playlists_obj = _as_dict(results.get("playlists"))
        albums_obj = _as_dict(results.get("albums"))

        raw_tracks = _as_list(tracks_obj.get("items"))
        raw_playlists = _as_list(playlists_obj.get("items"))
        raw_albums = _as_list(albums_obj.get("items"))

        tracks = [self._build_track(t) for t in raw_tracks if _is_valid_track_payload(t)]
        playlists = [
            self._build_playlist_search_result(p)
            for p in raw_playlists
            if isinstance(p, dict) and isinstance(p.get("id"), str) and p["id"].strip()
        ]
        albums = [
            self._build_album_search_result(a)
            for a in raw_albums
            if isinstance(a, dict) and isinstance(a.get("id"), str) and a["id"].strip()
        ]
        search_results = SearchResults(tracks=tracks, playlists=playlists, albums=albums)
        await self._cache_set(
            cache_key,
            search_results.model_dump_json(),
            self._search_ttl_seconds,
        )
        return search_results

    async def _collect_paginated_tracks(
        self,
        initial_page: dict[str, Any],
        parse_entry: Callable[[dict[str, Any]], TrackModel | None],
        *,
        resource_label: str,
    ) -> list[TrackModel]:
        tracks: list[TrackModel] = []
        cap = self._max_collection_browse_tracks
        max_pages = max(20, (cap // 10) + 5)
        page = initial_page
        seen_urls: set[str] = set()
        pages_fetched = 0

        while True:
            raw_items = page.get("items")
            if isinstance(raw_items, list):
                for entry in raw_items:
                    if len(tracks) >= cap:
                        break
                    if not isinstance(entry, dict) or entry.get("is_local") is True:
                        continue
                    parsed = parse_entry(entry)
                    if parsed is not None:
                        tracks.append(parsed)

            if len(tracks) >= cap:
                break
            next_url = page.get("next")
            if (
                not isinstance(next_url, str)
                or not next_url
                or next_url in seen_urls
                or not _is_trusted_spotify_api_url(next_url)
                or pages_fetched >= max_pages
            ):
                break
            seen_urls.add(next_url)
            pages_fetched += 1
            page = await self._api_get(next_url, resource_label=resource_label)

        return tracks

    async def get_playlist(self, playlist_id: str) -> PlaylistModel:
        validated_id = validate_spotify_id(playlist_id, resource="Playlist")
        cap = self._max_collection_browse_tracks
        cache_key = f"spotify:playlist:v1:{cap}:{validated_id}"
        cached = await self._cache_get(cache_key)
        if cached is not None:
            try:
                return PlaylistModel.model_validate_json(cached)
            except ValidationError:
                logger.warning("Corrupt cached Playlist entry for %s; refetching", validated_id)
                await self._cache_delete(cache_key)

        playlist = await self._api_get(
            f"{SPOTIFY_API_BASE_URL}/playlists/{validated_id}",
            resource_label="Playlist",
        )
        resolved_id = playlist.get("id")
        if not isinstance(resolved_id, str) or not resolved_id:
            raise UpstreamError(
                "Spotify returned an invalid Playlist response",
                code="spotify_invalid_response",
            )

        def _parse_playlist_entry(entry: dict[str, Any]) -> TrackModel | None:
            raw_track = (
                entry.get("item") if isinstance(entry.get("item"), dict) else entry.get("track")
            )
            if not _is_valid_track_payload(raw_track):
                return None
            assert isinstance(raw_track, dict)
            return self._build_track(raw_track)

        tracks = await self._collect_paginated_tracks(
            _extract_paging_object(playlist),
            _parse_playlist_entry,
            resource_label="Playlist",
        )

        owner = _as_dict(playlist.get("owner"))
        creator = _safe_str(owner.get("display_name")) or _safe_str(owner.get("id"))
        model = PlaylistModel(
            spotify_id=resolved_id,
            name=_safe_str(playlist.get("name")),
            cover_url=_extract_cover_url(playlist.get("images")),
            creator=creator,
            length=len(tracks),
            tracks=tracks,
            duration_seconds=sum(t.duration_seconds for t in tracks),
        )
        await self._cache_set(cache_key, model.model_dump_json(), self._collection_ttl_seconds)
        return model

    def _build_album_track(self, track: dict[str, Any], album: dict[str, Any]) -> TrackModel:
        duration_ms = _safe_non_negative_int(track.get("duration_ms"))
        release_date = _safe_str(album.get("release_date"))
        return TrackModel(
            spotify_id=_safe_str(track.get("id")),
            name=_safe_str(track.get("name")),
            cover_url=_extract_cover_url(album.get("images")),
            artists=_extract_artist_names(track.get("artists")),
            album_name=_safe_str(album.get("name")),
            year=release_date[:4] if release_date else "",
            duration_seconds=duration_ms // 1000,
            track_number=_extract_track_number(track.get("track_number")),
            album_artists=_extract_artist_names(album.get("artists")),
        )

    async def get_album(self, album_id: str) -> AlbumModel:
        validated_id = validate_spotify_id(album_id, resource="Album")
        cap = self._max_collection_browse_tracks
        cache_key = f"spotify:album:v1:{cap}:{validated_id}"
        cached = await self._cache_get(cache_key)
        if cached is not None:
            try:
                return AlbumModel.model_validate_json(cached)
            except ValidationError:
                logger.warning("Corrupt cached Album entry for %s; refetching", validated_id)
                await self._cache_delete(cache_key)

        album = await self._api_get(
            f"{SPOTIFY_API_BASE_URL}/albums/{validated_id}",
            resource_label="Album",
        )
        resolved_id = album.get("id")
        if not isinstance(resolved_id, str) or not resolved_id:
            raise UpstreamError(
                "Spotify returned an invalid Album response",
                code="spotify_invalid_response",
            )

        def _parse_album_entry(entry: dict[str, Any]) -> TrackModel | None:
            nested = (
                entry.get("item") if isinstance(entry.get("item"), dict) else entry.get("track")
            )
            if isinstance(nested, dict):
                return self._build_track(nested) if _is_valid_track_payload(nested) else None
            return self._build_album_track(entry, album) if _is_valid_track_payload(entry) else None

        tracks = await self._collect_paginated_tracks(
            _extract_paging_object(album),
            _parse_album_entry,
            resource_label="Album",
        )

        model = AlbumModel(
            spotify_id=resolved_id,
            name=_safe_str(album.get("name")),
            cover_url=_extract_cover_url(album.get("images")),
            artists=_extract_artist_names(album.get("artists")),
            length=len(tracks),
            tracks=tracks,
            duration_seconds=sum(t.duration_seconds for t in tracks),
        )
        await self._cache_set(cache_key, model.model_dump_json(), self._collection_ttl_seconds)
        return model
