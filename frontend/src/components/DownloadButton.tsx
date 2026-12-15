import { AnimatePresence, motion } from "motion/react";
import { Check, Download, Loader2, RotateCcw } from "lucide-react";
import {
  IDLE_DOWNLOAD_SNAPSHOT,
  type DownloadSessionSnapshot,
} from "@/lib/download-job-session";
import { LIQUID_SNAPPY } from "@/lib/motion";
import { cn, formatFileSize } from "@/lib/utils";

type DownloadButtonProps = {
  session?: DownloadSessionSnapshot;
  onClick?: () => void;
  onManualSave?: () => void;
  className?: string;
  disabled?: boolean;
  idleLabel?: string;
};

export function DownloadButton({
  session = IDLE_DOWNLOAD_SNAPSHOT,
  disabled = false,
  onClick,
  onManualSave,
  className,
  idleLabel = "Save MP3",
}: DownloadButtonProps) {
  const {
    phase,
    job,
    isDownloading: isWorking,
    progressPercent: progress,
    fileUrl,
    artifactFilename,
    artifactSizeBytes,
    artifactKind: kindLabel,
  } = session;

  const isPreparing = phase === "submitting" || phase === "queued";
  const isDownloadingPhase = phase === "downloading";
  const isPackaging = phase === "packaging";
  const isReadyToSave = phase === "ready" && !!fileUrl;
  const isCompletedExpired = phase === "expired";
  const isFailed = phase === "failed";
  const isCancelled = phase === "cancelled";
  const isIdleLike = phase === "idle" || isCancelled;
  const isLocked = isWorking || (isIdleLike && disabled);

  const isFinalizingTrack =
    isDownloadingPhase && job?.type === "track" && progress >= 97;

  const sizeLabel = formatFileSize(artifactSizeBytes);

  const stateKey = isReadyToSave
    ? "ready"
    : isCompletedExpired
      ? "expired"
      : isFinalizingTrack
        ? "finalizing"
        : isPreparing
          ? "preparing"
          : phase === "idle" && disabled
            ? "disabled"
            : phase;

  const sharedClasses = cn(
    "relative flex h-12 w-full items-center justify-center overflow-hidden rounded-full px-5 text-[15.5px] font-semibold tracking-[-0.015em] transition-colors cursor-pointer",
    "disabled:cursor-not-allowed",
    (isIdleLike && !disabled) || isReadyToSave || isCompletedExpired
      ? "lg-emerald-btn hover:brightness-105"
      : null,
    isIdleLike &&
      disabled &&
      "lg-glass text-muted-foreground opacity-65",
    isWorking && "lg-capsule",
    isFailed &&
      "bg-destructive-soft text-destructive ring-1 ring-inset ring-destructive/22 backdrop-blur-md hover:brightness-95",
    className,
  );

  const labelContent = (
    <>
      {(isDownloadingPhase || isPackaging) && (
        <motion.span
          className="absolute inset-0 origin-left bg-primary-vivid/28"
          initial={{ scaleX: 0 }}
          animate={{ scaleX: progress / 100 }}
          transition={{ duration: 0.3, ease: [0.22, 1, 0.36, 1] }}
          aria-hidden="true"
        />
      )}

      <AnimatePresence mode="wait" initial={false}>
        <motion.span
          key={stateKey}
          initial={{ opacity: 0, y: 5 }}
          animate={{ opacity: 1, y: 0 }}
          exit={{ opacity: 0, y: -5 }}
          transition={{ duration: 0.16, ease: [0.22, 1, 0.36, 1] }}
          className="tabular relative z-10 inline-flex items-center gap-2"
        >
          {(phase === "idle" || isReadyToSave || (isCancelled && disabled)) && (
            <Download className="size-[18px]" strokeWidth={2.2} aria-hidden="true" />
          )}
          {isWorking && (
            <Loader2
              className="size-[18px] animate-spin text-primary-vivid"
              strokeWidth={2.2}
              aria-hidden="true"
            />
          )}
          {(isFailed || isCompletedExpired || (isCancelled && !disabled)) && (
            <RotateCcw className="size-[18px]" strokeWidth={2.2} aria-hidden="true" />
          )}

          {isIdleLike && idleLabel}
          {isPreparing && "Preparing download…"}
          {isDownloadingPhase &&
            (isFinalizingTrack
              ? "Finalizing MP3…"
              : `Downloading… ${progress}%`)}
          {isPackaging && "Packaging ZIP…"}
          {isReadyToSave &&
            (sizeLabel ? `Save ${kindLabel} · ${sizeLabel}` : `Save ${kindLabel}`)}
          {isCompletedExpired && `Download ${kindLabel} again`}
          {isFailed && "Couldn't save — Try again"}
        </motion.span>
      </AnimatePresence>
    </>
  );

  return (
    <div className="w-full">
      {isReadyToSave && fileUrl ? (
        <motion.a
          href={fileUrl}
          download={artifactFilename ?? undefined}
          rel="noopener"
          onClick={onManualSave}
          whileTap={{ scale: 0.975 }}
          transition={LIQUID_SNAPPY}
          className={sharedClasses}
        >
          {labelContent}
        </motion.a>
      ) : (
        <motion.button
          type="button"
          onClick={onClick}
          disabled={isLocked}
          whileTap={isLocked ? undefined : { scale: 0.975 }}
          transition={LIQUID_SNAPPY}
          className={sharedClasses}
        >
          {labelContent}
        </motion.button>
      )}

      <AnimatePresence initial={false}>
        {isReadyToSave && (
          <motion.p
            key="ready-hint"
            role="status"
            aria-live="polite"
            initial={{ opacity: 0, y: 4 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: -2 }}
            transition={{ duration: 0.18, ease: [0.22, 1, 0.36, 1] }}
            className="mt-2.5 flex items-center justify-center gap-1.5 px-1 text-center text-[12.5px] font-medium text-status-success"
          >
            <Check className="size-3.5 shrink-0" strokeWidth={2.6} aria-hidden="true" />
            <span>Download started — tap above if it didn&apos;t save</span>
          </motion.p>
        )}
        {isCompletedExpired && (
          <motion.p
            key="expired-hint"
            role="status"
            aria-live="polite"
            initial={{ opacity: 0, y: 4 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: -2 }}
            transition={{ duration: 0.18, ease: [0.22, 1, 0.36, 1] }}
            className="mt-2.5 px-1 text-center text-[12.5px] font-medium text-muted-foreground"
          >
            File link expired — tap above to prepare a fresh copy
          </motion.p>
        )}
        {isCancelled && (
          <motion.p
            key="cancelled-hint"
            role="status"
            aria-live="polite"
            initial={{ opacity: 0, y: 4 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: -2 }}
            transition={{ duration: 0.18, ease: [0.22, 1, 0.36, 1] }}
            className="mt-2.5 px-1 text-center text-[12.5px] font-medium text-muted-foreground"
          >
            Download cancelled — tap above to start again
          </motion.p>
        )}
      </AnimatePresence>
    </div>
  );
}
