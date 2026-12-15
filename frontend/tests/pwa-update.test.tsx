import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { toast } from "sonner";
import { ThemeProvider } from "@/contexts/theme-provider";
import { Toaster } from "@/components/ui/sonner";
import { usePwaUpdate } from "@/hooks/use-pwa-update";
import type {
  ServiceWorkerContainerLike,
  ServiceWorkerLike,
  ServiceWorkerRegistrationLike,
} from "@/lib/pwa";
import App from "@/App";

type ListenerMap = Map<string, Set<EventListenerOrEventListenerObject>>;

function dispatchToListeners(listeners: ListenerMap, type: string): void {
  const event = new Event(type);
  for (const listener of [...(listeners.get(type) ?? [])]) {
    if (typeof listener === "function") {
      listener(event);
    } else {
      listener.handleEvent(event);
    }
  }
}

class FakeServiceWorker implements ServiceWorkerLike {
  state: ServiceWorkerState;
  readonly postMessage = vi.fn<(message: unknown) => void>();
  private readonly listeners: ListenerMap = new Map();

  constructor(initialState: ServiceWorkerState = "installing") {
    this.state = initialState;
  }

  addEventListener(
    type: string,
    listener: EventListenerOrEventListenerObject
  ): void {
    const set = this.listeners.get(type) ?? new Set();
    set.add(listener);
    this.listeners.set(type, set);
  }

  removeEventListener(
    type: string,
    listener: EventListenerOrEventListenerObject
  ): void {
    this.listeners.get(type)?.delete(listener);
  }

  setState(nextState: ServiceWorkerState): void {
    this.state = nextState;
    dispatchToListeners(this.listeners, "statechange");
  }
}

class FakeServiceWorkerRegistration implements ServiceWorkerRegistrationLike {
  installing: FakeServiceWorker | null = null;
  waiting: FakeServiceWorker | null = null;
  readonly update = vi.fn<() => Promise<void>>(async () => {});
  private readonly listeners: ListenerMap = new Map();

  addEventListener(
    type: string,
    listener: EventListenerOrEventListenerObject
  ): void {
    const set = this.listeners.get(type) ?? new Set();
    set.add(listener);
    this.listeners.set(type, set);
  }

  removeEventListener(
    type: string,
    listener: EventListenerOrEventListenerObject
  ): void {
    this.listeners.get(type)?.delete(listener);
  }

  emitUpdateFound(worker: FakeServiceWorker): void {
    this.installing = worker;
    dispatchToListeners(this.listeners, "updatefound");
  }
}

class FakeServiceWorkerContainer implements ServiceWorkerContainerLike {
  controller: FakeServiceWorker | null;
  readonly registration: FakeServiceWorkerRegistration;
  readonly register: ReturnType<
    typeof vi.fn<
      (
        scriptURL: string,
        options?: RegistrationOptions
      ) => Promise<ServiceWorkerRegistrationLike>
    >
  >;
  private readonly listeners: ListenerMap = new Map();

  constructor(options: {
    controller?: FakeServiceWorker | null;
    waiting?: FakeServiceWorker | null;
  } = {}) {
    this.controller = options.controller ?? null;
    this.registration = new FakeServiceWorkerRegistration();
    this.registration.waiting = options.waiting ?? null;
    this.register = vi.fn(async () => this.registration);
  }

  addEventListener(
    type: string,
    listener: EventListenerOrEventListenerObject
  ): void {
    const set = this.listeners.get(type) ?? new Set();
    set.add(listener);
    this.listeners.set(type, set);
  }

  removeEventListener(
    type: string,
    listener: EventListenerOrEventListenerObject
  ): void {
    this.listeners.get(type)?.delete(listener);
  }

  emitControllerChange(nextController?: FakeServiceWorker): void {
    if (nextController) {
      this.controller = nextController;
    }
    dispatchToListeners(this.listeners, "controllerchange");
  }
}

function installMatchMediaStub(): void {
  Object.defineProperty(window, "matchMedia", {
    writable: true,
    configurable: true,
    value: (query: string): MediaQueryList =>
      ({
        matches: false,
        media: query,
        onchange: null,
        addEventListener: () => {},
        removeEventListener: () => {},
        addListener: () => {},
        removeListener: () => {},
        dispatchEvent: () => true,
      }) as MediaQueryList,
  });
}

function PwaUpdateHarness({
  isDownloading,
  isProd = true,
  serviceWorker,
  reload,
}: {
  isDownloading: boolean;
  isProd?: boolean;
  serviceWorker: ServiceWorkerContainerLike;
  reload: () => void;
}) {
  usePwaUpdate({
    isDownloading,
    isProd,
    serviceWorker,
    reload,
  });

  return (
    <ThemeProvider defaultTheme="light">
      <Toaster />
      <div data-testid="downloading-state">{String(isDownloading)}</div>
    </ThemeProvider>
  );
}

async function flushMicrotasksAndSonner(): Promise<void> {
  await act(async () => {
    await Promise.resolve();
    await new Promise((r) => setTimeout(r, 30));
  });
}

describe("PWA registration and Download Job-safe deferred update toast", () => {
  beforeEach(() => {
    installMatchMediaStub();
    toast.dismiss();
  });

  afterEach(async () => {
    toast.dismiss();
    await act(async () => {
      await new Promise((r) => setTimeout(r, 250));
    });
    cleanup();
  });

  it("does not register /sw.js outside production builds (protects Vite dev/HMR)", async () => {
    const container = new FakeServiceWorkerContainer({
      controller: new FakeServiceWorker("activated"),
      waiting: new FakeServiceWorker("installed"),
    });
    const reload = vi.fn();

    render(
      <PwaUpdateHarness
        isDownloading={false}
        isProd={false}
        serviceWorker={container}
        reload={reload}
      />
    );

    await flushMicrotasksAndSonner();

    expect(container.register).not.toHaveBeenCalled();
    expect(screen.queryByText("Update available")).toBeNull();
  });

  it("does not show an update toast on first-ever service worker install (controller === null)", async () => {
    const container = new FakeServiceWorkerContainer({ controller: null });
    const reload = vi.fn();

    render(
      <PwaUpdateHarness
        isDownloading={false}
        serviceWorker={container}
        reload={reload}
      />
    );

    await waitFor(() => {
      expect(container.register).toHaveBeenCalledWith("/sw.js");
    });

    const firstInstallWorker = new FakeServiceWorker("installing");
    act(() => {
      container.registration.emitUpdateFound(firstInstallWorker);
      firstInstallWorker.setState("installed");
    });

    await flushMicrotasksAndSonner();

    expect(screen.queryByText("Update available")).toBeNull();
    expect(reload).not.toHaveBeenCalled();
  });

  it("shows a single update toast for a waiting worker while idle and reloads once on controllerchange", async () => {
    const activeWorker = new FakeServiceWorker("activated");
    const waitingWorker = new FakeServiceWorker("installed");
    const container = new FakeServiceWorkerContainer({
      controller: activeWorker,
      waiting: waitingWorker,
    });
    const reload = vi.fn();

    render(
      <PwaUpdateHarness
        isDownloading={false}
        serviceWorker={container}
        reload={reload}
      />
    );

    expect(await screen.findByText("Update available")).toBeTruthy();
    expect(
      screen.getByText("Reload to get the latest version of Spotidex.")
    ).toBeTruthy();
    expect(screen.getAllByText("Update available")).toHaveLength(1);

    const reloadButton = screen.getByRole("button", { name: "Reload" });
    expect(reloadButton.className).toContain("min-h-11!");
    expect(reloadButton.className).toContain("h-11!");
    expect(reloadButton.className).not.toContain("h-8!");
    fireEvent.click(reloadButton);

    expect(waitingWorker.postMessage).toHaveBeenCalledTimes(1);
    expect(waitingWorker.postMessage).toHaveBeenCalledWith({
      type: "SKIP_WAITING",
    });
    expect(reload).not.toHaveBeenCalled();

    // Firing controllerchange multiple times must only reload once (no reload loop)
    act(() => {
      container.emitControllerChange(waitingWorker);
      container.emitControllerChange(waitingWorker);
    });

    expect(reload).toHaveBeenCalledTimes(1);
  });

  it("suppresses the update toast while a Download Job is active and surfaces it once downloading ends", async () => {
    const activeWorker = new FakeServiceWorker("activated");
    const container = new FakeServiceWorkerContainer({
      controller: activeWorker,
    });
    const reload = vi.fn();

    const { rerender } = render(
      <PwaUpdateHarness
        isDownloading={true}
        serviceWorker={container}
        reload={reload}
      />
    );

    await waitFor(() => {
      expect(container.register).toHaveBeenCalledWith("/sw.js");
    });

    // New worker finishes installing mid-Download Job
    const nextWorker = new FakeServiceWorker("installing");
    act(() => {
      container.registration.emitUpdateFound(nextWorker);
      container.registration.waiting = nextWorker;
      nextWorker.setState("installed");
    });

    await flushMicrotasksAndSonner();
    expect(screen.queryByText("Update available")).toBeNull();

    // Download Job completes -> toast surfaces immediately
    rerender(
      <PwaUpdateHarness
        isDownloading={false}
        serviceWorker={container}
        reload={reload}
      />
    );

    expect(await screen.findByText("Update available")).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "Reload" }));
    expect(nextWorker.postMessage).toHaveBeenCalledWith({
      type: "SKIP_WAITING",
    });

    act(() => {
      container.emitControllerChange(nextWorker);
    });
    expect(reload).toHaveBeenCalledTimes(1);
  });

  it("temporarily hides an undismissed update toast when a Download Job starts and restores it when idle", async () => {
    const activeWorker = new FakeServiceWorker("activated");
    const waitingWorker = new FakeServiceWorker("installed");
    const container = new FakeServiceWorkerContainer({
      controller: activeWorker,
      waiting: waitingWorker,
    });
    const reload = vi.fn();

    const { rerender } = render(
      <PwaUpdateHarness
        isDownloading={false}
        serviceWorker={container}
        reload={reload}
      />
    );

    expect(await screen.findByText("Update available")).toBeTruthy();

    // Start a Download Job without dismissing -> toast hides
    rerender(
      <PwaUpdateHarness
        isDownloading={true}
        serviceWorker={container}
        reload={reload}
      />
    );

    await waitFor(() => {
      expect(screen.queryByText("Update available")).toBeNull();
    });

    // Finish Download Job -> toast re-surfaces because user never dismissed it
    rerender(
      <PwaUpdateHarness
        isDownloading={false}
        serviceWorker={container}
        reload={reload}
      />
    );

    expect(await screen.findByText("Update available")).toBeTruthy();
  });

  it("does not re-toast after dismissal for the same waiting worker, but toasts when a newer waiting worker arrives", async () => {
    const activeWorker = new FakeServiceWorker("activated");
    const waitingV2 = new FakeServiceWorker("installed");
    const container = new FakeServiceWorkerContainer({
      controller: activeWorker,
      waiting: waitingV2,
    });
    const reload = vi.fn();

    const { rerender } = render(
      <PwaUpdateHarness
        isDownloading={false}
        serviceWorker={container}
        reload={reload}
      />
    );

    expect(await screen.findByText("Update available")).toBeTruthy();

    // User explicitly dismisses the toast for waitingV2
    const closeButton = screen.getByRole("button", { name: /close toast/i });
    fireEvent.click(closeButton);

    await waitFor(() => {
      expect(screen.queryByText("Update available")).toBeNull();
    });

    // Run another Download Job cycle -> must NOT re-toast for waitingV2
    rerender(
      <PwaUpdateHarness
        isDownloading={true}
        serviceWorker={container}
        reload={reload}
      />
    );
    await flushMicrotasksAndSonner();
    rerender(
      <PwaUpdateHarness
        isDownloading={false}
        serviceWorker={container}
        reload={reload}
      />
    );
    await flushMicrotasksAndSonner();
    expect(screen.queryByText("Update available")).toBeNull();

    // A brand-new deploy (waitingV3) installs -> MUST toast when idle
    const waitingV3 = new FakeServiceWorker("installing");
    act(() => {
      container.registration.emitUpdateFound(waitingV3);
      container.registration.waiting = waitingV3;
      waitingV3.setState("installed");
    });

    expect(await screen.findByText("Update available")).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "Reload" }));
    expect(waitingV3.postMessage).toHaveBeenCalledWith({
      type: "SKIP_WAITING",
    });
    expect(waitingV2.postMessage).not.toHaveBeenCalled();
  });

  it("fails silently without crashing or toasting when service worker registration rejects", async () => {
    const container = new FakeServiceWorkerContainer();
    container.register.mockRejectedValueOnce(new Error("SecurityError"));
    const reload = vi.fn();

    render(
      <PwaUpdateHarness
        isDownloading={false}
        serviceWorker={container}
        reload={reload}
      />
    );

    await flushMicrotasksAndSonner();

    expect(container.register).toHaveBeenCalledWith("/sw.js");
    expect(screen.queryByText("Update available")).toBeNull();
    expect(reload).not.toHaveBeenCalled();
  });

  it("immediately reloads once without deadlocking if another tab already activated the waiting worker", async () => {
    const activeWorker = new FakeServiceWorker("activated");
    const waitingWorker = new FakeServiceWorker("installed");
    const container = new FakeServiceWorkerContainer({
      controller: activeWorker,
      waiting: waitingWorker,
    });
    const reload = vi.fn();

    render(
      <PwaUpdateHarness
        isDownloading={false}
        serviceWorker={container}
        reload={reload}
      />
    );

    expect(await screen.findByText("Update available")).toBeTruthy();

    // Another tab activates the shared waiting worker and controllerchange fires before user clicks Reload
    act(() => {
      waitingWorker.setState("activating");
      waitingWorker.setState("activated");
      container.emitControllerChange(waitingWorker);
    });

    expect(reload).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole("button", { name: "Reload" }));

    expect(waitingWorker.postMessage).not.toHaveBeenCalled();
    expect(reload).toHaveBeenCalledTimes(1);

    // Extra controllerchange events must not cause a second reload
    act(() => {
      container.emitControllerChange(waitingWorker);
    });
    expect(reload).toHaveBeenCalledTimes(1);
  });

  it("dismisses the stale update toast and clears waiting state if the waiting worker becomes redundant", async () => {
    const activeWorker = new FakeServiceWorker("activated");
    const staleWaiting = new FakeServiceWorker("installed");
    const container = new FakeServiceWorkerContainer({
      controller: activeWorker,
      waiting: staleWaiting,
    });
    const reload = vi.fn();

    render(
      <PwaUpdateHarness
        isDownloading={false}
        serviceWorker={container}
        reload={reload}
      />
    );

    expect(await screen.findByText("Update available")).toBeTruthy();

    // Worker transitions to redundant while toast is open -> toast dismisses cleanly
    act(() => {
      staleWaiting.setState("redundant");
    });

    await waitFor(() => {
      expect(screen.queryByText("Update available")).toBeNull();
    });
    expect(staleWaiting.postMessage).not.toHaveBeenCalled();
    expect(reload).not.toHaveBeenCalled();

    // A newer waiting worker arriving afterwards still works cleanly
    const freshWaiting = new FakeServiceWorker("installing");
    act(() => {
      container.registration.emitUpdateFound(freshWaiting);
      container.registration.waiting = freshWaiting;
      freshWaiting.setState("installed");
    });

    expect(await screen.findByText("Update available")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Reload" }));
    expect(freshWaiting.postMessage).toHaveBeenCalledWith({
      type: "SKIP_WAITING",
    });

    act(() => {
      container.emitControllerChange(freshWaiting);
    });
    expect(reload).toHaveBeenCalledTimes(1);
  });

  it("does not post SKIP_WAITING or deadlock if Reload is clicked on an already-redundant waiting worker", async () => {
    const activeWorker = new FakeServiceWorker("activated");
    const staleWaiting = new FakeServiceWorker("installed");
    const container = new FakeServiceWorkerContainer({
      controller: activeWorker,
      waiting: staleWaiting,
    });
    const reload = vi.fn();

    render(
      <PwaUpdateHarness
        isDownloading={false}
        serviceWorker={container}
        reload={reload}
      />
    );

    expect(await screen.findByText("Update available")).toBeTruthy();

    // Simulate state becoming redundant right before Reload click fires (without waiting for re-render)
    staleWaiting.state = "redundant";
    fireEvent.click(screen.getByRole("button", { name: "Reload" }));

    expect(staleWaiting.postMessage).not.toHaveBeenCalled();
    expect(reload).not.toHaveBeenCalled();

    await waitFor(() => {
      expect(screen.queryByText("Update available")).toBeNull();
    });

    // Future update must not be deadlocked by reloadArmedRef
    const freshWaiting = new FakeServiceWorker("installing");
    act(() => {
      container.registration.emitUpdateFound(freshWaiting);
      container.registration.waiting = freshWaiting;
      freshWaiting.setState("installed");
    });

    expect(await screen.findByText("Update available")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Reload" }));
    expect(freshWaiting.postMessage).toHaveBeenCalledWith({
      type: "SKIP_WAITING",
    });
  });

  it("checks for service worker updates when returning to foreground and cleans up on unmount", async () => {
    const container = new FakeServiceWorkerContainer({
      controller: new FakeServiceWorker("activated"),
    });
    const reload = vi.fn();
    let currentTime = 1_000_000;
    const dateNowSpy = vi.spyOn(Date, "now").mockImplementation(() => currentTime);
    const originalVisibility = Object.getOwnPropertyDescriptor(
      document,
      "visibilityState"
    );

    const setVisibility = (state: DocumentVisibilityState) => {
      Object.defineProperty(document, "visibilityState", {
        configurable: true,
        value: state,
      });
      document.dispatchEvent(new Event("visibilitychange"));
    };

    try {
      const { unmount } = render(
        <PwaUpdateHarness
          isDownloading={false}
          serviceWorker={container}
          reload={reload}
        />
      );

      await waitFor(() => {
        expect(container.register).toHaveBeenCalledWith("/sw.js");
      });

      // Backgrounding must not trigger an update check
      setVisibility("hidden");
      expect(container.registration.update).not.toHaveBeenCalled();

      // Returning to foreground triggers registration.update()
      setVisibility("visible");
      expect(container.registration.update).toHaveBeenCalledTimes(1);

      // Rapid visibility flip within throttle window does not spam update()
      currentTime += 10_000;
      setVisibility("hidden");
      setVisibility("visible");
      expect(container.registration.update).toHaveBeenCalledTimes(1);

      // After throttle interval elapses, foreground resume checks again (and swallows rejections)
      container.registration.update.mockRejectedValueOnce(new Error("offline"));
      currentTime += 60_000;
      setVisibility("visible");
      expect(container.registration.update).toHaveBeenCalledTimes(2);
      await flushMicrotasksAndSonner();

      // Unmounting removes the visibilitychange listener cleanly
      unmount();
      currentTime += 120_000;
      setVisibility("visible");
      expect(container.registration.update).toHaveBeenCalledTimes(2);
    } finally {
      dateNowSpy.mockRestore();
      if (originalVisibility) {
        Object.defineProperty(document, "visibilityState", originalVisibility);
      } else {
        Reflect.deleteProperty(document, "visibilityState");
      }
    }
  });

  it("wires App with zero custom install prompts and never intercepts beforeinstallprompt", async () => {
    const container = new FakeServiceWorkerContainer({
      controller: new FakeServiceWorker("activated"),
    });
    const originalSw = Object.getOwnPropertyDescriptor(
      navigator,
      "serviceWorker"
    );
    Object.defineProperty(navigator, "serviceWorker", {
      configurable: true,
      value: container,
    });

    try {
      render(<App />);
      await flushMicrotasksAndSonner();

      // Test/dev environment is not PROD -> App must not register SW in dev
      expect(container.register).not.toHaveBeenCalled();

      // Native-only install UX: zero custom install buttons and no beforeinstallprompt interception
      expect(screen.queryByRole("button", { name: /install/i })).toBeNull();
      const installPromptEvent = new Event("beforeinstallprompt", {
        cancelable: true,
      });
      window.dispatchEvent(installPromptEvent);
      expect(installPromptEvent.defaultPrevented).toBe(false);
    } finally {
      if (originalSw) {
        Object.defineProperty(navigator, "serviceWorker", originalSw);
      } else {
        Reflect.deleteProperty(navigator, "serviceWorker");
      }
    }
  });
});
