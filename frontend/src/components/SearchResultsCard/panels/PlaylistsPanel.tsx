import type { PlaylistSearchResult } from "@/api/types";
import type { SpotifyResource } from "@/components/types";
import { PlaylistResultItem } from "../items/PlaylistResultItem";
import { EmptyResult } from "../EmptyResult";

type PlaylistsPanelProps = {
  playlists: PlaylistSearchResult[];
  onSelect: (resource: SpotifyResource) => void;
  isActive?: boolean;
};

export function PlaylistsPanel({
  playlists,
  onSelect,
  isActive = false,
}: PlaylistsPanelProps) {
  return (
    <div
      id="spotidex-panel-playlists"
      aria-labelledby="spotidex-tab-playlists"
      inert={!isActive}
      className="h-full w-full shrink-0 snap-start snap-always overflow-y-auto"
      role="tabpanel"
    >
      <div className="flex min-h-full flex-col pb-4">
        {playlists.map((playlist, index) => (
          <PlaylistResultItem
            key={playlist.spotify_id}
            playlist={playlist}
            isFirst={index === 0}
            onClick={() =>
              onSelect({ type: "playlist", id: playlist.spotify_id })
            }
          />
        ))}
        {playlists.length === 0 && <EmptyResult message="No playlists found" />}
      </div>
    </div>
  );
}
