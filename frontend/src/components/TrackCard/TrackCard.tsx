import { useEffect } from "react";
import { AlertCircle, Disc3, RotateCcw } from "lucide-react";
import { DownloadButton } from "@/components/DownloadButton";
import { useTrack } from "@/hooks/use-track";
import { useDownload } from "@/hooks/use-download";
import { useLiquidPointer } from "@/lib/motion";
import { getTrackDurationString } from "@/lib/utils";
import { TrackCardSkeleton } from "./TrackCardSkeleton";

type TrackCardProps = {
  trackId: string;
  onLoadingChange?: (isLoading: boolean) => void;
  onDownloadingChange?: (isDownloading: boolean) => void;
  onCoverChange?: (coverUrl: string | null) => void;
  onClear?: () => void;
};

export function TrackCard({
  trackId,
  onLoadingChange,
  onDownloadingChange,
  onCoverChange,
  onClear,
}: TrackCardProps) {
  const { data: track, isLoading, isError, refetch } = useTrack(trackId);
  const { download, job, fileUrl, isExpired, onManualSave, isPending } =
    useDownload();
  const cardGlare = useLiquidPointer<HTMLElement>();

  const isDownloading =
    isPending ||
    job?.status === "downloading" ||
    job?.status === "pending" ||
    job?.status === "packaging";

  useEffect(() => {
    onDownloadingChange?.(isDownloading);
  }, [isDownloading, onDownloadingChange]);

  useEffect(() => {
    onLoadingChange?.(isLoading);
  }, [isLoading, onLoadingChange]);

  useEffect(() => {
    onCoverChange?.(track?.cover_url ?? null);
    return () => onCoverChange?.(null);
  }, [track?.cover_url, onCoverChange]);

  if (isLoading) {
    return <TrackCardSkeleton />;
  }

  if (isError || !track) {
    return (
      <div className="my-auto mx-auto w-full max-w-[420px]">
        <div className="lg-surface flex flex-col items-center gap-3 p-6 text-center">
          <span className="inline-flex size-12 items-center justify-center rounded-full bg-destructive-soft text-destructive">
            <AlertCircle className="size-6" aria-hidden="true" />
          </span>
          <div>
            <h2 className="text-[18px] font-bold tracking-[-0.02em] text-foreground">
              Couldn&apos;t load this track
            </h2>
            <p className="mt-1 text-[14px] text-muted-foreground">
              Check your connection or verify the Spotify track link.
            </p>
          </div>
          <div className="mt-2 flex w-full gap-2.5">
            <button
              type="button"
              onClick={() => void refetch()}
              className="lg-emerald-btn lg-press inline-flex h-11 flex-1 items-center justify-center gap-2 rounded-full text-[14.5px] font-semibold cursor-pointer"
            >
              <RotateCcw className="size-4" aria-hidden="true" />
              Try again
            </button>
            {onClear && (
              <button
                type="button"
                onClick={onClear}
                className="lg-glass lg-press inline-flex h-11 flex-1 items-center justify-center rounded-full text-[14.5px] font-semibold text-foreground hover:bg-(--glass-chrome-hover) cursor-pointer"
              >
                <span className="relative z-10">Home</span>
              </button>
            )}
          </div>
        </div>
      </div>
    );
  }

  const formattedDuration = getTrackDurationString(track.duration_seconds);

  return (
    <div className="flex min-h-0 flex-1 flex-col items-center justify-center overflow-y-auto py-2">
      <article
        {...cardGlare}
        className="lg-surface lg-glare w-full max-w-[420px] overflow-hidden rounded-[28px] p-3.5"
      >
        <div className="relative z-10 overflow-hidden rounded-[14px] bg-secondary shadow-[0_14px_32px_-12px_rgba(8,22,15,0.3)] ring-1 ring-black/6 dark:ring-white/12">
          <img
            src={track.cover_url}
            alt={`${track.name} cover artwork`}
            className="aspect-square w-full object-cover"
          />
        </div>

        <div className="relative z-10 mt-4 px-0.5">
          <h2 className="text-[22px] font-extrabold tracking-[-0.025em] leading-[1.18] text-foreground line-clamp-2">
            {track.name}
          </h2>
          <p className="mt-1 text-[15.5px] font-medium text-muted-foreground truncate">
            {track.artists.join(", ")}
          </p>

          <div className="tabular mt-2.5 flex flex-wrap items-center gap-x-2 gap-y-1 text-[13.5px] text-muted-foreground">
            {track.album_name && (
              <span className="inline-flex min-w-0 items-center gap-1.5">
                <Disc3 className="size-3.5 shrink-0 text-primary" aria-hidden="true" />
                <span className="truncate max-w-[210px]">{track.album_name}</span>
              </span>
            )}
            {track.album_name && track.year && <span aria-hidden="true">·</span>}
            {track.year && <span>{track.year}</span>}
            {(track.album_name || track.year) && <span aria-hidden="true">·</span>}
            <span className="font-medium text-foreground/85">
              {formattedDuration}
            </span>
          </div>
        </div>

        <div className="relative z-10 mt-5">
          <DownloadButton
            job={job}
            isPending={isPending}
            fileUrl={fileUrl}
            isExpired={isExpired}
            idleLabel="Save MP3"
            onClick={() => download(track.spotify_id)}
            onManualSave={onManualSave}
          />
        </div>
      </article>
    </div>
  );
}
