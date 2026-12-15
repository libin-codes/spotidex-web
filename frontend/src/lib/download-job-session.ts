import { ApiError } from "@/api/client";
import type { DownloadJobRequest, DownloadTransport } from "@/api/transport";
import type { DownloadJob, DownloadJobStatus } from "@/api/types";
import { formatFileSize } from "@/lib/utils";

export const ARTIFACT_EXPIRY_BUFFER_MS = 5_000;
export const ARTIFACT_REFRESH_TTL_MS = 295_000;
export const WS_MAX_RECONNECT_ATTEMPTS = 3;
export const WS_RECONNECT_DELAY_MS = 1_500;
export const HTTP_POLL_INTERVAL_MS = 2_000;
export const MAX_HTTP_POLL_ERRORS = 3;
export const WS_CLOSE_NOT_FOUND_OR_EXPIRED = 4004;

export type DownloadSessionPhase =
  | "idle"
  | "submitting"
  | "queued"
  | "downloading"
  | "packaging"
  | "ready"
  | "expired"
  | "cancelled"
  | "failed";

export type ArtifactKind = "MP3" | "ZIP";

export type DownloadSessionSnapshot = Readonly<{
  phase: DownloadSessionPhase;
  jobId: string | null;
  job: DownloadJob | null;
  isActive: boolean;
  isDownloading: boolean;
  progressPercent: number;
  fileUrl: string | null;
  artifactFilename: string | null;
  artifactSizeBytes: number | null;
  artifactKind: ArtifactKind;
  completedCount: number;
  failedCount: number;
  totalCount: number;
  errorMessage: string | null;
}>;

export type ReadyArtifactEvent = Readonly<{
  jobId: string;
  fileUrl: string;
  filename: string | null;
  kind: ArtifactKind;
}>;

export type DownloadSessionNotice = Readonly<{
  tone: "success" | "info" | "error";
  message: string;
}>;

export type TimerHandle = ReturnType<typeof setTimeout>;

export interface DownloadSessionEventHandlers {
  onArtifactReady?: (artifact: ReadyArtifactEvent) => void;
  onNotice?: (notice: DownloadSessionNotice) => void;
}

export interface DownloadJobSessionOptions
  extends DownloadSessionEventHandlers {
  transport: DownloadTransport;
  now?: () => number;
  setTimeout?: (callback: () => void, delayMs: number) => TimerHandle;
  clearTimeout?: (handle: TimerHandle) => void;
}

export interface DownloadJobSession {
  getSnapshot(): DownloadSessionSnapshot;
  subscribe(listener: () => void): () => void;
  subscribeEvents(handlers: DownloadSessionEventHandlers): () => void;
  start(request: DownloadJobRequest): Promise<void>;
  markArtifactSaved(): void;
  reset(): void;
  dispose(): void;
}

export const IDLE_DOWNLOAD_SNAPSHOT: DownloadSessionSnapshot = Object.freeze({
  phase: "idle",
  jobId: null,
  job: null,
  isActive: false,
  isDownloading: false,
  progressPercent: 0,
  fileUrl: null,
  artifactFilename: null,
  artifactSizeBytes: null,
  artifactKind: "MP3",
  completedCount: 0,
  failedCount: 0,
  totalCount: 0,
  errorMessage: null,
});

function isTerminalStatus(status: DownloadJobStatus): boolean {
  return (
    status === "completed" || status === "failed" || status === "cancelled"
  );
}

function getArtifactKind(job: DownloadJob | null): ArtifactKind {
  return job?.type === "track" ? "MP3" : "ZIP";
}

function derivePhase(
  isSubmitting: boolean,
  jobId: string | null,
  job: DownloadJob | null,
  isExpired: boolean,
): DownloadSessionPhase {
  if (isSubmitting) {
    return "submitting";
  }
  if (!job) {
    return jobId ? "queued" : "idle";
  }
  switch (job.status) {
    case "pending":
      return "queued";
    case "downloading":
      return "downloading";
    case "packaging":
      return "packaging";
    case "completed":
      return isExpired ? "expired" : "ready";
    case "cancelled":
      return "cancelled";
    case "failed":
      return "failed";
  }
}

function computeProgressPercent(
  phase: DownloadSessionPhase,
  job: DownloadJob | null,
): number {
  switch (phase) {
    case "downloading":
      return Math.min(99, Math.max(0, Math.round(job?.overall_progress ?? 0)));
    case "packaging":
      return 97;
    case "ready":
    case "expired":
      return 100;
    case "idle":
    case "submitting":
    case "queued":
    case "cancelled":
    case "failed":
      return 0;
  }
}

function deriveJobErrorMessage(
  job: DownloadJob | null,
  explicitError: string | null,
): string | null {
  if (explicitError) {
    return explicitError;
  }
  if (job?.status !== "failed") {
    return null;
  }
  const firstTrackError = job.tracks.find((t) => Boolean(t.error))?.error;
  return firstTrackError ?? null;
}

export function buildDownloadSessionSnapshot(params: {
  isSubmitting?: boolean;
  jobId?: string | null;
  job?: DownloadJob | null;
  isExpired?: boolean;
  fileUrl?: string | null;
  errorMessage?: string | null;
}): DownloadSessionSnapshot {
  const isSubmitting = params.isSubmitting ?? false;
  const job = params.job ?? null;
  const jobId = params.jobId ?? job?.job_id ?? null;
  const isExpired = params.isExpired ?? false;
  const explicitError = params.errorMessage ?? null;

  if (!isSubmitting && jobId === null && job === null && !isExpired && explicitError === null) {
    return IDLE_DOWNLOAD_SNAPSHOT;
  }

  const phase = derivePhase(isSubmitting, jobId, job, isExpired);
  const isDownloading =
    phase === "submitting" ||
    phase === "queued" ||
    phase === "downloading" ||
    phase === "packaging";
  const isActive = phase !== "idle" && phase !== "cancelled";

  return Object.freeze({
    phase,
    jobId,
    job,
    isActive,
    isDownloading,
    progressPercent: computeProgressPercent(phase, job),
    fileUrl: phase === "ready" ? (params.fileUrl ?? null) : null,
    artifactFilename: job?.filename ?? null,
    artifactSizeBytes: job?.file_size ?? null,
    artifactKind: getArtifactKind(job),
    completedCount: job?.completed ?? 0,
    failedCount: job?.failed ?? 0,
    totalCount: job?.total ?? 0,
    errorMessage: deriveJobErrorMessage(job, explicitError),
  });
}

function buildReadyNotice(job: DownloadJob): DownloadSessionNotice {
  const kindLabel = getArtifactKind(job);
  const sizeLabel = formatFileSize(job.file_size);
  if (job.failed > 0 && job.completed > 0) {
    return {
      tone: "success",
      message: `${kindLabel} ready (${job.completed}/${job.total} tracks) — download started`,
    };
  }
  return {
    tone: "success",
    message: sizeLabel
      ? `${kindLabel} ready (${sizeLabel}) — download started`
      : `${kindLabel} ready — download started`,
  };
}

export function createDownloadJobSession(
  options: DownloadJobSessionOptions,
): DownloadJobSession {
  const { transport, onArtifactReady, onNotice } = options;
  const now = options.now ?? (() => Date.now());
  const scheduleTimer =
    options.setTimeout ??
    ((callback: () => void, delayMs: number) =>
      globalThis.setTimeout(callback, delayMs));
  const cancelTimer =
    options.clearTimeout ??
    ((handle: TimerHandle) => globalThis.clearTimeout(handle));

  const listeners = new Set<() => void>();
  const eventSubscribers = new Set<DownloadSessionEventHandlers>();
  if (onArtifactReady || onNotice) {
    eventSubscribers.add({ onArtifactReady, onNotice });
  }

  const emitArtifactReady = (artifact: ReadyArtifactEvent) => {
    for (const subscriber of [...eventSubscribers]) {
      subscriber.onArtifactReady?.(artifact);
    }
  };

  const emitNotice = (notice: DownloadSessionNotice) => {
    for (const subscriber of [...eventSubscribers]) {
      subscriber.onNotice?.(notice);
    }
  };

  let disposed = false;
  let runId = 0;

  let isSubmitting = false;
  let jobId: string | null = null;
  let job: DownloadJob | null = null;
  let isExpired = false;
  let errorMessage: string | null = null;

  let deliveredJobId: string | null = null;
  let cancelledNotifiedJobId: string | null = null;
  let reachedTerminal = false;
  let wsReconnectAttempts = 0;
  let fallbackStarted = false;
  let consecutivePollErrors = 0;

  let unsubscribeWs: (() => void) | null = null;
  let wsReconnectTimer: TimerHandle | null = null;
  let pollTimer: TimerHandle | null = null;
  let expiryTimer: TimerHandle | null = null;

  let snapshot: DownloadSessionSnapshot = IDLE_DOWNLOAD_SNAPSHOT;

  const emitSnapshot = () => {
    const nextSnapshot = buildDownloadSessionSnapshot({
      isSubmitting,
      jobId,
      job,
      isExpired,
      fileUrl: jobId ? transport.getDownloadFileUrl(jobId) : null,
      errorMessage,
    });
    if (nextSnapshot === snapshot) {
      return;
    }
    snapshot = nextSnapshot;
    for (const listener of [...listeners]) {
      listener();
    }
  };

  const clearWsReconnectTimer = () => {
    if (wsReconnectTimer !== null) {
      cancelTimer(wsReconnectTimer);
      wsReconnectTimer = null;
    }
  };

  const clearPollTimer = () => {
    if (pollTimer !== null) {
      cancelTimer(pollTimer);
      pollTimer = null;
    }
  };

  const clearExpiryTimer = () => {
    if (expiryTimer !== null) {
      cancelTimer(expiryTimer);
      expiryTimer = null;
    }
  };

  const closeWs = () => {
    if (unsubscribeWs) {
      const cleanup = unsubscribeWs;
      unsubscribeWs = null;
      cleanup();
    }
  };

  const cancelRuntime = () => {
    closeWs();
    clearWsReconnectTimer();
    clearPollTimer();
    clearExpiryTimer();
  };

  const resetRunTracking = () => {
    deliveredJobId = null;
    cancelledNotifiedJobId = null;
    reachedTerminal = false;
    wsReconnectAttempts = 0;
    fallbackStarted = false;
    consecutivePollErrors = 0;
  };

  const armExpiryTimer = (activeRunId: number, deadlineMs: number) => {
    clearExpiryTimer();
    const delayMs = Math.max(0, deadlineMs - now());
    expiryTimer = scheduleTimer(() => {
      expiryTimer = null;
      if (disposed || activeRunId !== runId) {
        return;
      }
      isExpired = true;
      emitSnapshot();
    }, delayMs);
  };

  const handleExpiredCompletedJob = (
    activeRunId: number,
    activeJobId: string,
    completedJob: DownloadJob,
  ) => {
    if (disposed || activeRunId !== runId) {
      return;
    }
    reachedTerminal = true;
    deliveredJobId = activeJobId;
    closeWs();
    clearWsReconnectTimer();
    clearPollTimer();
    clearExpiryTimer();

    isExpired = true;
    job = completedJob;
    emitSnapshot();
    emitNotice({
      tone: "error",
      message:
        "Your download expired before it could be saved. Tap to prepare a fresh copy.",
    });
  };

  const applyJobSnapshot = (activeRunId: number, updatedJob: DownloadJob) => {
    if (disposed || activeRunId !== runId || !jobId) {
      return;
    }

    const currentJobId = jobId;
    job = updatedJob;

    if (isTerminalStatus(updatedJob.status)) {
      reachedTerminal = true;
      closeWs();
      clearWsReconnectTimer();
      clearPollTimer();
    }

    if (
      updatedJob.status === "completed" &&
      deliveredJobId !== currentJobId
    ) {
      deliveredJobId = currentJobId;
      isExpired = false;

      const parsedExpiry = updatedJob.expires_at
        ? Date.parse(updatedJob.expires_at)
        : Number.NaN;
      const deadlineMs = Number.isFinite(parsedExpiry)
        ? parsedExpiry - ARTIFACT_EXPIRY_BUFFER_MS
        : now() + ARTIFACT_REFRESH_TTL_MS;
      armExpiryTimer(activeRunId, deadlineMs);

      emitSnapshot();

      emitArtifactReady({
        jobId: currentJobId,
        fileUrl: transport.getDownloadFileUrl(currentJobId),
        filename: updatedJob.filename ?? null,
        kind: getArtifactKind(updatedJob),
      });
      emitNotice(buildReadyNotice(updatedJob));
      return;
    }

    if (
      updatedJob.status === "cancelled" &&
      cancelledNotifiedJobId !== currentJobId
    ) {
      cancelledNotifiedJobId = currentJobId;
      isExpired = false;
      clearExpiryTimer();
      emitSnapshot();
      emitNotice({ tone: "info", message: "Download cancelled." });
      return;
    }

    emitSnapshot();
  };

  const isArtifactExpiredOnServer = async (
    activeJobId: string,
    completedJob: DownloadJob,
    closeCode?: number,
  ): Promise<boolean> => {
    if (closeCode === WS_CLOSE_NOT_FOUND_OR_EXPIRED) {
      return true;
    }
    const parsedExpiry = completedJob.expires_at
      ? Date.parse(completedJob.expires_at)
      : Number.NaN;
    if (Number.isFinite(parsedExpiry) && parsedExpiry <= now()) {
      return true;
    }
    const probeResult = await transport.probeArtifact(activeJobId);
    return probeResult === "expired" || probeResult === "missing";
  };

  const exitFallbackToIdle = (activeRunId: number, message: string) => {
    if (disposed || activeRunId !== runId) {
      return;
    }
    reachedTerminal = true;
    cancelRuntime();
    isSubmitting = false;
    jobId = null;
    job = null;
    isExpired = false;
    errorMessage = message;
    emitSnapshot();
    emitNotice({ tone: "error", message });
  };

  const pollStatusFallback = async (
    activeRunId: number,
    activeJobId: string,
    initialCloseCode?: number,
  ): Promise<void> => {
    if (disposed || activeRunId !== runId || reachedTerminal) {
      return;
    }

    try {
      const latestJob = await transport.getDownloadJob(activeJobId);
      if (disposed || activeRunId !== runId || reachedTerminal) {
        return;
      }
      consecutivePollErrors = 0;

      if (latestJob.status === "completed") {
        const expired = await isArtifactExpiredOnServer(
          activeJobId,
          latestJob,
          initialCloseCode,
        );
        if (disposed || activeRunId !== runId || reachedTerminal) {
          return;
        }
        if (expired) {
          handleExpiredCompletedJob(activeRunId, activeJobId, latestJob);
        } else {
          applyJobSnapshot(activeRunId, latestJob);
        }
        return;
      }

      if (latestJob.status === "failed" || latestJob.status === "cancelled") {
        applyJobSnapshot(activeRunId, latestJob);
        return;
      }

      applyJobSnapshot(activeRunId, latestJob);
      clearPollTimer();
      pollTimer = scheduleTimer(() => {
        pollTimer = null;
        void pollStatusFallback(activeRunId, activeJobId);
      }, HTTP_POLL_INTERVAL_MS);
    } catch (error) {
      if (disposed || activeRunId !== runId || reachedTerminal) {
        return;
      }

      if (
        error instanceof ApiError &&
        (error.status === 404 || error.status === 410)
      ) {
        const message =
          error.status === 410
            ? "Your download link expired. Please start again."
            : "Download session expired or was not found. Please try again.";
        exitFallbackToIdle(activeRunId, message);
        return;
      }

      consecutivePollErrors += 1;
      if (consecutivePollErrors < MAX_HTTP_POLL_ERRORS) {
        clearPollTimer();
        pollTimer = scheduleTimer(() => {
          pollTimer = null;
          void pollStatusFallback(activeRunId, activeJobId);
        }, HTTP_POLL_INTERVAL_MS);
        return;
      }

      exitFallbackToIdle(
        activeRunId,
        "Connection interrupted while preparing your download. Please try again.",
      );
    }
  };

  const startHttpFallback = (
    activeRunId: number,
    activeJobId: string,
    closeCode?: number,
  ) => {
    if (disposed || activeRunId !== runId || reachedTerminal || fallbackStarted) {
      return;
    }
    fallbackStarted = true;
    closeWs();
    clearWsReconnectTimer();
    void pollStatusFallback(activeRunId, activeJobId, closeCode);
  };

  const openWsSubscription = (activeRunId: number, activeJobId: string) => {
    if (disposed || activeRunId !== runId || reachedTerminal || fallbackStarted) {
      return;
    }
    closeWs();
    let subscriptionStale = false;
    const rawUnsubscribe = transport.subscribeDownloadProgress(activeJobId, {
      onHeartbeat: () => {
        if (subscriptionStale || disposed || activeRunId !== runId) {
          return;
        }
        wsReconnectAttempts = 0;
      },
      onUpdate: (updatedJob) => {
        if (subscriptionStale || disposed || activeRunId !== runId) {
          return;
        }
        wsReconnectAttempts = 0;
        applyJobSnapshot(activeRunId, updatedJob);
      },
      onDisconnect: (closeCode) => {
        if (
          subscriptionStale ||
          disposed ||
          activeRunId !== runId ||
          reachedTerminal ||
          fallbackStarted
        ) {
          return;
        }
        subscriptionStale = true;
        unsubscribeWs = null;

        if (closeCode === WS_CLOSE_NOT_FOUND_OR_EXPIRED) {
          startHttpFallback(activeRunId, activeJobId, closeCode);
          return;
        }

        if (wsReconnectAttempts < WS_MAX_RECONNECT_ATTEMPTS) {
          wsReconnectAttempts += 1;
          clearWsReconnectTimer();
          wsReconnectTimer = scheduleTimer(() => {
            wsReconnectTimer = null;
            openWsSubscription(activeRunId, activeJobId);
          }, WS_RECONNECT_DELAY_MS);
          return;
        }

        startHttpFallback(activeRunId, activeJobId, closeCode);
      },
    });

    unsubscribeWs = () => {
      subscriptionStale = true;
      rawUnsubscribe();
    };
  };

  const start = async (request: DownloadJobRequest): Promise<void> => {
    if (disposed) {
      return;
    }

    runId += 1;
    const activeRunId = runId;
    cancelRuntime();
    resetRunTracking();

    isSubmitting = true;
    jobId = null;
    job = null;
    isExpired = false;
    errorMessage = null;
    emitSnapshot();

    try {
      const response = await transport.startDownloadJob(request);
      if (disposed || activeRunId !== runId) {
        return;
      }

      isSubmitting = false;
      jobId = response.job_id;
      job = null;
      emitSnapshot();

      openWsSubscription(activeRunId, response.job_id);
    } catch (error) {
      if (disposed || activeRunId !== runId) {
        return;
      }

      isSubmitting = false;
      jobId = null;
      job = null;
      isExpired = false;
      const message =
        error instanceof ApiError && error.message.trim()
          ? error.message
          : "Couldn't start download. Check your connection and try again.";
      errorMessage = message;
      emitSnapshot();
      emitNotice({ tone: "error", message });
    }
  };

  const markArtifactSaved = () => {
    if (disposed || snapshot.phase !== "ready" || !jobId || !job) {
      return;
    }
    armExpiryTimer(runId, now() + ARTIFACT_REFRESH_TTL_MS);
    const kindLabel = getArtifactKind(job);
    emitNotice({
      tone: "success",
      message: `Saving ${kindLabel} to your device…`,
    });
  };

  const reset = () => {
    if (disposed) {
      return;
    }
    runId += 1;
    cancelRuntime();
    resetRunTracking();
    isSubmitting = false;
    jobId = null;
    job = null;
    isExpired = false;
    errorMessage = null;
    emitSnapshot();
  };

  const dispose = () => {
    if (disposed) {
      return;
    }
    disposed = true;
    runId += 1;
    cancelRuntime();
    listeners.clear();
    eventSubscribers.clear();
  };

  return {
    getSnapshot: () => snapshot,
    subscribe: (listener: () => void) => {
      if (disposed) {
        return () => {};
      }
      listeners.add(listener);
      return () => {
        listeners.delete(listener);
      };
    },
    subscribeEvents: (handlers: DownloadSessionEventHandlers) => {
      if (disposed) {
        return () => {};
      }
      eventSubscribers.add(handlers);
      return () => {
        eventSubscribers.delete(handlers);
      };
    },
    start,
    markArtifactSaved,
    reset,
    dispose,
  };
}
