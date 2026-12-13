import { create } from "zustand";
import type { Agent, AgentStatus, OfficeEvent, Project, TaskSummary } from "./types";

export interface AgentLive {
  status: AgentStatus;
  taskId: string | null;
  activity: string | null;
  since: string | null;
  lastEventId: number;
}

export interface Speech {
  eventId: number;
  text: string;
  ts: string;
  /** Milliseconds the bubble should still be visible when the event arrived (0 = old). */
  showForMs: number;
}

export const SPEECH_VISIBLE_MS = 7000;

interface TrackedTask {
  task: TaskSummary;
  lastEventId: number;
  createdEventId: number;
  updatedTs: string;
  /** LLM spend of the attempt in progress (llm.call events since the last task update). */
  runCostUsd: number;
  runTokens: number;
}

export type Connection = "idle" | "connecting" | "replaying" | "live" | "offline";

const EVENT_LOG_LIMIT = 400;
const FILE_EVENTS = new Set(["upload.created", "artifact.created", "project_file.updated"]);

interface OfficeState {
  agents: Agent[];
  projects: Project[];
  projectId: string | null;
  connection: Connection;
  tasks: Record<string, TrackedTask>;
  agentLive: Record<string, AgentLive>;
  speech: Record<string, Speech>;
  log: OfficeEvent[];
  seen: Set<number>;
  maxSeen: number;
  /** Bumped when uploads, artifacts or Project File sections change (panels refetch). */
  filesVersion: number;
  selectedAgentId: string | null;

  setAgents: (agents: Agent[]) => void;
  setProjects: (projects: Project[]) => void;
  selectProject: (projectId: string | null) => void;
  setConnection: (connection: Connection) => void;
  selectAgent: (agentId: string | null) => void;
  applyEvents: (events: OfficeEvent[]) => void;
}

const emptyProjectState = () => ({
  tasks: {} as Record<string, TrackedTask>,
  agentLive: {} as Record<string, AgentLive>,
  speech: {} as Record<string, Speech>,
  log: [] as OfficeEvent[],
  seen: new Set<number>(),
  maxSeen: 0,
  filesVersion: 0,
});

export const useOffice = create<OfficeState>((set) => ({
  agents: [],
  projects: [],
  projectId: null,
  connection: "idle",
  selectedAgentId: null,
  ...emptyProjectState(),

  setAgents: (agents) => set({ agents }),
  setProjects: (projects) => set({ projects }),
  selectProject: (projectId) =>
    set((s) => (s.projectId === projectId ? s : { projectId, ...emptyProjectState() })),
  setConnection: (connection) => set({ connection }),
  selectAgent: (selectedAgentId) => set({ selectedAgentId }),

  applyEvents: (events) =>
    set((s) => {
      const fresh = events.filter((e) => e.project_id === s.projectId && !s.seen.has(e.id));
      if (fresh.length === 0) return s;
      const seen = new Set(s.seen);
      const tasks = { ...s.tasks };
      const agentLive = { ...s.agentLive };
      const speech = { ...s.speech };
      let maxSeen = s.maxSeen;
      let filesVersion = s.filesVersion;

      for (const e of fresh) {
        seen.add(e.id);
        maxSeen = Math.max(maxSeen, e.id);
        if (FILE_EVENTS.has(e.type)) filesVersion += 1;
        if (e.type === "task.created" || e.type === "task.updated") {
          const summary = e.data as unknown as TaskSummary;
          const prev = tasks[summary.id];
          // Late-committed events may arrive out of order: never move a task backwards.
          if (prev && prev.lastEventId > e.id) continue;
          tasks[summary.id] = {
            task: summary,
            lastEventId: e.id,
            createdEventId: prev?.createdEventId ?? e.id,
            updatedTs: e.ts,
            // The update commits the attempt's spend into task.cost_usd / used_tokens.
            runCostUsd: 0,
            runTokens: 0,
          };
        } else if (e.type === "llm.call" && e.task_id) {
          const prev = tasks[e.task_id];
          if (prev && prev.lastEventId < e.id) {
            tasks[e.task_id] = {
              ...prev,
              runCostUsd: prev.runCostUsd + Number(e.data.cost_usd ?? 0),
              runTokens: prev.runTokens + Number(e.data.total_tokens ?? 0),
            };
          }
        } else if (e.type === "agent.status" && e.agent_id) {
          const prev = agentLive[e.agent_id];
          if (prev && prev.lastEventId > e.id) continue;
          const d = e.data as { status: AgentStatus; task_id: string | null; activity: string | null };
          agentLive[e.agent_id] = {
            status: d.status,
            taskId: d.status === "idle" ? null : d.task_id,
            activity: d.activity,
            since: e.ts,
            lastEventId: e.id,
          };
        } else if (e.type === "agent.speech" && e.agent_id) {
          const prev = speech[e.agent_id];
          if (!prev || prev.eventId < e.id) {
            const age = Date.now() - new Date(e.ts).getTime();
            speech[e.agent_id] = {
              eventId: e.id,
              text: String(e.data.text ?? ""),
              ts: e.ts,
              // Replayed history must not pop old bubbles.
              showForMs: Math.max(0, SPEECH_VISIBLE_MS - Math.max(age, 0)),
            };
          }
        }
      }
      const log = [...s.log, ...fresh].sort((a, b) => a.id - b.id).slice(-EVENT_LOG_LIMIT);
      return { seen, tasks, agentLive, speech, log, maxSeen, filesVersion };
    }),
}));

export const orderedTasks = (tasks: Record<string, TrackedTask>) =>
  Object.values(tasks).sort((a, b) => a.createdEventId - b.createdEventId);

/** Spend of a task so far, including the attempt in progress. */
export const taskCost = (t: TrackedTask) => ({
  usd: (t.task.cost_usd ?? 0) + t.runCostUsd,
  tokens: t.task.used_tokens + t.runTokens,
});

export function totalCost(tracked: TrackedTask[]) {
  return tracked.reduce(
    (acc, t) => {
      const c = taskCost(t);
      return { usd: acc.usd + c.usd, tokens: acc.tokens + c.tokens };
    },
    { usd: 0, tokens: 0 },
  );
}

export type { TrackedTask };
