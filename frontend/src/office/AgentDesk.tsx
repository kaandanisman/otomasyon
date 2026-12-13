import { AGENT_STATUS, splitName } from "../labels";
import { useOffice } from "../store";
import type { Agent } from "../types";
import { Avatar } from "./Avatar";
import { SpeechBubble } from "./SpeechBubble";

export function AgentDesk({ agent }: { agent: Agent }) {
  const live = useOffice((s) => s.agentLive[agent.id]);
  const speech = useOffice((s) => s.speech[agent.id]);
  const selected = useOffice((s) => s.selectedAgentId === agent.id);
  const selectAgent = useOffice((s) => s.selectAgent);
  const status = live?.status ?? "idle";
  const look = AGENT_STATUS[status];
  const [person, role] = splitName(agent);
  const busy = status === "working" || status === "thinking";

  return (
    <div className="relative">
      <SpeechBubble speech={speech} />
      <button
        type="button"
        onClick={() => selectAgent(selected ? null : agent.id)}
        data-testid={`desk-${agent.id}`}
        data-status={status}
        className={`flex w-full flex-col gap-3 rounded-xl border bg-white p-3 text-left shadow-sm ring-2 transition hover:shadow-md ${look.ring} ${
          selected ? "border-slate-800" : "border-slate-200"
        }`}
      >
        <div className="flex items-center gap-3">
          <Avatar agent={agent} status={status} />
          <div className="min-w-0">
            <div className="truncate text-sm font-semibold text-slate-800">{person}</div>
            <div className="truncate text-xs text-slate-500">{role}</div>
          </div>
        </div>

        {/* the desk: monitor glows while the agent works */}
        <div className="flex items-end gap-2">
          <div
            className={`flex h-9 flex-1 items-center justify-center rounded-md border text-[10px] font-mono transition-colors ${
              busy
                ? "border-emerald-300 bg-emerald-50 text-emerald-700"
                : "border-slate-200 bg-slate-50 text-slate-300"
            }`}
          >
            {busy ? (
              <span className="flex gap-1" aria-hidden>
                {[0, 1, 2].map((i) => (
                  <span
                    key={i}
                    className="animate-typing h-1.5 w-1.5 rounded-full bg-emerald-600"
                    style={{ animationDelay: `${i * 0.2}s` }}
                  />
                ))}
              </span>
            ) : (
              "—"
            )}
          </div>
        </div>

        <div className="flex min-h-[2.5rem] flex-col gap-1">
          <span className="flex items-center gap-1.5 text-xs font-medium text-slate-600">
            <span className={`h-2 w-2 rounded-full ${look.dot}`} />
            <span data-testid={`status-${agent.id}`}>{look.label}</span>
          </span>
          {busy && live?.activity && (
            <span className="line-clamp-2 text-xs text-slate-500">{live.activity}</span>
          )}
        </div>
      </button>
    </div>
  );
}
