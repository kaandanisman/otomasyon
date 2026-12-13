import { useState } from "react";
import { api } from "../api/client";
import { useOffice } from "../store";

export function PromptBar() {
  const projectId = useOffice((s) => s.projectId);
  const [text, setText] = useState("");
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    const prompt = text.trim();
    if (!prompt || sending) return;
    setSending(true);
    setError(null);
    try {
      let target = projectId;
      if (!target) {
        // No project yet: the first prompt opens one.
        const project = await api.createProject(prompt.slice(0, 60));
        const { setProjects, selectProject } = useOffice.getState();
        setProjects(await api.listProjects());
        selectProject(project.id);
        target = project.id;
      }
      await api.submitPrompt(target, prompt);
      setText("");
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setSending(false);
    }
  }

  return (
    <form
      onSubmit={submit}
      className="fixed inset-x-0 bottom-0 z-30 border-t border-slate-200 bg-white/95 px-4 py-3 backdrop-blur"
    >
      <div className="mx-auto flex max-w-7xl flex-col gap-1.5">
        <div className="flex gap-2">
          <input
            value={text}
            onChange={(e) => setText(e.target.value)}
            className="flex-1 rounded-lg border border-slate-300 px-3 py-2 text-sm outline-none focus:border-slate-500 focus:ring-2 focus:ring-slate-200"
            placeholder="Ofise bir iş verin… (ör. “Ekteki EPLAN projesi için teklif ve PLC yazılımı hazırla”)"
            aria-label="İş tarifi"
            disabled={sending}
          />
          <button
            type="submit"
            className="rounded-lg bg-slate-800 px-4 py-2 text-sm font-medium text-white hover:bg-slate-700 disabled:opacity-40"
            disabled={sending || !text.trim()}
          >
            {sending ? "Gönderiliyor…" : "Gönder"}
          </button>
        </div>
        <div className="flex justify-between text-[11px] text-slate-400">
          <span>
            {projectId ? "İş seçili projeye eklenecek." : "Proje yok: ilk iş yeni bir proje açar."}
          </span>
          {error && <span className="text-rose-600">Gönderilemedi: {error}</span>}
        </div>
      </div>
    </form>
  );
}
