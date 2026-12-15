import {
  useCallback,
  useEffect,
  useState,
  useSyncExternalStore,
} from "react";
import { toast } from "sonner";
import type { DownloadJobRequest, DownloadTransport } from "@/api/transport";
import { useSpotidexTransport } from "@/contexts/transport-context";
import {
  createDownloadJobSession,
  type DownloadSessionNotice,
  type DownloadSessionSnapshot,
  type ReadyArtifactEvent,
} from "@/lib/download-job-session";

export interface UseDownloadOptions {
  transport?: DownloadTransport;
  triggerFileDownload?: (artifact: ReadyArtifactEvent) => void;
}

export interface UseDownloadResult extends DownloadSessionSnapshot {
  session: DownloadSessionSnapshot;
  start: (request: DownloadJobRequest) => void;
  startTrack: (spotifyId: string) => void;
  startPlaylist: (spotifyId: string, trackIds?: string[]) => void;
  startAlbum: (spotifyId: string, trackIds?: string[]) => void;
  markArtifactSaved: () => void;
  reset: () => void;
}

function triggerNativeFileDownload(artifact: ReadyArtifactEvent): void {
  const anchor = document.createElement("a");
  anchor.href = artifact.fileUrl;
  if (artifact.filename) {
    anchor.download = artifact.filename;
  }
  anchor.rel = "noopener";
  anchor.style.display = "none";
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
}

function dispatchNoticeToast(notice: DownloadSessionNotice): void {
  switch (notice.tone) {
    case "success":
      toast.success(notice.message);
      break;
    case "info":
      toast.info(notice.message);
      break;
    case "error":
      toast.error(notice.message);
      break;
  }
}

export function useDownload(
  options: UseDownloadOptions = {},
): UseDownloadResult {
  const contextTransport = useSpotidexTransport();
  const activeTransport = options.transport ?? contextTransport;
  const triggerDownload =
    options.triggerFileDownload ?? triggerNativeFileDownload;

  const [controller] = useState(() =>
    createDownloadJobSession({
      transport: activeTransport,
    }),
  );

  const snapshot = useSyncExternalStore(
    useCallback((listener) => controller.subscribe(listener), [controller]),
    useCallback(() => controller.getSnapshot(), [controller]),
  );

  useEffect(() => {
    return controller.subscribeEvents({
      onArtifactReady: triggerDownload,
      onNotice: dispatchNoticeToast,
    });
  }, [controller, triggerDownload]);

  useEffect(() => {
    return () => {
      controller.reset();
    };
  }, [controller]);

  const start = useCallback(
    (request: DownloadJobRequest) => {
      void controller.start(request);
    },
    [controller],
  );

  const startTrack = useCallback(
    (spotifyId: string) => {
      void controller.start({ kind: "track", spotifyId });
    },
    [controller],
  );

  const startPlaylist = useCallback(
    (spotifyId: string, trackIds?: string[]) => {
      void controller.start(
        trackIds !== undefined
          ? { kind: "playlist", spotifyId, trackIds }
          : { kind: "playlist", spotifyId },
      );
    },
    [controller],
  );

  const startAlbum = useCallback(
    (spotifyId: string, trackIds?: string[]) => {
      void controller.start(
        trackIds !== undefined
          ? { kind: "album", spotifyId, trackIds }
          : { kind: "album", spotifyId },
      );
    },
    [controller],
  );

  const markArtifactSaved = useCallback(() => {
    controller.markArtifactSaved();
  }, [controller]);

  const reset = useCallback(() => {
    controller.reset();
  }, [controller]);

  return {
    ...snapshot,
    session: snapshot,
    start,
    startTrack,
    startPlaylist,
    startAlbum,
    markArtifactSaved,
    reset,
  };
}
