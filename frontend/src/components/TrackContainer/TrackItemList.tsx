import { useMemo } from "react";
import { AnimatePresence, motion } from "motion/react";
import { AlertCircle, Check, Clock, Minus } from "lucide-react";
import TrackItem from "./TrackItem";
import {
  IDLE_DOWNLOAD_SNAPSHOT,
  type DownloadSessionSnapshot,
} from "@/lib/download-job-session";
import { LIQUID_SNAPPY } from "@/lib/motion";
import { cn } from "@/lib/utils";
import type { TrackDownloadProgress, TrackModel } from "@/api/types";

const STATUS_ORDER: Record<string, number> = {
  downloading: 0,
  pending: 1,
  failed: 2,
  completed: 3,
};

function makeQueuedTrackProgress(track: TrackModel): TrackDownloadProgress {
  return {
    spotify_id: track.spotify_id,
    name: track.name,
    artists: track.artists,
    status: "pending",
    percent: 0,
    error: null,
    duration_seconds: track.duration_seconds,
  };
}

type TrackItemListProps = {
  tracks: readonly TrackModel[];
  selectedIds: ReadonlySet<string>;
  onToggle: (id: string) => void;
  onToggleAll: () => void;
  session?: DownloadSessionSnapshot;
};

export default function TrackItemList({
  tracks,
  selectedIds,
  onToggle,
  onToggleAll,
  session = IDLE_DOWNLOAD_SNAPSHOT,
}: TrackItemListProps) {
  const { isActive: isJobActive, job } = session;
  const jobTracks = isJobActive ? job?.tracks : undefined;

  const trackStatusMap = useMemo(() => {
    const map = new Map<string, TrackDownloadProgress>();
    for (const t of jobTracks ?? []) map.set(t.spotify_id, t);
    return map;
  }, [jobTracks]);

  const totalTracks = tracks.length;

  const selectedCount = useMemo(
    () =>
      tracks.reduce(
        (count, track) => count + (selectedIds.has(track.spotify_id) ? 1 : 0),
        0,
      ),
    [tracks, selectedIds],
  );

  const isAllSelected = totalTracks > 0 && selectedCount === totalTracks;

  const visibleTracks = useMemo(() => {
    return isJobActive
      ? tracks.filter((track) => selectedIds.has(track.spotify_id))
      : tracks;
  }, [tracks, isJobActive, selectedIds]);

  const sortedTracks = useMemo(() => {
    return [...visibleTracks].sort((a, b) => {
      const aStatus =
        trackStatusMap.get(a.spotify_id)?.status ??
        (isJobActive ? "pending" : "idle");
      const bStatus =
        trackStatusMap.get(b.spotify_id)?.status ??
        (isJobActive ? "pending" : "idle");
      return (STATUS_ORDER[aStatus] ?? 4) - (STATUS_ORDER[bStatus] ?? 4);
    });
  }, [visibleTracks, trackStatusMap, isJobActive]);

  const pendingCount = useMemo(() => {
    if (!isJobActive) return 0;
    if (!job) return selectedCount;
    return job.tracks.filter((t) => t.status === "pending").length;
  }, [isJobActive, job, selectedCount]);

  const activeTotalCount = job ? session.totalCount : selectedCount;

  return (
    <section
      aria-label="Tracklist"
      className="lg-surface flex min-h-0 flex-1 flex-col overflow-hidden"
    >
      {isJobActive ? (
        <div className="tabular flex shrink-0 flex-wrap items-center justify-between gap-2 border-b border-separator px-3 py-2.5 text-[12.5px] font-semibold">
          <div className="flex items-center gap-3.5">
            <span className="inline-flex items-center gap-1.5 text-status-success">
              <Check className="size-3.5" strokeWidth={2.6} aria-hidden="true" />
              {session.completedCount} Ready
            </span>
            <span className="inline-flex items-center gap-1.5 text-status-pending">
              <Clock className="size-3.5" strokeWidth={2.2} aria-hidden="true" />
              {pendingCount} Queued
            </span>
            {session.failedCount > 0 && (
              <span className="inline-flex items-center gap-1.5 text-destructive">
                <AlertCircle className="size-3.5" strokeWidth={2.2} aria-hidden="true" />
                {session.failedCount} Failed
              </span>
            )}
          </div>
          <span className="text-muted-foreground">
            {activeTotalCount} {activeTotalCount === 1 ? "track" : "tracks"}
          </span>
        </div>
      ) : (
        <div className="flex shrink-0 items-center justify-between border-b border-separator px-3 py-1">
          <button
            type="button"
            role="checkbox"
            aria-checked={
              isAllSelected ? true : selectedCount > 0 ? "mixed" : false
            }
            onClick={onToggleAll}
            className="lg-press inline-flex min-h-11 items-center gap-2.5 pr-2 text-[13.5px] font-semibold text-foreground cursor-pointer"
          >
            <span
              aria-hidden="true"
              className={cn(
                "inline-flex size-5 items-center justify-center rounded-full border transition-all duration-150",
                isAllSelected || selectedCount > 0
                  ? "border-primary bg-primary text-primary-foreground shadow-[0_2px_8px_-2px_rgba(18,122,59,0.45)]"
                  : "border-input bg-background/40",
              )}
            >
              <AnimatePresence mode="wait" initial={false}>
                {isAllSelected ? (
                  <motion.span
                    key="check-all"
                    initial={{ scale: 0.4, opacity: 0 }}
                    animate={{ scale: 1, opacity: 1 }}
                    exit={{ scale: 0.4, opacity: 0 }}
                    transition={LIQUID_SNAPPY}
                    className="inline-flex"
                  >
                    <Check className="size-3" strokeWidth={3} />
                  </motion.span>
                ) : selectedCount > 0 ? (
                  <motion.span
                    key="mixed-all"
                    initial={{ scale: 0.4, opacity: 0 }}
                    animate={{ scale: 1, opacity: 1 }}
                    exit={{ scale: 0.4, opacity: 0 }}
                    transition={LIQUID_SNAPPY}
                    className="inline-flex"
                  >
                    <Minus className="size-3" strokeWidth={3} />
                  </motion.span>
                ) : null}
              </AnimatePresence>
            </span>
            <span>{isAllSelected ? "Deselect all" : "Select all"}</span>
          </button>

          <span className="tabular rounded-full bg-primary-soft px-2.5 py-1 text-[12px] font-bold text-primary-soft-foreground ring-1 ring-inset ring-primary/14">
            {selectedCount} of {totalTracks}
          </span>
        </div>
      )}

      <div className="relative min-h-0 flex-1 overflow-y-auto [mask-image:linear-gradient(to_bottom,black_calc(100%-18px),transparent_100%)]">
        <div className="pb-5">
          {sortedTracks.map((track, index) => (
            <TrackItem
              key={track.spotify_id}
              track={track}
              isFirst={index === 0}
              isSelected={selectedIds.has(track.spotify_id)}
              onSelectChange={() => onToggle(track.spotify_id)}
              trackStatus={
                isJobActive
                  ? (trackStatusMap.get(track.spotify_id) ??
                    makeQueuedTrackProgress(track))
                  : "idle"
              }
            />
          ))}
        </div>
      </div>
    </section>
  );
}
