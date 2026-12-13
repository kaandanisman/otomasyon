export function PromptBar() {
  return (
    <form
      className="fixed inset-x-0 bottom-0 border-t border-slate-200 bg-white/95 p-3 backdrop-blur"
      onSubmit={(e) => e.preventDefault()}
    >
      <div className="mx-auto flex max-w-5xl gap-2">
        <input
          className="flex-1 rounded-lg border border-slate-300 px-3 py-2 text-sm disabled:bg-slate-50"
          placeholder="Ofise bir iş verin… (ör. “Ekteki EPLAN projesi için teklif hazırla”)"
          disabled
        />
        <button
          type="submit"
          className="rounded-lg bg-slate-800 px-4 py-2 text-sm font-medium text-white disabled:opacity-40"
          disabled
          title="Sprint 2'de etkinleşecek"
        >
          Gönder
        </button>
      </div>
    </form>
  );
}
