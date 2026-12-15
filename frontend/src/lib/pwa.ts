export const SW_SCRIPT_URL = "/sw.js";
export const SW_SKIP_WAITING_MESSAGE = { type: "SKIP_WAITING" } as const;

export interface ServiceWorkerLike {
  state: ServiceWorkerState;
  postMessage(message: unknown): void;
  addEventListener(
    type: string,
    listener: EventListenerOrEventListenerObject
  ): void;
  removeEventListener(
    type: string,
    listener: EventListenerOrEventListenerObject
  ): void;
}

export interface ServiceWorkerRegistrationLike {
  installing: ServiceWorkerLike | null;
  waiting: ServiceWorkerLike | null;
  addEventListener(
    type: string,
    listener: EventListenerOrEventListenerObject
  ): void;
  removeEventListener(
    type: string,
    listener: EventListenerOrEventListenerObject
  ): void;
}

export interface ServiceWorkerContainerLike {
  controller: ServiceWorkerLike | null;
  register(
    scriptURL: string,
    options?: RegistrationOptions
  ): Promise<ServiceWorkerRegistrationLike>;
  addEventListener(
    type: string,
    listener: EventListenerOrEventListenerObject
  ): void;
  removeEventListener(
    type: string,
    listener: EventListenerOrEventListenerObject
  ): void;
}

export interface RegisterPwaUpdateListenerOptions {
  onUpdateReady: (waitingWorker: ServiceWorkerLike) => void;
  isProd?: boolean;
  serviceWorker?: ServiceWorkerContainerLike | null;
  scriptUrl?: string;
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

/**
 * Registers the Spotidex pass-through service worker in production builds only
 * and invokes `onUpdateReady` whenever an updated worker is waiting to replace
 * an existing active controller. Never fires on first-ever install.
 */
export function registerPwaUpdateListener({
  onUpdateReady,
  isProd = import.meta.env.PROD,
  serviceWorker = resolveDefaultServiceWorker(),
  scriptUrl = SW_SCRIPT_URL,
}: RegisterPwaUpdateListenerOptions): () => void {
  if (!isProd || !serviceWorker) {
    return () => {};
  }

  let disposed = false;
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

    if (worker.state === "installed" && serviceWorker.controller !== null) {
      onUpdateReady(registration.waiting ?? worker);
      return;
    }

    const handleStateChange = () => {
      if (disposed) {
        return;
      }
      if (worker.state === "installed" && serviceWorker.controller !== null) {
        onUpdateReady(registration.waiting ?? worker);
      }
    };

    worker.addEventListener("statechange", handleStateChange);
    cleanups.push(() => {
      worker.removeEventListener("statechange", handleStateChange);
    });
  };

  void serviceWorker
    .register(scriptUrl)
    .then((registration) => {
      if (disposed) {
        return;
      }

      if (registration.waiting && serviceWorker.controller !== null) {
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
 */
export function activateWaitingServiceWorker(
  waitingWorker: Pick<ServiceWorkerLike, "postMessage">,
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

  let hasReloaded = false;
  const handleControllerChange = () => {
    if (hasReloaded) {
      return;
    }
    hasReloaded = true;
    container?.removeEventListener("controllerchange", handleControllerChange);
    reload();
  };

  container?.addEventListener("controllerchange", handleControllerChange);
  waitingWorker.postMessage(SW_SKIP_WAITING_MESSAGE);

  return () => {
    container?.removeEventListener("controllerchange", handleControllerChange);
  };
}
