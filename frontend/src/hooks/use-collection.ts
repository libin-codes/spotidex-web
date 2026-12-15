import { useQuery } from "@tanstack/react-query";
import type { AlbumModel, PlaylistModel, TrackModel } from "@/api/types";
import { useSpotidexTransport } from "@/contexts/transport-context";
import { dedupeTracksById } from "./use-track-selection";

export type CollectionKind = "playlist" | "album";

export type CollectionViewModel = {
  kind: CollectionKind;
  spotify_id: string;
  name: string;
  cover_url: string;
  subtitle: string;
  tracks: TrackModel[];
  totalDurationSeconds: number;
};

export function normalizeCollection(
  kind: "playlist",
  collection: PlaylistModel,
): CollectionViewModel;
export function normalizeCollection(
  kind: "album",
  collection: AlbumModel,
): CollectionViewModel;
export function normalizeCollection(
  kind: CollectionKind,
  collection: PlaylistModel | AlbumModel,
): CollectionViewModel {
  const tracks = dedupeTracksById(collection.tracks);
  const totalDurationSeconds = tracks.reduce(
    (sum, track) => sum + track.duration_seconds,
    0,
  );
  const subtitle =
    kind === "playlist"
      ? (collection as PlaylistModel).creator
      : (collection as AlbumModel).artists.join(", ");

  return {
    kind,
    spotify_id: collection.spotify_id,
    name: collection.name,
    cover_url: collection.cover_url,
    subtitle,
    tracks,
    totalDurationSeconds,
  };
}

export function useCollection(
  kind: CollectionKind,
  collectionId: string | null,
) {
  const transport = useSpotidexTransport();

  return useQuery<CollectionViewModel>({
    queryKey: ["collection", kind, collectionId],
    queryFn: async () => {
      const id = collectionId!;
      if (kind === "playlist") {
        return normalizeCollection("playlist", await transport.fetchPlaylist(id));
      }
      return normalizeCollection("album", await transport.fetchAlbum(id));
    },
    enabled: !!collectionId,
    staleTime: Infinity,
  });
}
