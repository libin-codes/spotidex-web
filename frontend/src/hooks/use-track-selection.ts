import { useCallback, useMemo, useState } from "react";
import type { TrackModel } from "@/api/types";

export function dedupeTracksById(tracks: TrackModel[]): TrackModel[] {
  const seen = new Set<string>();
  const unique: TrackModel[] = [];
  for (const track of tracks) {
    if (!seen.has(track.spotify_id)) {
      seen.add(track.spotify_id);
      unique.push(track);
    }
  }
  return unique;
}

export function useTrackSelection(ids: string[]) {
  const uniqueIds = useMemo(() => Array.from(new Set(ids)), [ids]);

  const [selectedIds, setSelectedIds] = useState(
    () => new Set(uniqueIds),
  );

  const toggle = useCallback((id: string) => {
    setSelectedIds((prev) => {
      const next = new Set(prev);

      if (next.has(id)) {
        next.delete(id);
      } else {
        next.add(id);
      }

      return next;
    });
  }, []);

  const toggleAll = useCallback(() => {
    setSelectedIds((prev) =>
      prev.size === uniqueIds.length ? new Set<string>() : new Set(uniqueIds),
    );
  }, [uniqueIds]);

  const selectedTrackIds = useMemo(
    () => uniqueIds.filter((id) => selectedIds.has(id)),
    [uniqueIds, selectedIds],
  );

  return {
    selectedIds,
    selectedTrackIds,
    selectedCount: selectedTrackIds.length,
    isAllSelected:
      uniqueIds.length > 0 && selectedTrackIds.length === uniqueIds.length,
    toggle,
    toggleAll,
  };
}
