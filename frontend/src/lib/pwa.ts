export const SW_SCRIPT_URL = "/sw.js";
export const SW_SKIP_WAITING_MESSAGE = { type: "SKIP_WAITING" } as const;
export const SW_UPDATE_CHECK_MIN_INTERVAL_MS = 60_000;

export interface EventTargetLike {
  addEventListener(
    type: string,
    listener: EventListenerOrEventListenerObject
  ): void;
  removeEventListener(
    type: string,
    listener: EventListenerOrEventListenerObject
  ): void;
}

export interface ServiceWorkerLike extends EventTargetLike {
  state: ServiceWorkerState;
  postMessage(message: unknown): void;
}

export interface ServiceWorkerRegistrationLike extends EventTargetLike {
  installing: ServiceWorkerLike | null;
  waiting: ServiceWorkerLike | null;
  update(): Promise<unknown>;
}

export interface ServiceWorkerContainerLike extends EventTargetLike {
  controller: ServiceWorkerLike | null;
  register(
    scriptURL: string,
    options?: RegistrationOptions
  ): Promise<ServiceWorkerRegistrationLike>;
}

export interface RegisterPwaUpdateListenerOptions {
  onUpdateReady: (waitingWorker: ServiceWorkerLike) => void;
  isProd?: boolean;
  serviceWorker?: ServiceWorkerContainerLike | null;
  updateCheckIntervalMs?: number;
}

export interface ActivateWaitingServiceWorkerOptions {
  serviceWorker?: ServiceWorkerContainerLike | null;
  reload?: () => void;
}

function resolveDefaultServiceWorker(): ServiceWorkerContainerLike | null {
  if (typeof navigator === "undefined" || !("serviceWorker" in navigator)) {
    return null;
  }
  return navigator.serviceWorker ?? null;
}

function isInstalledUpdate(
  worker: ServiceWorkerLike | null,
  serviceWorker: ServiceWorkerContainerLike
): boolean {
  return (
    worker !== null &&
    worker.state === "installed" &&
    serviceWorker.controller !== null
  );
}

/**
 * Registers the Spotidex pass-through service worker in production builds only,
 * checks for updates when returning to foreground, and invokes `onUpdateReady`
 * whenever an updated worker is waiting to replace an existing active controller.
 * Never fires on first-ever install.
 */
export function registerPwaUpdateListener({
  onUpdateReady,
  isProd = import.meta.env.PROD,
  serviceWorker = resolveDefaultServiceWorker(),
  updateCheckIntervalMs = SW_UPDATE_CHECK_MIN_INTERVAL_MS,
}: RegisterPwaUpdateListenerOptions): () => void {
  if (!isProd || !serviceWorker) {
    return () => {};
  }

  let disposed = false;
  let lastUpdateCheckAt = -Infinity;
  const cleanups: Array<() => void> = [];
  const watchedWorkers = new WeakSet<ServiceWorkerLike>();

  const watchInstallingWorker = (
    registration: ServiceWorkerRegistrationLike,
    worker: ServiceWorkerLike | null
  ) => {
    if (!worker || watchedWorkers.has(worker)) {
      return;
    }
    watchedWorkers.add(worker);

    if (isInstalledUpdate(worker, serviceWorker)) {
      onUpdateReady(registration.waiting ?? worker);
      return;
    }

    const handleStateChange = () => {
      if (disposed) {
        return;
      }
      if (isInstalledUpdate(worker, serviceWorker)) {
        onUpdateReady(registration.waiting ?? worker);
      }
    };

    worker.addEventListener("statechange", handleStateChange);
    cleanups.push(() => {
      worker.removeEventListener("statechange", handleStateChange);
    });
  };

  void serviceWorker
    .register(SW_SCRIPT_URL)
    .then((registration) => {
      if (disposed) {
        return;
      }

      if (
        registration.waiting &&
        isInstalledUpdate(registration.waiting, serviceWorker)
      ) {
        onUpdateReady(registration.waiting);
      }

      watchInstallingWorker(registration, registration.installing);

      const handleUpdateFound = () => {
        if (disposed) {
          return;
        }
        watchInstallingWorker(registration, registration.installing);
      };

      registration.addEventListener("updatefound", handleUpdateFound);
      cleanups.push(() => {
        registration.removeEventListener("updatefound", handleUpdateFound);
      });

      if (typeof document !== "undefined") {
        const handleVisibilityChange = () => {
          if (disposed || document.visibilityState !== "visible") {
            return;
          }
          const now = Date.now();
          if (now - lastUpdateCheckAt < updateCheckIntervalMs) {
            return;
          }
          lastUpdateCheckAt = now;
          void registration.update().catch(() => {
            // Foreground update check failures (e.g. offline) must stay silent.
          });
        };

        document.addEventListener("visibilitychange", handleVisibilityChange);
        cleanups.push(() => {
          document.removeEventListener(
            "visibilitychange",
            handleVisibilityChange
          );
        });
      }
    })
    .catch(() => {
      // Service worker registration failure must never block normal web usage.
    });

  return () => {
    disposed = true;
    for (const cleanup of cleanups) {
      cleanup();
    }
    cleanups.length = 0;
  };
}

/**
 * Arms a one-shot `controllerchange` listener and requests activation of a
 * waiting service worker via `{ type: "SKIP_WAITING" }`.
 *
 * - If the worker is already `"activated"` (e.g., activated by another tab),
 *   immediately invokes `reload()` once without waiting for `controllerchange`.
 * - If the worker is `"redundant"`, returns a no-op cleanup without posting.
 */
export function activateWaitingServiceWorker(
  waitingWorker: ServiceWorkerLike,
  options: ActivateWaitingServiceWorkerOptions = {}
): () => void {
  const container =
    options.serviceWorker !== undefined
      ? options.serviceWorker
      : resolveDefaultServiceWorker();
  const reload =
    options.reload ??
    (() => {
      window.location.reload();
    });

  if (waitingWorker.state === "redundant") {
    return () => {};
  }

  if (waitingWorker.state === "activated") {
    reload();
    return () => {};
  }

  let settled = false;
  const cleanup = () => {
    container?.removeEventListener("controllerchange", handleControllerChange);
    waitingWorker.removeEventListener("statechange", handleStateChange);
  };

  const triggerReloadOnce = () => {
    if (settled) {
      return;
    }
    settled = true;
    cleanup();
    reload();
  };

  const handleControllerChange = () => {
    triggerReloadOnce();
  };

  const handleStateChange = () => {
    if (waitingWorker.state === "redundant") {
      settled = true;
      cleanup();
    } else if (waitingWorker.state === "activated") {
      triggerReloadOnce();
    }
  };

  container?.addEventListener("controllerchange", handleControllerChange);
  waitingWorker.addEventListener("statechange", handleStateChange);
  waitingWorker.postMessage(SW_SKIP_WAITING_MESSAGE);

  return cleanup;
}
