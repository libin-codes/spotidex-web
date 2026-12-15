import type { PlaylistSearchResult } from "@/api/types";
import { cn } from "@/lib/utils";
import { ChevronRight } from "lucide-react";

type PlaylistResultItemProps = {
  playlist: PlaylistSearchResult;
  onClick: () => void;
  isFirst?: boolean;
};

export function PlaylistResultItem({
  playlist,
  onClick,
  isFirst = false,
}: PlaylistResultItemProps) {
  const songCount = `${playlist.total_tracks} ${playlist.total_tracks === 1 ? "song" : "songs"}`;

  return (
    <button
      type="button"
      onClick={onClick}
      className={cn(
        "flex min-h-[68px] w-full items-center gap-3 p-3 text-left transition-colors duration-150 cursor-pointer",
        "hover:bg-foreground/[0.04] active:bg-foreground/[0.08] dark:hover:bg-white/[0.055] dark:active:bg-white/[0.1]",
        !isFirst && "lg-inset-divider"
      )}
    >
      <img
        src={playlist.cover_url}
        alt=""
        loading="lazy"
        className="size-11 shrink-0 rounded-[12px] bg-secondary object-cover ring-1 ring-black/6 dark:ring-white/10"
      />
      <div className="min-w-0 flex-1">
        <p className="truncate text-[15px] font-semibold tracking-[-0.015em] leading-[1.25] text-foreground">
          {playlist.name}
        </p>
        <p className="tabular mt-0.5 flex items-center gap-1.5 text-[13px] text-muted-foreground">
          {playlist.creator && (
            <>
              <span className="truncate">{playlist.creator}</span>
              <span aria-hidden="true" className="shrink-0 opacity-60">
                ·
              </span>
            </>
          )}
          <span className="shrink-0 font-medium text-primary-soft-foreground">
            {songCount}
          </span>
        </p>
      </div>
      <ChevronRight
        className="size-4 shrink-0 text-muted-foreground opacity-55"
        strokeWidth={2.1}
        aria-hidden="true"
      />
    </button>
  );
}
