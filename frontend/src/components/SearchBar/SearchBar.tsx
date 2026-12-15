import { useRef, useState } from "react";
import { AnimatePresence, motion } from "motion/react";
import { ArrowRight, ClipboardPaste, Loader2, Search, X } from "lucide-react";
import { toast } from "sonner";
import { parseSpotifyUrl } from "@/api/parse-url";
import { LIQUID_SNAPPY, useLiquidPointer } from "@/lib/motion";
import { cn } from "@/lib/utils";
import type { SpotifyResource } from "../types";

type SearchBarProps = {
  onPaste: (resource: SpotifyResource) => void;
  onSearch: (query: string) => void;
  onClear: () => void;
  activeQuery?: string;
  hasResults: boolean;
  isLoading: boolean;
  isDownloading?: boolean;
};

export function SearchBar({
  onPaste,
  onSearch,
  onClear,
  activeQuery,
  hasResults,
  isLoading,
  isDownloading = false,
}: SearchBarProps) {
  const [prevActiveQuery, setPrevActiveQuery] = useState(activeQuery);
  const [prevHasResults, setPrevHasResults] = useState(hasResults);
  const [searchInput, setSearchInput] = useState(activeQuery ?? "");
  const inputRef = useRef<HTMLInputElement>(null);
  const dockGlare = useLiquidPointer<HTMLFormElement>();

  if (activeQuery !== prevActiveQuery || hasResults !== prevHasResults) {
    setPrevActiveQuery(activeQuery);
    setPrevHasResults(hasResults);
    if (activeQuery !== undefined) {
      setSearchInput(activeQuery);
    } else if (!hasResults) {
      setSearchInput("");
    }
  }

  const trimmedInput = searchInput.trim();
  const parsedInput = trimmedInput ? parseSpotifyUrl(trimmedInput) : null;
  const isLocked = isLoading || isDownloading;

  const actionKey = isLoading
    ? "loading"
    : trimmedInput
      ? parsedInput
        ? "open"
        : "search"
      : "paste";

  function submitText(raw: string) {
    const clean = raw.trim();
    if (!clean) return;
    const resource = parseSpotifyUrl(clean);
    if (resource) {
      onPaste(resource);
      setSearchInput("");
      inputRef.current?.blur();
    } else {
      onSearch(clean);
      inputRef.current?.blur();
    }
  }

  async function handleClipboardPaste() {
    if (isLocked) return;
    if (!navigator.clipboard?.readText) {
      inputRef.current?.focus();
      toast.info("Tap the box and paste your Spotify link.");
      return;
    }

    try {
      const clipText = (await navigator.clipboard.readText()).trim();
      if (!clipText) {
        inputRef.current?.focus();
        toast.info("Clipboard is empty — copy a Spotify link or type a song.");
        return;
      }

      const resource = parseSpotifyUrl(clipText);
      if (resource) {
        onPaste(resource);
        setSearchInput("");
        return;
      }

      setSearchInput(clipText);
      onSearch(clipText);
    } catch {
      inputRef.current?.focus();
      toast.info("Clipboard access blocked — paste directly into the search bar.");
    }
  }

  function handleClearInput() {
    setSearchInput("");
    if (hasResults && !isDownloading) {
      onClear();
    }
    inputRef.current?.focus();
  }

  function handlePrimaryAction() {
    if (isLocked) return;
    if (trimmedInput) {
      submitText(trimmedInput);
    } else {
      void handleClipboardPaste();
    }
  }

  const showClear = trimmedInput.length > 0;

  return (
    <div className="shrink-0 pt-2 pb-[max(0.875rem,env(safe-area-inset-bottom,0px))] md:pt-1">
      <div className="mx-auto w-full max-w-[680px] px-4">
        <form
          onSubmit={(e) => {
            e.preventDefault();
            handlePrimaryAction();
          }}
          {...dockGlare}
          className={cn(
            "lg-dock lg-glare flex h-14 items-center gap-2 overflow-hidden rounded-full pl-4 pr-1.5 transition-shadow duration-200",
            isLocked && "opacity-75"
          )}
        >
          <Search
            className="relative z-10 size-[18px] shrink-0 text-muted-foreground"
            strokeWidth={2.1}
            aria-hidden="true"
          />

          <input
            ref={inputRef}
            id="spotidex-search"
            name="query"
            type="search"
            enterKeyHint="search"
            autoComplete="off"
            autoCorrect="off"
            spellCheck={false}
            aria-label="Search Spotify or paste a Spotify link"
            placeholder={
              isDownloading ? "Saving in progress…" : "Search or paste link"
            }
            value={searchInput}
            disabled={isLocked}
            onChange={(e) => setSearchInput(e.target.value)}
            onPaste={(e) => {
              const text = e.clipboardData.getData("text");
              const resource = parseSpotifyUrl(text);
              if (resource) {
                e.preventDefault();
                onPaste(resource);
                setSearchInput("");
                inputRef.current?.blur();
              }
            }}
            className="relative z-10 h-full min-w-0 flex-1 bg-transparent text-[16px] text-foreground placeholder:text-muted-foreground focus:outline-none disabled:cursor-not-allowed [&::-webkit-search-cancel-button]:hidden"
          />

          <AnimatePresence initial={false}>
            {showClear && (
              <motion.button
                key="clear-btn"
                type="button"
                initial={{ opacity: 0, scale: 0.6 }}
                animate={{ opacity: 1, scale: 1 }}
                exit={{ opacity: 0, scale: 0.6 }}
                whileTap={{ scale: 0.88 }}
                transition={LIQUID_SNAPPY}
                onClick={handleClearInput}
                disabled={isLocked}
                aria-label="Clear search"
                className="relative z-10 inline-flex size-11 -mx-1 shrink-0 items-center justify-center rounded-full text-muted-foreground transition-colors hover:text-foreground cursor-pointer disabled:pointer-events-none disabled:opacity-40"
              >
                <span className="inline-flex size-7 items-center justify-center rounded-full bg-secondary ring-1 ring-inset ring-border">
                  <X className="size-3.5" strokeWidth={2.4} aria-hidden="true" />
                </span>
              </motion.button>
            )}
          </AnimatePresence>

          <motion.button
            type="submit"
            layout
            whileTap={isLocked ? undefined : { scale: 0.94 }}
            transition={LIQUID_SNAPPY}
            disabled={isLocked}
            className={cn(
              "relative z-10 inline-flex h-11 shrink-0 items-center justify-center rounded-full px-4 text-[14.5px] font-semibold tracking-[-0.01em] cursor-pointer overflow-hidden",
              isLocked
                ? "bg-secondary text-muted-foreground pointer-events-none"
                : "lg-emerald-btn hover:brightness-105"
            )}
          >
            <AnimatePresence mode="wait" initial={false}>
              <motion.span
                key={actionKey}
                initial={{ opacity: 0, y: 5 }}
                animate={{ opacity: 1, y: 0 }}
                exit={{ opacity: 0, y: -5 }}
                transition={{ duration: 0.16, ease: [0.22, 1, 0.36, 1] }}
                className="inline-flex items-center gap-1.5"
              >
                {isLoading ? (
                  <>
                    <Loader2 className="size-4 animate-spin" aria-hidden="true" />
                    <span>Finding</span>
                  </>
                ) : trimmedInput ? (
                  <>
                    <span>{parsedInput ? "Open" : "Search"}</span>
                    <ArrowRight
                      className="size-4"
                      strokeWidth={2.2}
                      aria-hidden="true"
                    />
                  </>
                ) : (
                  <>
                    <ClipboardPaste
                      className="size-4"
                      strokeWidth={2.1}
                      aria-hidden="true"
                    />
                    <span>Paste</span>
                  </>
                )}
              </motion.span>
            </AnimatePresence>
          </motion.button>
        </form>
      </div>
    </div>
  );
}
