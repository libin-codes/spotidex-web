import type {
  AlbumModel,
  ApiErrorEnvelope,
  CollectionDownloadRequest,
  DownloadJob,
  DownloadResponse,
  PlaylistModel,
  SearchResults,
  TrackDownloadRequest,
  TrackModel,
} from "./types";

const DEFAULT_API_BASE_URL = "/api";
const ABSOLUTE_HTTP_RE = /^https?:\/\//i;

export class ApiError extends Error {
  readonly status: number;
  readonly code?: string;
  readonly retryAfter?: number;

  constructor(
    message: string,
    status: number,
    code?: string,
    retryAfter?: number,
  ) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.retryAfter = retryAfter;
  }
}

export function resolveApiBaseUrl(rawBase?: string): string {
  const trimmed = rawBase?.trim();
  if (!trimmed) {
    return DEFAULT_API_BASE_URL;
  }
  if (ABSOLUTE_HTTP_RE.test(trimmed)) {
    return trimmed.replace(/\/+$/, "");
  }
  const withoutTrailing = trimmed.replace(/\/+$/, "");
  if (!withoutTrailing) {
    return "";
  }
  return withoutTrailing.startsWith("/")
    ? withoutTrailing
    : `/${withoutTrailing}`;
}

export const API_BASE_URL = resolveApiBaseUrl(
  import.meta.env?.VITE_API_BASE_URL,
);

export function buildApiUrl(
  path: string,
  baseUrl: string = API_BASE_URL,
): string {
  const normalizedPath = path.startsWith("/") ? path : `/${path}`;
  return `${baseUrl}${normalizedPath}`;
}

export function buildWebSocketUrl(
  path: string,
  baseUrl: string = API_BASE_URL,
  locationObj: Pick<Location, "protocol" | "host"> = window.location,
): string {
  const apiUrl = buildApiUrl(path, baseUrl);
  if (ABSOLUTE_HTTP_RE.test(apiUrl)) {
    const parsed = new URL(apiUrl);
    parsed.protocol = parsed.protocol === "https:" ? "wss:" : "ws:";
    return parsed.toString();
  }
  const protocol = locationObj.protocol === "https:" ? "wss:" : "ws:";
  return `${protocol}//${locationObj.host}${apiUrl}`;
}

async function parseApiError(
  res: Response,
  fallbackPrefix: string,
): Promise<ApiError> {
  try {
    const body = (await res.json()) as ApiErrorEnvelope;
    if (body && typeof body.detail === "string" && body.detail.trim()) {
      return new ApiError(
        body.detail,
        res.status,
        typeof body.code === "string" ? body.code : undefined,
        typeof body.retry_after === "number" ? body.retry_after : undefined,
      );
    }
  } catch {
    // Non-JSON error body; fall through to HTTP status fallback.
  }
  const statusSuffix = res.statusText || String(res.status);
  return new ApiError(`${fallbackPrefix}: ${statusSuffix}`, res.status);
}

export async function fetchTrack(trackId: string): Promise<TrackModel> {
  const res = await fetch(buildApiUrl(`/track/${encodeURIComponent(trackId)}`));
  if (!res.ok) throw await parseApiError(res, "Failed to fetch track");
  return res.json();
}

export async function searchTracks(query: string): Promise<TrackModel[]> {
  const trimmedQuery = query.trim();
  if (!trimmedQuery) return [];

  const res = await fetch(
    buildApiUrl(`/search/tracks?query=${encodeURIComponent(trimmedQuery)}`),
  );
  if (!res.ok) throw await parseApiError(res, "Failed to search tracks");
  return res.json();
}

export async function search(query: string): Promise<SearchResults> {
  const trimmedQuery = query.trim();
  if (!trimmedQuery) return { tracks: [], playlists: [], albums: [] };

  const res = await fetch(
    buildApiUrl(`/search?query=${encodeURIComponent(trimmedQuery)}`),
  );
  if (!res.ok) throw await parseApiError(res, "Failed to search");
  return res.json();
}

export async function downloadTrack(
  spotifyId: string,
): Promise<DownloadResponse> {
  const payload: TrackDownloadRequest = { spotify_id: spotifyId };
  const res = await fetch(buildApiUrl("/download/track"), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!res.ok) throw await parseApiError(res, "Failed to start download");
  return res.json();
}

export async function fetchPlaylist(
  playlistId: string,
): Promise<PlaylistModel> {
  const res = await fetch(
    buildApiUrl(`/playlist/${encodeURIComponent(playlistId)}`),
  );
  if (!res.ok) throw await parseApiError(res, "Failed to fetch playlist");
  return res.json();
}

function buildCollectionPayload(
  request: CollectionDownloadRequest,
): CollectionDownloadRequest {
  if (request.track_ids !== undefined) {
    return {
      spotify_id: request.spotify_id,
      track_ids: request.track_ids,
    };
  }
  return { spotify_id: request.spotify_id };
}

export async function downloadPlaylist(
  request: CollectionDownloadRequest,
): Promise<DownloadResponse> {
  const res = await fetch(buildApiUrl("/download/playlist"), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(buildCollectionPayload(request)),
  });
  if (!res.ok) throw await parseApiError(res, "Failed to start download");
  return res.json();
}

export async function fetchAlbum(albumId: string): Promise<AlbumModel> {
  const res = await fetch(buildApiUrl(`/album/${encodeURIComponent(albumId)}`));
  if (!res.ok) throw await parseApiError(res, "Failed to fetch album");
  return res.json();
}

export async function downloadAlbum(
  request: CollectionDownloadRequest,
): Promise<DownloadResponse> {
  const res = await fetch(buildApiUrl("/download/album"), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(buildCollectionPayload(request)),
  });
  if (!res.ok) throw await parseApiError(res, "Failed to start download");
  return res.json();
}

export async function getDownloadJob(jobId: string): Promise<DownloadJob> {
  const res = await fetch(
    buildApiUrl(`/download/${encodeURIComponent(jobId)}`),
  );
  if (!res.ok) throw await parseApiError(res, "Failed to fetch download status");
  return res.json();
}

export function getDownloadFileUrl(jobId: string): string {
  return buildApiUrl(`/download/${encodeURIComponent(jobId)}/file`);
}

export type ArtifactProbeResult = "available" | "expired" | "missing" | "error";

export async function probeDownloadArtifact(
  jobId: string,
): Promise<ArtifactProbeResult> {
  try {
    const res = await fetch(getDownloadFileUrl(jobId), {
      method: "HEAD",
    });
    if (res.ok) {
      return "available";
    }
    if (res.status === 410) {
      return "expired";
    }
    if (res.status === 404) {
      return "missing";
    }
    return "error";
  } catch {
    return "error";
  }
}
