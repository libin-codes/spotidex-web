import { AnimatePresence, motion } from "motion/react";
import { Check, Download, Loader2, RotateCcw } from "lucide-react";
import { DownloadButton } from "@/components/DownloadButton";
import { LIQUID_FLUID, LIQUID_SNAPPY } from "@/lib/motion";
import { formatFileSize } from "@/lib/utils";
import type { DownloadJob } from "@/api/types";

type TrackContainerFooterProps = {
  job?: DownloadJob | null;
  isPending?: boolean;
  fileUrl?: string | null;
  isExpired?: boolean;
  onDownloadClick?: () => void;
  onManualSave?: () => void;
  onReset?: () => void;
  selectedCount: number;
  coverUrl?: string;
};

export default function TrackContainerFooter({
  job,
  isPending = false,
  fileUrl = null,
  isExpired = false,
  onDownloadClick,
  onManualSave,
  onReset,
  selectedCount,
  coverUrl,
}: TrackContainerFooterProps) {
  const effectiveStatus = job?.status ?? (isPending ? "pending" : null);
  const isJobActive =
    effectiveStatus === "pending" ||
    effectiveStatus === "downloading" ||
    effectiveStatus === "packaging" ||
    effectiveStatus === "completed" ||
    effectiveStatus === "failed";

  const label =
    selectedCount === 0
      ? "Select songs to save"
      : `Save ${selectedCount} ${selectedCount === 1 ? "song" : "songs"} as ZIP`;

  const isPreparing = effectiveStatus === "pending";
  const isPackaging = effectiveStatus === "packaging";
  const isCompleted = effectiveStatus === "completed";
  const isFailed = effectiveStatus === "failed";
  const isReadyToSave = isCompleted && !!fileUrl && !isExpired;

  const percent = !isJobActive
    ? 0
    : isCompleted
      ? 100
      : isPackaging
        ? 97
        : isPreparing
          ? 0
          : Math.min(95, Math.max(0, Math.round(job?.overall_progress ?? 0)));

  const activeTrack = job?.tracks.find((t) => t.status === "downloading");
  const sizeLabel = formatFileSize(job?.file_size);
  const totalCount = job?.total ?? selectedCount;
  const completedCount = job?.completed ?? 0;
  const failedCount = job?.failed ?? 0;

  const headline = !isJobActive
    ? ""
    : isCompleted
      ? failedCount > 0
        ? `${completedCount} of ${totalCount} songs ready · ${failedCount} failed`
        : `${completedCount} ${completedCount === 1 ? "song" : "songs"} ready`
      : isFailed
        ? `Couldn't finish downloading (${failedCount} failed)`
        : isPackaging
          ? "Packaging ZIP archive…"
          : isPreparing
            ? `Preparing ${totalCount} ${totalCount === 1 ? "song" : "songs"}…`
            : `Downloading ${completedCount} of ${totalCount} songs`;

  const subtitle = isCompleted
    ? isReadyToSave
      ? "Download started — tap Save if needed"
      : "File link expired — tap Rebuild to try again"
    : isPackaging
      ? `Bundling ${completedCount} ${completedCount === 1 ? "track" : "tracks"} with artwork`
      : activeTrack && !isFailed
        ? `Now downloading: ${activeTrack.name}`
        : null;

  return (
    <AnimatePresence mode="wait" initial={false}>
      {!isJobActive ? (
        <motion.div
          key="footer-idle"
          initial={{ opacity: 0, y: 6 }}
          animate={{ opacity: 1, y: 0 }}
          exit={{ opacity: 0, y: -4 }}
          transition={LIQUID_SNAPPY}
          className="shrink-0 pt-1"
        >
          <DownloadButton
            job={job}
            onClick={onDownloadClick}
            disabled={selectedCount === 0}
            idleLabel={label}
          />
        </motion.div>
      ) : (
        <motion.div
          key="footer-capsule"
          role="status"
          aria-live="polite"
          initial={{ opacity: 0, y: 10, scale: 0.96 }}
          animate={{ opacity: 1, y: 0, scale: 1 }}
          exit={{ opacity: 0, y: 6, scale: 0.96 }}
          transition={LIQUID_FLUID}
          className="lg-capsule shrink-0 overflow-hidden rounded-[24px] p-3"
        >
          <div className="relative z-10 flex items-center gap-3">
            {coverUrl && (
              <img
                src={coverUrl}
                alt=""
                className="size-10 shrink-0 rounded-[12px] object-cover ring-1 ring-white/15"
              />
            )}

            <div className="min-w-0 flex-1">
              <div className="flex items-center justify-between gap-2">
                <span className="inline-flex min-w-0 items-center gap-1.5 text-[13.5px] font-semibold tracking-[-0.01em]">
                  {isCompleted ? (
                    <motion.span
                      initial={{ scale: 0.5, opacity: 0 }}
                      animate={{ scale: 1, opacity: 1 }}
                      transition={LIQUID_SNAPPY}
                      className="inline-flex"
                    >
                      <Check
                        className="size-4 shrink-0 text-primary-vivid"
                        strokeWidth={2.6}
                        aria-hidden="true"
                      />
                    </motion.span>
                  ) : !isFailed ? (
                    <Loader2
                      className="size-3.5 shrink-0 animate-spin text-primary-vivid"
                      strokeWidth={2.4}
                      aria-hidden="true"
                    />
                  ) : null}
                  <span className="truncate">{headline}</span>
                </span>

                {isFailed ? (
                  <motion.button
                    type="button"
                    whileTap={{ scale: 0.94 }}
                    transition={LIQUID_SNAPPY}
                    onClick={onDownloadClick}
                    className="inline-flex min-h-11 shrink-0 items-center gap-1.5 rounded-full bg-primary-vivid px-4 text-[13px] font-bold text-[#05160b] shadow-[inset_0_1px_0_rgba(255,255,255,0.5)] cursor-pointer"
                  >
                    <RotateCcw
                      className="size-3.5"
                      strokeWidth={2.4}
                      aria-hidden="true"
                    />
                    Retry
                  </motion.button>
                ) : isCompleted && isReadyToSave && sizeLabel ? (
                  <span className="tabular shrink-0 text-[12.5px] font-semibold text-primary-vivid">
                    {sizeLabel}
                  </span>
                ) : !isCompleted ? (
                  <span className="tabular shrink-0 text-[13px] font-bold text-primary-vivid">
                    {percent}%
                  </span>
                ) : null}
              </div>

              {subtitle && (
                <p className="tabular mt-0.5 truncate text-[12px] text-capsule-muted">
                  {subtitle}
                </p>
              )}

              {!isCompleted && !isFailed && (
                <div className="mt-2 h-1.5 w-full overflow-hidden rounded-full bg-white/16">
                  <motion.div
                    className="h-full w-full origin-left rounded-full bg-primary-vivid"
                    initial={{ scaleX: 0 }}
                    animate={{ scaleX: percent / 100 }}
                    transition={{ duration: 0.32, ease: [0.22, 1, 0.36, 1] }}
                  />
                </div>
              )}
            </div>
          </div>

          {isCompleted && (
            <div className="relative z-10 mt-2.5 flex items-center gap-2">
              {isReadyToSave && fileUrl ? (
                <motion.a
                  href={fileUrl}
                  download={job?.filename ?? undefined}
                  rel="noopener"
                  onClick={onManualSave}
                  whileTap={{ scale: 0.96 }}
                  transition={LIQUID_SNAPPY}
                  className="inline-flex min-h-11 flex-1 items-center justify-center gap-1.5 rounded-full bg-primary-vivid px-4 text-[13.5px] font-bold text-[#05160b] shadow-[inset_0_1px_0_rgba(255,255,255,0.5)] cursor-pointer"
                >
                  <Download
                    className="size-4 shrink-0"
                    strokeWidth={2.4}
                    aria-hidden="true"
                  />
                  <span>Save ZIP</span>
                </motion.a>
              ) : (
                <motion.button
                  type="button"
                  onClick={onDownloadClick}
                  whileTap={{ scale: 0.96 }}
                  transition={LIQUID_SNAPPY}
                  className="inline-flex min-h-11 flex-1 items-center justify-center gap-1.5 rounded-full bg-primary-vivid px-4 text-[13.5px] font-bold text-[#05160b] shadow-[inset_0_1px_0_rgba(255,255,255,0.5)] cursor-pointer"
                >
                  <RotateCcw
                    className="size-4 shrink-0"
                    strokeWidth={2.4}
                    aria-hidden="true"
                  />
                  <span>Rebuild ZIP</span>
                </motion.button>
              )}

              {onReset && (
                <motion.button
                  type="button"
                  onClick={onReset}
                  whileTap={{ scale: 0.95 }}
                  transition={LIQUID_SNAPPY}
                  className="inline-flex min-h-11 shrink-0 items-center justify-center rounded-full bg-white/12 px-4 text-[13px] font-semibold text-capsule-foreground transition-colors hover:bg-white/18 cursor-pointer"
                >
                  Done
                </motion.button>
              )}
            </div>
          )}
        </motion.div>
      )}
    </AnimatePresence>
  );
}
