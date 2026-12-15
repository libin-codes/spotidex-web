export type TrackModel = {
  spotify_id: string;
  name: string;
  cover_url: string;
  artists: string[];
  album_name: string;
  year: string;
  duration_seconds: number;
  track_number?: number | null;
  album_artists?: string[];
};

export type TrackDownloadStatus =
  | "pending"
  | "downloading"
  | "completed"
  | "failed";

export type TrackDownloadProgress = {
  spotify_id: string;
  name: string;
  artists: string[];
  status: TrackDownloadStatus;
  percent: number;
  error: string | null;
  duration_seconds: number;
};

export type DownloadJobStatus =
  | "pending"
  | "downloading"
  | "packaging"
  | "completed"
  | "failed"
  | "cancelled";

export type DownloadJob = {
  job_id: string;
  name: string;
  type: "track" | "playlist" | "album";
  status: DownloadJobStatus;
  total: number;
  completed: number;
  failed: number;
  tracks: TrackDownloadProgress[];
  created_at: string;
  overall_progress: number;
  filename?: string | null;
  file_size?: number | null;
  expires_at?: string | null;
};

export type PlaylistModel = {
  spotify_id: string;
  name: string;
  cover_url: string;
  creator: string;
  length: number;
  tracks: TrackModel[];
  duration_seconds: number;
};

export type AlbumModel = {
  spotify_id: string;
  name: string;
  cover_url: string;
  artists: string[];
  length: number;
  tracks: TrackModel[];
  duration_seconds: number;
};

export type TrackDownloadRequest = {
  spotify_id: string;
};

export type CollectionDownloadRequest = {
  spotify_id: string;
  track_ids?: string[];
};

export type ApiErrorEnvelope = {
  detail?: string;
  code?: string;
  retry_after?: number;
};

export type DownloadResponse = {
  job_id: string;
};

export type PlaylistSearchResult = {
  spotify_id: string;
  name: string;
  cover_url: string;
  creator: string;
  total_tracks: number;
};

export type AlbumSearchResult = {
  spotify_id: string;
  name: string;
  cover_url: string;
  artists: string[];
  total_tracks: number;
};

export type SearchResults = {
  tracks: TrackModel[];
  playlists: PlaylistSearchResult[];
  albums: AlbumSearchResult[];
};
