import { buildWebSocketUrl } from "./client";
import type { DownloadJob } from "./types";

export type DownloadProgressHandlers = {
  onUpdate: (job: DownloadJob) => void;
  onDisconnect: (closeCode?: number) => void;
  onHeartbeat?: () => void;
};

/**
 * Opens a single WebSocket subscription for a Download Job status stream.
 * Responds to server ping heartbeats and forwards job snapshots and unexpected
 * close codes without duplicating reconnect or terminal-state logic.
 */
export function connectDownloadProgress(
  jobId: string,
  handlers: DownloadProgressHandlers,
): () => void {
  const url = buildWebSocketUrl(
    `/download/${encodeURIComponent(jobId)}/status`,
  );

  let closedByClient = false;
  const ws = new WebSocket(url);

  ws.onmessage = (event) => {
    if (closedByClient) {
      return;
    }

    let payload: unknown;
    try {
      payload = JSON.parse(String(event.data));
    } catch {
      return;
    }

    if (payload && typeof payload === "object" && "type" in payload) {
      const frameType = (payload as { type?: unknown }).type;
      if (frameType === "ping") {
        handlers.onHeartbeat?.();
        if (ws.readyState === WebSocket.OPEN) {
          ws.send(JSON.stringify({ type: "pong" }));
        }
        return;
      }
      if (frameType === "pong") {
        handlers.onHeartbeat?.();
        return;
      }
    }

    handlers.onUpdate(payload as DownloadJob);
  };

  ws.onclose = (event) => {
    if (closedByClient) {
      return;
    }
    handlers.onDisconnect(event.code);
  };

  return () => {
    if (closedByClient) {
      return;
    }
    closedByClient = true;
    ws.close();
  };
}
