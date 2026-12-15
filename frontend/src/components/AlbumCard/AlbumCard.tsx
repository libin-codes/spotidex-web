import { useEffect } from "react";
import { AlertCircle, RotateCcw } from "lucide-react";
import { useAlbum } from "@/hooks/use-album";
import AlbumCardContent from "./AlbumCardContent";
import { AlbumCardSkeleton } from "./AlbumCardSkeleton";

type AlbumCardProps = {
  albumId: string;
  onLoadingChange?: (isLoading: boolean) => void;
  onDownloadingChange?: (isDownloading: boolean) => void;
  onCoverChange?: (coverUrl: string | null) => void;
  onClear?: () => void;
};

export function AlbumCard({
  albumId,
  onLoadingChange,
  onDownloadingChange,
  onCoverChange,
  onClear,
}: AlbumCardProps) {
  const { data: album, isLoading, isError, refetch } = useAlbum(albumId);

  useEffect(() => {
    onLoadingChange?.(isLoading);
  }, [isLoading, onLoadingChange]);

  useEffect(() => {
    onCoverChange?.(album?.cover_url ?? null);
    return () => onCoverChange?.(null);
  }, [album?.cover_url, onCoverChange]);

  if (isLoading) {
    return <AlbumCardSkeleton />;
  }

  if (isError || !album) {
    return (
      <div className="my-auto mx-auto w-full max-w-[420px]">
        <div className="lg-surface flex flex-col items-center gap-3 p-6 text-center">
          <span className="inline-flex size-12 items-center justify-center rounded-full bg-destructive-soft text-destructive">
            <AlertCircle className="size-6" aria-hidden="true" />
          </span>
          <div>
            <h2 className="text-[18px] font-bold tracking-[-0.02em] text-foreground">
              Couldn&apos;t load this album
            </h2>
            <p className="mt-1 text-[14px] text-muted-foreground">
              Check your connection or verify the Spotify album link.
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

  return (
    <AlbumCardContent
      album={album}
      key={albumId}
      onDownloadingChange={onDownloadingChange}
    />
  );
}
