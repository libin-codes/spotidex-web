import {
  copyFileSync,
  existsSync,
  mkdtempSync,
  readFileSync,
  rmSync,
  writeFileSync,
} from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { build as viteBuild } from "vite";
import { describe, expect, it, vi } from "vitest";
import { stampServiceWorkerVersion } from "../scripts/sw-version-plugin.ts";

const THIS_DIR = dirname(fileURLToPath(import.meta.url));
const FRONTEND_DIR = resolve(THIS_DIR, "..");
const PUBLIC_DIR = resolve(FRONTEND_DIR, "public");
const SW_ORIGIN = "https://spotidex.app";

type SwListener = (event: unknown) => void;

type FakeRequestLike = {
  url: string;
  method: string;
  mode: RequestMode;
};

class FakeCache {
  readonly entries = new Map<string, Response>();
  private readonly fetcher: (input: string | FakeRequestLike) => Promise<Response>;

  constructor(fetcher: (input: string | FakeRequestLike) => Promise<Response>) {
    this.fetcher = fetcher;
  }

  private normalizeKey(input: string | FakeRequestLike): string {
    const rawUrl = typeof input === "string" ? input : input.url;
    return new URL(rawUrl, SW_ORIGIN).href;
  }

  async add(input: string | FakeRequestLike): Promise<void> {
    const response = await this.fetcher(input);
    if (!response.ok) {
      throw new TypeError(`Failed to cache ${this.normalizeKey(input)}`);
    }
    this.entries.set(this.normalizeKey(input), response);
  }

  async put(input: string | FakeRequestLike, response: Response): Promise<void> {
    this.entries.set(this.normalizeKey(input), response);
  }

  async match(input: string | FakeRequestLike): Promise<Response | undefined> {
    return this.entries.get(this.normalizeKey(input));
  }

  async keys(): Promise<string[]> {
    return Array.from(this.entries.keys());
  }
}

class FakeCacheStorage {
  readonly caches = new Map<string, FakeCache>();
  private readonly fetcher: (input: string | FakeRequestLike) => Promise<Response>;

  constructor(fetcher: (input: string | FakeRequestLike) => Promise<Response>) {
    this.fetcher = fetcher;
  }

  async open(cacheName: string): Promise<FakeCache> {
    let cache = this.caches.get(cacheName);
    if (!cache) {
      cache = new FakeCache(this.fetcher);
      this.caches.set(cacheName, cache);
    }
    return cache;
  }

  async keys(): Promise<string[]> {
    return Array.from(this.caches.keys());
  }

  async delete(cacheName: string): Promise<boolean> {
    return this.caches.delete(cacheName);
  }

  async match(input: string | FakeRequestLike): Promise<Response | undefined> {
    for (const cache of this.caches.values()) {
      const hit = await cache.match(input);
      if (hit) return hit;
    }
    return undefined;
  }
}

function createServiceWorkerHarness(
  swSource: string,
  options: {
    fetchImpl?: (input: string | FakeRequestLike) => Promise<Response>;
  } = {}
) {
  const listeners = new Map<string, SwListener[]>();
  const defaultFetch = vi.fn(async (input: string | FakeRequestLike) => {
    const rawUrl = typeof input === "string" ? input : input.url;
    const url = new URL(rawUrl, SW_ORIGIN);
    if (url.pathname === "/offline.html") {
      return new Response("<html><body>Offline fallback</body></html>", {
        status: 200,
        headers: { "Content-Type": "text/html; charset=utf-8" },
      });
    }
    return new Response(`live:${url.pathname}`, {
      status: 200,
      headers: { "Content-Type": "text/html; charset=utf-8" },
    });
  });

  const fetchSpy = vi.fn((input: string | FakeRequestLike) =>
    options.fetchImpl ? options.fetchImpl(input) : defaultFetch(input)
  );
  const cacheStorage = new FakeCacheStorage(fetchSpy);
  const skipWaiting = vi.fn(() => Promise.resolve());
  const claim = vi.fn(() => Promise.resolve());

  const swSelf = {
    location: new URL(`${SW_ORIGIN}/sw.js`),
    skipWaiting,
    clients: { claim },
    addEventListener(type: string, listener: SwListener) {
      const existing = listeners.get(type) ?? [];
      existing.push(listener);
      listeners.set(type, existing);
    },
  };

  const evaluateSw = new Function(
    "self",
    "caches",
    "fetch",
    "URL",
    "Response",
    swSource
  );
  evaluateSw(swSelf, cacheStorage, fetchSpy, URL, Response);

  async function dispatchExtendable(type: "install" | "activate"): Promise<void> {
    const promises: Promise<unknown>[] = [];
    const event = {
      waitUntil(promise: Promise<unknown>) {
        promises.push(promise);
      },
    };
    for (const listener of listeners.get(type) ?? []) {
      listener(event);
    }
    await Promise.all(promises);
  }

  function dispatchMessage(data: unknown): void {
    const event = { data };
    for (const listener of listeners.get("message") ?? []) {
      listener(event);
    }
  }

  function dispatchFetch(request: FakeRequestLike): {
    responded: boolean;
    responsePromise: Promise<Response> | null;
  } {
    let responded = false;
    let responsePromise: Promise<Response> | null = null;
    const event = {
      request,
      respondWith(responseOrPromise: Response | Promise<Response>) {
        responded = true;
        responsePromise = Promise.resolve(responseOrPromise);
      },
    };
    for (const listener of listeners.get("fetch") ?? []) {
      listener(event);
    }
    return { responded, responsePromise };
  }

  return {
    cacheStorage,
    fetchSpy,
    skipWaiting,
    claim,
    dispatchInstall: () => dispatchExtendable("install"),
    dispatchActivate: () => dispatchExtendable("activate"),
    dispatchMessage,
    dispatchFetch,
  };
}

function assertSelfContainedOfflineDocument(html: string): void {
  const doc = new DOMParser().parseFromString(html, "text/html");

  // Zero external network requests: no external stylesheets, scripts, images, or http(s) URLs
  expect(doc.querySelectorAll('link[rel="stylesheet"]')).toHaveLength(0);
  expect(doc.querySelectorAll("link[href]")).toHaveLength(0);
  expect(doc.querySelectorAll("script[src]")).toHaveLength(0);
  expect(doc.querySelectorAll("img[src]")).toHaveLength(0);
  expect(html).not.toMatch(/https?:\/\//i);
  expect(html).not.toMatch(/@import\b/i);
  expect(html).not.toMatch(/url\(\s*['"]?(?:https?:|\/)/i);

  // Light and Dark theme support matching Spotidex's exact surface colors
  const lightThemeMeta = doc.querySelector(
    'meta[name="theme-color"][media="(prefers-color-scheme: light)"]'
  );
  const darkThemeMeta = doc.querySelector(
    'meta[name="theme-color"][media="(prefers-color-scheme: dark)"]'
  );
  expect(lightThemeMeta?.getAttribute("content")).toBe("#ebf1f3");
  expect(darkThemeMeta?.getAttribute("content")).toBe("#070b0a");

  const inlineStyle = Array.from(doc.querySelectorAll("style"))
    .map((el) => el.textContent ?? "")
    .join("\n");
  expect(inlineStyle).toContain("#ebf1f3");
  expect(inlineStyle).toContain("#070b0a");
  expect(inlineStyle).toContain("prefers-color-scheme: dark");

  // Inline Spotidex SVG mark matching favicon.svg geometry
  const svg = doc.querySelector('svg[viewBox="0 0 64 64"]');
  expect(svg).not.toBeNull();
  const pathData = Array.from(svg!.querySelectorAll("path"))
    .map((p) => p.getAttribute("d") ?? "")
    .join(" ");
  expect(pathData).toContain("M18 22.5");
  expect(pathData).toContain("M32 34.5V47.5");

  // Honest Spotidex copy in canonical domain language
  const textContent = doc.body.textContent ?? "";
  expect(textContent).toMatch(/spotidex/i);
  expect(textContent).toMatch(/offline/i);
  expect(textContent).toMatch(/internet connection/i);
  expect(textContent).toMatch(/spotify/i);

  // Working Retry button wired to reload
  const retryButton = Array.from(doc.querySelectorAll("button")).find((btn) =>
    /retry/i.test(btn.textContent ?? "")
  );
  expect(retryButton).toBeDefined();

  // Execute the inline script in a minimal DOM/window context to verify Retry triggers reload
  const inlineScripts = Array.from(doc.querySelectorAll("script"))
    .filter((s) => !s.hasAttribute("src"))
    .map((s) => s.textContent ?? "")
    .join("\n");

  const reload = vi.fn();
  const scriptRunner = new Function("document", "window", inlineScripts);
  scriptRunner(doc, { location: { reload } });

  retryButton!.click();
  expect(reload).toHaveBeenCalledTimes(1);
}

describe("Branded offline fallback page (offline.html)", () => {
  it("is 100% self-contained with Light/Dark theming, Spotidex mark, honest copy, and working Retry", () => {
    const offlinePath = resolve(PUBLIC_DIR, "offline.html");
    expect(existsSync(offlinePath)).toBe(true);

    const html = readFileSync(offlinePath, "utf-8");
    assertSelfContainedOfflineDocument(html);
  });
});

describe("Minimal pass-through service worker (sw.js)", () => {
  function loadSwSource(): string {
    const swPath = resolve(PUBLIC_DIR, "sw.js");
    expect(existsSync(swPath)).toBe(true);
    return readFileSync(swPath, "utf-8");
  }

  it("caches only /offline.html on install and never calls skipWaiting automatically", async () => {
    const harness = createServiceWorkerHarness(loadSwSource());
    await harness.dispatchInstall();

    expect(harness.skipWaiting).not.toHaveBeenCalled();

    const cacheNames = await harness.cacheStorage.keys();
    expect(cacheNames).toHaveLength(1);
    expect(cacheNames[0]).toMatch(/^spotidex-offline-/);

    const cache = await harness.cacheStorage.open(cacheNames[0]);
    expect(await cache.keys()).toEqual([`${SW_ORIGIN}/offline.html`]);
  });

  it("prunes obsolete spotidex-offline-* caches on activate while preserving current and unrelated caches", async () => {
    const harness = createServiceWorkerHarness(loadSwSource());
    await harness.cacheStorage.open("spotidex-offline-old-v1");
    await harness.cacheStorage.open("spotidex-offline-old-v2");
    await harness.cacheStorage.open("unrelated-third-party-cache");

    await harness.dispatchInstall();
    await harness.dispatchActivate();

    const remainingCaches = await harness.cacheStorage.keys();
    expect(remainingCaches).not.toContain("spotidex-offline-old-v1");
    expect(remainingCaches).not.toContain("spotidex-offline-old-v2");
    expect(remainingCaches).toContain("unrelated-third-party-cache");
    expect(
      remainingCaches.filter((name) => name.startsWith("spotidex-offline-"))
    ).toHaveLength(1);
  });

  it("activates via skipWaiting only when receiving a SKIP_WAITING message", () => {
    const harness = createServiceWorkerHarness(loadSwSource());

    harness.dispatchMessage(null);
    harness.dispatchMessage({ type: "OTHER" });
    expect(harness.skipWaiting).not.toHaveBeenCalled();

    harness.dispatchMessage({ type: "SKIP_WAITING" });
    expect(harness.skipWaiting).toHaveBeenCalledTimes(1);
  });

  it("strictly bypasses non-GET, cross-origin, /api/* (including Artifact downloads & WebSocket paths), and non-navigation requests", () => {
    const harness = createServiceWorkerHarness(loadSwSource());

    const bypassedRequests: FakeRequestLike[] = [
      // Non-GET requests
      { url: `${SW_ORIGIN}/`, method: "POST", mode: "navigate" },
      { url: `${SW_ORIGIN}/api/download/track`, method: "POST", mode: "cors" },
      { url: `${SW_ORIGIN}/api/download/123`, method: "DELETE", mode: "cors" },
      { url: `${SW_ORIGIN}/api/download/123/file`, method: "HEAD", mode: "cors" },
      // Cross-origin requests (even top-level navigations)
      { url: "https://external.example/track/123", method: "GET", mode: "navigate" },
      { url: "https://api.spotidex.example/download/123/file", method: "GET", mode: "navigate" },
      { url: "https://i.scdn.co/image/cover.jpg", method: "GET", mode: "no-cors" },
      // Same-origin /api routes (ADR-0001: lookups, WebSockets, ephemeral Artifacts)
      { url: `${SW_ORIGIN}/api`, method: "GET", mode: "navigate" },
      { url: `${SW_ORIGIN}/api/search?q=daft`, method: "GET", mode: "cors" },
      { url: `${SW_ORIGIN}/api/search?q=daft`, method: "GET", mode: "navigate" },
      { url: `${SW_ORIGIN}/api/download/123/file`, method: "GET", mode: "navigate" },
      { url: `${SW_ORIGIN}/api/download/123/file`, method: "GET", mode: "cors" },
      { url: `${SW_ORIGIN}/api/download/123/status`, method: "GET", mode: "cors" },
      { url: `${SW_ORIGIN}/api/download/123/status`, method: "GET", mode: "navigate" },
      // Non-navigation same-origin subresources
      { url: `${SW_ORIGIN}/assets/index-abc123.js`, method: "GET", mode: "cors" },
      { url: `${SW_ORIGIN}/assets/index-abc123.css`, method: "GET", mode: "no-cors" },
      { url: `${SW_ORIGIN}/favicon.svg`, method: "GET", mode: "no-cors" },
      { url: `${SW_ORIGIN}/manifest.webmanifest`, method: "GET", mode: "same-origin" },
      { url: `${SW_ORIGIN}/`, method: "GET", mode: "same-origin" },
    ];

    for (const req of bypassedRequests) {
      const result = harness.dispatchFetch(req);
      expect(
        result.responded,
        `expected bypass (no respondWith) for ${req.method} ${req.url} (${req.mode})`
      ).toBe(false);
    }

    expect(harness.fetchSpy).not.toHaveBeenCalled();
  });

  it("passes online same-origin navigations straight to network without caching normal HTML", async () => {
    const harness = createServiceWorkerHarness(loadSwSource());
    await harness.dispatchInstall();
    harness.fetchSpy.mockClear();

    const navRequest: FakeRequestLike = {
      url: `${SW_ORIGIN}/`,
      method: "GET",
      mode: "navigate",
    };

    const result = harness.dispatchFetch(navRequest);
    expect(result.responded).toBe(true);
    const response = await result.responsePromise;
    expect(response?.status).toBe(200);
    expect(await response?.text()).toBe("live:/");
    expect(harness.fetchSpy).toHaveBeenCalledTimes(1);

    // Ensure normal HTML navigation response was NOT written to cache
    const cacheNames = await harness.cacheStorage.keys();
    expect(cacheNames).toHaveLength(1);
    const cache = await harness.cacheStorage.open(cacheNames[0]);
    expect(await cache.keys()).toEqual([`${SW_ORIGIN}/offline.html`]);
  });

  it("serves cached /offline.html when a same-origin navigation fails offline", async () => {
    let isOnline = true;
    const harness = createServiceWorkerHarness(loadSwSource(), {
      fetchImpl: async (input) => {
        const rawUrl = typeof input === "string" ? input : input.url;
        const url = new URL(rawUrl, SW_ORIGIN);
        if (!isOnline) {
          throw new TypeError("Failed to fetch");
        }
        if (url.pathname === "/offline.html") {
          return new Response("<html><body>Spotidex Offline Fallback</body></html>", {
            status: 200,
            headers: { "Content-Type": "text/html; charset=utf-8" },
          });
        }
        return new Response("live", { status: 200 });
      },
    });

    await harness.dispatchInstall();
    isOnline = false;

    const result = harness.dispatchFetch({
      url: `${SW_ORIGIN}/`,
      method: "GET",
      mode: "navigate",
    });

    expect(result.responded).toBe(true);
    const response = await result.responsePromise;
    expect(response?.status).toBe(200);
    expect(await response?.text()).toContain("Spotidex Offline Fallback");
  });
});

describe("Production build PWA artifacts (dist/sw.js & dist/offline.html)", () => {
  it(
    "injects a deterministic content-hash version stamp into dist/sw.js and emits self-contained dist/offline.html",
    async () => {
      const firstOutDir = mkdtempSync(join(tmpdir(), "spotidex-sw-build-1-"));
      const secondOutDir = mkdtempSync(join(tmpdir(), "spotidex-sw-build-2-"));

      try {
        await viteBuild({
          root: FRONTEND_DIR,
          configFile: resolve(FRONTEND_DIR, "vite.config.ts"),
          logLevel: "silent",
          build: {
            outDir: firstOutDir,
            emptyOutDir: true,
          },
        });
        await viteBuild({
          root: FRONTEND_DIR,
          configFile: resolve(FRONTEND_DIR, "vite.config.ts"),
          logLevel: "silent",
          build: {
            outDir: secondOutDir,
            emptyOutDir: true,
          },
        });

        const builtSw1 = readFileSync(join(firstOutDir, "sw.js"), "utf-8");
        const builtSw2 = readFileSync(join(secondOutDir, "sw.js"), "utf-8");

        // No raw placeholder remains; stamped with a real hex version digest
        expect(builtSw1).not.toContain("__SPOTIDEX_SW_VERSION__");
        const versionMatch = builtSw1.match(
          /const CACHE_VERSION = "([0-9a-f]{12})";/
        );
        expect(versionMatch).not.toBeNull();
        expect(builtSw1).toBe(builtSw2);

        // Built sw.js executes cleanly and uses the stamped cache name
        const harness = createServiceWorkerHarness(builtSw1);
        await harness.dispatchInstall();
        expect(await harness.cacheStorage.keys()).toEqual([
          `spotidex-offline-${versionMatch![1]}`,
        ]);

        // Built offline.html is present and 100% self-contained
        const builtOffline = readFileSync(
          join(firstOutDir, "offline.html"),
          "utf-8"
        );
        assertSelfContainedOfflineDocument(builtOffline);
      } finally {
        rmSync(firstOutDir, { recursive: true, force: true });
        rmSync(secondOutDir, { recursive: true, force: true });
      }
    },
    20_000
  );

  it("changes the stamped sw.js version whenever emitted bundle assets or offline.html change", () => {
    const dirA = mkdtempSync(join(tmpdir(), "spotidex-sw-stamp-a-"));
    const dirB = mkdtempSync(join(tmpdir(), "spotidex-sw-stamp-b-"));

    try {
      copyFileSync(resolve(PUBLIC_DIR, "sw.js"), join(dirA, "sw.js"));
      copyFileSync(resolve(PUBLIC_DIR, "offline.html"), join(dirA, "offline.html"));
      writeFileSync(join(dirA, "index.html"), "<script src='/assets/app-v1.js'></script>");

      copyFileSync(resolve(PUBLIC_DIR, "sw.js"), join(dirB, "sw.js"));
      copyFileSync(resolve(PUBLIC_DIR, "offline.html"), join(dirB, "offline.html"));
      writeFileSync(join(dirB, "index.html"), "<script src='/assets/app-v2.js'></script>");

      const versionA = stampServiceWorkerVersion(dirA);
      const versionB = stampServiceWorkerVersion(dirB);

      expect(versionA).toMatch(/^[0-9a-f]{12}$/);
      expect(versionB).toMatch(/^[0-9a-f]{12}$/);
      expect(versionA).not.toBe(versionB);
      expect(readFileSync(join(dirA, "sw.js"), "utf-8")).not.toBe(
        readFileSync(join(dirB, "sw.js"), "utf-8")
      );
    } finally {
      rmSync(dirA, { recursive: true, force: true });
      rmSync(dirB, { recursive: true, force: true });
    }
  });
});
