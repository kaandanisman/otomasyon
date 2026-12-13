import type {
  Agent,
  Artifact,
  PriceStats,
  Project,
  SectionRevision,
  TaskSummary,
  Upload,
} from "../types";

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, {
    ...init,
    // FormData bodies set their own multipart Content-Type.
    headers:
      init?.body instanceof FormData
        ? init.headers
        : { "Content-Type": "application/json", ...init?.headers },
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
  uploadFiles: (projectId: string, files: File[]) => {
    const form = new FormData();
    for (const file of files) form.append("files", file);
    return request<Upload[]>(`/api/projects/${projectId}/uploads`, { method: "POST", body: form });
  },
  listUploads: (projectId: string) => request<Upload[]>(`/api/projects/${projectId}/uploads`),
  listArtifacts: (projectId: string) => request<Artifact[]>(`/api/projects/${projectId}/artifacts`),
  projectFile: (projectId: string) =>
    request<SectionRevision[]>(`/api/projects/${projectId}/project-file`),
  answerQuestion: (projectId: string, questionId: string, answer: string) =>
    request<SectionRevision>(
      `/api/projects/${projectId}/open-questions/${encodeURIComponent(questionId)}/answer`,
      { method: "POST", body: JSON.stringify({ answer }) },
    ),
  importPrices: (file: File, source: string) => {
    const form = new FormData();
    form.append("file", file);
    form.append("source", source);
    return request<{ imported: number; skipped: number }>("/api/prices/import", {
      method: "POST",
      body: form,
    });
  },
  priceStats: () => request<PriceStats>("/api/prices/stats"),
};

export const downloadUrl = {
  upload: (id: string) => `/api/uploads/${id}/download`,
  artifact: (id: string) => `/api/artifacts/${id}/download`,
};
