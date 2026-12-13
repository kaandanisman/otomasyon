import { OfficeScene } from "./office/OfficeScene";
import { PromptBar } from "./prompt/PromptBar";
import { useHealth, type HealthState } from "./useHealth";

function HealthBadge({ state }: { state: HealthState }) {
  const [label, color] =
    state.kind === "loading"
      ? ["Bağlanıyor…", "bg-slate-300"]
      : state.kind === "down"
        ? ["Sunucuya ulaşılamıyor", "bg-red-500"]
        : state.health.status === "ok"
          ? ["Sistem hazır", "bg-emerald-500"]
          : ["Kısmi arıza", "bg-amber-500"];
  return (
    <span className="flex items-center gap-2 text-xs text-slate-600" data-testid="health">
      <span className={`h-2.5 w-2.5 rounded-full ${color}`} />
      {label}
    </span>
  );
}

export default function App() {
  const health = useHealth();
  return (
    <div className="min-h-screen pb-24">
      <header className="border-b border-slate-200 bg-white">
        <div className="mx-auto flex max-w-5xl items-center justify-between px-4 py-3">
          <h1 className="text-lg font-semibold text-slate-800">Dijital Otomasyon Ofisi</h1>
          <HealthBadge state={health} />
        </div>
      </header>
      <main className="mx-auto max-w-5xl px-4 py-6">
        <OfficeScene />
      </main>
      <PromptBar />
    </div>
  );
}
