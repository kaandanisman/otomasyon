import { ROOM_ORDER, roomName } from "../labels";
import { useOffice } from "../store";
import type { Agent } from "../types";
import { AgentDesk } from "./AgentDesk";

export function OfficeScene() {
  const agents = useOffice((s) => s.agents);
  const rooms = new Map<string, Agent[]>();
  for (const agent of agents) rooms.set(agent.room, [...(rooms.get(agent.room) ?? []), agent]);
  const order = [...rooms.keys()].sort(
    (a, b) => (ROOM_ORDER.indexOf(a) + 1 || 99) - (ROOM_ORDER.indexOf(b) + 1 || 99),
  );

  if (agents.length === 0) {
    return <p className="text-sm text-slate-500">Ajan kartları yükleniyor…</p>;
  }

  return (
    <div className="grid gap-4 lg:grid-cols-[1fr_2fr_1fr]">
      {order.map((room) => (
        <section
          key={room}
          aria-label={roomName(room)}
          className="rounded-2xl border border-slate-200 bg-slate-50/70 p-4 pt-3"
        >
          <h2 className="mb-11 text-xs font-semibold tracking-wide text-slate-500 uppercase">
            {roomName(room)}
          </h2>
          <div className="grid grid-cols-[repeat(auto-fill,minmax(11rem,1fr))] gap-x-3 gap-y-12">
            {rooms.get(room)!.map((agent) => (
              <AgentDesk key={agent.id} agent={agent} />
            ))}
          </div>
        </section>
      ))}
    </div>
  );
}
