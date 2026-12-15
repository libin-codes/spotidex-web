import { AnimatePresence, motion } from "motion/react";
import type { TrackDownloadProgress, TrackModel } from "@/api/types";
import { LIQUID_SNAPPY } from "@/lib/motion";
import { cn, getTrackDurationString } from "@/lib/utils";
import { AlertCircle, Check, Clock, Loader2 } from "lucide-react";

type TrackItemProps = {
  track: TrackModel;
  isSelected: boolean;
  onSelectChange?: (isSelected: boolean) => void;
  trackStatus?: TrackDownloadProgress | "idle";
  isFirst?: boolean;
};

export default function TrackItem({
  track,
  isSelected,
  onSelectChange,
  trackStatus = "idle",
  isFirst = false,
}: TrackItemProps) {
  const status = trackStatus === "idle" ? "idle" : trackStatus.status;
  const percent =
    trackStatus !== "idle"
      ? Math.min(100, Math.max(0, Math.round(trackStatus.percent)))
      : 0;
  const isIdle = status === "idle";
  const artistsText = track.artists.join(", ");

  const subtitleText =
    status === "downloading"
      ? percent >= 97
        ? `${artistsText} · Finalizing MP3…`
        : `${artistsText} · Downloading…`
      : status === "pending"
        ? `${artistsText} · Queued`
        : status === "failed"
          ? `${artistsText} · Couldn't download`
          : artistsText;

  const rowContent = (
    <>
      {status === "downloading" && (
        <motion.span
          aria-hidden="true"
          initial={{ scaleX: 0 }}
          animate={{ scaleX: percent / 100 }}
          transition={{ duration: 0.32, ease: [0.22, 1, 0.36, 1] }}
          className="pointer-events-none absolute inset-0 z-0 origin-left bg-gradient-to-r from-primary/12 via-primary/18 to-primary/24 dark:from-primary/12 dark:via-primary/18 dark:to-primary/24"
        />
      )}

      {isIdle && (
        <span
          aria-hidden="true"
          className={cn(
            "relative z-10 inline-flex size-[22px] shrink-0 items-center justify-center rounded-full border transition-all duration-150",
            isSelected
              ? "border-primary bg-primary text-primary-foreground shadow-[0_2px_8px_-2px_rgba(18,122,59,0.45)]"
              : "border-input bg-background/40"
          )}
        >
          <AnimatePresence initial={false}>
            {isSelected && (
              <motion.span
                key="check"
                initial={{ scale: 0.4, opacity: 0 }}
                animate={{ scale: 1, opacity: 1 }}
                exit={{ scale: 0.4, opacity: 0 }}
                transition={LIQUID_SNAPPY}
                className="inline-flex"
              >
                <Check className="size-3.5" strokeWidth={3} />
              </motion.span>
            )}
          </AnimatePresence>
        </span>
      )}

      <img
        src={track.cover_url}
        alt=""
        loading="lazy"
        className="relative z-10 size-11 shrink-0 rounded-[12px] bg-secondary object-cover ring-1 ring-black/6 dark:ring-white/10"
      />

      <div className="relative z-10 min-w-0 flex-1 text-left">
        <p className="truncate text-[15px] font-semibold tracking-[-0.015em] leading-[1.25] text-foreground">
          {track.name}
        </p>
        <p
          className={cn(
            "mt-0.5 truncate text-[13px]",
            status === "downloading"
              ? "text-foreground/80"
              : "text-muted-foreground"
          )}
        >
          {subtitleText}
        </p>
      </div>

      <div className="tabular relative z-10 shrink-0">
        {status === "idle" && (
          <span className="text-[13px] font-medium text-muted-foreground">
            {getTrackDurationString(track.duration_seconds)}
          </span>
        )}
        {status === "downloading" && (
          <span
            role="progressbar"
            aria-valuenow={percent}
            aria-valuemin={0}
            aria-valuemax={100}
            aria-label={`Downloading ${percent}%`}
            className="inline-flex items-center gap-1.5 text-[13.5px] font-bold tracking-[-0.01em] text-primary-soft-foreground"
          >
            <Loader2
              className="size-3.5 animate-spin text-primary"
              strokeWidth={2.4}
              aria-hidden="true"
            />
            <span>{percent}%</span>
          </span>
        )}
        {status === "pending" && (
          <span
            aria-label="Queued"
            className="inline-flex size-6 items-center justify-center text-status-pending"
          >
            <Clock className="size-[18px]" strokeWidth={2.1} aria-hidden="true" />
          </span>
        )}
        {status === "completed" && (
          <motion.span
            initial={{ scale: 0.5, opacity: 0 }}
            animate={{ scale: 1, opacity: 1 }}
            transition={LIQUID_SNAPPY}
            aria-label="Ready"
            className="inline-flex size-6 items-center justify-center rounded-full bg-status-success-soft text-status-success ring-1 ring-inset ring-status-success/20"
          >
            <Check className="size-3.5" strokeWidth={2.8} aria-hidden="true" />
          </motion.span>
        )}
        {status === "failed" && (
          <span
            aria-label="Failed"
            className="inline-flex size-6 items-center justify-center text-destructive"
          >
            <AlertCircle
              className="size-[18px]"
              strokeWidth={2.1}
              aria-hidden="true"
            />
          </span>
        )}
      </div>
    </>
  );

  const baseClasses = cn(
    "relative flex min-h-[68px] w-full items-center gap-3 overflow-hidden p-3 transition-colors duration-200",
    !isFirst && (isIdle ? "lg-inset-divider-wide" : "lg-inset-divider"),
    status === "downloading" && "bg-primary-soft/15",
    status === "pending" && "bg-status-pending-soft/55",
    status === "completed" && "bg-status-success-soft/35 opacity-85",
    status === "failed" && "bg-destructive-soft/50"
  );

  if (isIdle) {
    return (
      <button
        type="button"
        role="checkbox"
        aria-checked={isSelected}
        onClick={() => onSelectChange?.(!isSelected)}
        className={cn(
          baseClasses,
          "cursor-pointer hover:bg-foreground/[0.04] active:bg-foreground/[0.075] dark:hover:bg-white/[0.055] dark:active:bg-white/[0.095]",
          isSelected && "bg-primary-soft/40 hover:bg-primary-soft/55"
        )}
      >
        {rowContent}
      </button>
    );
  }

  return <div className={baseClasses}>{rowContent}</div>;
}
