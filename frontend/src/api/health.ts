export type ComponentStatus = "ok" | "error";

export interface Health {
  status: "ok" | "degraded";
  database: ComponentStatus;
  redis: ComponentStatus;
}

export async function fetchHealth(signal?: AbortSignal): Promise<Health> {
  const response = await fetch("/health", { signal });
  if (!response.ok) throw new Error(`HTTP ${response.status}`);
  return (await response.json()) as Health;
}
