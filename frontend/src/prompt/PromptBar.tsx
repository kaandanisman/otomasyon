import { useRef, useState } from "react";
import { api } from "../api/client";
import { useOffice } from "../store";

const ACCEPT = ".xml,.csv,.xlsx,.xlsm,.txt";

export function PromptBar() {
  const projectId = useOffice((s) => s.projectId);
  const [text, setText] = useState("");
  const [files, setFiles] = useState<File[]>([]);
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const picker = useRef<HTMLInputElement>(null);

  function addFiles(list: FileList | null) {
    if (!list) return;
    const names = new Set(files.map((f) => f.name));
    setFiles([...files, ...Array.from(list).filter((f) => !names.has(f.name))]);
    if (picker.current) picker.current.value = "";
  }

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
      // Files first: the planner sees the project's uploads in its task input.
      if (files.length > 0) await api.uploadFiles(target, files);
      await api.submitPrompt(target, prompt);
      setText("");
      setFiles([]);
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
        {files.length > 0 && (
          <ul className="flex flex-wrap gap-1.5" data-testid="attached-files">
            {files.map((f) => (
              <li
                key={f.name}
                className="flex items-center gap-1 rounded-full bg-slate-100 py-0.5 pl-2.5 pr-1 text-xs text-slate-700"
              >
                {f.name}
                <button
                  type="button"
                  className="rounded-full px-1.5 text-slate-400 hover:bg-slate-200 hover:text-slate-700"
                  onClick={() => setFiles(files.filter((x) => x !== f))}
                  aria-label={`${f.name} dosyasını çıkar`}
                >
                  ×
                </button>
              </li>
            ))}
          </ul>
        )}
        <div className="flex gap-2">
          <input
            ref={picker}
            type="file"
            multiple
            accept={ACCEPT}
            className="hidden"
            onChange={(e) => addFiles(e.target.files)}
            data-testid="file-input"
          />
          <button
            type="button"
            className="rounded-lg border border-slate-300 px-3 py-2 text-sm text-slate-700 hover:bg-slate-50 disabled:opacity-40"
            onClick={() => picker.current?.click()}
            disabled={sending}
            title="EPLAN export'ları (XML/CSV/Excel) ekle"
          >
            📎 Dosya ekle
          </button>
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
            {files.length > 0 && ` ${files.length} dosya iş ile birlikte yüklenecek.`}
          </span>
          {error && <span className="text-rose-600">Gönderilemedi: {error}</span>}
        </div>
      </div>
    </form>
  );
}
