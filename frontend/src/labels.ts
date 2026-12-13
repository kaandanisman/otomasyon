import type { Agent, AgentStatus, OfficeEvent, TaskStatus, TaskSummary } from "./types";

export const AGENT_STATUS: Record<AgentStatus, { label: string; dot: string; ring: string }> = {
  idle: { label: "Boşta", dot: "bg-slate-300", ring: "ring-transparent" },
  thinking: { label: "Düşünüyor", dot: "bg-amber-400", ring: "ring-amber-200" },
  working: { label: "Çalışıyor", dot: "bg-emerald-500", ring: "ring-emerald-300" },
  waiting: { label: "Onay bekliyor", dot: "bg-violet-500", ring: "ring-violet-300" },
  error: { label: "Hata", dot: "bg-rose-500", ring: "ring-rose-300" },
};

export const TASK_STATUS: Record<TaskStatus, string> = {
  pending: "Bekliyor",
  ready: "Hazır",
  claimed: "Üstlenildi",
  running: "Çalışıyor",
  waiting_approval: "Onay bekliyor",
  done: "Tamamlandı",
  failed: "Başarısız",
};

export const ROOMS: Record<string, string> = {
  yonetim: "Yönetim",
  muhendislik: "Mühendislik",
  muhasebe: "Muhasebe / Satın Alma",
};
export const ROOM_ORDER = Object.keys(ROOMS);

export const roomName = (room: string) =>
  ROOMS[room] ?? room.charAt(0).toLocaleUpperCase("tr") + room.slice(1);

/** "Ayşe — Fiyatlandırma" -> ["Ayşe", "Fiyatlandırma"] */
export function splitName(agent: Agent): [string, string] {
  const [person, ...role] = agent.name.split("—").map((p) => p.trim());
  return [person, role.join(" — ") || agent.id];
}

export const initials = (text: string) =>
  text
    .split(/\s+/)
    .map((w) => w.charAt(0))
    .join("")
    .slice(0, 2)
    .toLocaleUpperCase("tr");

const AVATAR_COLORS = [
  "bg-sky-600",
  "bg-indigo-600",
  "bg-teal-600",
  "bg-fuchsia-600",
  "bg-orange-600",
  "bg-lime-700",
  "bg-cyan-700",
  "bg-rose-600",
];

export function avatarColor(agentId: string): string {
  let h = 0;
  for (const ch of agentId) h = (h * 31 + ch.charCodeAt(0)) >>> 0;
  return AVATAR_COLORS[h % AVATAR_COLORS.length];
}

export const timeOf = (ts: string) =>
  new Date(ts).toLocaleTimeString("tr-TR", { hour: "2-digit", minute: "2-digit", second: "2-digit" });

export function formatUsd(usd: number): string {
  return usd.toLocaleString("tr-TR", {
    style: "currency",
    currency: "USD",
    minimumFractionDigits: usd > 0 && usd < 1 ? 4 : 2,
    maximumFractionDigits: usd > 0 && usd < 1 ? 4 : 2,
  });
}

export const formatTokens = (n: number) => n.toLocaleString("tr-TR");

export function describeEvent(e: OfficeEvent): string {
  switch (e.type) {
    case "project.created":
      return `Proje oluşturuldu: ${String(e.data.name ?? "")}`;
    case "task.created":
      return `Görev panoya eklendi: ${(e.data as unknown as TaskSummary).title}`;
    case "task.updated": {
      const t = e.data as unknown as TaskSummary;
      return `“${t.title}” → ${TASK_STATUS[t.status] ?? t.status}`;
    }
    case "agent.status": {
      const status = e.data.status as AgentStatus;
      const activity = e.data.activity ? `: ${String(e.data.activity)}` : "";
      return `${AGENT_STATUS[status]?.label ?? status}${activity}`;
    }
    case "agent.speech":
      return `“${String(e.data.text ?? "")}”`;
    case "project_file.updated":
      return `Proje Dosyası güncellendi: ${String(e.data.section)} (rev. ${String(e.data.revision)})`;
    case "approval.requested":
      return `Onay istendi: ${String(e.data.question ?? "")}`;
    case "approval.resolved":
      return `Onay kararı: ${String(e.data.decision ?? "")}`;
    case "llm.call": {
      const tools = (e.data.tools as string[] | undefined) ?? [];
      return (
        `Model çağrısı (${String(e.data.model)}): ${formatTokens(Number(e.data.total_tokens ?? 0))} token, ` +
        `${formatUsd(Number(e.data.cost_usd ?? 0))}` +
        (tools.length ? ` → ${tools.join(", ")}` : "")
      );
    }
    default:
      return e.type;
  }
}

export const SECTIONS: Record<string, string> = {
  meta: "Proje bilgileri",
  process: "Süreç",
  io_list: "I/O listesi",
  devices: "Cihazlar",
  bom: "Malzeme listesi (BOM)",
  plc_ir: "PLC tasarımı",
  hmi_ir: "HMI tasarımı",
  quote: "Teklif",
  open_questions: "Açık sorular",
  notes: "Notlar",
};

export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}
