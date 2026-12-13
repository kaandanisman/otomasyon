import { useEffect, useState } from "react";
import { api, downloadUrl } from "../api/client";
import { formatBytes, SECTIONS } from "../labels";
import { useOffice } from "../store";
import type { Artifact, OpenQuestion, SectionRevision, Upload } from "../types";

interface ProjectData {
  uploads: Upload[];
  artifacts: Artifact[];
  sections: SectionRevision[];
}

const EMPTY: ProjectData = { uploads: [], artifacts: [], sections: [] };

/** Uploads, agent outputs (Excel), open questions and the Project File of the selected project. */
export function ProjectPanel() {
  const projectId = useOffice((s) => s.projectId);
  const version = useOffice((s) => s.filesVersion);
  const [data, setData] = useState<ProjectData>(EMPTY);

  useEffect(() => {
    if (!projectId) return;
    let stale = false;
    Promise.all([
      api.listUploads(projectId),
      api.listArtifacts(projectId),
      api.projectFile(projectId),
    ])
      .then(([uploads, artifacts, sections]) => {
        if (!stale) setData({ uploads, artifacts, sections });
      })
      .catch(() => {
        if (!stale) setData(EMPTY);
      });
    return () => {
      stale = true;
    };
  }, [projectId, version]);

  if (!projectId) return null;
  const questions = data.sections.find((s) => s.section === "open_questions");
  const items = ((questions?.data.items as OpenQuestion[] | undefined) ?? []).slice();

  return (
    <section className="grid gap-4 lg:grid-cols-3" data-testid="project-panel">
      <Card title="Dosyalar ve çıktılar">
        <h3 className="mb-1 text-xs font-medium text-slate-500">Çıktılar</h3>
        {data.artifacts.length === 0 ? (
          <Empty>Henüz çıktı yok.</Empty>
        ) : (
          <ul className="mb-3 space-y-1" data-testid="artifacts">
            {data.artifacts.map((a) => (
              <li key={a.id} className="flex items-center justify-between gap-2 text-sm">
                <a
                  className="truncate font-medium text-emerald-700 hover:underline"
                  href={downloadUrl.artifact(a.id)}
                  download
                >
                  ⬇ {a.filename}
                </a>
                <span className="shrink-0 text-[11px] text-slate-400">
                  {a.agent_id ?? ""} · {formatBytes(a.size)}
                </span>
              </li>
            ))}
          </ul>
        )}
        <h3 className="mb-1 text-xs font-medium text-slate-500">Yüklenen dosyalar</h3>
        {data.uploads.length === 0 ? (
          <Empty>Dosya yok. Alttaki çubuktan “Dosya ekle”.</Empty>
        ) : (
          <ul className="space-y-1" data-testid="uploads">
            {data.uploads.map((u) => (
              <li key={u.id} className="flex items-center justify-between gap-2 text-sm">
                <a className="truncate text-slate-700 hover:underline" href={downloadUrl.upload(u.id)}>
                  {u.filename}
                </a>
                <span className="shrink-0 text-[11px] text-slate-400">{formatBytes(u.size)}</span>
              </li>
            ))}
          </ul>
        )}
        <PriceImport />
      </Card>

      <Card title={`Açık sorular (${items.filter((q) => !q.answer).length})`}>
        {items.length === 0 ? (
          <Empty>Ajanların sorusu yok.</Empty>
        ) : (
          <ul className="space-y-2.5" data-testid="open-questions">
            {items.map((q) => (
              <QuestionItem key={q.id} projectId={projectId} question={q} />
            ))}
          </ul>
        )}
      </Card>

      <Card title="Proje Dosyası">
        {data.sections.length === 0 ? (
          <Empty>Henüz bölüm yazılmadı.</Empty>
        ) : (
          <ul className="space-y-1" data-testid="sections">
            {data.sections.map((s) => (
              <SectionItem key={s.section} revision={s} />
            ))}
          </ul>
        )}
      </Card>
    </section>
  );
}

function Card({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
      <h2 className="mb-3 text-sm font-semibold text-slate-700">{title}</h2>
      {children}
    </div>
  );
}

const Empty = ({ children }: { children: React.ReactNode }) => (
  <p className="mb-3 text-xs text-slate-400">{children}</p>
);

function QuestionItem({ projectId, question }: { projectId: string; question: OpenQuestion }) {
  const [answer, setAnswer] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (!answer.trim()) return;
    setBusy(true);
    setError(null);
    try {
      await api.answerQuestion(projectId, question.id, answer.trim());
      setAnswer(""); // the project_file.updated event refreshes the list
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <li className="rounded-lg bg-slate-50 p-2.5 text-sm">
      <p className="text-slate-800">{question.question}</p>
      <p className="mt-0.5 text-[11px] text-slate-400">
        {question.asked_by ?? "?"}
        {question.context ? ` · ${question.context}` : ""}
      </p>
      {question.answer ? (
        <p className="mt-1.5 text-emerald-700">
          ✓ {question.answer}
          <span className="text-[11px] text-slate-400"> — {question.answered_by ?? ""}</span>
        </p>
      ) : (
        <form onSubmit={submit} className="mt-1.5 flex gap-1.5">
          <input
            value={answer}
            onChange={(e) => setAnswer(e.target.value)}
            className="min-w-0 flex-1 rounded border border-slate-300 px-2 py-1 text-xs"
            placeholder="Cevap…"
            aria-label={`Cevap: ${question.question}`}
            disabled={busy}
          />
          <button
            className="rounded bg-slate-700 px-2 py-1 text-xs text-white disabled:opacity-40"
            disabled={busy || !answer.trim()}
          >
            Cevapla
          </button>
        </form>
      )}
      {error && <p className="mt-1 text-[11px] text-rose-600">{error}</p>}
    </li>
  );
}

function SectionItem({ revision }: { revision: SectionRevision }) {
  const [open, setOpen] = useState(false);
  const items = revision.data.items;
  const count = Array.isArray(items) ? ` · ${items.length} kalem` : "";
  return (
    <li className="text-sm">
      <button
        className="flex w-full items-center justify-between gap-2 text-left hover:text-slate-900"
        onClick={() => setOpen(!open)}
      >
        <span className="text-slate-700">
          {open ? "▾" : "▸"} {SECTIONS[revision.section] ?? revision.section}
        </span>
        <span className="text-[11px] text-slate-400">
          r{revision.revision} · {revision.written_by_agent ?? "?"}
          {count}
        </span>
      </button>
      {open && (
        <pre className="mt-1 max-h-64 overflow-auto rounded bg-slate-900 p-2 text-[11px] text-slate-100">
          {JSON.stringify(revision.data, null, 2)}
        </pre>
      )}
    </li>
  );
}

function PriceImport() {
  const [file, setFile] = useState<File | null>(null);
  const [source, setSource] = useState("");
  const [message, setMessage] = useState<string | null>(null);
  const [entries, setEntries] = useState<number | null>(null);

  useEffect(() => {
    api.priceStats().then((s) => setEntries(s.entries)).catch(() => setEntries(null));
  }, []);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (!file || !source.trim()) return;
    try {
      const r = await api.importPrices(file, source.trim());
      setMessage(`${r.imported} fiyat alındı, ${r.skipped} satır atlandı.`);
      setEntries((await api.priceStats()).entries);
      setFile(null);
    } catch (err) {
      setMessage(err instanceof Error ? err.message : String(err));
    }
  }

  return (
    <details className="mt-4 border-t border-slate-100 pt-3 text-xs">
      <summary className="cursor-pointer text-slate-500">
        Fiyat listesi {entries !== null && `(${entries} kayıt)`}
      </summary>
      <form onSubmit={submit} className="mt-2 flex flex-col gap-1.5">
        <input
          type="file"
          accept=".csv,.xlsx"
          onChange={(e) => setFile(e.target.files?.[0] ?? null)}
        />
        <input
          value={source}
          onChange={(e) => setSource(e.target.value)}
          className="rounded border border-slate-300 px-2 py-1"
          placeholder="Kaynak (ör. Distribütör X, Ekim 2026)"
        />
        <button
          className="self-start rounded bg-slate-700 px-2 py-1 text-white disabled:opacity-40"
          disabled={!file || !source.trim()}
        >
          İçe aktar
        </button>
        {message && <p className="text-slate-600">{message}</p>}
      </form>
    </details>
  );
}
