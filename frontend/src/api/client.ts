import type { Agent, Project, TaskSummary } from "../types";

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, {
    ...init,
    headers: { "Content-Type": "application/json", ...init?.headers },
  });
  if (!response.ok) {
    let detail = `HTTP ${response.status}`;
    try {
      const body = (await response.json()) as { detail?: unknown };
      if (typeof body.detail === "string") detail = body.detail;
    } catch {
      /* not JSON */
    }
    throw new Error(detail);
  }
  return (await response.json()) as T;
}

export const api = {
  listAgents: () => request<Agent[]>("/api/agents"),
  listProjects: () => request<Project[]>("/api/projects"),
  createProject: (name: string, customer = "") =>
    request<Project>("/api/projects", { method: "POST", body: JSON.stringify({ name, customer }) }),
  submitPrompt: (projectId: string, text: string) =>
    request<TaskSummary[]>(`/api/projects/${projectId}/prompt`, {
      method: "POST",
      body: JSON.stringify({ text }),
    }),
};
