from fastapi import APIRouter, Depends

from app.dependencies import SpotifyServiceDep, require_rate_limit
from app.models import AlbumModel, PlaylistModel, SearchResults, TrackModel

router = APIRouter(tags=["spotify"])

_search_rate_limit = Depends(require_rate_limit("search"))
_metadata_rate_limit = Depends(require_rate_limit("metadata"))


@router.get("/track/{track_id}", response_model=TrackModel, dependencies=[_metadata_rate_limit])
async def get_track(track_id: str, spotify: SpotifyServiceDep) -> TrackModel:
    return await spotify.get_track(track_id)


@router.get("/search/tracks", response_model=list[TrackModel], dependencies=[_search_rate_limit])
async def search_tracks(query: str, spotify: SpotifyServiceDep) -> list[TrackModel]:
    return await spotify.search_tracks(query)


@router.get("/search", response_model=SearchResults, dependencies=[_search_rate_limit])
async def search(query: str, spotify: SpotifyServiceDep) -> SearchResults:
    return await spotify.search(query)


@router.get(
    "/playlist/{playlist_id}",
    response_model=PlaylistModel,
    dependencies=[_metadata_rate_limit],
)
async def get_playlist(playlist_id: str, spotify: SpotifyServiceDep) -> PlaylistModel:
    return await spotify.get_playlist(playlist_id)


@router.get("/album/{album_id}", response_model=AlbumModel, dependencies=[_metadata_rate_limit])
async def get_album(album_id: str, spotify: SpotifyServiceDep) -> AlbumModel:
    return await spotify.get_album(album_id)
