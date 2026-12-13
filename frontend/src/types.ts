export type TaskStatus =
  | "pending"
  | "ready"
  | "claimed"
  | "running"
  | "waiting_approval"
  | "done"
  | "failed";

export type AgentStatus = "idle" | "thinking" | "working" | "waiting" | "error";

export interface Agent {
  id: string;
  name: string;
  room: string;
  avatar: string;
  runtime: string;
  capabilities: string[];
  reads: string[];
  writes: string[];
  workers: number;
}

export interface Project {
  id: string;
  name: string;
  customer: string;
  status: "active" | "archived";
  created_at: string;
}

/** Task summary as carried by `task.created` / `task.updated` events. */
export interface TaskSummary {
  id: string;
  parent_id: string | null;
  title: string;
  capability: string;
  status: TaskStatus;
  priority: number;
  assigned_agent: string | null;
  worker_id: string | null;
  attempts: number;
  max_attempts: number;
  depends_on: string[];
  output_sections: string[];
  used_tokens: number;
  budget_tokens: number;
  /** USD, committed attempts only (live spend of a running attempt comes from llm.call). */
  cost_usd: number;
  requires_approval: boolean;
  result_summary: string | null;
  error: string | null;
}

/** WebSocket message (docs/TASARIM.md §7.2). */
export interface OfficeEvent {
  id: number;
  type: string;
  ts: string;
  project_id: string;
  task_id: string | null;
  agent_id: string | null;
  data: Record<string, unknown>;
}

export interface Upload {
  id: string;
  project_id: string;
  filename: string;
  size: number;
  content_type: string;
  sha256: string;
  created_at: string;
}

/** A file an agent produced (e.g. the quote Excel). */
export interface Artifact {
  id: string;
  project_id: string;
  task_id: string | null;
  agent_id: string | null;
  kind: string;
  filename: string;
  size: number;
  created_at: string;
}

export interface SectionRevision {
  section: string;
  revision: number;
  written_by_task: string | null;
  written_by_agent: string | null;
  data: Record<string, unknown>;
  created_at: string;
}

export interface OpenQuestion {
  id: string;
  question: string;
  asked_by?: string;
  context?: string;
  answer?: string;
  answered_by?: string;
}

export interface PriceStats {
  entries: number;
  newest_price_date: string | null;
}
