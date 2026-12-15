import { useCallback, useEffect, useMemo } from "react";
import { ResourceErrorCard } from "@/components/ResourceErrorCard";
import TrackContainerFooter from "@/components/TrackContainer/TrackContainerFooter";
import TrackContainerHeader from "@/components/TrackContainer/TrackContainerHeader";
import TrackItemList from "@/components/TrackContainer/TrackItemList";
import {
  useCollection,
  type CollectionKind,
  type CollectionViewModel,
} from "@/hooks/use-collection";
import { useDownload } from "@/hooks/use-download";
import { useTrackSelection } from "@/hooks/use-track-selection";
import { CollectionCardSkeleton } from "./CollectionCardSkeleton";

const COLLECTION_COPY: Record<
  CollectionKind,
  {
    kindLabel: "Playlist" | "Album";
    errorTitle: string;
    errorDescription: string;
  }
> = {
  playlist: {
    kindLabel: "Playlist",
    errorTitle: "Couldn't load this playlist",
    errorDescription: "Make sure the playlist is public and try again.",
  },
  album: {
    kindLabel: "Album",
    errorTitle: "Couldn't load this album",
    errorDescription:
      "Check your connection or verify the Spotify album link.",
  },
};

export type CollectionCardProps = {
  kind: CollectionKind;
  collectionId: string;
  onLoadingChange?: (isLoading: boolean) => void;
  onDownloadingChange?: (isDownloading: boolean) => void;
  onCoverChange?: (coverUrl: string | null) => void;
  onClear?: () => void;
};

type CollectionCardContentProps = {
  collection: CollectionViewModel;
  onDownloadingChange?: (isDownloading: boolean) => void;
};

function CollectionCardContent({
  collection,
  onDownloadingChange,
}: CollectionCardContentProps) {
  const trackIds = useMemo(
    () => collection.tracks.map((track) => track.spotify_id),
    [collection.tracks],
  );

  const { selectedIds, selectedTrackIds, selectedCount, toggle, toggleAll } =
    useTrackSelection(trackIds);

  const { session, start, markArtifactSaved, reset } = useDownload();

  useEffect(() => {
    onDownloadingChange?.(session.isDownloading);
  }, [session.isDownloading, onDownloadingChange]);

  const handleDownload = useCallback(() => {
    start({
      kind: collection.kind,
      spotifyId: collection.spotify_id,
      trackIds: selectedTrackIds,
    });
  }, [collection.kind, collection.spotify_id, selectedTrackIds, start]);

  return (
    <div className="flex min-h-0 flex-1 flex-col gap-3">
      <TrackContainerHeader
        title={collection.name}
        subtitle={collection.subtitle}
        cover_url={collection.cover_url}
        totalTracks={collection.tracks.length}
        durationSeconds={collection.totalDurationSeconds}
        kindLabel={COLLECTION_COPY[collection.kind].kindLabel}
      />
      <TrackItemList
        tracks={collection.tracks}
        selectedIds={selectedIds}
        onToggle={toggle}
        onToggleAll={toggleAll}
        session={session}
      />
      <TrackContainerFooter
        session={session}
        onDownloadClick={handleDownload}
        onManualSave={markArtifactSaved}
        onReset={reset}
        selectedCount={selectedCount}
        coverUrl={collection.cover_url}
      />
    </div>
  );
}

export function CollectionCard({
  kind,
  collectionId,
  onLoadingChange,
  onDownloadingChange,
  onCoverChange,
  onClear,
}: CollectionCardProps) {
  const {
    data: collection,
    isLoading,
    isError,
    refetch,
  } = useCollection(kind, collectionId);

  useEffect(() => {
    onLoadingChange?.(isLoading);
  }, [isLoading, onLoadingChange]);

  useEffect(() => {
    onCoverChange?.(collection?.cover_url ?? null);
    return () => onCoverChange?.(null);
  }, [collection?.cover_url, onCoverChange]);

  if (isLoading) {
    return <CollectionCardSkeleton />;
  }

  if (isError || !collection) {
    const copy = COLLECTION_COPY[kind];
    return (
      <ResourceErrorCard
        title={copy.errorTitle}
        description={copy.errorDescription}
        onRetry={() => void refetch()}
        onHome={onClear}
      />
    );
  }

  return (
    <CollectionCardContent
      key={`${collection.kind}:${collection.spotify_id}`}
      collection={collection}
      onDownloadingChange={onDownloadingChange}
    />
  );
}
