import type { TrackModel } from "@/api/types";
import { cn, getTrackDurationString } from "@/lib/utils";
import { ChevronRight } from "lucide-react";

type TrackResultItemProps = {
  track: TrackModel;
  onClick: () => void;
  isFirst?: boolean;
};

export function TrackResultItem({
  track,
  onClick,
  isFirst = false,
}: TrackResultItemProps) {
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
        src={track.cover_url}
        alt=""
        loading="lazy"
        className="size-11 shrink-0 rounded-[12px] bg-secondary object-cover ring-1 ring-black/6 dark:ring-white/10"
      />
      <div className="min-w-0 flex-1">
        <p className="truncate text-[15px] font-semibold tracking-[-0.015em] leading-[1.25] text-foreground">
          {track.name}
        </p>
        <p className="mt-0.5 truncate text-[13px] text-muted-foreground">
          {track.artists.join(", ")}
        </p>
      </div>
      <div className="tabular flex shrink-0 items-center gap-1.5 text-[13px] font-medium text-muted-foreground">
        <span>{getTrackDurationString(track.duration_seconds)}</span>
        <ChevronRight className="size-4 opacity-55" strokeWidth={2.1} aria-hidden="true" />
      </div>
    </button>
  );
}
