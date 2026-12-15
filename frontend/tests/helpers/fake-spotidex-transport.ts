import { ApiError } from "@/api/client";
import type {
  ArtifactProbeResult,
  DownloadJobRequest,
  DownloadProgressHandlers,
  SpotidexTransport,
} from "@/api/transport";
import type {
  AlbumModel,
  DownloadJob,
  DownloadResponse,
  PlaylistModel,
  SearchResults,
  TrackModel,
} from "@/api/types";

export interface Deferred<T> {
  readonly promise: Promise<T>;
  resolve: (value: T) => void;
  reject: (reason?: unknown) => void;
}

export function createDeferred<T>(): Deferred<T> {
  let resolve!: (value: T) => void;
  let reject!: (reason?: unknown) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

export class FakeWsSubscription {
  readonly jobId: string;
  active = true;
  unsubscribeCount = 0;
  private readonly handlers: DownloadProgressHandlers;

  constructor(jobId: string, handlers: DownloadProgressHandlers) {
    this.jobId = jobId;
    this.handlers = handlers;
  }

  emitUpdate(job: DownloadJob): void {
    this.handlers.onUpdate(job);
  }

  emitHeartbeat(): void {
    this.handlers.onHeartbeat?.();
  }

  emitDisconnect(closeCode?: number): void {
    this.active = false;
    this.handlers.onDisconnect(closeCode);
  }

  unsubscribe(): void {
    this.active = false;
    this.unsubscribeCount += 1;
  }
}

type StartOutcome = DownloadResponse | Error | Promise<DownloadResponse>;
type PollOutcome = DownloadJob | Error | Promise<DownloadJob>;
type ProbeOutcome = ArtifactProbeResult | Promise<ArtifactProbeResult>;

/**
 * In-memory fake SpotidexTransport adapter for deterministic offline Vitest suites.
 * Supports Download Job lifecycle control (start, WS stream, HTTP poll, HEAD probe)
 * plus metadata lookup fixtures for Collection/Track/Search tests.
 */
export class FakeSpotidexTransport implements SpotidexTransport {
  readonly startedRequests: DownloadJobRequest[] = [];
  readonly polledJobIds: string[] = [];
  readonly probedJobIds: string[] = [];
  readonly subscriptions: FakeWsSubscription[] = [];
  readonly fetchedTrackIds: string[] = [];
  readonly fetchedPlaylistIds: string[] = [];
  readonly fetchedAlbumIds: string[] = [];
  readonly searchedQueries: string[] = [];

  readonly tracks = new Map<string, TrackModel>();
  readonly playlists = new Map<string, PlaylistModel>();
  readonly albums = new Map<string, AlbumModel>();
  readonly jobs = new Map<string, DownloadJob>();

  defaultProbeResult: ArtifactProbeResult = "available";
  trackHandler?: (trackId: string) => TrackModel | Promise<TrackModel>;
  playlistHandler?: (
    playlistId: string,
  ) => PlaylistModel | Promise<PlaylistModel>;
  albumHandler?: (albumId: string) => AlbumModel | Promise<AlbumModel>;
  searchHandler: (query: string) => SearchResults | Promise<SearchResults> =
    () => ({ tracks: [], playlists: [], albums: [] });

  private jobSeq = 0;
  private readonly startQueue: StartOutcome[] = [];
  private readonly pollQueue: PollOutcome[] = [];
  private readonly probeQueue: ProbeOutcome[] = [];

  enqueueStart(outcome: StartOutcome): void {
    this.startQueue.push(outcome);
  }

  enqueuePoll(outcome: PollOutcome): void {
    this.pollQueue.push(outcome);
  }

  enqueueProbe(outcome: ProbeOutcome): void {
    this.probeQueue.push(outcome);
  }

  latestSubscription(): FakeWsSubscription {
    const sub = this.subscriptions.at(-1);
    if (!sub) {
      throw new Error("Expected at least one WebSocket subscription");
    }
    return sub;
  }

  async startDownloadJob(
    request: DownloadJobRequest,
  ): Promise<DownloadResponse> {
    this.startedRequests.push(request);
    if (this.startQueue.length > 0) {
      const next = this.startQueue.shift()!;
      if (next instanceof Error) {
        throw next;
      }
      return await next;
    }
    this.jobSeq += 1;
    return { job_id: `job-${this.jobSeq}` };
  }

  async getDownloadJob(jobId: string): Promise<DownloadJob> {
    this.polledJobIds.push(jobId);
    if (this.pollQueue.length > 0) {
      const next = this.pollQueue.shift()!;
      if (next instanceof Error) {
        throw next;
      }
      return await next;
    }
    const stored = this.jobs.get(jobId);
    if (!stored) {
      throw new ApiError("Download Job not found", 404, "not_found");
    }
    return stored;
  }

  async probeArtifact(jobId: string): Promise<ArtifactProbeResult> {
    this.probedJobIds.push(jobId);
    if (this.probeQueue.length > 0) {
      return await this.probeQueue.shift()!;
    }
    return this.defaultProbeResult;
  }

  subscribeDownloadProgress(
    jobId: string,
    handlers: DownloadProgressHandlers,
  ): () => void {
    const subscription = new FakeWsSubscription(jobId, handlers);
    this.subscriptions.push(subscription);
    return () => {
      subscription.unsubscribe();
    };
  }

  getDownloadFileUrl(jobId: string): string {
    return `/api/download/${encodeURIComponent(jobId)}/file`;
  }

  async fetchTrack(trackId: string): Promise<TrackModel> {
    this.fetchedTrackIds.push(trackId);
    if (this.trackHandler) {
      return await this.trackHandler(trackId);
    }
    const track = this.tracks.get(trackId);
    if (!track) {
      throw new ApiError("Track not found", 404, "not_found");
    }
    return track;
  }

  async fetchPlaylist(playlistId: string): Promise<PlaylistModel> {
    this.fetchedPlaylistIds.push(playlistId);
    if (this.playlistHandler) {
      return await this.playlistHandler(playlistId);
    }
    const playlist = this.playlists.get(playlistId);
    if (!playlist) {
      throw new ApiError("Playlist not found", 404, "not_found");
    }
    return playlist;
  }

  async fetchAlbum(albumId: string): Promise<AlbumModel> {
    this.fetchedAlbumIds.push(albumId);
    if (this.albumHandler) {
      return await this.albumHandler(albumId);
    }
    const album = this.albums.get(albumId);
    if (!album) {
      throw new ApiError("Album not found", 404, "not_found");
    }
    return album;
  }

  async searchSpotify(query: string): Promise<SearchResults> {
    this.searchedQueries.push(query);
    return await this.searchHandler(query);
  }
}
