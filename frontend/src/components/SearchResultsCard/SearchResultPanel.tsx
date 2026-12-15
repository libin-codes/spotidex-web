import { SearchX } from "lucide-react";
import type { SpotifyResource } from "@/components/types";
import type { SearchTabDescriptor } from "./search-tabs";
import { SearchResultRow, type SearchResultEntry } from "./SearchResultRow";

type SearchResultPanelProps = {
  tab: SearchTabDescriptor;
  entries: readonly SearchResultEntry[];
  onSelect: (resource: SpotifyResource) => void;
  isActive: boolean;
};

export function SearchResultPanel({
  tab,
  entries,
  onSelect,
  isActive,
}: SearchResultPanelProps) {
  return (
    <div
      id={tab.panelId}
      aria-labelledby={tab.tabId}
      inert={!isActive}
      className="h-full w-full shrink-0 snap-start snap-always overflow-y-auto"
      role="tabpanel"
    >
      <div className="flex min-h-full flex-col pb-4">
        {entries.map((entry, index) => (
          <SearchResultRow
            key={entry.item.spotify_id}
            entry={entry}
            isFirst={index === 0}
            onSelect={onSelect}
          />
        ))}
        {entries.length === 0 && (
          <div className="flex flex-1 flex-col items-center justify-center gap-2.5 p-8 text-center">
            <span className="inline-flex size-12 items-center justify-center rounded-full bg-secondary text-muted-foreground ring-1 ring-inset ring-border">
              <SearchX className="size-5" strokeWidth={1.9} aria-hidden="true" />
            </span>
            <p className="text-[15px] font-semibold text-foreground">
              {tab.emptyMessage}
            </p>
            <p className="text-[13.5px] text-muted-foreground">
              Try another keyword or paste a direct Spotify link below.
            </p>
          </div>
        )}
      </div>
    </div>
  );
}
