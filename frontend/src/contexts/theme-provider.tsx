import { useEffect, useState } from "react";
import { ThemeProviderContext } from "./theme-context";

type Theme = "dark" | "light" | "system";
type ResolvedTheme = "dark" | "light";

const THEME_COLOR_BY_APPEARANCE: Record<ResolvedTheme, string> = {
  light: "#ebf1f3",
  dark: "#070b0a",
};

function syncThemeColorMeta(resolved: ResolvedTheme): void {
  const head = window.document.head;
  if (!head) return;

  const existing = Array.from(
    head.querySelectorAll<HTMLMetaElement>('meta[name="theme-color"]')
  );

  let managed: HTMLMetaElement | null = null;
  for (const tag of existing) {
    if (!managed && !tag.hasAttribute("media")) {
      managed = tag;
    } else {
      tag.remove();
    }
  }

  if (!managed) {
    managed = window.document.createElement("meta");
    managed.setAttribute("name", "theme-color");
    head.appendChild(managed);
  }

  managed.setAttribute("content", THEME_COLOR_BY_APPEARANCE[resolved]);
}

type ThemeProviderProps = {
  children: React.ReactNode;
  defaultTheme?: Theme;
  storageKey?: string;
};

export function ThemeProvider({
  children,
  defaultTheme = "system",
  storageKey = "spotidex-theme",
  ...props
}: ThemeProviderProps) {
  const [theme, setTheme] = useState<Theme>(
    () => (localStorage.getItem(storageKey) as Theme) || defaultTheme
  );

  useEffect(() => {
    const root = window.document.documentElement;
    const media = window.matchMedia("(prefers-color-scheme: dark)");

    const applyTheme = () => {
      root.classList.remove("light", "dark");
      const resolved: ResolvedTheme =
        theme === "system" ? (media.matches ? "dark" : "light") : theme;
      root.classList.add(resolved);
      syncThemeColorMeta(resolved);
    };

    applyTheme();

    if (theme === "system") {
      media.addEventListener("change", applyTheme);
      return () => media.removeEventListener("change", applyTheme);
    }
  }, [theme]);

  const value = {
    theme,
    setTheme: (nextTheme: Theme) => {
      localStorage.setItem(storageKey, nextTheme);
      setTheme(nextTheme);
    },
  };

  return (
    <ThemeProviderContext.Provider {...props} value={value}>
      {children}
    </ThemeProviderContext.Provider>
  );
}
