import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
} from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MotionGlobalConfig } from "motion/react";
import { ApiError } from "@/api/client";
import type { SearchResults } from "@/api/types";
import type { SpotifyResource } from "@/components/types";
import { SpotidexTransportProvider } from "@/contexts/transport-provider";
import SearchResultsCard from "@/components/SearchResultsCard/SearchResultsCard";
import {
  createDeferred,
  FakeSpotidexTransport,
} from "./helpers/fake-spotidex-transport";

const SAMPLE_RESULTS: SearchResults = {
  tracks: [
    {
      spotify_id: "trk-1",
      name: "Midnight City",
      cover_url: "https://i.scdn.co/image/trk-1",
      artists: ["M83"],
      album_name: "Hurry Up, We're Dreaming",
      year: "2011",
      duration_seconds: 243,
    },
    {
      spotify_id: "trk-2",
      name: "Outro",
      cover_url: "https://i.scdn.co/image/trk-2",
      artists: ["M83", "Zola Jesus"],
      album_name: "Hurry Up, We're Dreaming",
      year: "2011",
      duration_seconds: 247,
    },
  ],
  playlists: [
    {
      spotify_id: "pl-1",
      name: "Synthwave Night Drive",
      cover_url: "https://i.scdn.co/image/pl-1",
      creator: "Spotidex Editorial",
      total_tracks: 12,
    },
    {
      spotify_id: "pl-solo",
      name: "Single Song Mix",
      cover_url: "https://i.scdn.co/image/pl-solo",
      creator: "",
      total_tracks: 1,
    },
  ],
  albums: [
    {
      spotify_id: "alb-1",
      name: "Hurry Up, We're Dreaming",
      cover_url: "https://i.scdn.co/image/alb-1",
      artists: ["M83"],
      total_tracks: 22,
    },
  ],
};

function renderSearchResults(
  transport: FakeSpotidexTransport,
  props: {
    query: string;
    onSelect?: (resource: SpotifyResource) => void;
    onLoadingChange?: (isLoading: boolean) => void;
  },
) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });

  return render(
    <QueryClientProvider client={queryClient}>
      <SpotidexTransportProvider transport={transport}>
        <SearchResultsCard
          query={props.query}
          onSelect={props.onSelect ?? (() => {})}
          onLoadingChange={props.onLoadingChange}
        />
      </SpotidexTransportProvider>
    </QueryClientProvider>,
  );
}

describe("SearchResultsCard collapsed tabs, ARIA linkage, and selection", () => {
  beforeEach(() => {
    MotionGlobalConfig.skipAnimations = true;
  });

  afterEach(() => {
    MotionGlobalConfig.skipAnimations = false;
    cleanup();
    vi.restoreAllMocks();
  });

  it("loads search results through SpotidexTransport, displays counts & metadata, and links tabs and panels via strict ARIA IDs", async () => {
    const transport = new FakeSpotidexTransport();
    const deferred = createDeferred<SearchResults>();
    transport.searchHandler = () => deferred.promise;

    const loadingStates: boolean[] = [];

    renderSearchResults(transport, {
      query: "m83",
      onLoadingChange: (loading) => loadingStates.push(loading),
    });

    expect(loadingStates.at(-1)).toBe(true);
    expect(transport.searchedQueries).toEqual(["m83"]);

    await act(async () => {
      deferred.resolve(SAMPLE_RESULTS);
      await Promise.resolve();
    });

    expect(await screen.findByText(/5 results/i)).toBeTruthy();
    expect(loadingStates.at(-1)).toBe(false);

    // Every tab trigger must point to an existing tabpanel whose aria-labelledby points right back
    const expectedPairs = [
      {
        label: /Tracks/i,
        tabId: "spotidex-tab-tracks",
        panelId: "spotidex-panel-tracks",
      },
      {
        label: /Playlists/i,
        tabId: "spotidex-tab-playlists",
        panelId: "spotidex-panel-playlists",
      },
      {
        label: /Albums/i,
        tabId: "spotidex-tab-albums",
        panelId: "spotidex-panel-albums",
      },
    ];

    for (const { label, tabId, panelId } of expectedPairs) {
      const tab = screen.getByRole("tab", { name: label });
      expect(tab.getAttribute("id")).toBe(tabId);
      expect(tab.getAttribute("aria-controls")).toBe(panelId);

      const panel = document.getElementById(panelId);
      expect(panel).not.toBeNull();
      expect(panel?.getAttribute("role")).toBe("tabpanel");
      expect(panel?.getAttribute("aria-labelledby")).toBe(tabId);
    }

    // Tracks tab is active initially -> tracks panel is interactive, other panels are inert
    expect(
      document.getElementById("spotidex-panel-tracks")?.hasAttribute("inert"),
    ).toBe(false);
    expect(
      document
        .getElementById("spotidex-panel-playlists")
        ?.hasAttribute("inert"),
    ).toBe(true);
    expect(
      document.getElementById("spotidex-panel-albums")?.hasAttribute("inert"),
    ).toBe(true);

    // Verify Track metadata rendering
    expect(screen.getByText("Midnight City")).toBeTruthy();
    expect(screen.getByText("4:03")).toBeTruthy();
    expect(screen.getByText("M83, Zola Jesus")).toBeTruthy();
  });

  it("switches tabs cleanly, toggles panel inert state, and emits typed SpotifyResource selections for Tracks, Playlists, and Albums", async () => {
    const transport = new FakeSpotidexTransport();
    transport.searchHandler = () => SAMPLE_RESULTS;
    const selected: SpotifyResource[] = [];

    renderSearchResults(transport, {
      query: "m83",
      onSelect: (res) => selected.push(res),
    });

    await screen.findByText("Midnight City");

    // 1. Select a Track from the initial Tracks tab
    fireEvent.click(screen.getByRole("button", { name: /Midnight City/i }));
    expect(selected).toEqual([{ type: "track", id: "trk-1" }]);

    // 2. Switch to Playlists tab and select a Playlist
    const playlistsTab = screen.getByRole("tab", { name: /Playlists/i });
    fireEvent.click(playlistsTab);

    expect(playlistsTab.getAttribute("aria-selected")).toBe("true");
    expect(
      document
        .getElementById("spotidex-panel-playlists")
        ?.hasAttribute("inert"),
    ).toBe(false);
    expect(
      document.getElementById("spotidex-panel-tracks")?.hasAttribute("inert"),
    ).toBe(true);

    expect(screen.getByText("Spotidex Editorial")).toBeTruthy();
    expect(screen.getByText("12 songs")).toBeTruthy();
    expect(screen.getByText("1 song")).toBeTruthy();

    fireEvent.click(
      screen.getByRole("button", { name: /Synthwave Night Drive/i }),
    );
    expect(selected.at(-1)).toEqual({ type: "playlist", id: "pl-1" });

    // 3. Switch to Albums tab and select an Album
    const albumsTab = screen.getByRole("tab", { name: /Albums/i });
    fireEvent.click(albumsTab);

    expect(albumsTab.getAttribute("aria-selected")).toBe("true");
    expect(
      document.getElementById("spotidex-panel-albums")?.hasAttribute("inert"),
    ).toBe(false);
    expect(
      document
        .getElementById("spotidex-panel-playlists")
        ?.hasAttribute("inert"),
    ).toBe(true);

    expect(screen.getByText("22 songs")).toBeTruthy();
    fireEvent.click(
      screen.getByRole("button", { name: /Hurry Up, We're Dreaming/i }),
    );
    expect(selected.at(-1)).toEqual({ type: "album", id: "alb-1" });
  });

  it("renders dedicated empty states for Tracks, Playlists, and Albums when search returns no matches", async () => {
    const transport = new FakeSpotidexTransport();
    transport.searchHandler = () => ({
      tracks: [],
      playlists: [],
      albums: [],
    });

    renderSearchResults(transport, { query: "zzzz-no-match" });

    expect(await screen.findByText("0 results")).toBeTruthy();
    expect(screen.getByText("No tracks found")).toBeTruthy();

    fireEvent.click(screen.getByRole("tab", { name: /Playlists/i }));
    expect(screen.getByText("No playlists found")).toBeTruthy();

    fireEvent.click(screen.getByRole("tab", { name: /Albums/i }));
    expect(screen.getByText("No albums found")).toBeTruthy();
  });

  it("renders shared error-retry card on search failure and recovers cleanly on Try again", async () => {
    const transport = new FakeSpotidexTransport();
    let shouldFail = true;
    transport.searchHandler = () => {
      if (shouldFail) {
        throw new ApiError("Upstream Spotify timeout", 502, "spotify_error");
      }
      return SAMPLE_RESULTS;
    };

    renderSearchResults(transport, { query: "m83" });

    expect(
      await screen.findByRole("heading", { name: "Search couldn't finish" }),
    ).toBeTruthy();
    expect(
      screen.getByText(/Spotify metadata didn't respond for/i),
    ).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Home" })).toBeNull();

    shouldFail = false;
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));

    expect(await screen.findByText("Midnight City")).toBeTruthy();
    expect(transport.searchedQueries).toEqual(["m83", "m83"]);
  });
});
