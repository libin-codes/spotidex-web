from pydantic import BaseModel


class TrackModel(BaseModel):
    spotify_id: str
    name: str
    cover_url: str
    artists: list[str]
    album_name: str
    year: str
    duration_seconds: int


class PlaylistModel(BaseModel):
    spotify_id: str
    name: str
    cover_url: str
    creator: str
    length: int
    tracks: list[TrackModel]
    duration_seconds: int


class AlbumModel(BaseModel):
    spotify_id: str
    name: str
    cover_url: str
    artists: list[str]
    length: int
    tracks: list[TrackModel]
    duration_seconds: int


class PlaylistSearchResult(BaseModel):
    spotify_id: str
    name: str
    cover_url: str
    creator: str
    total_tracks: int = 0


class AlbumSearchResult(BaseModel):
    spotify_id: str
    name: str
    cover_url: str
    artists: list[str]
    total_tracks: int = 0


class SearchResults(BaseModel):
    tracks: list[TrackModel]
    playlists: list[PlaylistSearchResult]
    albums: list[AlbumSearchResult]
