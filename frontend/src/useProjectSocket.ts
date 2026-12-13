import { useEffect } from "react";
import { useOffice } from "./store";
import type { OfficeEvent } from "./types";

/** On reconnect, re-ask for a margin of older ids: events can commit out of id order. */
const RECONNECT_REPLAY_MARGIN = 200;

/**
 * Keeps one WebSocket open for the selected project. The server replays history
 * first (so a page refresh rebuilds the whole office), then streams live events.
 */
export function useProjectSocket(projectId: string | null) {
  useEffect(() => {
    if (!projectId) return;
    const { setConnection, applyEvents } = useOffice.getState();
    let socket: WebSocket | null = null;
    let retry = 0;
    let closed = false;
    let timer: number | undefined;
    let batch: OfficeEvent[] = [];
    let flushScheduled = false;

    const flush = () => {
      flushScheduled = false;
      const events = batch;
      batch = [];
      applyEvents(events);
    };

    const connect = () => {
      const { maxSeen } = useOffice.getState();
      const afterId = Math.max(0, maxSeen - RECONNECT_REPLAY_MARGIN);
      const scheme = window.location.protocol === "https:" ? "wss" : "ws";
      setConnection(maxSeen === 0 ? "replaying" : "connecting");
      socket = new WebSocket(
        `${scheme}://${window.location.host}/ws/projects/${projectId}?after_id=${afterId}`,
      );
      socket.onmessage = (msg) => {
        const event = JSON.parse(msg.data as string) as OfficeEvent;
        if (event.type === "replay.done") {
          flush();
          retry = 0;
          setConnection("live");
          return;
        }
        batch.push(event);
        if (!flushScheduled) {
          flushScheduled = true;
          requestAnimationFrame(flush);
        }
      };
      socket.onclose = () => {
        if (closed) return;
        setConnection("offline");
        retry = Math.min(retry + 1, 6);
        timer = window.setTimeout(connect, 500 * 2 ** retry);
      };
    };

    connect();
    return () => {
      closed = true;
      window.clearTimeout(timer);
      socket?.close();
    };
  }, [projectId]);
}
