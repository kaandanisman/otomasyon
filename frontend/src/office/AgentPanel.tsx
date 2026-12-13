import {
  AGENT_STATUS,
  describeEvent,
  formatTokens,
  formatUsd,
  roomName,
  splitName,
  TASK_STATUS,
  timeOf,
} from "../labels";
import { orderedTasks, totalCost, useOffice } from "../store";
import { Avatar } from "./Avatar";

export function AgentPanel() {
  const agentId = useOffice((s) => s.selectedAgentId);
  const agent = useOffice((s) => s.agents.find((a) => a.id === agentId));
  const live = useOffice((s) => (agentId ? s.agentLive[agentId] : undefined));
  const tasks = useOffice((s) => s.tasks);
  const log = useOffice((s) => s.log);
  const selectAgent = useOffice((s) => s.selectAgent);
  if (!agent) return null;

  const status = live?.status ?? "idle";
  const [person, role] = splitName(agent);
  const current = live?.taskId ? tasks[live.taskId]?.task : undefined;
  const mine = orderedTasks(tasks).filter((t) => t.task.assigned_agent === agent.id);
  const spent = totalCost(mine);
  const recent = log.filter((e) => e.agent_id === agent.id).slice(-15).reverse();

  return (
    <aside
      className="fixed top-0 right-0 bottom-0 z-20 flex w-full max-w-sm flex-col gap-5 overflow-y-auto border-l border-slate-200 bg-white p-5 pb-28 shadow-xl"
      aria-label={`${person} ayrıntıları`}
      data-testid="agent-panel"
    >
      <div className="flex items-start gap-3">
        <Avatar agent={agent} status={status} size="lg" />
        <div className="min-w-0 flex-1">
          <div className="text-base font-semibold text-slate-800">{person}</div>
          <div className="text-sm text-slate-500">
            {role} · {roomName(agent.room)}
          </div>
          <div className="mt-1 flex items-center gap-1.5 text-xs text-slate-600">
            <span className={`h-2 w-2 rounded-full ${AGENT_STATUS[status].dot}`} />
            {AGENT_STATUS[status].label}
          </div>
        </div>
        <button
          type="button"
          onClick={() => selectAgent(null)}
          className="rounded-md px-2 py-1 text-slate-400 hover:bg-slate-100 hover:text-slate-700"
          aria-label="Kapat"
        >
          ✕
        </button>
      </div>

      <section>
        <h3 className="mb-1.5 text-xs font-semibold tracking-wide text-slate-500 uppercase">Mevcut görev</h3>
        {current ? (
          <div className="rounded-lg border border-emerald-200 bg-emerald-50 p-3 text-sm">
            <div className="font-medium text-slate-800">{current.title}</div>
            <div className="mt-1 text-xs text-slate-500">
              {TASK_STATUS[current.status]} · deneme {current.attempts}/{current.max_attempts}
              {live?.since && ` · ${timeOf(live.since)} başladı`}
            </div>
          </div>
        ) : (
          <p className="text-sm text-slate-500">Şu an bir görevi yok.</p>
        )}
      </section>

      <section>
        <h3 className="mb-1.5 text-xs font-semibold tracking-wide text-slate-500 uppercase">Yetenekler</h3>
        <div className="flex flex-wrap gap-1.5">
          {agent.capabilities.map((c) => (
            <code key={c} className="rounded bg-slate-100 px-1.5 py-0.5 text-[11px] text-slate-600">
              {c}
            </code>
          ))}
        </div>
      </section>

      <section>
        <h3 className="mb-1.5 text-xs font-semibold tracking-wide text-slate-500 uppercase">
          Bu projedeki görevler ({mine.length})
        </h3>
        <p className="mb-1.5 text-xs text-slate-500" data-testid="agent-cost">
          Harcama: {formatUsd(spent.usd)} · {formatTokens(spent.tokens)} token
        </p>
        <ul className="flex flex-col gap-1 text-sm">
          {mine.map(({ task }) => (
            <li key={task.id} className="flex justify-between gap-2">
              <span className="truncate text-slate-700">{task.title}</span>
              <span className="shrink-0 text-xs text-slate-400">{TASK_STATUS[task.status]}</span>
            </li>
          ))}
          {mine.length === 0 && <li className="text-slate-500">—</li>}
        </ul>
      </section>

      <section>
        <h3 className="mb-1.5 text-xs font-semibold tracking-wide text-slate-500 uppercase">Son olaylar</h3>
        <ol className="flex flex-col gap-1.5 text-xs">
          {recent.map((e) => (
            <li key={e.id} className="flex gap-2">
              <span className="shrink-0 font-mono text-slate-400">{timeOf(e.ts)}</span>
              <span className="text-slate-600">{describeEvent(e)}</span>
            </li>
          ))}
          {recent.length === 0 && <li className="text-slate-500">Henüz olay yok.</li>}
        </ol>
      </section>
    </aside>
  );
}
