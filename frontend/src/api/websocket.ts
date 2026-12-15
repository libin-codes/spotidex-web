import type { DownloadJob } from "./types";

const MAX_RECONNECT_ATTEMPTS = 3;
const RECONNECT_DELAY_MS = 1500;

export function connectDownloadProgress(
  jobId: string,
  onUpdate: (job: DownloadJob) => void,
  onDisconnect?: () => void,
): () => void {
  const protocol = window.location.protocol === "https:" ? "wss:" : "ws:";
  const url = `${protocol}//${window.location.host}/api/download/${jobId}/status`;

  let ws: WebSocket | null = null;
  let closedByClient = false;
  let reachedTerminal = false;
  let reconnectAttempts = 0;
  let reconnectTimer: number | null = null;

  const connect = () => {
    ws = new WebSocket(url);

    ws.onmessage = (event) => {
      reconnectAttempts = 0;
      const payload: unknown = JSON.parse(event.data);
      if (payload && typeof payload === "object" && "type" in payload) {
        const frameType = (payload as { type?: unknown }).type;
        if (frameType === "ping") {
          if (ws?.readyState === WebSocket.OPEN) {
            ws.send(JSON.stringify({ type: "pong" }));
          }
          return;
        }
        if (frameType === "pong") {
          return;
        }
      }

      const job = payload as DownloadJob;
      if (
        job.status === "completed" ||
        job.status === "failed" ||
        job.status === "cancelled"
      ) {
        reachedTerminal = true;
      }
      onUpdate(job);
    };

    ws.onclose = (event) => {
      if (closedByClient || reachedTerminal) return;
      if (event.code === 4004) {
        onDisconnect?.();
        return;
      }
      if (reconnectAttempts < MAX_RECONNECT_ATTEMPTS) {
        reconnectAttempts += 1;
        reconnectTimer = window.setTimeout(connect, RECONNECT_DELAY_MS);
      } else {
        onDisconnect?.();
      }
    };
  };

  connect();

  return () => {
    closedByClient = true;
    if (reconnectTimer !== null) {
      window.clearTimeout(reconnectTimer);
      reconnectTimer = null;
    }
    ws?.close();
  };
}
