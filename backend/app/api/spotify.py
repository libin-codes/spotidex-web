from fastapi import APIRouter

from app.dependencies import SpotifyServiceDep
from app.models import AlbumModel, PlaylistModel, SearchResults, TrackModel

router = APIRouter(tags=["spotify"])


@router.get("/track/{track_id}", response_model=TrackModel)
async def get_track(track_id: str, spotify: SpotifyServiceDep) -> TrackModel:
    return await spotify.get_track(track_id)


@router.get("/search/tracks", response_model=list[TrackModel])
async def search_tracks(query: str, spotify: SpotifyServiceDep) -> list[TrackModel]:
    return await spotify.search_tracks(query)


@router.get("/search", response_model=SearchResults)
async def search(query: str, spotify: SpotifyServiceDep) -> SearchResults:
    return await spotify.search(query)


@router.get("/playlist/{playlist_id}", response_model=PlaylistModel)
async def get_playlist(playlist_id: str, spotify: SpotifyServiceDep) -> PlaylistModel:
    return await spotify.get_playlist(playlist_id)


@router.get("/album/{album_id}", response_model=AlbumModel)
async def get_album(album_id: str, spotify: SpotifyServiceDep) -> AlbumModel:
    return await spotify.get_album(album_id)
