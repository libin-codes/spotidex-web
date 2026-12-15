import { useState, useEffect, useCallback, useRef } from "react";
import { useMutation } from "@tanstack/react-query";
import { toast } from "sonner";
import {
  ApiError,
  downloadTrack,
  downloadPlaylist,
  downloadAlbum,
  getDownloadFileUrl,
  getDownloadJob,
} from "@/api/client";
import { connectDownloadProgress } from "@/api/websocket";
import { formatFileSize } from "@/lib/utils";
import type { DownloadJob } from "@/api/types";

const EXPIRY_BUFFER_MS = 5_000;
const REFRESH_TTL_MS = 295_000;
const HTTP_POLL_INTERVAL_MS = 2_000;
const MAX_HTTP_POLL_ERRORS = 3;

function triggerNativeFileDownload(jobId: string, filename?: string | null) {
  const anchor = document.createElement("a");
  anchor.href = getDownloadFileUrl(jobId);
  if (filename) {
    anchor.download = filename;
  }
  anchor.rel = "noopener";
  anchor.style.display = "none";
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
}

export function useDownload() {
  const [jobId, setJobId] = useState<string | null>(null);
  const [job, setJob] = useState<DownloadJob | null>(null);
  const [isExpired, setIsExpired] = useState(false);
  const [expiryDeadlineMs, setExpiryDeadlineMs] = useState<number | null>(null);
  const downloadedJobIdRef = useRef<string | null>(null);
  const cancelledJobIdRef = useRef<string | null>(null);

  const onMutationSuccess = useCallback((data: { job_id: string }) => {
    downloadedJobIdRef.current = null;
    cancelledJobIdRef.current = null;
    setIsExpired(false);
    setExpiryDeadlineMs(null);
    setJobId(data.job_id);
    setJob(null);
  }, []);

  const onMutationError = useCallback((error: Error) => {
    setJob(null);
    if (error instanceof ApiError && error.message) {
      toast.error(error.message);
      return;
    }
    toast.error("Couldn't start download. Check your connection and try again.");
  }, []);

  const trackMutation = useMutation({
    mutationFn: downloadTrack,
    onSuccess: onMutationSuccess,
    onError: onMutationError,
  });

  const playlistMutation = useMutation({
    mutationFn: downloadPlaylist,
    onSuccess: onMutationSuccess,
    onError: onMutationError,
  });

  const albumMutation = useMutation({
    mutationFn: downloadAlbum,
    onSuccess: onMutationSuccess,
    onError: onMutationError,
  });

  useEffect(() => {
    if (!jobId) return;

    let disposed = false;
    let pollTimer: number | null = null;
    let fallbackStarted = false;
    let consecutivePollErrors = 0;

    const clearPollTimer = () => {
      if (pollTimer !== null) {
        window.clearTimeout(pollTimer);
        pollTimer = null;
      }
    };

    const handleExpiredCompletedJob = (completedJob: DownloadJob) => {
      downloadedJobIdRef.current = jobId;
      setIsExpired(true);
      setExpiryDeadlineMs(null);
      setJob(completedJob);
      toast.error(
        "Your download expired before it could be saved. Tap to prepare a fresh copy.",
      );
    };

    const applyJobSnapshot = (updatedJob: DownloadJob) => {
      if (
        updatedJob.status === "completed" &&
        downloadedJobIdRef.current !== jobId
      ) {
        downloadedJobIdRef.current = jobId;
        setIsExpired(false);

        const parsedExpiry = updatedJob.expires_at
          ? Date.parse(updatedJob.expires_at)
          : Number.NaN;
        setExpiryDeadlineMs(
          Number.isFinite(parsedExpiry)
            ? parsedExpiry - EXPIRY_BUFFER_MS
            : Date.now() + REFRESH_TTL_MS,
        );

        triggerNativeFileDownload(jobId, updatedJob.filename);

        const sizeLabel = formatFileSize(updatedJob.file_size);
        const kindLabel = updatedJob.type === "track" ? "MP3" : "ZIP";
        if (updatedJob.failed > 0 && updatedJob.completed > 0) {
          toast.success(
            `${kindLabel} ready (${updatedJob.completed}/${updatedJob.total} tracks) — download started`,
          );
        } else {
          toast.success(
            sizeLabel
              ? `${kindLabel} ready (${sizeLabel}) — download started`
              : `${kindLabel} ready — download started`,
          );
        }
      } else if (
        updatedJob.status === "cancelled" &&
        cancelledJobIdRef.current !== jobId
      ) {
        cancelledJobIdRef.current = jobId;
        setIsExpired(false);
        setExpiryDeadlineMs(null);
        toast.info("Download cancelled.");
      }
      setJob(updatedJob);
    };

    const isArtifactExpiredOnServer = async (
      completedJob: DownloadJob,
      closeCode?: number,
    ): Promise<boolean> => {
      if (closeCode === 4004) {
        return true;
      }
      const parsedExpiry = completedJob.expires_at
        ? Date.parse(completedJob.expires_at)
        : Number.NaN;
      if (Number.isFinite(parsedExpiry) && parsedExpiry <= Date.now()) {
        return true;
      }
      try {
        const headRes = await fetch(getDownloadFileUrl(jobId), {
          method: "HEAD",
        });
        if (headRes.status === 410 || headRes.status === 404) {
          return true;
        }
      } catch {
        // Ignore transient HEAD network error and fall through to manual-save state.
      }
      return false;
    };

    const pollStatusFallback = async (initialCloseCode?: number) => {
      if (disposed) return;

      try {
        const latestJob = await getDownloadJob(jobId);
        if (disposed) return;
        consecutivePollErrors = 0;

        if (latestJob.status === "completed") {
          const expired = await isArtifactExpiredOnServer(
            latestJob,
            initialCloseCode,
          );
          if (disposed) return;
          if (expired) {
            handleExpiredCompletedJob(latestJob);
          } else {
            applyJobSnapshot(latestJob);
          }
          return;
        }

        if (latestJob.status === "failed" || latestJob.status === "cancelled") {
          applyJobSnapshot(latestJob);
          return;
        }

        setJob(latestJob);
        clearPollTimer();
        pollTimer = window.setTimeout(() => {
          void pollStatusFallback();
        }, HTTP_POLL_INTERVAL_MS);
      } catch (error) {
        if (disposed) return;

        if (
          error instanceof ApiError &&
          (error.status === 404 || error.status === 410)
        ) {
          setIsExpired(false);
          setExpiryDeadlineMs(null);
          setJob(null);
          setJobId(null);
          toast.error(
            error.status === 410
              ? "Your download link expired. Please start again."
              : "Download session expired or was not found. Please try again.",
          );
          return;
        }

        consecutivePollErrors += 1;
        if (consecutivePollErrors < MAX_HTTP_POLL_ERRORS) {
          clearPollTimer();
          pollTimer = window.setTimeout(() => {
            void pollStatusFallback();
          }, HTTP_POLL_INTERVAL_MS);
          return;
        }

        setExpiryDeadlineMs(null);
        setJob(null);
        setJobId(null);
        toast.error(
          "Connection interrupted while preparing your download. Please try again.",
        );
      }
    };

    const disconnectWs = connectDownloadProgress(
      jobId,
      (updatedJob: DownloadJob) => {
        if (disposed) return;
        applyJobSnapshot(updatedJob);
      },
      (closeCode?: number) => {
        if (disposed || fallbackStarted) return;
        fallbackStarted = true;
        void pollStatusFallback(closeCode);
      },
    );

    return () => {
      disposed = true;
      clearPollTimer();
      disconnectWs();
    };
  }, [jobId]);

  useEffect(() => {
    if (expiryDeadlineMs === null) return;

    const delayMs = Math.max(0, expiryDeadlineMs - Date.now());
    const timer = window.setTimeout(() => {
      setIsExpired(true);
    }, delayMs);

    return () => window.clearTimeout(timer);
  }, [expiryDeadlineMs]);

  const onManualSave = useCallback(() => {
    if (!jobId || job?.status !== "completed" || isExpired) return;
    setExpiryDeadlineMs(Date.now() + REFRESH_TTL_MS);
    const kindLabel = job.type === "track" ? "MP3" : "ZIP";
    toast.success(`Saving ${kindLabel} to your device…`);
  }, [jobId, job, isExpired]);

  const download = useCallback(
    (spotifyId: string) => trackMutation.mutate(spotifyId),
    [trackMutation],
  );

  const downloadPlaylistTracks = useCallback(
    (spotifyId: string, trackIds?: string[]) =>
      playlistMutation.mutate(
        trackIds !== undefined
          ? { spotify_id: spotifyId, track_ids: trackIds }
          : { spotify_id: spotifyId },
      ),
    [playlistMutation],
  );

  const downloadAlbumTracks = useCallback(
    (spotifyId: string, trackIds?: string[]) =>
      albumMutation.mutate(
        trackIds !== undefined
          ? { spotify_id: spotifyId, track_ids: trackIds }
          : { spotify_id: spotifyId },
      ),
    [albumMutation],
  );

  const reset = useCallback(() => {
    downloadedJobIdRef.current = null;
    cancelledJobIdRef.current = null;
    setIsExpired(false);
    setExpiryDeadlineMs(null);
    setJobId(null);
    setJob(null);
    trackMutation.reset();
    playlistMutation.reset();
    albumMutation.reset();
  }, [trackMutation, playlistMutation, albumMutation]);

  const fileUrl =
    jobId && job?.status === "completed" && !isExpired
      ? getDownloadFileUrl(jobId)
      : null;

  return {
    job,
    fileUrl,
    isExpired,
    onManualSave,
    download,
    downloadPlaylist: downloadPlaylistTracks,
    downloadAlbum: downloadAlbumTracks,
    reset,
    isPending:
      trackMutation.isPending ||
      playlistMutation.isPending ||
      albumMutation.isPending,
  };
}
