import { useState } from "react";
import { api } from "./api/client";
import { formatTokens, formatUsd } from "./labels";
import { type Connection, totalCost, useOffice } from "./store";
import { useHealth, type HealthState } from "./useHealth";

const CONNECTION: Record<Connection, [string, string]> = {
  idle: ["Proje seçilmedi", "bg-slate-300"],
  connecting: ["Bağlanıyor…", "bg-amber-400"],
  replaying: ["Geçmiş yükleniyor…", "bg-amber-400"],
  live: ["Canlı", "bg-emerald-500"],
  offline: ["Bağlantı koptu, yeniden deneniyor", "bg-rose-500"],
};

function Badge({ label, color, testId }: { label: string; color: string; testId?: string }) {
  return (
    <span className="flex items-center gap-1.5 text-xs text-slate-600" data-testid={testId}>
      <span className={`h-2.5 w-2.5 rounded-full ${color}`} />
      {label}
    </span>
  );
}

function healthBadge(state: HealthState): [string, string] {
  if (state.kind === "loading") return ["Sunucu kontrol ediliyor", "bg-slate-300"];
  if (state.kind === "down") return ["Sunucuya ulaşılamıyor", "bg-rose-500"];
  return state.health.status === "ok" ? ["Sistem hazır", "bg-emerald-500"] : ["Kısmi arıza", "bg-amber-500"];
}

export function Header() {
  const projects = useOffice((s) => s.projects);
  const projectId = useOffice((s) => s.projectId);
  const connection = useOffice((s) => s.connection);
  const tasks = useOffice((s) => s.tasks);
  const cost = totalCost(Object.values(tasks));
  const health = useHealth();
  const [creating, setCreating] = useState(false);
  const [name, setName] = useState("");

  function select(id: string) {
    useOffice.getState().selectProject(id || null);
  }

  async function create(e: React.FormEvent) {
    e.preventDefault();
    if (!name.trim()) return;
    const project = await api.createProject(name.trim());
    useOffice.getState().setProjects(await api.listProjects());
    select(project.id);
    setName("");
    setCreating(false);
  }

  const [hLabel, hColor] = healthBadge(health);
  const [cLabel, cColor] = projectId ? CONNECTION[connection] : CONNECTION.idle;

  return (
    <header className="border-b border-slate-200 bg-white">
      <div className="mx-auto flex max-w-7xl flex-wrap items-center gap-x-6 gap-y-2 px-4 py-3">
        <h1 className="text-lg font-semibold text-slate-800">Dijital Otomasyon Ofisi</h1>
        <div className="flex items-center gap-2">
          {creating ? (
            <form onSubmit={create} className="flex gap-2">
              <input
                autoFocus
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="Proje adı"
                className="rounded-md border border-slate-300 px-2 py-1 text-sm"
              />
              <button className="rounded-md bg-slate-800 px-2.5 py-1 text-sm text-white">Oluştur</button>
              <button type="button" onClick={() => setCreating(false)} className="text-sm text-slate-500">
                Vazgeç
              </button>
            </form>
          ) : (
            <>
              <select
                value={projectId ?? ""}
                onChange={(e) => select(e.target.value)}
                className="max-w-[16rem] rounded-md border border-slate-300 bg-white px-2 py-1 text-sm"
                aria-label="Proje"
                data-testid="project-select"
              >
                <option value="">Proje seçin…</option>
                {projects.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.name}
                  </option>
                ))}
              </select>
              <button
                type="button"
                onClick={() => setCreating(true)}
                className="rounded-md border border-slate-300 px-2.5 py-1 text-sm text-slate-700 hover:bg-slate-50"
              >
                + Yeni proje
              </button>
            </>
          )}
        </div>
        <div className="ml-auto flex items-center gap-4">
          {projectId && (
            <span
              className="text-xs text-slate-600"
              title={`${formatTokens(cost.tokens)} token (liste fiyatlarıyla tahmini)`}
              data-testid="project-cost"
            >
              Maliyet: <span className="font-semibold text-slate-800">{formatUsd(cost.usd)}</span>
            </span>
          )}
          <Badge label={cLabel} color={cColor} testId="connection" />
          <Badge label={hLabel} color={hColor} testId="health" />
        </div>
      </div>
    </header>
  );
}
