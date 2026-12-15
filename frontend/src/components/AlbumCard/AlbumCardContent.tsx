import { useDownload } from "@/hooks/use-download";
import { useTrackSelection } from "@/hooks/use-track-selection";
import { useCallback, useEffect } from "react";
import TrackContainerHeader from "../TrackContainer/TrackContainerHeader";
import TrackItemList from "../TrackContainer/TrackItemList";
import TrackContainerFooter from "../TrackContainer/TrackContainerFooter";
import type { AlbumModel } from "@/api/types";

export default function AlbumCardContent({
  album,
  onDownloadingChange,
}: {
  album: AlbumModel;
  onDownloadingChange?: (isDownloading: boolean) => void;
}) {
  const { selectedIds, selectedCount, isAllSelected, toggle, toggleAll } =
    useTrackSelection(album.tracks.map((t) => t.spotify_id));

  const { job, fileUrl, isExpired, onManualSave, downloadAlbum, reset, isPending } =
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
    for (const track of album.tracks) {
      if (selectedIds.has(track.spotify_id) && !seen.has(track.spotify_id)) {
        seen.add(track.spotify_id);
        selectedTrackIds.push(track.spotify_id);
      }
    }
    downloadAlbum(album.spotify_id, selectedTrackIds);
  }, [album.spotify_id, album.tracks, selectedIds, downloadAlbum]);

  return (
    <div className="flex min-h-0 flex-1 flex-col gap-3">
      <TrackContainerHeader
        title={album.name}
        subtitle={album.artists.join(", ")}
        cover_url={album.cover_url}
        totalTracks={album.length}
        durationSeconds={album.duration_seconds}
        kindLabel="Album"
      />
      <TrackItemList
        tracks={album.tracks}
        onToggle={toggle}
        selectedIds={selectedIds}
        selectedCount={selectedCount}
        totalTracks={album.length}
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
        coverUrl={album.cover_url}
      />
    </div>
  );
}
