import { motion } from "motion/react";
import { TabsList, TabsTrigger } from "../ui/tabs";
import { LIQUID_TAB_SLIDE } from "@/lib/motion";

type SearchTab = "tracks" | "playlists" | "albums";

type SearchResultsHeaderProps = {
  query: string;
  activeTab: SearchTab;
  totalCount: number;
  tracksCount: number;
  playlistsCount: number;
  albumsCount: number;
};

const TAB_ITEMS: { value: SearchTab; label: string }[] = [
  { value: "tracks", label: "Tracks" },
  { value: "playlists", label: "Playlists" },
  { value: "albums", label: "Albums" },
];

export function SearchResultsHeader({
  query,
  activeTab,
  totalCount,
  tracksCount,
  playlistsCount,
  albumsCount,
}: SearchResultsHeaderProps) {
  const counts: Record<SearchTab, number> = {
    tracks: tracksCount,
    playlists: playlistsCount,
    albums: albumsCount,
  };

  return (
    <div className="flex shrink-0 flex-col gap-2.5">
      <div className="flex items-baseline justify-between gap-3 px-1.5">
        <h2 className="truncate text-[22px] font-extrabold tracking-[-0.025em] text-foreground">
          &ldquo;{query}&rdquo;
        </h2>
        <span className="tabular shrink-0 rounded-full bg-primary-soft px-2.5 py-0.5 text-[12.5px] font-semibold text-primary-soft-foreground">
          {totalCount} {totalCount === 1 ? "result" : "results"}
        </span>
      </div>

      <TabsList className="lg-segmented-track relative grid h-[52px] w-full grid-cols-3 items-stretch rounded-full bg-transparent p-1 text-muted-foreground">
        {TAB_ITEMS.map(({ value, label }) => {
          const isActive = activeTab === value;
          return (
            <TabsTrigger
              key={value}
              id={`spotidex-tab-${value}`}
              aria-controls={`spotidex-panel-${value}`}
              value={value}
              className="tabular relative z-10 flex h-full w-full items-center justify-center rounded-full bg-transparent px-2 text-[13.5px] font-semibold text-muted-foreground transition-colors duration-200 cursor-pointer hover:text-foreground data-active:text-foreground"
            >
              {isActive && (
                <motion.span
                  layoutId="spotidex-segmented-glass"
                  aria-hidden="true"
                  transition={LIQUID_TAB_SLIDE}
                  className="lg-segmented-thumb pointer-events-none absolute inset-0 -z-10 overflow-hidden rounded-full"
                />
              )}
              <span className="relative z-10">{label}</span>
              <span className="relative z-10 text-[12px] font-semibold">
                {counts[value]}
              </span>
            </TabsTrigger>
          );
        })}
      </TabsList>
    </div>
  );
}
