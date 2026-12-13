import { useEffect, useState } from "react";
import { fetchHealth, type Health } from "./api/health";

export type HealthState = { kind: "loading" } | { kind: "ok"; health: Health } | { kind: "down" };

export function useHealth(intervalMs = 10_000): HealthState {
  const [state, setState] = useState<HealthState>({ kind: "loading" });

  useEffect(() => {
    const controller = new AbortController();
    const poll = () =>
      fetchHealth(controller.signal)
        .then((health) => setState({ kind: "ok", health }))
        .catch(() => {
          if (!controller.signal.aborted) setState({ kind: "down" });
        });
    poll();
    const id = window.setInterval(poll, intervalMs);
    return () => {
      controller.abort();
      window.clearInterval(id);
    };
  }, [intervalMs]);

  return state;
}
