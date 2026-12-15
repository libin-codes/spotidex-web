import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { act, cleanup, fireEvent, render } from "@testing-library/react";
import { ThemeProvider } from "@/contexts/theme-provider";
import { useTheme } from "@/contexts/use-theme";

type MediaChangeListener = (event: MediaQueryListEvent) => void;

class FakeMatchMediaController {
  private isDark: boolean;
  private listeners = new Set<MediaChangeListener>();

  constructor(initialDark: boolean) {
    this.isDark = initialDark;
  }

  install(): void {
    const getIsDark = () => this.isDark;
    const listeners = this.listeners;

    Object.defineProperty(window, "matchMedia", {
      writable: true,
      configurable: true,
      value: (query: string): MediaQueryList => {
        return {
          get matches() {
            return query === "(prefers-color-scheme: dark)"
              ? getIsDark()
              : false;
          },
          media: query,
          onchange: null,
          addEventListener: (
            _type: string,
            listener: EventListenerOrEventListenerObject
          ) => {
            if (typeof listener === "function") {
              listeners.add(listener as MediaChangeListener);
            }
          },
          removeEventListener: (
            _type: string,
            listener: EventListenerOrEventListenerObject
          ) => {
            if (typeof listener === "function") {
              listeners.delete(listener as MediaChangeListener);
            }
          },
          addListener: () => {},
          removeListener: () => {},
          dispatchEvent: () => true,
        } as MediaQueryList;
      },
    });
  }

  setDark(nextDark: boolean): void {
    this.isDark = nextDark;
    const event = {
      matches: nextDark,
      media: "(prefers-color-scheme: dark)",
    } as MediaQueryListEvent;
    for (const listener of [...this.listeners]) {
      listener(event);
    }
  }
}

function ThemeControls() {
  const { theme, setTheme } = useTheme();
  return (
    <div>
      <span data-testid="current-theme">{theme}</span>
      <button type="button" onClick={() => setTheme("light")}>
        Light
      </button>
      <button type="button" onClick={() => setTheme("dark")}>
        Dark
      </button>
      <button type="button" onClick={() => setTheme("system")}>
        System
      </button>
    </div>
  );
}

function seedStaticMediaThemeColorTags(): void {
  const lightMeta = document.createElement("meta");
  lightMeta.setAttribute("name", "theme-color");
  lightMeta.setAttribute("content", "#ebf1f3");
  lightMeta.setAttribute("media", "(prefers-color-scheme: light)");

  const darkMeta = document.createElement("meta");
  darkMeta.setAttribute("name", "theme-color");
  darkMeta.setAttribute("content", "#070b0a");
  darkMeta.setAttribute("media", "(prefers-color-scheme: dark)");

  document.head.append(lightMeta, darkMeta);
}

function getThemeColorMetas(): HTMLMetaElement[] {
  return Array.from(
    document.head.querySelectorAll<HTMLMetaElement>('meta[name="theme-color"]')
  );
}

describe("ThemeProvider dynamic theme-color synchronization", () => {
  beforeEach(() => {
    localStorage.clear();
    document.documentElement.classList.remove("light", "dark");
    for (const meta of getThemeColorMetas()) {
      meta.remove();
    }
  });

  afterEach(() => {
    cleanup();
  });

  it("reconciles static media-query theme-color tags into a single managed tag on mount (light system)", () => {
    seedStaticMediaThemeColorTags();
    const media = new FakeMatchMediaController(false);
    media.install();

    render(
      <ThemeProvider defaultTheme="system">
        <ThemeControls />
      </ThemeProvider>
    );

    const metas = getThemeColorMetas();
    expect(metas).toHaveLength(1);
    expect(metas[0].getAttribute("content")).toBe("#ebf1f3");
    expect(metas[0].hasAttribute("media")).toBe(false);
    expect(document.documentElement.classList.contains("light")).toBe(true);
    expect(document.documentElement.classList.contains("dark")).toBe(false);
  });

  it("reconciles static media-query theme-color tags into dark color when system prefers dark", () => {
    seedStaticMediaThemeColorTags();
    const media = new FakeMatchMediaController(true);
    media.install();

    render(
      <ThemeProvider defaultTheme="system">
        <ThemeControls />
      </ThemeProvider>
    );

    const metas = getThemeColorMetas();
    expect(metas).toHaveLength(1);
    expect(metas[0].getAttribute("content")).toBe("#070b0a");
    expect(metas[0].hasAttribute("media")).toBe(false);
    expect(document.documentElement.classList.contains("dark")).toBe(true);
  });

  it("updates the single theme-color meta tag immediately on manual light/dark toggles", () => {
    seedStaticMediaThemeColorTags();
    const media = new FakeMatchMediaController(false);
    media.install();

    const { getByRole } = render(
      <ThemeProvider defaultTheme="system">
        <ThemeControls />
      </ThemeProvider>
    );

    expect(getThemeColorMetas()).toHaveLength(1);
    expect(getThemeColorMetas()[0].getAttribute("content")).toBe("#ebf1f3");

    fireEvent.click(getByRole("button", { name: "Dark" }));
    expect(getThemeColorMetas()).toHaveLength(1);
    expect(getThemeColorMetas()[0].getAttribute("content")).toBe("#070b0a");
    expect(getThemeColorMetas()[0].hasAttribute("media")).toBe(false);
    expect(document.documentElement.classList.contains("dark")).toBe(true);

    fireEvent.click(getByRole("button", { name: "Light" }));
    expect(getThemeColorMetas()).toHaveLength(1);
    expect(getThemeColorMetas()[0].getAttribute("content")).toBe("#ebf1f3");
    expect(document.documentElement.classList.contains("light")).toBe(true);
  });

  it("follows live prefers-color-scheme changes while on system, and stops once toggled manually", () => {
    const media = new FakeMatchMediaController(false);
    media.install();

    const { getByRole } = render(
      <ThemeProvider defaultTheme="system">
        <ThemeControls />
      </ThemeProvider>
    );

    expect(getThemeColorMetas()).toHaveLength(1);
    expect(getThemeColorMetas()[0].getAttribute("content")).toBe("#ebf1f3");

    act(() => {
      media.setDark(true);
    });
    expect(getThemeColorMetas()).toHaveLength(1);
    expect(getThemeColorMetas()[0].getAttribute("content")).toBe("#070b0a");
    expect(document.documentElement.classList.contains("dark")).toBe(true);

    act(() => {
      media.setDark(false);
    });
    expect(getThemeColorMetas()).toHaveLength(1);
    expect(getThemeColorMetas()[0].getAttribute("content")).toBe("#ebf1f3");
    expect(document.documentElement.classList.contains("light")).toBe(true);

    // Switch manually to light, then flip OS to dark — manual choice must hold
    fireEvent.click(getByRole("button", { name: "Light" }));
    act(() => {
      media.setDark(true);
    });
    expect(getThemeColorMetas()).toHaveLength(1);
    expect(getThemeColorMetas()[0].getAttribute("content")).toBe("#ebf1f3");
    expect(document.documentElement.classList.contains("light")).toBe(true);
  });
});
