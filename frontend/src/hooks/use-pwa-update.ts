import { useEffect, useRef, useState } from "react";
import { toast } from "sonner";
import {
  activateWaitingServiceWorker,
  registerPwaUpdateListener,
  type ServiceWorkerContainerLike,
  type ServiceWorkerLike,
} from "@/lib/pwa";

export interface UsePwaUpdateOptions {
  isDownloading: boolean;
  isProd?: boolean;
  serviceWorker?: ServiceWorkerContainerLike | null;
  reload?: () => void;
}

interface ActiveUpdateToast {
  id: string;
  showId: number;
  worker: ServiceWorkerLike;
}

/**
 * Registers the Spotidex service worker in production and surfaces a single,
 * Download Job-safe Sonner reload toast when a newer version is waiting.
 */
export function usePwaUpdate({
  isDownloading,
  isProd,
  serviceWorker,
  reload,
}: UsePwaUpdateOptions): void {
  const [waitingWorker, setWaitingWorker] = useState<ServiceWorkerLike | null>(
    null
  );
  const dismissedWorkersRef = useRef(new WeakSet<ServiceWorkerLike>());
  const activeToastRef = useRef<ActiveUpdateToast | null>(null);
  const showSeqRef = useRef(0);
  const reloadArmedRef = useRef(false);
  const cancelReloadListenerRef = useRef<(() => void) | null>(null);
  const reloadCallbackRef = useRef(reload);

  useEffect(() => {
    reloadCallbackRef.current = reload;
  }, [reload]);

  useEffect(() => {
    const unregister = registerPwaUpdateListener({
      isProd,
      serviceWorker,
      onUpdateReady: (worker) => {
        setWaitingWorker(worker);
      },
    });

    return () => {
      unregister();
      cancelReloadListenerRef.current?.();
      cancelReloadListenerRef.current = null;
      if (activeToastRef.current) {
        const toastId = activeToastRef.current.id;
        activeToastRef.current = null;
        toast.dismiss(toastId);
      }
    };
  }, [isProd, serviceWorker]);

  useEffect(() => {
    const hideActiveToast = () => {
      if (!activeToastRef.current) {
        return;
      }
      const prevId = activeToastRef.current.id;
      // Clear active ref BEFORE calling toast.dismiss so Sonner's async rAF
      // onDismiss callback recognizes this as programmatic suppression, not user dismissal.
      activeToastRef.current = null;
      toast.dismiss(prevId);
    };

    if (
      !waitingWorker ||
      isDownloading ||
      reloadArmedRef.current ||
      dismissedWorkersRef.current.has(waitingWorker)
    ) {
      hideActiveToast();
      return;
    }

    if (activeToastRef.current?.worker === waitingWorker) {
      return;
    }

    hideActiveToast();

    const showId = ++showSeqRef.current;
    const toastId = `spotidex-pwa-update-${showId}`;
    activeToastRef.current = { id: toastId, showId, worker: waitingWorker };

    toast.info("Update available", {
      id: toastId,
      description: "Reload to get the latest version of Spotidex.",
      duration: Infinity,
      closeButton: true,
      classNames: {
        toast: "rounded-3xl! gap-3!",
        description: "text-muted-foreground! text-xs!",
        actionButton:
          "rounded-full! bg-primary! text-primary-foreground! h-8! px-3.5! text-xs! font-semibold!",
      },
      action: {
        label: "Reload",
        onClick: () => {
          if (activeToastRef.current?.showId === showId) {
            activeToastRef.current = null;
          }
          if (reloadArmedRef.current) {
            return;
          }
          reloadArmedRef.current = true;
          cancelReloadListenerRef.current = activateWaitingServiceWorker(
            waitingWorker,
            {
              serviceWorker,
              reload: () => {
                if (reloadCallbackRef.current) {
                  reloadCallbackRef.current();
                } else {
                  window.location.reload();
                }
              },
            }
          );
        },
      },
      onDismiss: () => {
        if (activeToastRef.current?.showId === showId) {
          dismissedWorkersRef.current.add(waitingWorker);
          activeToastRef.current = null;
        }
      },
    });
  }, [waitingWorker, isDownloading, serviceWorker]);
}
