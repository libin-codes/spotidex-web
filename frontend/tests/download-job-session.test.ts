import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "@/api/client";
import { createHttpSpotidexTransport } from "@/api/transport";
import {
  ARTIFACT_EXPIRY_BUFFER_MS,
  ARTIFACT_REFRESH_TTL_MS,
  HTTP_POLL_INTERVAL_MS,
  WS_CLOSE_NOT_FOUND_OR_EXPIRED,
  WS_MAX_RECONNECT_ATTEMPTS,
  WS_RECONNECT_DELAY_MS,
  createDownloadJobSession,
  type DownloadSessionNotice,
  type ReadyArtifactEvent,
} from "@/lib/download-job-session";
import type { DownloadJob } from "@/api/types";
import {
  createDeferred,
  FakeSpotidexTransport,
} from "./helpers/fake-spotidex-transport";

function makeJob(overrides: Partial<DownloadJob> = {}): DownloadJob {
  return {
    job_id: "job-1",
    name: "Midnight City",
    type: "track",
    status: "pending",
    total: 1,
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
    ],
    created_at: "2026-01-01T00:00:00.000Z",
    overall_progress: 0,
    filename: null,
    file_size: null,
    expires_at: null,
    ...overrides,
  };
}

class StubWebSocket {
  static readonly CONNECTING = 0;
  static readonly OPEN = 1;
  static readonly CLOSING = 2;
  static readonly CLOSED = 3;
  static instances: StubWebSocket[] = [];

  readonly url: string;
  readyState: number = StubWebSocket.OPEN;
  sent: string[] = [];
  closeCalls = 0;
  onmessage: ((event: { data: string }) => void) | null = null;
  onclose: ((event: { code: number }) => void) | null = null;

  constructor(url: string) {
    this.url = url;
    StubWebSocket.instances.push(this);
  }

  send(data: string): void {
    this.sent.push(data);
  }

  close(): void {
    this.closeCalls += 1;
    this.readyState = StubWebSocket.CLOSED;
    this.onclose?.({ code: 1000 });
  }

  emitMessage(payload: unknown): void {
    this.onmessage?.({ data: JSON.stringify(payload) });
  }

  emitRawMessage(raw: string): void {
    this.onmessage?.({ data: raw });
  }

  emitClose(code: number): void {
    this.readyState = StubWebSocket.CLOSED;
    this.onclose?.({ code });
  }
}

describe("createHttpSpotidexTransport", () => {
  afterEach(() => {
    StubWebSocket.instances = [];
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it("dispatches Track, Playlist, and Album start requests to the ID-driven download endpoints", async () => {
    const fetchMock = vi.fn<typeof fetch>(async () => {
      return new Response(JSON.stringify({ job_id: "job-42" }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      });
    });
    vi.stubGlobal("fetch", fetchMock);

    const transport = createHttpSpotidexTransport();

    const trackRes = await transport.startDownloadJob({
      kind: "track",
      spotifyId: "track-abc",
    });
    expect(trackRes).toEqual({ job_id: "job-42" });
    expect(fetchMock).toHaveBeenNthCalledWith(
      1,
      "/api/download/track",
      expect.objectContaining({
        method: "POST",
        body: JSON.stringify({ spotify_id: "track-abc" }),
      }),
    );

    await transport.startDownloadJob({
      kind: "playlist",
      spotifyId: "playlist-xyz",
      trackIds: ["t1", "t2"],
    });
    expect(fetchMock).toHaveBeenNthCalledWith(
      2,
      "/api/download/playlist",
      expect.objectContaining({
        method: "POST",
        body: JSON.stringify({
          spotify_id: "playlist-xyz",
          track_ids: ["t1", "t2"],
        }),
      }),
    );

    await transport.startDownloadJob({
      kind: "album",
      spotifyId: "album-999",
    });
    expect(fetchMock).toHaveBeenNthCalledWith(
      3,
      "/api/download/album",
      expect.objectContaining({
        method: "POST",
        body: JSON.stringify({ spotify_id: "album-999" }),
      }),
    );
  });

  it("maps HEAD /download/{jobId}/file status codes to canonical ArtifactProbeResult values", async () => {
    const fetchMock = vi
      .fn<typeof fetch>()
      .mockResolvedValueOnce(new Response(null, { status: 200 }))
      .mockResolvedValueOnce(new Response(null, { status: 410 }))
      .mockResolvedValueOnce(new Response(null, { status: 404 }))
      .mockResolvedValueOnce(new Response(null, { status: 503 }))
      .mockRejectedValueOnce(new TypeError("Failed to fetch"));
    vi.stubGlobal("fetch", fetchMock);

    const transport = createHttpSpotidexTransport();

    expect(await transport.probeArtifact("job-1")).toBe("available");
    expect(await transport.probeArtifact("job-2")).toBe("expired");
    expect(await transport.probeArtifact("job-3")).toBe("missing");
    expect(await transport.probeArtifact("job-4")).toBe("error");
    expect(await transport.probeArtifact("job-5")).toBe("error");

    expect(fetchMock).toHaveBeenNthCalledWith(1, "/api/download/job-1/file", {
      method: "HEAD",
    });
    expect(transport.getDownloadFileUrl("job/1")).toBe(
      "/api/download/job%2F1/file",
    );
  });

  it("parses ApiError envelopes from getDownloadJob failures", async () => {
    const fetchMock = vi.fn<typeof fetch>(async () => {
      return new Response(
        JSON.stringify({
          detail: "Download Job not found",
          code: "not_found",
        }),
        { status: 404, headers: { "Content-Type": "application/json" } },
      );
    });
    vi.stubGlobal("fetch", fetchMock);

    const transport = createHttpSpotidexTransport();
    await expect(transport.getDownloadJob("missing-job")).rejects.toMatchObject({
      name: "ApiError",
      status: 404,
      code: "not_found",
      message: "Download Job not found",
    } satisfies Partial<ApiError>);
  });

  it("handles WebSocket ping/pong, job updates, close codes, and client unsubscribe cleanly", () => {
    vi.stubGlobal("WebSocket", StubWebSocket);
    const transport = createHttpSpotidexTransport();

    const updates: DownloadJob[] = [];
    const disconnects: Array<number | undefined> = [];
    let heartbeats = 0;

    const unsubscribe = transport.subscribeDownloadProgress("job-ws", {
      onUpdate: (job) => updates.push(job),
      onDisconnect: (code) => disconnects.push(code),
      onHeartbeat: () => {
        heartbeats += 1;
      },
    });

    expect(StubWebSocket.instances).toHaveLength(1);
    const socket = StubWebSocket.instances[0];
    expect(socket.url).toContain("/api/download/job-ws/status");

    // Server ping -> client replies pong & signals heartbeat
    socket.emitMessage({ type: "ping" });
    expect(socket.sent).toEqual([JSON.stringify({ type: "pong" })]);
    expect(heartbeats).toBe(1);
    expect(updates).toHaveLength(0);

    // Server pong & malformed frames are ignored safely
    socket.emitMessage({ type: "pong" });
    socket.emitRawMessage("{not-json");
    expect(updates).toHaveLength(0);

    // Job snapshot is forwarded
    const snapshot = makeJob({ job_id: "job-ws", status: "downloading", overall_progress: 42 });
    socket.emitMessage(snapshot);
    expect(updates).toEqual([snapshot]);

    // Unsubscribing closes socket and suppresses onDisconnect
    unsubscribe();
    expect(socket.closeCalls).toBe(1);
    expect(disconnects).toEqual([]);

    // Separate subscription relays server close code (e.g. 4004) without retrying inside WS adapter
    transport.subscribeDownloadProgress("job-gone", {
      onUpdate: (job) => updates.push(job),
      onDisconnect: (code) => disconnects.push(code),
    });
    expect(StubWebSocket.instances).toHaveLength(2);
    StubWebSocket.instances[1].emitClose(4004);
    expect(disconnects).toEqual([4004]);
  });
});

describe("DownloadJobSession core lifecycle & TTL management", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date("2026-01-01T12:00:00.000Z"));
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it("drives a Track Download Job through submitting -> queued -> downloading -> ready, fires auto-save once, expires after TTL, and supports re-downloading", async () => {
    const transport = new FakeSpotidexTransport();
    const startDeferred = createDeferred<{ job_id: string }>();
    transport.enqueueStart(startDeferred.promise);

    const readyEvents: ReadyArtifactEvent[] = [];
    const notices: DownloadSessionNotice[] = [];
    const session = createDownloadJobSession({
      transport,
      onArtifactReady: (event) => readyEvents.push(event),
      onNotice: (notice) => notices.push(notice),
    });

    const snapshotChanges: string[] = [];
    session.subscribe(() => {
      snapshotChanges.push(session.getSnapshot().phase);
    });

    // Initial idle state
    expect(session.getSnapshot()).toMatchObject({
      phase: "idle",
      jobId: null,
      job: null,
      isActive: false,
      isDownloading: false,
      progressPercent: 0,
      fileUrl: null,
    });

    // Submitting synchronously locks UI before POST settles
    const startPromise = session.start({
      kind: "track",
      spotifyId: "track-1",
    });
    expect(session.getSnapshot()).toMatchObject({
      phase: "submitting",
      jobId: null,
      job: null,
      isActive: true,
      isDownloading: true,
      progressPercent: 0,
    });

    // POST resolves -> immediately transitions to queued BEFORE first WS frame (no flash back to idle)
    startDeferred.resolve({ job_id: "job-track-1" });
    await startPromise;

    expect(transport.startedRequests).toEqual([
      { kind: "track", spotifyId: "track-1" },
    ]);
    expect(session.getSnapshot()).toMatchObject({
      phase: "queued",
      jobId: "job-track-1",
      job: null,
      isActive: true,
      isDownloading: true,
      progressPercent: 0,
    });

    const sub = transport.latestSubscription();
    expect(sub.jobId).toBe("job-track-1");

    // Server sends pending snapshot
    sub.emitUpdate(makeJob({ job_id: "job-track-1", status: "pending" }));
    expect(session.getSnapshot().phase).toBe("queued");
    expect(session.getSnapshot().progressPercent).toBe(0);

    // Server sends downloading updates with clamping [0, 99]
    sub.emitUpdate(
      makeJob({
        job_id: "job-track-1",
        status: "downloading",
        overall_progress: -5,
      }),
    );
    expect(session.getSnapshot()).toMatchObject({
      phase: "downloading",
      isActive: true,
      isDownloading: true,
      progressPercent: 0,
    });

    sub.emitUpdate(
      makeJob({
        job_id: "job-track-1",
        status: "downloading",
        overall_progress: 98.4,
      }),
    );
    expect(session.getSnapshot().progressPercent).toBe(98);

    sub.emitUpdate(
      makeJob({
        job_id: "job-track-1",
        status: "downloading",
        overall_progress: 104,
      }),
    );
    expect(session.getSnapshot().progressPercent).toBe(99);

    // Server completes job with 5-minute expires_at
    const expiresAt = new Date(Date.now() + 300_000).toISOString();
    const completedJob = makeJob({
      job_id: "job-track-1",
      status: "completed",
      completed: 1,
      overall_progress: 100,
      filename: "M83 - Midnight City.mp3",
      file_size: 5 * 1024 * 1024,
      expires_at: expiresAt,
    });
    sub.emitUpdate(completedJob);

    expect(session.getSnapshot()).toMatchObject({
      phase: "ready",
      jobId: "job-track-1",
      isActive: true,
      isDownloading: false,
      progressPercent: 100,
      fileUrl: "/api/download/job-track-1/file",
      artifactFilename: "M83 - Midnight City.mp3",
      artifactSizeBytes: 5 * 1024 * 1024,
      artifactKind: "MP3",
      completedCount: 1,
      failedCount: 0,
      totalCount: 1,
    });
    expect(sub.unsubscribeCount).toBe(1);
    expect(readyEvents).toEqual([
      {
        jobId: "job-track-1",
        fileUrl: "/api/download/job-track-1/file",
        filename: "M83 - Midnight City.mp3",
        kind: "MP3",
      },
    ]);
    expect(notices).toEqual([
      {
        tone: "success",
        message: "MP3 ready (5.0 MB) — download started",
      },
    ]);

    // Duplicate completed frame or server close(1000) must not double-trigger save or poll
    sub.emitUpdate(completedJob);
    sub.emitDisconnect(1000);
    expect(readyEvents).toHaveLength(1);
    expect(transport.polledJobIds).toEqual([]);

    // Right before expiry buffer (300s - 5s = 295s): still ready
    vi.advanceTimersByTime(300_000 - ARTIFACT_EXPIRY_BUFFER_MS - 1);
    expect(session.getSnapshot().phase).toBe("ready");
    expect(session.getSnapshot().fileUrl).toBe("/api/download/job-track-1/file");

    // At expiry deadline: transitions to expired & clears fileUrl
    vi.advanceTimersByTime(1);
    expect(session.getSnapshot()).toMatchObject({
      phase: "expired",
      isActive: true,
      isDownloading: false,
      progressPercent: 100,
      fileUrl: null,
    });

    // Manual save while expired is a no-op
    session.markArtifactSaved();
    expect(notices).toHaveLength(1);

    // Re-downloading after expiry starts a fresh job cleanly
    transport.enqueueStart({ job_id: "job-track-2" });
    await session.start({ kind: "track", spotifyId: "track-1" });
    expect(session.getSnapshot()).toMatchObject({
      phase: "queued",
      jobId: "job-track-2",
      job: null,
      isActive: true,
      isDownloading: true,
      fileUrl: null,
    });

    transport.latestSubscription().emitUpdate(
      makeJob({
        job_id: "job-track-2",
        status: "completed",
        completed: 1,
        overall_progress: 100,
        filename: "M83 - Midnight City.mp3",
      }),
    );
    expect(session.getSnapshot().phase).toBe("ready");
    expect(readyEvents).toHaveLength(2);
    expect(snapshotChanges.at(-1)).toBe("ready");
  });

  it("handles Collection packaging, partial failure notice, and manual-save TTL refresh", async () => {
    const transport = new FakeSpotidexTransport();
    transport.enqueueStart({ job_id: "job-pl-1" });

    const notices: DownloadSessionNotice[] = [];
    const session = createDownloadJobSession({
      transport,
      onNotice: (notice) => notices.push(notice),
    });

    await session.start({
      kind: "playlist",
      spotifyId: "pl-1",
      trackIds: ["t1", "t2", "t3"],
    });
    expect(transport.startedRequests).toEqual([
      { kind: "playlist", spotifyId: "pl-1", trackIds: ["t1", "t2", "t3"] },
    ]);

    const sub = transport.latestSubscription();

    // Packaging phase sets canonical progress to 97%
    sub.emitUpdate(
      makeJob({
        job_id: "job-pl-1",
        type: "playlist",
        status: "packaging",
        total: 3,
        completed: 2,
        failed: 1,
        overall_progress: 97,
      }),
    );
    expect(session.getSnapshot()).toMatchObject({
      phase: "packaging",
      isActive: true,
      isDownloading: true,
      progressPercent: 97,
      artifactKind: "ZIP",
    });

    // Partial failure completion without expires_at uses ARTIFACT_REFRESH_TTL_MS fallback
    sub.emitUpdate(
      makeJob({
        job_id: "job-pl-1",
        type: "playlist",
        status: "completed",
        total: 3,
        completed: 2,
        failed: 1,
        overall_progress: 100,
        filename: "Roadtrip.zip",
        file_size: 12 * 1024 * 1024,
        expires_at: null,
      }),
    );
    expect(session.getSnapshot()).toMatchObject({
      phase: "ready",
      progressPercent: 100,
      artifactKind: "ZIP",
      completedCount: 2,
      failedCount: 1,
      totalCount: 3,
      fileUrl: "/api/download/job-pl-1/file",
    });
    expect(notices[0]).toEqual({
      tone: "success",
      message: "ZIP ready (2/3 tracks) — download started",
    });

    // Advance 200s (before 295s expiry) and manually save again -> refreshes TTL by 295s
    vi.advanceTimersByTime(200_000);
    expect(session.getSnapshot().phase).toBe("ready");

    session.markArtifactSaved();
    expect(notices[1]).toEqual({
      tone: "success",
      message: "Saving ZIP to your device…",
    });

    // Past the original 295s deadline (now at 350s total): still ready!
    vi.advanceTimersByTime(150_000);
    expect(session.getSnapshot().phase).toBe("ready");
    expect(session.getSnapshot().fileUrl).toBe("/api/download/job-pl-1/file");

    // Advance remaining time to reach refreshed deadline (200s + 295s = 495s)
    vi.advanceTimersByTime(ARTIFACT_REFRESH_TTL_MS - 150_000);
    expect(session.getSnapshot().phase).toBe("expired");
    expect(session.getSnapshot().fileUrl).toBeNull();
  });
});

describe("DownloadJobSession WebSocket recovery, HTTP fallback & HEAD probing", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date("2026-01-01T12:00:00.000Z"));
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it("retries WebSocket disconnects with backoff (resetting on heartbeat), then falls back to HTTP polling and HEAD probes available Artifacts", async () => {
    const transport = new FakeSpotidexTransport();
    transport.enqueueStart({ job_id: "job-recover" });

    const readyEvents: ReadyArtifactEvent[] = [];
    const notices: DownloadSessionNotice[] = [];
    const session = createDownloadJobSession({
      transport,
      onArtifactReady: (event) => readyEvents.push(event),
      onNotice: (notice) => notices.push(notice),
    });

    await session.start({ kind: "track", spotifyId: "track-1" });
    expect(transport.subscriptions).toHaveLength(1);

    // Transient disconnect -> schedules reconnect #1 after 1500ms
    transport.latestSubscription().emitDisconnect(1006);
    expect(transport.subscriptions).toHaveLength(1);
    expect(transport.polledJobIds).toEqual([]);

    await vi.advanceTimersByTimeAsync(WS_RECONNECT_DELAY_MS);
    expect(transport.subscriptions).toHaveLength(2);

    // Heartbeat resets reconnect attempt counter
    transport.latestSubscription().emitHeartbeat();

    // Now exhaust all 3 reconnect retries (disconnect -> 3 retries -> 4th disconnect triggers HTTP fallback)
    transport.enqueuePoll(
      makeJob({
        job_id: "job-recover",
        status: "downloading",
        overall_progress: 55,
      }),
    );
    transport.enqueuePoll(
      makeJob({
        job_id: "job-recover",
        status: "completed",
        completed: 1,
        overall_progress: 100,
        filename: "M83 - Midnight City.mp3",
        file_size: 4_096_000,
        expires_at: new Date(Date.now() + 300_000).toISOString(),
      }),
    );
    transport.enqueueProbe("available");

    for (let attempt = 0; attempt < WS_MAX_RECONNECT_ATTEMPTS; attempt += 1) {
      transport.latestSubscription().emitDisconnect(1006);
      expect(transport.polledJobIds).toEqual([]);
      await vi.advanceTimersByTimeAsync(WS_RECONNECT_DELAY_MS);
    }
    expect(transport.subscriptions).toHaveLength(2 + WS_MAX_RECONNECT_ATTEMPTS);

    // Final disconnect exhausts WS retries -> immediately polls HTTP
    transport.latestSubscription().emitDisconnect(1006);
    await vi.advanceTimersByTimeAsync(0);

    expect(transport.polledJobIds).toEqual(["job-recover"]);
    expect(session.getSnapshot()).toMatchObject({
      phase: "downloading",
      progressPercent: 55,
      isActive: true,
      isDownloading: true,
    });

    // Next HTTP poll after 2000ms sees completed -> runs HEAD probe -> available -> ready!
    await vi.advanceTimersByTimeAsync(HTTP_POLL_INTERVAL_MS);

    expect(transport.polledJobIds).toEqual(["job-recover", "job-recover"]);
    expect(transport.probedJobIds).toEqual(["job-recover"]);
    expect(session.getSnapshot()).toMatchObject({
      phase: "ready",
      progressPercent: 100,
      isDownloading: false,
      fileUrl: "/api/download/job-recover/file",
    });
    expect(readyEvents).toHaveLength(1);
    expect(notices).toHaveLength(1);

    // No further polling after terminal state
    await vi.advanceTimersByTimeAsync(HTTP_POLL_INTERVAL_MS * 3);
    expect(transport.polledJobIds).toHaveLength(2);
  });

  it("marks a recovered completed job expired without auto-download when HEAD probe returns expired or missing", async () => {
    for (const probeOutcome of ["expired", "missing"] as const) {
      const transport = new FakeSpotidexTransport();
      transport.enqueueStart({ job_id: `job-${probeOutcome}` });

      const readyEvents: ReadyArtifactEvent[] = [];
      const notices: DownloadSessionNotice[] = [];
      const session = createDownloadJobSession({
        transport,
        onArtifactReady: (event) => readyEvents.push(event),
        onNotice: (notice) => notices.push(notice),
      });

      await session.start({ kind: "track", spotifyId: "track-1" });

      // Exhaust WS retries
      for (let i = 0; i < WS_MAX_RECONNECT_ATTEMPTS; i += 1) {
        transport.latestSubscription().emitDisconnect(1006);
        await vi.advanceTimersByTimeAsync(WS_RECONNECT_DELAY_MS);
      }

      transport.enqueuePoll(
        makeJob({
          job_id: `job-${probeOutcome}`,
          status: "completed",
          completed: 1,
          overall_progress: 100,
          expires_at: new Date(Date.now() + 120_000).toISOString(),
        }),
      );
      transport.enqueueProbe(probeOutcome);

      transport.latestSubscription().emitDisconnect(1006);
      await vi.advanceTimersByTimeAsync(0);

      expect(transport.probedJobIds).toEqual([`job-${probeOutcome}`]);
      expect(session.getSnapshot()).toMatchObject({
        phase: "expired",
        isActive: true,
        isDownloading: false,
        progressPercent: 100,
        fileUrl: null,
      });
      expect(readyEvents).toEqual([]);
      expect(notices).toEqual([
        {
          tone: "error",
          message:
            "Your download expired before it could be saved. Tap to prepare a fresh copy.",
        },
      ]);
    }
  });

  it("falls through to ready when HEAD probe encounters a transient network error, and expires immediately when expires_at is past", async () => {
    // Transient probe error -> fall through to ready
    const t1 = new FakeSpotidexTransport();
    t1.enqueueStart({ job_id: "job-probe-err" });
    const ready1: ReadyArtifactEvent[] = [];
    const s1 = createDownloadJobSession({
      transport: t1,
      onArtifactReady: (event) => ready1.push(event),
    });
    await s1.start({ kind: "track", spotifyId: "track-1" });
    for (let i = 0; i < WS_MAX_RECONNECT_ATTEMPTS; i += 1) {
      t1.latestSubscription().emitDisconnect(1006);
      await vi.advanceTimersByTimeAsync(WS_RECONNECT_DELAY_MS);
    }
    t1.enqueuePoll(
      makeJob({
        job_id: "job-probe-err",
        status: "completed",
        completed: 1,
        overall_progress: 100,
        expires_at: new Date(Date.now() + 60_000).toISOString(),
      }),
    );
    t1.enqueueProbe("error");
    t1.latestSubscription().emitDisconnect(1006);
    await vi.advanceTimersByTimeAsync(0);
    expect(s1.getSnapshot().phase).toBe("ready");
    expect(ready1).toHaveLength(1);

    // Already past expires_at -> expired without calling probeArtifact or auto-downloading
    const t2 = new FakeSpotidexTransport();
    t2.enqueueStart({ job_id: "job-past-exp" });
    const ready2: ReadyArtifactEvent[] = [];
    const s2 = createDownloadJobSession({
      transport: t2,
      onArtifactReady: (event) => ready2.push(event),
    });
    await s2.start({ kind: "track", spotifyId: "track-1" });
    for (let i = 0; i < WS_MAX_RECONNECT_ATTEMPTS; i += 1) {
      t2.latestSubscription().emitDisconnect(1006);
      await vi.advanceTimersByTimeAsync(WS_RECONNECT_DELAY_MS);
    }
    t2.enqueuePoll(
      makeJob({
        job_id: "job-past-exp",
        status: "completed",
        completed: 1,
        overall_progress: 100,
        expires_at: new Date(Date.now() - 1_000).toISOString(),
      }),
    );
    t2.latestSubscription().emitDisconnect(1006);
    await vi.advanceTimersByTimeAsync(0);
    expect(t2.probedJobIds).toEqual([]);
    expect(s2.getSnapshot().phase).toBe("expired");
    expect(ready2).toEqual([]);
  });

  it("skips WS retries on close code 4004 and handles completed-expired, 404, and 410 HTTP responses", async () => {
    // 4004 + HTTP completed -> expired without auto-download
    const tCompleted = new FakeSpotidexTransport();
    tCompleted.enqueueStart({ job_id: "job-4004-exp" });
    tCompleted.enqueuePoll(
      makeJob({
        job_id: "job-4004-exp",
        status: "completed",
        completed: 1,
        overall_progress: 100,
      }),
    );
    const readyEvents: ReadyArtifactEvent[] = [];
    const notices: DownloadSessionNotice[] = [];
    const sCompleted = createDownloadJobSession({
      transport: tCompleted,
      onArtifactReady: (event) => readyEvents.push(event),
      onNotice: (notice) => notices.push(notice),
    });

    await sCompleted.start({ kind: "track", spotifyId: "track-1" });
    tCompleted.latestSubscription().emitDisconnect(WS_CLOSE_NOT_FOUND_OR_EXPIRED);
    await vi.advanceTimersByTimeAsync(0);

    expect(tCompleted.subscriptions).toHaveLength(1); // Zero WS retries!
    expect(tCompleted.polledJobIds).toEqual(["job-4004-exp"]);
    expect(sCompleted.getSnapshot().phase).toBe("expired");
    expect(readyEvents).toEqual([]);
    expect(notices[0].tone).toBe("error");

    // 4004 + HTTP 404 -> cleanly exits to idle with not-found notice
    const t404 = new FakeSpotidexTransport();
    t404.enqueueStart({ job_id: "job-404" });
    t404.enqueuePoll(new ApiError("Not found", 404, "not_found"));
    const notices404: DownloadSessionNotice[] = [];
    const s404 = createDownloadJobSession({
      transport: t404,
      onNotice: (notice) => notices404.push(notice),
    });

    await s404.start({ kind: "track", spotifyId: "track-1" });
    t404.latestSubscription().emitDisconnect(WS_CLOSE_NOT_FOUND_OR_EXPIRED);
    await vi.advanceTimersByTimeAsync(0);

    expect(s404.getSnapshot()).toMatchObject({
      phase: "idle",
      isActive: false,
      isDownloading: false,
      job: null,
      errorMessage:
        "Download session expired or was not found. Please try again.",
    });
    expect(notices404).toEqual([
      {
        tone: "error",
        message: "Download session expired or was not found. Please try again.",
      },
    ]);

    // 4004 + HTTP 410 -> cleanly exits to idle with expired-link notice
    const t410 = new FakeSpotidexTransport();
    t410.enqueueStart({ job_id: "job-410" });
    t410.enqueuePoll(new ApiError("Gone", 410, "artifact_expired"));
    const notices410: DownloadSessionNotice[] = [];
    const s410 = createDownloadJobSession({
      transport: t410,
      onNotice: (notice) => notices410.push(notice),
    });

    await s410.start({ kind: "track", spotifyId: "track-1" });
    t410.latestSubscription().emitDisconnect(WS_CLOSE_NOT_FOUND_OR_EXPIRED);
    await vi.advanceTimersByTimeAsync(0);

    expect(s410.getSnapshot()).toMatchObject({
      phase: "idle",
      isActive: false,
      isDownloading: false,
      errorMessage: "Your download link expired. Please start again.",
    });
    expect(notices410).toEqual([
      {
        tone: "error",
        message: "Your download link expired. Please start again.",
      },
    ]);
  });

  it("handles terminal failed and cancelled jobs via HTTP fallback and allows restarting after cancellation", async () => {
    // Failed job via HTTP fallback
    const tFailed = new FakeSpotidexTransport();
    tFailed.enqueueStart({ job_id: "job-fail" });
    tFailed.enqueuePoll(
      makeJob({
        job_id: "job-fail",
        status: "failed",
        failed: 1,
        tracks: [
          {
            spotify_id: "track-1",
            name: "Midnight City",
            artists: ["M83"],
            status: "failed",
            percent: 0,
            error: "No matching source found",
            duration_seconds: 243,
          },
        ],
      }),
    );
    const failedNotices: DownloadSessionNotice[] = [];
    const sFailed = createDownloadJobSession({
      transport: tFailed,
      onNotice: (notice) => failedNotices.push(notice),
    });

    await sFailed.start({ kind: "track", spotifyId: "track-1" });
    tFailed.latestSubscription().emitDisconnect(WS_CLOSE_NOT_FOUND_OR_EXPIRED);
    await vi.advanceTimersByTimeAsync(0);

    expect(sFailed.getSnapshot()).toMatchObject({
      phase: "failed",
      isActive: true,
      isDownloading: false,
      progressPercent: 0,
      failedCount: 1,
      errorMessage: "No matching source found",
    });
    expect(failedNotices).toEqual([]);

    // Cancelled job via HTTP fallback
    const tCancelled = new FakeSpotidexTransport();
    tCancelled.enqueueStart({ job_id: "job-cancel" });
    tCancelled.enqueuePoll(
      makeJob({
        job_id: "job-cancel",
        status: "cancelled",
      }),
    );
    const cancelledNotices: DownloadSessionNotice[] = [];
    const sCancelled = createDownloadJobSession({
      transport: tCancelled,
      onNotice: (notice) => cancelledNotices.push(notice),
    });

    await sCancelled.start({ kind: "album", spotifyId: "album-1" });
    tCancelled
      .latestSubscription()
      .emitDisconnect(WS_CLOSE_NOT_FOUND_OR_EXPIRED);
    await vi.advanceTimersByTimeAsync(0);

    expect(sCancelled.getSnapshot()).toMatchObject({
      phase: "cancelled",
      isActive: false,
      isDownloading: false,
      progressPercent: 0,
    });
    expect(cancelledNotices).toEqual([
      { tone: "info", message: "Download cancelled." },
    ]);

    // Restart cleanly after cancellation
    tCancelled.enqueueStart({ job_id: "job-restart" });
    await sCancelled.start({ kind: "album", spotifyId: "album-1" });
    expect(sCancelled.getSnapshot()).toMatchObject({
      phase: "queued",
      jobId: "job-restart",
      isActive: true,
      isDownloading: true,
    });
  });

  it("exits active state cleanly after exhausting consecutive HTTP poll errors so UI never stalls", async () => {
    const transport = new FakeSpotidexTransport();
    transport.enqueueStart({ job_id: "job-flaky" });

    // 2 errors, then 1 successful poll resets error streak, then 3 consecutive errors abort cleanly
    transport.enqueuePoll(new Error("network blip 1"));
    transport.enqueuePoll(new Error("network blip 2"));
    transport.enqueuePoll(
      makeJob({
        job_id: "job-flaky",
        status: "downloading",
        overall_progress: 30,
      }),
    );
    transport.enqueuePoll(new Error("network down 1"));
    transport.enqueuePoll(new Error("network down 2"));
    transport.enqueuePoll(new Error("network down 3"));

    const notices: DownloadSessionNotice[] = [];
    const session = createDownloadJobSession({
      transport,
      onNotice: (notice) => notices.push(notice),
    });

    await session.start({ kind: "track", spotifyId: "track-1" });
    transport.latestSubscription().emitDisconnect(WS_CLOSE_NOT_FOUND_OR_EXPIRED);

    // Poll 1 fails -> still active
    await vi.advanceTimersByTimeAsync(0);
    expect(session.getSnapshot().isDownloading).toBe(true);

    // Poll 2 fails -> still active
    await vi.advanceTimersByTimeAsync(HTTP_POLL_INTERVAL_MS);
    expect(session.getSnapshot().isDownloading).toBe(true);

    // Poll 3 succeeds -> streak resets, progress updates to 30%
    await vi.advanceTimersByTimeAsync(HTTP_POLL_INTERVAL_MS);
    expect(session.getSnapshot()).toMatchObject({
      phase: "downloading",
      progressPercent: 30,
      isDownloading: true,
    });

    // Poll 4 & 5 fail -> still active
    await vi.advanceTimersByTimeAsync(HTTP_POLL_INTERVAL_MS);
    await vi.advanceTimersByTimeAsync(HTTP_POLL_INTERVAL_MS);
    expect(session.getSnapshot().isDownloading).toBe(true);
    expect(notices).toEqual([]);

    // Poll 6 (3rd consecutive error) -> exits cleanly to idle with interruption notice
    await vi.advanceTimersByTimeAsync(HTTP_POLL_INTERVAL_MS);
    expect(session.getSnapshot()).toMatchObject({
      phase: "idle",
      jobId: null,
      job: null,
      isActive: false,
      isDownloading: false,
      errorMessage:
        "Connection interrupted while preparing your download. Please try again.",
    });
    expect(notices).toEqual([
      {
        tone: "error",
        message:
          "Connection interrupted while preparing your download. Please try again.",
      },
    ]);

    // Polling stopped completely
    const countAfterAbort = transport.polledJobIds.length;
    await vi.advanceTimersByTimeAsync(HTTP_POLL_INTERVAL_MS * 3);
    expect(transport.polledJobIds).toHaveLength(countAfterAbort);
  });
});

describe("DownloadJobSession error handling, reset, dispose & concurrency safety", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date("2026-01-01T12:00:00.000Z"));
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it("surfaces ApiError messages and generic network fallbacks on start failures while unlocking back to idle", async () => {
    const transport = new FakeSpotidexTransport();
    transport.enqueueStart(
      new ApiError("Too many requests — try again shortly.", 429, "rate_limited", 30),
    );
    transport.enqueueStart(new TypeError("Failed to fetch"));

    const notices: DownloadSessionNotice[] = [];
    const session = createDownloadJobSession({
      transport,
      onNotice: (notice) => notices.push(notice),
    });

    await session.start({ kind: "track", spotifyId: "track-1" });
    expect(session.getSnapshot()).toMatchObject({
      phase: "idle",
      isActive: false,
      isDownloading: false,
      job: null,
      errorMessage: "Too many requests — try again shortly.",
    });
    expect(notices[0]).toEqual({
      tone: "error",
      message: "Too many requests — try again shortly.",
    });

    await session.start({ kind: "playlist", spotifyId: "pl-1", trackIds: ["t1"] });
    expect(session.getSnapshot()).toMatchObject({
      phase: "idle",
      isActive: false,
      isDownloading: false,
      errorMessage:
        "Couldn't start download. Check your connection and try again.",
    });
    expect(notices[1]).toEqual({
      tone: "error",
      message: "Couldn't start download. Check your connection and try again.",
    });
  });

  it("cancels active subscriptions/timers and ignores late start, WS, HTTP poll, and HEAD probe callbacks after reset()", async () => {
    const transport = new FakeSpotidexTransport();
    const pendingStart = createDeferred<{ job_id: string }>();
    transport.enqueueStart(pendingStart.promise);

    const readyEvents: ReadyArtifactEvent[] = [];
    const notices: DownloadSessionNotice[] = [];
    const session = createDownloadJobSession({
      transport,
      onArtifactReady: (event) => readyEvents.push(event),
      onNotice: (notice) => notices.push(notice),
    });

    // Reset mid-submission -> late start resolution must be ignored
    const firstStart = session.start({ kind: "track", spotifyId: "track-1" });
    expect(session.getSnapshot().phase).toBe("submitting");
    session.reset();
    expect(session.getSnapshot().phase).toBe("idle");

    pendingStart.resolve({ job_id: "stale-job" });
    await firstStart;
    expect(transport.subscriptions).toHaveLength(0);
    expect(session.getSnapshot().phase).toBe("idle");

    // Start a real job, enter HTTP fallback with an in-flight HEAD probe, then reset before probe settles
    const pendingProbe = createDeferred<"available">();
    transport.enqueueStart({ job_id: "job-probe-race" });
    transport.enqueuePoll(
      makeJob({
        job_id: "job-probe-race",
        status: "completed",
        completed: 1,
        overall_progress: 100,
        expires_at: new Date(Date.now() + 60_000).toISOString(),
      }),
    );
    transport.enqueueProbe(pendingProbe.promise);

    await session.start({ kind: "track", spotifyId: "track-1" });
    const sub = transport.latestSubscription();
    // Exhaust WS retries to trigger HTTP poll + HEAD probe
    for (let i = 0; i < WS_MAX_RECONNECT_ATTEMPTS; i += 1) {
      transport.latestSubscription().emitDisconnect(1006);
      await vi.advanceTimersByTimeAsync(WS_RECONNECT_DELAY_MS);
    }
    transport.latestSubscription().emitDisconnect(1006);
    await vi.advanceTimersByTimeAsync(0);
    expect(transport.probedJobIds).toEqual(["job-probe-race"]);

    session.reset();
    expect(session.getSnapshot().phase).toBe("idle");

    // Late HEAD probe resolves + late WS message arrives -> both completely ignored!
    pendingProbe.resolve("available");
    await vi.advanceTimersByTimeAsync(0);
    sub.emitUpdate(
      makeJob({
        job_id: "job-probe-race",
        status: "completed",
        completed: 1,
        overall_progress: 100,
      }),
    );

    expect(session.getSnapshot().phase).toBe("idle");
    expect(readyEvents).toEqual([]);
    expect(notices).toEqual([]);
  });

  it("cleans up completely on dispose(), ignoring late callbacks, timers, and subsequent calls", async () => {
    const transport = new FakeSpotidexTransport();
    transport.enqueueStart({ job_id: "job-dispose" });

    const readyEvents: ReadyArtifactEvent[] = [];
    const notices: DownloadSessionNotice[] = [];
    const listener = vi.fn();

    const session = createDownloadJobSession({
      transport,
      onArtifactReady: (event) => readyEvents.push(event),
      onNotice: (notice) => notices.push(notice),
    });
    session.subscribe(listener);

    await session.start({ kind: "track", spotifyId: "track-1" });
    const sub = transport.latestSubscription();
    const callsBeforeDispose = listener.mock.calls.length;

    session.dispose();
    expect(sub.unsubscribeCount).toBe(1);

    // Late WS frame & disconnect after dispose must be completely ignored
    sub.emitUpdate(
      makeJob({
        job_id: "job-dispose",
        status: "completed",
        completed: 1,
        overall_progress: 100,
      }),
    );
    sub.emitDisconnect(4004);
    await vi.advanceTimersByTimeAsync(ARTIFACT_REFRESH_TTL_MS);

    // Subsequent API calls after dispose are safe no-ops
    await session.start({ kind: "track", spotifyId: "track-2" });
    session.markArtifactSaved();
    session.reset();

    expect(listener.mock.calls.length).toBe(callsBeforeDispose);
    expect(readyEvents).toEqual([]);
    expect(notices).toEqual([]);
    expect(transport.polledJobIds).toEqual([]);
    expect(transport.startedRequests).toHaveLength(1);
  });

  it("ignores late updates from a superseded job when a new start() begins and honors injected clock/timer adapters", async () => {
    const transport = new FakeSpotidexTransport();
    transport.enqueueStart({ job_id: "job-old" });
    transport.enqueueStart({ job_id: "job-new" });

    let currentNow = 1_700_000_000_000;
    const scheduled: Array<{ id: number; delayMs: number; callback: () => void; cleared: boolean }> = [];
    let nextTimerId = 1;

    const session = createDownloadJobSession({
      transport,
      now: () => currentNow,
      setTimeout: (callback, delayMs) => {
        const entry = { id: nextTimerId++, delayMs, callback, cleared: false };
        scheduled.push(entry);
        return entry.id as unknown as ReturnType<typeof setTimeout>;
      },
      clearTimeout: (handle) => {
        const entry = scheduled.find((item) => item.id === (handle as unknown as number));
        if (entry) {
          entry.cleared = true;
        }
      },
    });

    await session.start({ kind: "track", spotifyId: "track-old" });
    const oldSub = transport.latestSubscription();

    // Immediately supersede with a new job
    await session.start({ kind: "track", spotifyId: "track-new" });
    expect(oldSub.unsubscribeCount).toBe(1);
    const newSub = transport.latestSubscription();

    // Late message on old subscription is ignored
    oldSub.emitUpdate(
      makeJob({ job_id: "job-old", status: "failed", failed: 1 }),
    );
    expect(session.getSnapshot().jobId).toBe("job-new");
    expect(session.getSnapshot().phase).toBe("queued");

    // Completing new job uses injected clock + injected timer for expiry
    newSub.emitUpdate(
      makeJob({
        job_id: "job-new",
        status: "completed",
        completed: 1,
        overall_progress: 100,
        expires_at: new Date(currentNow + 60_000).toISOString(),
      }),
    );

    expect(scheduled).toHaveLength(1);
    expect(scheduled[0].delayMs).toBe(60_000 - ARTIFACT_EXPIRY_BUFFER_MS);
    expect(session.getSnapshot().phase).toBe("ready");

    // Fire the injected expiry timer
    currentNow += 60_000 - ARTIFACT_EXPIRY_BUFFER_MS;
    scheduled[0].callback();
    expect(session.getSnapshot().phase).toBe("expired");
  });
});
