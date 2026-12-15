import { useState, useEffect, useCallback } from "react";
import { AnimatePresence, MotionConfig, motion } from "motion/react";
import { ThemeProvider } from "./contexts/theme-provider";
import { SearchBar } from "./components/SearchBar/SearchBar";
import { TrackCard } from "./components/TrackCard/TrackCard";
import { PlaylistCard } from "./components/PlaylistCard/PlaylistCard";
import { AlbumCard } from "./components/AlbumCard/AlbumCard";
import SearchResultsCard from "./components/SearchResultsCard/SearchResultsCard";
import { Toaster } from "@/components/ui/sonner";
import { AppHeader } from "./components/AppHeader";
import { EmptyOutline } from "./components/EmptyOutline";
import { AmbientBackdrop } from "./components/AmbientBackdrop";
import { LIQUID_SHEET_VARIANTS } from "./lib/motion";
import { usePwaUpdate } from "./hooks/use-pwa-update";
import type { SpotifyResource } from "./components/types";

function getResourceKey(resource: SpotifyResource | null): string {
  if (!resource) return "idle";
  if (resource.type === "search") return `search:${resource.query}`;
  return `${resource.type}:${resource.id}`;
}

function App() {
  const [resource, setResource] = useState<SpotifyResource | null>(null);
  const [lastSearch, setLastSearch] = useState<{
    type: "search";
    query: string;
  } | null>(null);
  const [isLoading, setIsLoading] = useState(false);
  const [isDownloading, setIsDownloading] = useState(false);
  const [ambientCoverUrl, setAmbientCoverUrl] = useState<string | null>(null);

  usePwaUpdate({ isDownloading });

  const handlePaste = useCallback((res: SpotifyResource) => {
    setResource(res);
    setLastSearch(null);
    setIsDownloading(false);
    setAmbientCoverUrl(null);
    window.history.pushState({ resource: res }, "");
  }, []);

  const handleSearch = useCallback((query: string) => {
    const searchRes = { type: "search" as const, query };
    setResource(searchRes);
    setLastSearch(searchRes);
    setIsDownloading(false);
    setAmbientCoverUrl(null);
    window.history.pushState({ resource: searchRes }, "");
  }, []);

  const handleSelect = useCallback(
    (selected: SpotifyResource) => {
      setResource(selected);
      setIsDownloading(false);
      setAmbientCoverUrl(null);
      window.history.pushState(
        {
          resource: selected,
          fromSearch: true,
          lastSearchQuery: lastSearch?.query,
        },
        ""
      );
    },
    [lastSearch?.query]
  );

  const handleBack = useCallback(() => {
    setIsDownloading(false);
    setAmbientCoverUrl(null);
    if (window.history.state?.fromSearch) {
      window.history.back();
    } else if (lastSearch) {
      setResource(lastSearch);
      window.history.pushState({ resource: lastSearch }, "");
    }
  }, [lastSearch]);

  const handleClear = useCallback(() => {
    setResource(null);
    setLastSearch(null);
    setIsDownloading(false);
    setAmbientCoverUrl(null);
    window.history.pushState(null, "");
  }, []);

  useEffect(() => {
    const handlePopState = (e: PopStateEvent) => {
      const stateResource = e.state?.resource as SpotifyResource | undefined;
      setResource(stateResource ?? null);
      setIsDownloading(false);
      setAmbientCoverUrl(null);

      if (stateResource?.type === "search") {
        setLastSearch(stateResource);
      } else if (e.state?.fromSearch && e.state?.lastSearchQuery) {
        setLastSearch({ type: "search", query: e.state.lastSearchQuery });
      } else if (!stateResource) {
        setLastSearch(null);
      }
    };

    window.addEventListener("popstate", handlePopState);
    return () => window.removeEventListener("popstate", handlePopState);
  }, []);

  const canGoBack =
    resource != null && resource.type !== "search" && lastSearch != null;

  const isIdle = resource == null;
  const activeAmbientCover =
    resource?.type === "track" ||
    resource?.type === "playlist" ||
    resource?.type === "album"
      ? ambientCoverUrl
      : null;

  const resourceKey = getResourceKey(resource);

  return (
    <MotionConfig reducedMotion="user">
      <ThemeProvider>
        <Toaster />
        <div className="relative flex h-dvh flex-col overflow-hidden bg-background text-foreground">
          <AmbientBackdrop coverUrl={activeAmbientCover} />

          <div className="relative z-10 flex min-h-0 flex-1 flex-col pl-[env(safe-area-inset-left,0px)] pr-[env(safe-area-inset-right,0px)]">
            <AppHeader
              canGoBack={canGoBack}
              onBack={handleBack}
              hasResource={resource != null}
              onHome={handleClear}
              isDownloading={isDownloading}
            />

            <div
              className={
                isIdle
                  ? "flex min-h-0 flex-1 flex-col md:justify-center md:gap-7 md:pb-20"
                  : "flex min-h-0 flex-1 flex-col"
              }
            >
              <main
                className={
                  isIdle
                    ? "mx-auto flex min-h-0 w-full max-w-[680px] flex-1 flex-col px-4 pt-1 pb-2 md:flex-none"
                    : "mx-auto flex min-h-0 w-full max-w-[680px] flex-1 flex-col px-4 pt-1 pb-2"
                }
              >
                <AnimatePresence mode="wait" initial={false}>
                  <motion.div
                    key={resourceKey}
                    variants={LIQUID_SHEET_VARIANTS}
                    initial="initial"
                    animate="animate"
                    exit="exit"
                    className={
                      isIdle
                        ? "flex min-h-0 flex-1 flex-col md:flex-none"
                        : "flex min-h-0 flex-1 flex-col"
                    }
                  >
                    {resource == null && <EmptyOutline />}
                    {resource?.type === "track" && (
                      <TrackCard
                        trackId={resource.id}
                        onLoadingChange={setIsLoading}
                        onDownloadingChange={setIsDownloading}
                        onCoverChange={setAmbientCoverUrl}
                        onClear={handleClear}
                      />
                    )}
                    {resource?.type === "playlist" && (
                      <PlaylistCard
                        playlistId={resource.id}
                        onLoadingChange={setIsLoading}
                        onDownloadingChange={setIsDownloading}
                        onCoverChange={setAmbientCoverUrl}
                        onClear={handleClear}
                      />
                    )}
                    {resource?.type === "album" && (
                      <AlbumCard
                        albumId={resource.id}
                        onLoadingChange={setIsLoading}
                        onDownloadingChange={setIsDownloading}
                        onCoverChange={setAmbientCoverUrl}
                        onClear={handleClear}
                      />
                    )}
                    {resource?.type === "search" && (
                      <SearchResultsCard
                        query={resource.query}
                        onSelect={handleSelect}
                        onLoadingChange={setIsLoading}
                      />
                    )}
                  </motion.div>
                </AnimatePresence>
              </main>

              <SearchBar
                onPaste={handlePaste}
                onSearch={handleSearch}
                onClear={handleClear}
                activeQuery={
                  resource?.type === "search"
                    ? resource.query
                    : lastSearch?.query
                }
                hasResults={resource != null}
                isLoading={isLoading}
                isDownloading={isDownloading}
              />
            </div>
          </div>
        </div>
      </ThemeProvider>
    </MotionConfig>
  );
}

export default App;
