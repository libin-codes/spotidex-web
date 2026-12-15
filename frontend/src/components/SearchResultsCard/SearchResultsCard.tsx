import { useEffect } from "react";
import { AlertCircle, RotateCcw } from "lucide-react";
import { Tabs } from "../ui/tabs";
import type { SpotifyResource } from "../types";
import { useSearch } from "@/hooks/use-search";
import { useSwipeTabs } from "@/hooks/use-swipe-tabs";
import { SearchResultsCardSkeleton } from "./SearchResultsCardSkeleton";
import { SearchResultsHeader } from "./SearchResultsHeader";
import { TracksPanel } from "./panels/TracksPanel";
import { PlaylistsPanel } from "./panels/PlaylistsPanel";
import { AlbumsPanel } from "./panels/AlbumsPanel";

type SearchResultsCardProps = {
  query: string;
  onSelect: (resource: SpotifyResource) => void;
  onLoadingChange?: (isLoading: boolean) => void;
};

const TABS = ["tracks", "playlists", "albums"] as const;

export default function SearchResultsCard({
  query,
  onSelect,
  onLoadingChange,
}: SearchResultsCardProps) {
  const {
    data: results = { tracks: [], playlists: [], albums: [] },
    isLoading,
    isError,
    refetch,
  } = useSearch(query);

  const { activeTab, handleTabChange, containerRef, containerProps } =
    useSwipeTabs({
      tabs: TABS,
      defaultTab: "tracks",
    });

  useEffect(() => {
    onLoadingChange?.(isLoading);
  }, [isLoading, onLoadingChange]);

  if (isLoading) {
    return <SearchResultsCardSkeleton />;
  }

  if (isError) {
    return (
      <div className="my-auto mx-auto w-full max-w-[420px]">
        <div className="lg-surface flex flex-col items-center gap-3 p-6 text-center">
          <span className="inline-flex size-12 items-center justify-center rounded-full bg-destructive-soft text-destructive">
            <AlertCircle className="size-6" aria-hidden="true" />
          </span>
          <div>
            <h2 className="text-[18px] font-bold tracking-[-0.02em] text-foreground">
              Search couldn&apos;t finish
            </h2>
            <p className="mt-1 text-[14px] text-muted-foreground">
              Spotify metadata didn&apos;t respond for &ldquo;{query}&rdquo;.
            </p>
          </div>
          <button
            type="button"
            onClick={() => void refetch()}
            className="lg-emerald-btn lg-press mt-2 inline-flex h-11 w-full items-center justify-center gap-2 rounded-full text-[14.5px] font-semibold cursor-pointer"
          >
            <RotateCcw className="size-4" aria-hidden="true" />
            Try again
          </button>
        </div>
      </div>
    );
  }

  const tracksCount = results.tracks.length;
  const playlistsCount = results.playlists.length;
  const albumsCount = results.albums.length;
  const totalCount = tracksCount + playlistsCount + albumsCount;

  return (
    <Tabs
      value={activeTab}
      onValueChange={handleTabChange}
      className="flex min-h-0 flex-1 flex-col gap-3"
    >
      <SearchResultsHeader
        query={query}
        activeTab={activeTab}
        totalCount={totalCount}
        tracksCount={tracksCount}
        playlistsCount={playlistsCount}
        albumsCount={albumsCount}
      />

      <div className="flex min-h-0 flex-1 flex-col">
        <section
          aria-label="Search results list"
          className="lg-surface flex min-h-0 flex-1 flex-col overflow-hidden"
        >
          <div
            ref={containerRef}
            {...containerProps}
            className="no-scrollbar flex min-h-0 flex-1 w-full snap-x snap-mandatory overflow-x-auto overflow-y-hidden [mask-image:linear-gradient(to_bottom,black_calc(100%-18px),transparent_100%)]"
            style={{
              scrollSnapType: "x mandatory",
              overscrollBehaviorX: "contain",
              WebkitOverflowScrolling: "touch",
            }}
          >
            <TracksPanel
              tracks={results.tracks}
              onSelect={onSelect}
              isActive={activeTab === "tracks"}
            />
            <PlaylistsPanel
              playlists={results.playlists}
              onSelect={onSelect}
              isActive={activeTab === "playlists"}
            />
            <AlbumsPanel
              albums={results.albums}
              onSelect={onSelect}
              isActive={activeTab === "albums"}
            />
          </div>
        </section>
      </div>
    </Tabs>
  );
}
