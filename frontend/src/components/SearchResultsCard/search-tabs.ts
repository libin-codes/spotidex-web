export type SearchTab = "tracks" | "playlists" | "albums";

export type SearchTabDescriptor = {
  readonly id: SearchTab;
  readonly label: string;
  readonly emptyMessage: string;
  readonly tabId: string;
  readonly panelId: string;
};

export function getSearchTabId(tab: SearchTab): string {
  return `spotidex-tab-${tab}`;
}

export function getSearchPanelId(tab: SearchTab): string {
  return `spotidex-panel-${tab}`;
}

export const SEARCH_TABS: readonly SearchTabDescriptor[] = [
  {
    id: "tracks",
    label: "Tracks",
    emptyMessage: "No tracks found",
    tabId: getSearchTabId("tracks"),
    panelId: getSearchPanelId("tracks"),
  },
  {
    id: "playlists",
    label: "Playlists",
    emptyMessage: "No playlists found",
    tabId: getSearchTabId("playlists"),
    panelId: getSearchPanelId("playlists"),
  },
  {
    id: "albums",
    label: "Albums",
    emptyMessage: "No albums found",
    tabId: getSearchTabId("albums"),
    panelId: getSearchPanelId("albums"),
  },
] as const;

export const SEARCH_TAB_IDS: readonly SearchTab[] = SEARCH_TABS.map(
  (tab) => tab.id,
);
