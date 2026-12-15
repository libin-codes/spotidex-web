import {
  downloadAlbum,
  downloadPlaylist,
  downloadTrack,
  fetchAlbum,
  fetchPlaylist,
  fetchTrack,
  getDownloadFileUrl,
  getDownloadJob,
  probeDownloadArtifact,
  search,
  type ArtifactProbeResult,
} from "./client";
import {
  connectDownloadProgress,
  type DownloadProgressHandlers,
} from "./websocket";
import type {
  AlbumModel,
  DownloadJob,
  DownloadResponse,
  PlaylistModel,
  SearchResults,
  TrackModel,
} from "./types";

export type { ArtifactProbeResult, DownloadProgressHandlers };

export type DownloadJobRequest =
  | { kind: "track"; spotifyId: string }
  | { kind: "playlist"; spotifyId: string; trackIds?: string[] }
  | { kind: "album"; spotifyId: string; trackIds?: string[] };

export interface DownloadTransport {
  startDownloadJob(request: DownloadJobRequest): Promise<DownloadResponse>;
  getDownloadJob(jobId: string): Promise<DownloadJob>;
  probeArtifact(jobId: string): Promise<ArtifactProbeResult>;
  subscribeDownloadProgress(
    jobId: string,
    handlers: DownloadProgressHandlers,
  ): () => void;
  getDownloadFileUrl(jobId: string): string;
}

export interface SpotidexTransport extends DownloadTransport {
  fetchTrack(trackId: string): Promise<TrackModel>;
  fetchPlaylist(playlistId: string): Promise<PlaylistModel>;
  fetchAlbum(albumId: string): Promise<AlbumModel>;
  searchSpotify(query: string): Promise<SearchResults>;
}

export function createHttpSpotidexTransport(): SpotidexTransport {
  return {
    startDownloadJob(request: DownloadJobRequest): Promise<DownloadResponse> {
      if (request.kind === "track") {
        return downloadTrack(request.spotifyId);
      }
      const payload =
        request.trackIds !== undefined
          ? { spotify_id: request.spotifyId, track_ids: request.trackIds }
          : { spotify_id: request.spotifyId };
      return request.kind === "playlist"
        ? downloadPlaylist(payload)
        : downloadAlbum(payload);
    },
    getDownloadJob,
    probeArtifact: probeDownloadArtifact,
    subscribeDownloadProgress: connectDownloadProgress,
    getDownloadFileUrl,
    fetchTrack,
    fetchPlaylist,
    fetchAlbum,
    searchSpotify: search,
  };
}

export const defaultSpotidexTransport: SpotidexTransport =
  createHttpSpotidexTransport();
