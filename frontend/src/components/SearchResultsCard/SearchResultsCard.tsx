import { useEffect, useMemo } from "react";
import { ResourceErrorCard } from "@/components/ResourceErrorCard";
import { Tabs } from "../ui/tabs";
import type { SpotifyResource } from "../types";
import { useSearch } from "@/hooks/use-search";
import { useSwipeTabs } from "@/hooks/use-swipe-tabs";
import {
  SEARCH_TABS,
  SEARCH_TAB_IDS,
  type SearchTab,
} from "./search-tabs";
import { SearchResultPanel } from "./SearchResultPanel";
import type { SearchResultEntry } from "./SearchResultRow";
import { SearchResultsCardSkeleton } from "./SearchResultsCardSkeleton";
import { SearchResultsHeader } from "./SearchResultsHeader";

type SearchResultsCardProps = {
  query: string;
  onSelect: (resource: SpotifyResource) => void;
  onLoadingChange?: (isLoading: boolean) => void;
};

export default function SearchResultsCard({
  query,
  onSelect,
  onLoadingChange,
}: SearchResultsCardProps) {
  const { data: results, isLoading, isError, refetch } = useSearch(query);

  const { activeTab, handleTabChange, containerRef, containerProps } =
    useSwipeTabs({
      tabs: SEARCH_TAB_IDS,
      defaultTab: "tracks",
    });

  useEffect(() => {
    onLoadingChange?.(isLoading);
  }, [isLoading, onLoadingChange]);

  const panelEntries = useMemo<Record<SearchTab, SearchResultEntry[]>>(
    () => ({
      tracks: (results?.tracks ?? []).map((item) => ({ kind: "track", item })),
      playlists: (results?.playlists ?? []).map((item) => ({
        kind: "playlist",
        item,
      })),
      albums: (results?.albums ?? []).map((item) => ({ kind: "album", item })),
    }),
    [results],
  );

  if (isLoading) {
    return <SearchResultsCardSkeleton />;
  }

  if (isError) {
    return (
      <ResourceErrorCard
        title="Search couldn't finish"
        description={`Spotify metadata didn't respond for \u201c${query}\u201d.`}
        onRetry={() => void refetch()}
      />
    );
  }

  const counts: Record<SearchTab, number> = {
    tracks: panelEntries.tracks.length,
    playlists: panelEntries.playlists.length,
    albums: panelEntries.albums.length,
  };
  const totalCount = counts.tracks + counts.playlists + counts.albums;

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
        counts={counts}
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
            {SEARCH_TABS.map((tab) => (
              <SearchResultPanel
                key={tab.id}
                tab={tab}
                entries={panelEntries[tab.id]}
                onSelect={onSelect}
                isActive={activeTab === tab.id}
              />
            ))}
          </div>
        </section>
      </div>
    </Tabs>
  );
}
