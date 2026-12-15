import { useDownload } from "@/hooks/use-download";
import { useTrackSelection } from "@/hooks/use-track-selection";
import { useCallback, useEffect } from "react";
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
  const { selectedIds, selectedCount, isAllSelected, toggle, toggleAll } =
    useTrackSelection(playlist.tracks.map((t) => t.spotify_id));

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
    const selectedTrackIds: string[] = [];
    const seen = new Set<string>();
    for (const track of playlist.tracks) {
      if (selectedIds.has(track.spotify_id) && !seen.has(track.spotify_id)) {
        seen.add(track.spotify_id);
        selectedTrackIds.push(track.spotify_id);
      }
    }
    downloadPlaylist(playlist.spotify_id, selectedTrackIds);
  }, [playlist.spotify_id, playlist.tracks, selectedIds, downloadPlaylist]);

  return (
    <div className="flex min-h-0 flex-1 flex-col gap-3">
      <TrackContainerHeader
        title={playlist.name}
        subtitle={playlist.creator}
        cover_url={playlist.cover_url}
        totalTracks={playlist.length}
        durationSeconds={playlist.duration_seconds}
        kindLabel="Playlist"
      />
      <TrackItemList
        tracks={playlist.tracks}
        onToggle={toggle}
        selectedIds={selectedIds}
        selectedCount={selectedCount}
        totalTracks={playlist.length}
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
