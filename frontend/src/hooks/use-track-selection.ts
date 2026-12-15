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

export function useTrackSelection(trackIds: readonly string[]) {
  const [selectedIds, setSelectedIds] = useState(() => new Set(trackIds));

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
      trackIds.length > 0 && trackIds.every((id) => prev.has(id))
        ? new Set<string>()
        : new Set(trackIds),
    );
  }, [trackIds]);

  const selectedTrackIds = useMemo(
    () => trackIds.filter((id) => selectedIds.has(id)),
    [trackIds, selectedIds],
  );

  return {
    selectedIds,
    selectedTrackIds,
    selectedCount: selectedTrackIds.length,
    toggle,
    toggleAll,
  };
}
