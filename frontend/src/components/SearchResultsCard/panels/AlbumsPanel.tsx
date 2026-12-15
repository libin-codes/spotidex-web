import type { AlbumSearchResult } from "@/api/types";
import type { SpotifyResource } from "@/components/types";
import { AlbumResultItem } from "../items/AlbumResultItem";
import { EmptyResult } from "../EmptyResult";

type AlbumsPanelProps = {
  albums: AlbumSearchResult[];
  onSelect: (resource: SpotifyResource) => void;
  isActive?: boolean;
};

export function AlbumsPanel({
  albums,
  onSelect,
  isActive = false,
}: AlbumsPanelProps) {
  return (
    <div
      id="spotidex-panel-albums"
      aria-labelledby="spotidex-tab-albums"
      inert={!isActive}
      className="h-full w-full shrink-0 snap-start snap-always overflow-y-auto"
      role="tabpanel"
    >
      <div className="flex min-h-full flex-col pb-4">
        {albums.map((album, index) => (
          <AlbumResultItem
            key={album.spotify_id}
            album={album}
            isFirst={index === 0}
            onClick={() => onSelect({ type: "album", id: album.spotify_id })}
          />
        ))}
        {albums.length === 0 && <EmptyResult message="No albums found" />}
      </div>
    </div>
  );
}
