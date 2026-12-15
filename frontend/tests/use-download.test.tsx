import { StrictMode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MotionGlobalConfig } from "motion/react";
import { toast } from "sonner";
import { ApiError } from "@/api/client";
import type {
  AlbumModel,
  DownloadJob,
  PlaylistModel,
  TrackModel,
} from "@/api/types";
import { Toaster } from "@/components/ui/sonner";
import { ThemeProvider } from "@/contexts/theme-provider";
import { SpotidexTransportProvider } from "@/contexts/transport-provider";
import { DownloadButton } from "@/components/DownloadButton";
import TrackContainerFooter from "@/components/TrackContainer/TrackContainerFooter";
import { TrackCard } from "@/components/TrackCard/TrackCard";
import { CollectionCard } from "@/components/CollectionCard/CollectionCard";
import { useDownload } from "@/hooks/use-download";
import {
  ARTIFACT_REFRESH_TTL_MS,
  buildDownloadSessionSnapshot,
  type ReadyArtifactEvent,
} from "@/lib/download-job-session";
import {
  createDeferred,
  FakeSpotidexTransport,
} from "./helpers/fake-spotidex-transport";

function installMatchMediaStub(): void {
  Object.defineProperty(window, "matchMedia", {
    writable: true,
    configurable: true,
    value: (query: string): MediaQueryList =>
      ({
        matches: false,
        media: query,
        onchange: null,
        addEventListener: () => {},
        removeEventListener: () => {},
        addListener: () => {},
        removeListener: () => {},
        dispatchEvent: () => true,
      }) as MediaQueryList,
  });
}

const SAMPLE_TRACK_1: TrackModel = {
  spotify_id: "track-1",
  name: "Midnight City",
  cover_url: "https://i.scdn.co/image/cover-1",
  artists: ["M83"],
  album_name: "Hurry Up, We're Dreaming",
  year: "2011",
  duration_seconds: 243,
};

const SAMPLE_TRACK_2: TrackModel = {
  spotify_id: "track-2",
  name: "Intro",
  cover_url: "https://i.scdn.co/image/cover-2",
  artists: ["M83", "Zola Jesus"],
  album_name: "Hurry Up, We're Dreaming",
  year: "2011",
  duration_seconds: 262,
};

const SAMPLE_PLAYLIST: PlaylistModel = {
  spotify_id: "playlist-1",
  name: "Night Drive",
  cover_url: "https://i.scdn.co/image/playlist-1",
  creator: "Spotidex Curator",
  length: 2,
  tracks: [SAMPLE_TRACK_1, SAMPLE_TRACK_2],
  duration_seconds: 505,
};

const SAMPLE_ALBUM: AlbumModel = {
  spotify_id: "album-1",
  name: "Hurry Up, We're Dreaming",
  cover_url: "https://i.scdn.co/image/album-1",
  artists: ["M83"],
  length: 2,
  tracks: [SAMPLE_TRACK_1, SAMPLE_TRACK_2],
  duration_seconds: 505,
};

function makeJob(overrides: Partial<DownloadJob> = {}): DownloadJob {
  return {
    job_id: "job-1",
    name: "Night Drive",
    type: "playlist",
    status: "pending",
    total: 2,
    completed: 0,
    failed: 0,
    tracks: [
      {
        spotify_id: "track-1",
        name: "Midnight City",
        artists: ["M83"],
        status: "pending",
        percent: 0,
        error: null,
        duration_seconds: 243,
      },
      {
        spotify_id: "track-2",
        name: "Intro",
        artists: ["M83", "Zola Jesus"],
        status: "pending",
        percent: 0,
        error: null,
        duration_seconds: 262,
      },
    ],
    created_at: "2026-01-01T00:00:00.000Z",
    overall_progress: 0,
    filename: null,
    file_size: null,
    expires_at: null,
    ...overrides,
  };
}

function HookHarness({
  transport,
  triggerFileDownload,
}: {
  transport: FakeSpotidexTransport;
  triggerFileDownload?: (artifact: ReadyArtifactEvent) => void;
}) {
  const dl = useDownload({ transport, triggerFileDownload });
  return (
    <ThemeProvider defaultTheme="light">
      <Toaster />
      <div data-testid="phase">{dl.session.phase}</div>
      <div data-testid="progress">{dl.session.progressPercent}</div>
      <div data-testid="is-active">{String(dl.session.isActive)}</div>
      <div data-testid="is-downloading">{String(dl.session.isDownloading)}</div>
      <div data-testid="file-url">{dl.session.fileUrl ?? ""}</div>
      <button type="button" onClick={() => dl.startTrack("track-1")}>
        Start track
      </button>
      <button type="button" onClick={() => dl.markArtifactSaved()}>
        Manual save
      </button>
      <button type="button" onClick={() => dl.reset()}>
        Reset
      </button>
    </ThemeProvider>
  );
}

describe("useDownload React adapter & UI caller alignment", () => {
  let anchorClickSpy: ReturnType<typeof vi.spyOn>;

  beforeEach(() => {
    MotionGlobalConfig.skipAnimations = true;
    installMatchMediaStub();
    toast.dismiss();
    anchorClickSpy = vi
      .spyOn(HTMLAnchorElement.prototype, "click")
      .mockImplementation(() => {});
  });

  afterEach(async () => {
    MotionGlobalConfig.skipAnimations = false;
    vi.useRealTimers();
    toast.dismiss();
    await act(async () => {
      await new Promise((r) => setTimeout(r, 50));
    });
    cleanup();
    anchorClickSpy.mockRestore();
    vi.restoreAllMocks();
  });

  it("works cleanly under React StrictMode, wires native anchor downloads and Sonner toasts, and cleans up on unmount", async () => {
    const transport = new FakeSpotidexTransport();
    transport.enqueueStart({ job_id: "job-strict-1" });

    const clickedAnchors: Array<{
      href: string | null;
      download: string | null;
      rel: string | null;
    }> = [];
    anchorClickSpy.mockImplementation(function (this: HTMLAnchorElement) {
      clickedAnchors.push({
        href: this.getAttribute("href"),
        download: this.getAttribute("download"),
        rel: this.getAttribute("rel"),
      });
    });

    const { unmount } = render(
      <StrictMode>
        <HookHarness transport={transport} />
      </StrictMode>,
    );

    expect(screen.getByTestId("phase").textContent).toBe("idle");

    fireEvent.click(screen.getByRole("button", { name: "Start track" }));

    await waitFor(() => {
      expect(screen.getByTestId("phase").textContent).toBe("queued");
    });

    const sub = transport.latestSubscription();
    act(() => {
      sub.emitUpdate(
        makeJob({
          job_id: "job-strict-1",
          type: "track",
          status: "completed",
          total: 1,
          completed: 1,
          overall_progress: 100,
          filename: "M83 - Midnight City.mp3",
          file_size: 4 * 1024 * 1024,
        }),
      );
    });

    expect(screen.getByTestId("phase").textContent).toBe("ready");
    expect(screen.getByTestId("file-url").textContent).toBe(
      "/api/download/job-strict-1/file",
    );
    expect(clickedAnchors).toEqual([
      {
        href: "/api/download/job-strict-1/file",
        download: "M83 - Midnight City.mp3",
        rel: "noopener",
      },
    ]);
    expect(
      await screen.findByText("MP3 ready (4.0 MB) — download started"),
    ).toBeTruthy();

    // Manual save emits toast
    fireEvent.click(screen.getByRole("button", { name: "Manual save" }));
    expect(await screen.findByText("Saving MP3 to your device…")).toBeTruthy();

    // Start a second job and unmount mid-download -> WS unsubscribed & late frames produce zero toasts/downloads
    transport.enqueueStart({ job_id: "job-unmount-2" });
    fireEvent.click(screen.getByRole("button", { name: "Start track" }));
    await waitFor(() => {
      expect(transport.subscriptions).toHaveLength(2);
    });

    const secondSub = transport.latestSubscription();
    unmount();
    expect(secondSub.unsubscribeCount).toBe(1);

    act(() => {
      secondSub.emitUpdate(
        makeJob({
          job_id: "job-unmount-2",
          type: "track",
          status: "completed",
          total: 1,
          completed: 1,
          overall_progress: 100,
          filename: "Should Not Save.mp3",
        }),
      );
    });

    expect(clickedAnchors).toHaveLength(1);
  });

  it("renders identical canonical progressPercent across DownloadButton and TrackContainerFooter (no 95% vs 99% drift)", async () => {
    const downloadingSession = buildDownloadSessionSnapshot({
      jobId: "job-progress",
      job: makeJob({
        job_id: "job-progress",
        type: "playlist",
        status: "downloading",
        overall_progress: 98,
        completed: 1,
        total: 2,
      }),
    });

    const { rerender } = render(
      <div>
        <div data-testid="btn-wrap">
          <DownloadButton session={downloadingSession} />
        </div>
        <div data-testid="footer-wrap">
          <TrackContainerFooter session={downloadingSession} selectedCount={2} />
        </div>
      </div>,
    );

    // Both controls must agree on 98% (fixes previous 98% vs 95% drift)
    expect(screen.getByTestId("btn-wrap").textContent).toContain("Downloading… 98%");
    expect(screen.getByTestId("footer-wrap").textContent).toContain("98%");

    // Packaging phase -> both reflect packaging at 97%
    const packagingSession = buildDownloadSessionSnapshot({
      jobId: "job-progress",
      job: makeJob({
        job_id: "job-progress",
        type: "playlist",
        status: "packaging",
        overall_progress: 97,
        completed: 2,
        total: 2,
      }),
    });
    rerender(
      <div>
        <div data-testid="btn-wrap">
          <DownloadButton session={packagingSession} />
        </div>
        <div data-testid="footer-wrap">
          <TrackContainerFooter session={packagingSession} selectedCount={2} />
        </div>
      </div>,
    );
    await waitFor(() => {
      expect(screen.getByTestId("btn-wrap").textContent).toContain("Packaging ZIP…");
    });
    expect(screen.getByTestId("footer-wrap").textContent).toContain("Packaging ZIP archive…");
    expect(screen.getByTestId("footer-wrap").textContent).toContain("97%");

    // Ready -> both render native save anchor links
    const readySession = buildDownloadSessionSnapshot({
      jobId: "job-progress",
      fileUrl: "/api/download/job-progress/file",
      job: makeJob({
        job_id: "job-progress",
        type: "playlist",
        status: "completed",
        completed: 2,
        total: 2,
        overall_progress: 100,
        filename: "Night Drive.zip",
        file_size: 8 * 1024 * 1024,
      }),
    });
    rerender(
      <div>
        <div data-testid="btn-wrap">
          <DownloadButton session={readySession} />
        </div>
        <div data-testid="footer-wrap">
          <TrackContainerFooter session={readySession} selectedCount={2} onReset={() => {}} />
        </div>
      </div>,
    );
    await waitFor(() => {
      expect(
        screen.getByRole("link", { name: /Save ZIP · 8\.0 MB/i }).getAttribute("href"),
      ).toBe("/api/download/job-progress/file");
    });
    expect(screen.getByRole("link", { name: /^Save ZIP$/i }).getAttribute("href")).toBe(
      "/api/download/job-progress/file",
    );

    // Expired -> both switch from anchor to re-download button
    const expiredSession = buildDownloadSessionSnapshot({
      jobId: "job-progress",
      fileUrl: "/api/download/job-progress/file",
      isExpired: true,
      job: makeJob({
        job_id: "job-progress",
        type: "playlist",
        status: "completed",
        completed: 2,
        total: 2,
        overall_progress: 100,
        filename: "Night Drive.zip",
      }),
    });
    rerender(
      <div>
        <div data-testid="btn-wrap">
          <DownloadButton session={expiredSession} />
        </div>
        <div data-testid="footer-wrap">
          <TrackContainerFooter session={expiredSession} selectedCount={2} onReset={() => {}} />
        </div>
      </div>,
    );
    await waitFor(() => {
      expect(screen.getByRole("button", { name: /Download ZIP again/i })).toBeTruthy();
    });
    expect(screen.queryAllByRole("link")).toHaveLength(0);
    expect(screen.getByRole("button", { name: /Rebuild ZIP/i })).toBeTruthy();

    // Cancelled -> both surface cancelled state cleanly
    const cancelledSession = buildDownloadSessionSnapshot({
      jobId: "job-progress",
      job: makeJob({
        job_id: "job-progress",
        type: "playlist",
        status: "cancelled",
      }),
    });
    rerender(
      <div>
        <div data-testid="btn-wrap">
          <DownloadButton session={cancelledSession} />
        </div>
        <div data-testid="footer-wrap">
          <TrackContainerFooter session={cancelledSession} selectedCount={2} />
        </div>
      </div>,
    );
    await waitFor(() => {
      expect(
        screen.getAllByText("Download cancelled — tap above to start again"),
      ).toHaveLength(2);
    });

    // Failed -> both surface failed retry controls cleanly
    const failedSession = buildDownloadSessionSnapshot({
      jobId: "job-progress",
      job: makeJob({
        job_id: "job-progress",
        type: "playlist",
        status: "failed",
        failed: 2,
      }),
    });
    rerender(
      <div>
        <div data-testid="btn-wrap">
          <DownloadButton session={failedSession} />
        </div>
        <div data-testid="footer-wrap">
          <TrackContainerFooter session={failedSession} selectedCount={2} />
        </div>
      </div>,
    );
    await waitFor(() => {
      expect(screen.getByRole("button", { name: /Couldn't save — Try again/i })).toBeTruthy();
      expect(screen.getByText("Couldn't finish downloading (2 failed)")).toBeTruthy();
      expect(screen.getByRole("button", { name: "Retry" })).toBeTruthy();
    });

    // Track finalizing threshold (>= 97%)
    const finalizingTrackSession = buildDownloadSessionSnapshot({
      jobId: "job-track",
      job: makeJob({
        job_id: "job-track",
        type: "track",
        status: "downloading",
        overall_progress: 97,
        total: 1,
      }),
    });
    rerender(
      <div data-testid="btn-wrap">
        <DownloadButton session={finalizingTrackSession} />
      </div>,
    );
    await waitFor(() => {
      expect(screen.getByTestId("btn-wrap").textContent).toContain("Finalizing MP3…");
    });
  });

  it("locks TrackItemList checkboxes immediately during submitting in CollectionCard (playlist), staying aligned with TrackContainerFooter and onDownloadingChange", async () => {
    const transport = new FakeSpotidexTransport();
    transport.playlists.set(SAMPLE_PLAYLIST.spotify_id, SAMPLE_PLAYLIST);
    const startDeferred = createDeferred<{ job_id: string }>();
    transport.enqueueStart(startDeferred.promise);

    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    });
    const downloadingStates: boolean[] = [];

    render(
      <QueryClientProvider client={queryClient}>
        <SpotidexTransportProvider transport={transport}>
          <ThemeProvider defaultTheme="light">
            <Toaster />
            <CollectionCard
              kind="playlist"
              collectionId={SAMPLE_PLAYLIST.spotify_id}
              onDownloadingChange={(value) => downloadingStates.push(value)}
            />
          </ThemeProvider>
        </SpotidexTransportProvider>
      </QueryClientProvider>,
    );

    // Wait for Playlist Collection to load via transport
    await screen.findByRole("heading", { name: SAMPLE_PLAYLIST.name });

    // Initially in selection mode: Select all + 2 track checkboxes are interactive
    expect(screen.getAllByRole("checkbox")).toHaveLength(3);
    expect(downloadingStates.at(-1)).toBe(false);

    // Tap Save 2 songs as ZIP -> POST is still in-flight ("submitting")
    fireEvent.click(screen.getByRole("button", { name: /Save 2 songs as ZIP/i }));

    // CRITICAL FIX: TrackItemList checkboxes must lock IMMEDIATELY during submitting,
    // matching TrackContainerFooter ("Preparing 2 songs…") and onDownloadingChange(true)
    expect(screen.queryAllByRole("checkbox")).toHaveLength(0);
    expect(screen.getByText("2 Queued")).toBeTruthy();
    expect(downloadingStates.at(-1)).toBe(true);
    expect(await screen.findByText("Preparing 2 songs…")).toBeTruthy();

    // Resolve POST -> still locked in queued before first WS frame
    await act(async () => {
      startDeferred.resolve({ job_id: "job-pl-sync" });
      await Promise.resolve();
    });
    expect(screen.queryAllByRole("checkbox")).toHaveLength(0);
    expect(downloadingStates.at(-1)).toBe(true);

    // Emit cancelled via WS -> both TrackItemList and TrackContainerFooter return to selection mode
    act(() => {
      transport.latestSubscription().emitUpdate(
        makeJob({
          job_id: "job-pl-sync",
          type: "playlist",
          status: "cancelled",
        }),
      );
    });

    await waitFor(() => {
      expect(screen.getAllByRole("checkbox")).toHaveLength(3);
    });
    expect(downloadingStates.at(-1)).toBe(false);
    expect(
      screen.getByText("Download cancelled — tap above to start again"),
    ).toBeTruthy();

    // Submission failure (ApiError) must ALSO unlock checkboxes cleanly back to selection mode
    transport.enqueueStart(
      new ApiError("Too many tracks selected", 422, "track_limit_exceeded"),
    );
    fireEvent.click(screen.getByRole("button", { name: /Save 2 songs as ZIP/i }));

    await waitFor(() => {
      expect(screen.getAllByRole("checkbox")).toHaveLength(3);
    });
    expect(downloadingStates.at(-1)).toBe(false);
    expect(await screen.findByText("Too many tracks selected")).toBeTruthy();
  });

  it("drives TrackCard and CollectionCard (album) through full Download Job completion, TTL expiry, and reset", async () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date("2026-01-01T12:00:00.000Z"));

    // 1. TrackCard flow
    const trackTransport = new FakeSpotidexTransport();
    trackTransport.tracks.set(SAMPLE_TRACK_1.spotify_id, SAMPLE_TRACK_1);
    trackTransport.enqueueStart({ job_id: "job-track-card" });

    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    });

    const trackDownloadingStates: boolean[] = [];

    const trackView = render(
      <QueryClientProvider client={queryClient}>
        <SpotidexTransportProvider transport={trackTransport}>
          <TrackCard
            trackId={SAMPLE_TRACK_1.spotify_id}
            onDownloadingChange={(v) => trackDownloadingStates.push(v)}
          />
        </SpotidexTransportProvider>
      </QueryClientProvider>,
    );

    await act(async () => {
      await vi.advanceTimersByTimeAsync(0);
    });

    fireEvent.click(screen.getByRole("button", { name: /Save MP3/i }));
    await act(async () => {
      await Promise.resolve();
    });
    expect(trackDownloadingStates.at(-1)).toBe(true);

    act(() => {
      trackTransport.latestSubscription().emitUpdate(
        makeJob({
          job_id: "job-track-card",
          type: "track",
          status: "completed",
          total: 1,
          completed: 1,
          overall_progress: 100,
          filename: "M83 - Midnight City.mp3",
          file_size: 3 * 1024 * 1024,
        }),
      );
    });

    expect(trackDownloadingStates.at(-1)).toBe(false);
    const saveMp3Link = screen.getByRole("link", { name: /Save MP3 · 3\.0 MB/i });
    expect(saveMp3Link.getAttribute("href")).toBe(
      "/api/download/job-track-card/file",
    );

    // Advance past 5-minute TTL -> switches to expired re-download button
    act(() => {
      vi.advanceTimersByTime(ARTIFACT_REFRESH_TTL_MS);
    });
    expect(
      screen.getByRole("button", { name: /Download MP3 again/i }),
    ).toBeTruthy();

    trackView.unmount();

    // 2. CollectionCard (album) flow
    const albumTransport = new FakeSpotidexTransport();
    albumTransport.albums.set(SAMPLE_ALBUM.spotify_id, SAMPLE_ALBUM);
    albumTransport.enqueueStart({ job_id: "job-album-card" });
    const albumDownloadingStates: boolean[] = [];

    render(
      <QueryClientProvider client={queryClient}>
        <SpotidexTransportProvider transport={albumTransport}>
          <CollectionCard
            kind="album"
            collectionId={SAMPLE_ALBUM.spotify_id}
            onDownloadingChange={(v) => albumDownloadingStates.push(v)}
          />
        </SpotidexTransportProvider>
      </QueryClientProvider>,
    );

    await act(async () => {
      await vi.advanceTimersByTimeAsync(0);
    });

    fireEvent.click(screen.getByRole("button", { name: /Save 2 songs as ZIP/i }));
    await act(async () => {
      await Promise.resolve();
    });

    expect(albumTransport.startedRequests).toEqual([
      {
        kind: "album",
        spotifyId: "album-1",
        trackIds: ["track-1", "track-2"],
      },
    ]);
    expect(albumDownloadingStates.at(-1)).toBe(true);
    expect(screen.queryAllByRole("checkbox")).toHaveLength(0);

    act(() => {
      albumTransport.latestSubscription().emitUpdate(
        makeJob({
          job_id: "job-album-card",
          type: "album",
          status: "completed",
          total: 2,
          completed: 2,
          overall_progress: 100,
          filename: "Hurry Up.zip",
          file_size: 10 * 1024 * 1024,
        }),
      );
    });

    expect(albumDownloadingStates.at(-1)).toBe(false);
    expect(screen.getByRole("link", { name: /Save ZIP/i })).toBeTruthy();

    // Tapping Done resets back to selection mode
    fireEvent.click(screen.getByRole("button", { name: "Done" }));
    expect(screen.getAllByRole("checkbox")).toHaveLength(3);
  });
});
