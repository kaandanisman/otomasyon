interface Room {
  id: string;
  name: string;
  desks: number;
}

// Sprint 2'de odalar ve masalar ajan kartlarından (room alanı) gelecek.
const ROOMS: Room[] = [
  { id: "yonetim", name: "Yönetim", desks: 1 },
  { id: "muhendislik", name: "Mühendislik", desks: 4 },
  { id: "muhasebe", name: "Muhasebe / Satın Alma", desks: 1 },
];

export function OfficeScene() {
  return (
    <div className="grid gap-4 md:grid-cols-3">
      {ROOMS.map((room) => (
        <section
          key={room.id}
          className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm"
          aria-label={room.name}
        >
          <h2 className="mb-3 text-sm font-semibold uppercase tracking-wide text-slate-500">
            {room.name}
          </h2>
          <div className="grid grid-cols-2 gap-3">
            {Array.from({ length: room.desks }, (_, i) => (
              <div
                key={i}
                className="flex h-24 items-center justify-center rounded-lg border-2 border-dashed border-slate-200 text-xs text-slate-400"
              >
                Boş masa
              </div>
            ))}
          </div>
        </section>
      ))}
    </div>
  );
}
