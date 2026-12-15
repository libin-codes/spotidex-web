import { ChevronRight } from "lucide-react";
import type {
  AlbumSearchResult,
  PlaylistSearchResult,
  TrackModel,
} from "@/api/types";
import type { SpotifyResource } from "@/components/types";
import { cn, getTrackDurationString } from "@/lib/utils";

export type SearchResultEntry =
  | { kind: "track"; item: TrackModel }
  | { kind: "playlist"; item: PlaylistSearchResult }
  | { kind: "album"; item: AlbumSearchResult };

type SearchResultRowProps = {
  entry: SearchResultEntry;
  onSelect: (resource: SpotifyResource) => void;
  isFirst?: boolean;
};

function formatSongCount(totalTracks: number): string {
  return `${totalTracks} ${totalTracks === 1 ? "song" : "songs"}`;
}

export function SearchResultRow({
  entry,
  onSelect,
  isFirst = false,
}: SearchResultRowProps) {
  const { kind, item } = entry;
  const subtitle =
    kind === "playlist" ? item.creator : item.artists.join(", ");
  const songCount =
    kind === "track" ? null : formatSongCount(item.total_tracks);
  const durationLabel =
    kind === "track" ? getTrackDurationString(item.duration_seconds) : null;

  return (
    <button
      type="button"
      onClick={() => onSelect({ type: kind, id: item.spotify_id })}
      className={cn(
        "flex min-h-[68px] w-full items-center gap-3 p-3 text-left transition-colors duration-150 cursor-pointer",
        "hover:bg-foreground/[0.04] active:bg-foreground/[0.08] dark:hover:bg-white/[0.055] dark:active:bg-white/[0.1]",
        !isFirst && "lg-inset-divider",
      )}
    >
      <img
        src={item.cover_url}
        alt=""
        loading="lazy"
        className="size-11 shrink-0 rounded-[12px] bg-secondary object-cover ring-1 ring-black/6 dark:ring-white/10"
      />

      <div className="min-w-0 flex-1">
        <p className="truncate text-[15px] font-semibold tracking-[-0.015em] leading-[1.25] text-foreground">
          {item.name}
        </p>
        {songCount ? (
          <p className="tabular mt-0.5 flex items-center gap-1.5 text-[13px] text-muted-foreground">
            {subtitle && (
              <>
                <span className="truncate">{subtitle}</span>
                <span aria-hidden="true" className="shrink-0 opacity-60">
                  ·
                </span>
              </>
            )}
            <span className="shrink-0 font-medium text-primary-soft-foreground">
              {songCount}
            </span>
          </p>
        ) : (
          <p className="mt-0.5 truncate text-[13px] text-muted-foreground">
            {subtitle}
          </p>
        )}
      </div>

      {durationLabel ? (
        <div className="tabular flex shrink-0 items-center gap-1.5 text-[13px] font-medium text-muted-foreground">
          <span>{durationLabel}</span>
          <ChevronRight
            className="size-4 opacity-55"
            strokeWidth={2.1}
            aria-hidden="true"
          />
        </div>
      ) : (
        <ChevronRight
          className="size-4 shrink-0 text-muted-foreground opacity-55"
          strokeWidth={2.1}
          aria-hidden="true"
        />
      )}
    </button>
  );
}
