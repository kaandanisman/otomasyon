import { formatTokens, formatUsd, splitName, TASK_STATUS } from "../labels";
import { orderedTasks, taskCost, type TrackedTask, useOffice } from "../store";
import type { TaskStatus } from "../types";

const COLUMNS: { id: string; title: string; statuses: TaskStatus[]; accent: string }[] = [
  { id: "pending", title: "Bekliyor", statuses: ["pending"], accent: "bg-slate-300" },
  { id: "ready", title: "Hazır", statuses: ["ready"], accent: "bg-sky-400" },
  { id: "active", title: "Çalışılıyor", statuses: ["claimed", "running"], accent: "bg-emerald-500" },
  { id: "approval", title: "Onay bekliyor", statuses: ["waiting_approval"], accent: "bg-violet-500" },
  { id: "done", title: "Tamamlandı", statuses: ["done"], accent: "bg-slate-700" },
  { id: "failed", title: "Başarısız", statuses: ["failed"], accent: "bg-rose-500" },
];

function TaskCard({ tracked }: { tracked: TrackedTask }) {
  const { task } = tracked;
  const agent = useOffice((s) => s.agents.find((a) => a.id === task.assigned_agent));
  const tasks = useOffice((s) => s.tasks);
  const cost = taskCost(tracked);
  const waitingOn = task.depends_on
    .map((id) => tasks[id]?.task)
    .filter((t) => t && t.status !== "done");

  return (
    <li
      key={tracked.lastEventId}
      data-testid={`task-${task.id}`}
      data-status={task.status}
      className="animate-flash rounded-lg border border-slate-200 bg-white p-2.5 shadow-sm"
    >
      <div className="text-sm leading-snug font-medium text-slate-800">{task.title}</div>
      <div className="mt-1.5 flex flex-wrap items-center gap-1.5 text-[11px]">
        <code className="rounded bg-slate-100 px-1.5 py-0.5 text-slate-600">{task.capability}</code>
        {agent && <span className="text-slate-500">{splitName(agent)[0]}</span>}
        {task.status === "running" && <span className="text-emerald-600">● {TASK_STATUS.running}</span>}
        {cost.usd > 0 && (
          <span
            className="text-slate-500"
            title={`${formatTokens(cost.tokens)} / ${formatTokens(task.budget_tokens)} token`}
            data-testid="task-cost"
          >
            {formatUsd(cost.usd)}
          </span>
        )}
        {task.requires_approval && <span className="text-violet-600">onaylı</span>}
        {task.attempts > 1 && (
          <span className="text-amber-600">
            deneme {task.attempts}/{task.max_attempts}
          </span>
        )}
      </div>
      {task.status === "pending" && waitingOn.length > 0 && (
        <div className="mt-1.5 text-[11px] text-slate-400">
          Bekliyor: {waitingOn.map((t) => t!.title).join(", ")}
        </div>
      )}
      {task.status === "done" && task.result_summary && (
        <div className="mt-1.5 text-[11px] text-slate-500">{task.result_summary}</div>
      )}
      {task.error && task.status !== "done" && (
        <div className="mt-1.5 text-[11px] text-rose-600">{task.error}</div>
      )}
    </li>
  );
}

export function KanbanBoard() {
  const tasks = useOffice((s) => s.tasks);
  const all = orderedTasks(tasks);

  return (
    <section aria-label="Görev panosu">
      <h2 className="mb-3 text-xs font-semibold tracking-wide text-slate-500 uppercase">
        Görev panosu
      </h2>
      {all.length === 0 ? (
        <p className="rounded-xl border border-dashed border-slate-300 p-6 text-center text-sm text-slate-500">
          Henüz görev yok. Aşağıdaki çubuktan ofise bir iş verin.
        </p>
      ) : (
        <div className="grid auto-cols-[minmax(11.5rem,1fr)] grid-flow-col gap-3 overflow-x-auto pb-2">
          {COLUMNS.map((col) => {
            const items = all.filter((t) => col.statuses.includes(t.task.status));
            return (
              <div key={col.id} className="rounded-xl bg-slate-100 p-2" data-testid={`column-${col.id}`}>
                <div className="mb-2 flex items-center gap-2 px-1 text-xs font-semibold text-slate-600">
                  <span className={`h-2 w-2 rounded-full ${col.accent}`} />
                  {col.title}
                  <span className="ml-auto text-slate-400">{items.length}</span>
                </div>
                <ul className="flex flex-col gap-2">
                  {items.map((t) => (
                    <TaskCard key={t.task.id} tracked={t} />
                  ))}
                </ul>
              </div>
            );
          })}
        </div>
      )}
    </section>
  );
}
