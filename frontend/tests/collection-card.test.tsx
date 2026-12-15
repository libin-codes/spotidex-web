import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MotionGlobalConfig } from "motion/react";
import type { AlbumModel, PlaylistModel, TrackModel } from "@/api/types";
import { SpotidexTransportProvider } from "@/contexts/transport-provider";
import { CollectionCard } from "@/components/CollectionCard/CollectionCard";
import { TrackCard } from "@/components/TrackCard/TrackCard";
import {
  createDeferred,
  FakeSpotidexTransport,
} from "./helpers/fake-spotidex-transport";

const TRACK_A: TrackModel = {
  spotify_id: "track-a",
  name: "Midnight City",
  cover_url: "https://i.scdn.co/image/track-a",
  artists: ["M83"],
  album_name: "Hurry Up, We're Dreaming",
  year: "2011",
  duration_seconds: 243,
};

const TRACK_B: TrackModel = {
  spotify_id: "track-b",
  name: "Wait",
  cover_url: "https://i.scdn.co/image/track-b",
  artists: ["M83"],
  album_name: "Hurry Up, We're Dreaming",
  year: "2011",
  duration_seconds: 343,
};

const TRACK_C: TrackModel = {
  spotify_id: "track-c",
  name: "Outro",
  cover_url: "https://i.scdn.co/image/track-c",
  artists: ["M83", "Zola Jesus"],
  album_name: "Hurry Up, We're Dreaming",
  year: "2011",
  duration_seconds: 247,
};

const PLAYLIST_WITH_DUPLICATE: PlaylistModel = {
  spotify_id: "pl-123",
  name: "Night Drive Essentials",
  cover_url: "https://i.scdn.co/image/pl-123",
  creator: "Spotidex Curator",
  length: 3,
  // TRACK_A appears twice; unique duration is 243 + 343 = 586s (9 mins), raw is 829s (13 mins)
  tracks: [TRACK_A, TRACK_B, { ...TRACK_A }],
  duration_seconds: 829,
};

const ALBUM_WITH_DUPLICATE: AlbumModel = {
  spotify_id: "alb-456",
  name: "Hurry Up, We're Dreaming",
  cover_url: "https://i.scdn.co/image/alb-456",
  artists: ["M83", "Anthony Gonzalez"],
  length: 4,
  // TRACK_B appears twice; unique duration is 243 + 343 + 247 = 833s (13 mins), raw is 1176s (19 mins)
  tracks: [TRACK_A, TRACK_B, TRACK_C, { ...TRACK_B }],
  duration_seconds: 1176,
};

function createTestQueryClient(): QueryClient {
  return new QueryClient({
    defaultOptions: {
      queries: {
        retry: false,
      },
    },
  });
}

function renderWithProviders(
  transport: FakeSpotidexTransport,
  ui: React.ReactElement,
) {
  const queryClient = createTestQueryClient();
  return render(
    <QueryClientProvider client={queryClient}>
      <SpotidexTransportProvider transport={transport}>
        {ui}
      </SpotidexTransportProvider>
    </QueryClientProvider>,
  );
}

describe("CollectionCard unified Playlist & Album workflow", () => {
  beforeEach(() => {
    MotionGlobalConfig.skipAnimations = true;
  });

  afterEach(() => {
    MotionGlobalConfig.skipAnimations = false;
    cleanup();
    vi.restoreAllMocks();
  });

  it("fetches and renders a Playlist Collection with single-pass deduplication, accurate count & duration, and cover/loading callbacks", async () => {
    const transport = new FakeSpotidexTransport();
    const deferred = createDeferred<PlaylistModel>();
    transport.playlistHandler = () => deferred.promise;

    const loadingStates: boolean[] = [];
    const coverUrls: Array<string | null> = [];

    renderWithProviders(
      transport,
      <CollectionCard
        kind="playlist"
        collectionId="pl-123"
        onLoadingChange={(loading) => loadingStates.push(loading)}
        onCoverChange={(cover) => coverUrls.push(cover)}
      />,
    );

    // Loading state shows skeleton and notifies parent
    expect(loadingStates.at(-1)).toBe(true);
    expect(transport.fetchedPlaylistIds).toEqual(["pl-123"]);
    expect(screen.queryByRole("heading", { name: "Night Drive Essentials" })).toBeNull();

    await act(async () => {
      deferred.resolve(PLAYLIST_WITH_DUPLICATE);
      await Promise.resolve();
    });

    expect(await screen.findByRole("heading", { name: "Night Drive Essentials" })).toBeTruthy();
    expect(screen.getByText("Spotidex Curator")).toBeTruthy();
    expect(screen.getByText("Playlist")).toBeTruthy();
    // Deduplicated track count (2, not 3) and deduplicated duration (586s = 9 mins, not 13 mins)
    expect(screen.getByText("2 songs")).toBeTruthy();
    expect(screen.getByText("9 mins")).toBeTruthy();
    expect(screen.getByText("2 of 2")).toBeTruthy();
    // Duplicate TRACK_A must only appear once in the Track list
    expect(screen.getAllByText("Midnight City")).toHaveLength(1);
    expect(screen.getAllByText("Wait")).toHaveLength(1);
    expect(loadingStates.at(-1)).toBe(false);
    expect(coverUrls.at(-1)).toBe("https://i.scdn.co/image/pl-123");
  });

  it("fetches and renders an Album Collection with comma-joined artists, deduplicated Tracks, and Album kind label", async () => {
    const transport = new FakeSpotidexTransport();
    transport.albums.set("alb-456", ALBUM_WITH_DUPLICATE);

    renderWithProviders(
      transport,
      <CollectionCard kind="album" collectionId="alb-456" />,
    );

    expect(
      await screen.findByRole("heading", { name: "Hurry Up, We're Dreaming" }),
    ).toBeTruthy();
    expect(transport.fetchedAlbumIds).toEqual(["alb-456"]);
    expect(screen.getByText("M83, Anthony Gonzalez")).toBeTruthy();
    expect(screen.getByText("Album")).toBeTruthy();
    // 3 unique tracks totaling 833s (13 mins)
    expect(screen.getByText("3 songs")).toBeTruthy();
    expect(screen.getByText("13 mins")).toBeTruthy();
    expect(screen.getByText("3 of 3")).toBeTruthy();
    expect(screen.getAllByText("Wait")).toHaveLength(1);
  });

  it("supports cherry-picking Tracks, Select/Deselect all, and submits exact selected trackIds for both Playlist and Album Download Jobs", async () => {
    const playlistTransport = new FakeSpotidexTransport();
    playlistTransport.playlists.set("pl-123", PLAYLIST_WITH_DUPLICATE);
    playlistTransport.enqueueStart({ job_id: "job-pl-cherry" });

    const playlistView = renderWithProviders(
      playlistTransport,
      <CollectionCard kind="playlist" collectionId="pl-123" />,
    );

    await screen.findByRole("heading", { name: "Night Drive Essentials" });

    // Initially all 2 unique tracks selected
    const toggleAllBtn = screen.getByRole("checkbox", { name: /Deselect all/i });
    expect(toggleAllBtn.getAttribute("aria-checked")).toBe("true");
    expect(
      screen.getByRole("button", { name: "Save 2 songs as ZIP" }),
    ).toBeTruthy();

    // Uncheck "Midnight City" -> mixed state, 1 of 2 selected
    const trackACheckbox = screen.getByRole("checkbox", {
      name: /Midnight City/i,
    });
    fireEvent.click(trackACheckbox);
    expect(trackACheckbox.getAttribute("aria-checked")).toBe("false");
    expect(screen.getByText("1 of 2")).toBeTruthy();
    const selectAllBtn = screen.getByRole("checkbox", { name: /^Select all$/i });
    expect(selectAllBtn.getAttribute("aria-checked")).toBe("mixed");

    // Re-select all, then deselect all -> CTA disables at 0 selected
    fireEvent.click(selectAllBtn);
    expect(screen.getByText("2 of 2")).toBeTruthy();
    fireEvent.click(screen.getByRole("checkbox", { name: /Deselect all/i }));
    expect(screen.getByText("0 of 2")).toBeTruthy();
    const disabledBtn = await screen.findByRole("button", {
      name: "Select songs to save",
    });
    expect(disabledBtn.hasAttribute("disabled")).toBe(true);

    // Pick only "Wait" and submit Playlist Download Job
    fireEvent.click(screen.getByRole("checkbox", { name: /Wait/i }));
    fireEvent.click(
      await screen.findByRole("button", { name: "Save 1 song as ZIP" }),
    );

    await waitFor(() => {
      expect(playlistTransport.startedRequests).toEqual([
        {
          kind: "playlist",
          spotifyId: "pl-123",
          trackIds: ["track-b"],
        },
      ]);
    });

    playlistView.unmount();

    // Now verify Album cherry-picked Download Job submission
    const albumTransport = new FakeSpotidexTransport();
    albumTransport.albums.set("alb-456", ALBUM_WITH_DUPLICATE);
    albumTransport.enqueueStart({ job_id: "job-alb-cherry" });

    renderWithProviders(
      albumTransport,
      <CollectionCard kind="album" collectionId="alb-456" />,
    );

    await screen.findByRole("heading", { name: "Hurry Up, We're Dreaming" });
    // Uncheck "Wait", leaving track-a and track-c selected
    fireEvent.click(screen.getByRole("checkbox", { name: /Wait/i }));
    fireEvent.click(
      screen.getByRole("button", { name: "Save 2 songs as ZIP" }),
    );

    await waitFor(() => {
      expect(albumTransport.startedRequests).toEqual([
        {
          kind: "album",
          spotifyId: "alb-456",
          trackIds: ["track-a", "track-c"],
        },
      ]);
    });
  });

  it("renders kind-specific error-retry cards and recovers cleanly on Try again (and invokes Home callback)", async () => {
    // 1. Playlist error -> Home callback & retry recovery
    const playlistTransport = new FakeSpotidexTransport();
    const onClear = vi.fn();

    const playlistView = renderWithProviders(
      playlistTransport,
      <CollectionCard
        kind="playlist"
        collectionId="pl-123"
        onClear={onClear}
      />,
    );

    expect(
      await screen.findByRole("heading", {
        name: "Couldn't load this playlist",
      }),
    ).toBeTruthy();
    expect(
      screen.getByText("Make sure the playlist is public and try again."),
    ).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "Home" }));
    expect(onClear).toHaveBeenCalledTimes(1);

    // Seed playlist and retry
    playlistTransport.playlists.set("pl-123", PLAYLIST_WITH_DUPLICATE);
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));

    expect(
      await screen.findByRole("heading", { name: "Night Drive Essentials" }),
    ).toBeTruthy();
    expect(playlistTransport.fetchedPlaylistIds).toEqual(["pl-123", "pl-123"]);

    playlistView.unmount();

    // 2. Album error -> retry recovery
    const albumTransport = new FakeSpotidexTransport();
    const albumView = renderWithProviders(
      albumTransport,
      <CollectionCard kind="album" collectionId="alb-456" />,
    );

    expect(
      await screen.findByRole("heading", { name: "Couldn't load this album" }),
    ).toBeTruthy();
    expect(
      screen.getByText(
        "Check your connection or verify the Spotify album link.",
      ),
    ).toBeTruthy();
    // Without onClear, Home button is omitted
    expect(screen.queryByRole("button", { name: "Home" })).toBeNull();

    albumTransport.albums.set("alb-456", ALBUM_WITH_DUPLICATE);
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));

    expect(
      await screen.findByRole("heading", { name: "Hurry Up, We're Dreaming" }),
    ).toBeTruthy();
    expect(albumTransport.fetchedAlbumIds).toEqual(["alb-456", "alb-456"]);

    albumView.unmount();

    // 3. TrackCard shares the same transport seam & error-retry recovery
    const trackTransport = new FakeSpotidexTransport();
    renderWithProviders(
      trackTransport,
      <TrackCard trackId="track-a" onClear={onClear} />,
    );

    expect(
      await screen.findByRole("heading", { name: "Couldn't load this track" }),
    ).toBeTruthy();

    trackTransport.tracks.set("track-a", TRACK_A);
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));

    expect(
      await screen.findByRole("heading", { name: "Midnight City" }),
    ).toBeTruthy();
    expect(trackTransport.fetchedTrackIds).toEqual(["track-a", "track-a"]);
  });

  it("handles empty Collections cleanly and resets selection when switching Collection kind or ID", async () => {
    const transport = new FakeSpotidexTransport();
    transport.playlists.set("pl-empty", {
      spotify_id: "pl-empty",
      name: "Empty Crate",
      cover_url: "https://i.scdn.co/image/pl-empty",
      creator: "Nobody",
      length: 0,
      tracks: [],
      duration_seconds: 0,
    });
    transport.albums.set("alb-456", ALBUM_WITH_DUPLICATE);

    const queryClient = createTestQueryClient();
    const { rerender } = render(
      <QueryClientProvider client={queryClient}>
        <SpotidexTransportProvider transport={transport}>
          <CollectionCard kind="playlist" collectionId="pl-empty" />
        </SpotidexTransportProvider>
      </QueryClientProvider>,
    );

    expect(
      await screen.findByRole("heading", { name: "Empty Crate" }),
    ).toBeTruthy();
    expect(screen.getByText("0 songs")).toBeTruthy();
    expect(screen.getByText("0 of 0")).toBeTruthy();
    expect(
      screen
        .getByRole("checkbox", { name: "Select all" })
        .getAttribute("aria-checked"),
    ).toBe("false");
    expect(
      screen
        .getByRole("button", { name: "Select songs to save" })
        .hasAttribute("disabled"),
    ).toBe(true);

    // Switching props directly to an Album remounts selection cleanly with all 3 unique tracks selected
    rerender(
      <QueryClientProvider client={queryClient}>
        <SpotidexTransportProvider transport={transport}>
          <CollectionCard kind="album" collectionId="alb-456" />
        </SpotidexTransportProvider>
      </QueryClientProvider>,
    );

    expect(
      await screen.findByRole("heading", { name: "Hurry Up, We're Dreaming" }),
    ).toBeTruthy();
    expect(screen.getByText("3 of 3")).toBeTruthy();
    expect(
      await screen.findByRole("button", { name: "Save 3 songs as ZIP" }),
    ).toBeTruthy();
  });
});
