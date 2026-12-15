import type { TrackModel } from "@/api/types";
import type { SpotifyResource } from "@/components/types";
import { TrackResultItem } from "../items/TrackResultItem";
import { EmptyResult } from "../EmptyResult";

type TracksPanelProps = {
  tracks: TrackModel[];
  onSelect: (resource: SpotifyResource) => void;
  isActive?: boolean;
};

export function TracksPanel({
  tracks,
  onSelect,
  isActive = true,
}: TracksPanelProps) {
  return (
    <div
      id="spotidex-panel-tracks"
      aria-labelledby="spotidex-tab-tracks"
      inert={!isActive}
      className="h-full w-full shrink-0 snap-start snap-always overflow-y-auto"
      role="tabpanel"
    >
      <div className="flex min-h-full flex-col pb-4">
        {tracks.map((track, index) => (
          <TrackResultItem
            key={track.spotify_id}
            track={track}
            isFirst={index === 0}
            onClick={() => onSelect({ type: "track", id: track.spotify_id })}
          />
        ))}
        {tracks.length === 0 && <EmptyResult message="No tracks found" />}
      </div>
    </div>
  );
}
