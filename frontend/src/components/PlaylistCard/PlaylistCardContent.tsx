import { useDownload } from "@/hooks/use-download";
import {
  dedupeTracksById,
  useTrackSelection,
} from "@/hooks/use-track-selection";
import { useCallback, useEffect, useMemo } from "react";
import TrackContainerHeader from "../TrackContainer/TrackContainerHeader";
import TrackItemList from "../TrackContainer/TrackItemList";
import TrackContainerFooter from "../TrackContainer/TrackContainerFooter";
import type { PlaylistModel } from "@/api/types";

export default function PlaylistCardContent({
  playlist,
  onDownloadingChange,
}: {
  playlist: PlaylistModel;
  onDownloadingChange?: (isDownloading: boolean) => void;
}) {
  const uniqueTracks = useMemo(
    () => dedupeTracksById(playlist.tracks),
    [playlist.tracks],
  );
  const trackIds = useMemo(
    () => uniqueTracks.map((t) => t.spotify_id),
    [uniqueTracks],
  );
  const totalDurationSeconds = useMemo(
    () => uniqueTracks.reduce((sum, t) => sum + t.duration_seconds, 0),
    [uniqueTracks],
  );

  const {
    selectedIds,
    selectedTrackIds,
    selectedCount,
    isAllSelected,
    toggle,
    toggleAll,
  } = useTrackSelection(trackIds);

  const { job, fileUrl, isExpired, onManualSave, downloadPlaylist, reset, isPending } =
    useDownload();

  const isDownloading =
    isPending ||
    job?.status === "downloading" ||
    job?.status === "pending" ||
    job?.status === "packaging";

  useEffect(() => {
    onDownloadingChange?.(isDownloading);
  }, [isDownloading, onDownloadingChange]);

  const handleDownload = useCallback(() => {
    downloadPlaylist(playlist.spotify_id, selectedTrackIds);
  }, [playlist.spotify_id, selectedTrackIds, downloadPlaylist]);

  return (
    <div className="flex min-h-0 flex-1 flex-col gap-3">
      <TrackContainerHeader
        title={playlist.name}
        subtitle={playlist.creator}
        cover_url={playlist.cover_url}
        totalTracks={uniqueTracks.length}
        durationSeconds={totalDurationSeconds}
        kindLabel="Playlist"
      />
      <TrackItemList
        tracks={uniqueTracks}
        onToggle={toggle}
        selectedIds={selectedIds}
        selectedCount={selectedCount}
        totalTracks={uniqueTracks.length}
        isAllSelected={isAllSelected}
        onToggleAll={toggleAll}
        job={job}
      />
      <TrackContainerFooter
        job={job}
        isPending={isPending}
        fileUrl={fileUrl}
        isExpired={isExpired}
        onDownloadClick={handleDownload}
        onManualSave={onManualSave}
        onReset={reset}
        selectedCount={selectedCount}
        coverUrl={playlist.cover_url}
      />
    </div>
  );
}
