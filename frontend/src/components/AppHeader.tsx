import { AnimatePresence, motion } from "motion/react";
import { useTheme } from "@/contexts/use-theme";
import { ChevronLeft, Moon, Sun } from "lucide-react";
import { FaGithub } from "react-icons/fa";
import { SpotidexMark } from "./SpotidexMark";
import { LIQUID_PILL_SWAP, LIQUID_SNAPPY } from "@/lib/motion";
import { cn } from "@/lib/utils";

type AppHeaderProps = {
  canGoBack?: boolean;
  onBack?: () => void;
  hasResource?: boolean;
  onHome?: () => void;
  isDownloading?: boolean;
};

export function AppHeader({
  canGoBack = false,
  onBack,
  hasResource = false,
  onHome,
  isDownloading = false,
}: AppHeaderProps) {
  const { theme, setTheme } = useTheme();

  const isDark =
    theme === "dark" ||
    (theme === "system" &&
      typeof window !== "undefined" &&
      window.matchMedia("(prefers-color-scheme: dark)").matches);

  const handleToggleTheme = () => {
    setTheme(isDark ? "light" : "dark");
  };

  return (
    <header className="sticky top-0 z-30 shrink-0 pt-[max(0.5rem,env(safe-area-inset-top,0px))]">
      <div className="mx-auto flex h-16 w-full max-w-[680px] items-center justify-between gap-3 px-4">
        <div className="flex min-w-0 items-center gap-2">
          <AnimatePresence mode="popLayout" initial={false}>
            {canGoBack ? (
              <motion.button
                key="header-back"
                type="button"
                variants={LIQUID_PILL_SWAP}
                initial="initial"
                animate="animate"
                exit="exit"
                whileTap={{ scale: 0.95 }}
                transition={LIQUID_SNAPPY}
                onClick={onBack}
                disabled={isDownloading}
                aria-label="Back to search results"
                className={cn(
                  "lg-glass inline-flex h-12 items-center gap-1 rounded-full pl-3 pr-4 text-[15px] font-semibold tracking-[-0.015em] text-foreground transition-colors",
                  "hover:bg-(--glass-chrome-hover) disabled:pointer-events-none disabled:opacity-45 cursor-pointer"
                )}
              >
                <ChevronLeft
                  className="relative z-10 size-[18px] text-primary"
                  strokeWidth={2.5}
                  aria-hidden="true"
                />
                <span className="relative z-10">Results</span>
              </motion.button>
            ) : (
              <motion.button
                key="header-brand"
                type="button"
                variants={LIQUID_PILL_SWAP}
                initial="initial"
                animate="animate"
                exit="exit"
                whileTap={
                  hasResource && !isDownloading ? { scale: 0.96 } : undefined
                }
                transition={LIQUID_SNAPPY}
                onClick={hasResource && !isDownloading ? onHome : undefined}
                disabled={!hasResource || isDownloading}
                aria-label={
                  hasResource ? "Return to Spotidex home" : "Spotidex"
                }
                className={cn(
                  "lg-glass inline-flex h-12 items-center gap-2.5 rounded-full pl-2 pr-4 text-left transition-colors",
                  hasResource && !isDownloading
                    ? "cursor-pointer hover:bg-(--glass-chrome-hover)"
                    : "cursor-default"
                )}
              >
                <SpotidexMark shape="circle" className="relative z-10 size-8" />
                <span className="relative z-10 font-heading text-[18px] font-bold tracking-[-0.025em] text-foreground">
                  Spotidex
                </span>
              </motion.button>
            )}
          </AnimatePresence>
        </div>

        <div className="flex items-center gap-2">
          <AnimatePresence mode="popLayout" initial={false}>
            {canGoBack && (
              <motion.button
                key="header-home"
                type="button"
                variants={LIQUID_PILL_SWAP}
                initial="initial"
                animate="animate"
                exit="exit"
                whileTap={{ scale: 0.93 }}
                transition={LIQUID_SNAPPY}
                onClick={onHome}
                disabled={isDownloading}
                aria-label="Go to Spotidex home"
                className="lg-glass inline-flex size-12 items-center justify-center rounded-full transition-colors hover:bg-(--glass-chrome-hover) disabled:pointer-events-none disabled:opacity-45 cursor-pointer"
                title="Home"
              >
                <SpotidexMark shape="circle" className="relative z-10 size-7" />
              </motion.button>
            )}
          </AnimatePresence>

          {/* Unified iOS 26 Liquid Glass utility capsule — matched 48px height */}
          <div className="lg-glass inline-flex h-12 items-center gap-2 rounded-full px-0.5">
            <motion.button
              type="button"
              whileTap={{ scale: 0.9 }}
              transition={LIQUID_SNAPPY}
              onClick={handleToggleTheme}
              aria-label={
                isDark ? "Switch to light mode" : "Switch to dark mode"
              }
              title={isDark ? "Light mode" : "Dark mode"}
              className="relative z-10 inline-flex size-11 items-center justify-center rounded-full text-muted-foreground transition-colors hover:bg-foreground/[0.06] hover:text-foreground dark:hover:bg-white/[0.08] cursor-pointer"
            >
              <AnimatePresence mode="wait" initial={false}>
                {isDark ? (
                  <motion.span
                    key="sun"
                    initial={{ opacity: 0, rotate: -45, scale: 0.7 }}
                    animate={{ opacity: 1, rotate: 0, scale: 1 }}
                    exit={{ opacity: 0, rotate: 45, scale: 0.7 }}
                    transition={{ duration: 0.18, ease: [0.22, 1, 0.36, 1] }}
                    className="inline-flex"
                  >
                    <Sun
                      className="size-[18px]"
                      strokeWidth={2}
                      aria-hidden="true"
                    />
                  </motion.span>
                ) : (
                  <motion.span
                    key="moon"
                    initial={{ opacity: 0, rotate: 45, scale: 0.7 }}
                    animate={{ opacity: 1, rotate: 0, scale: 1 }}
                    exit={{ opacity: 0, rotate: -45, scale: 0.7 }}
                    transition={{ duration: 0.18, ease: [0.22, 1, 0.36, 1] }}
                    className="inline-flex"
                  >
                    <Moon
                      className="size-[18px]"
                      strokeWidth={2}
                      aria-hidden="true"
                    />
                  </motion.span>
                )}
              </AnimatePresence>
            </motion.button>

            <motion.a
              href="https://github.com/libin-codes/spotidex-web"
              target="_blank"
              rel="noopener noreferrer"
              whileTap={{ scale: 0.9 }}
              transition={LIQUID_SNAPPY}
              aria-label="View Spotidex on GitHub"
              title="GitHub"
              className="relative z-10 inline-flex size-11 items-center justify-center rounded-full text-muted-foreground transition-colors hover:bg-foreground/[0.06] hover:text-foreground dark:hover:bg-white/[0.08]"
            >
              <FaGithub className="size-[18px]" aria-hidden="true" />
            </motion.a>
          </div>
        </div>
      </div>
    </header>
  );
}
