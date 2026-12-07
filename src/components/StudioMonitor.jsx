import { useState } from "react";
import { RefreshCw, ExternalLink, Info } from "lucide-react";

const DEFAULT_URL = "https://muse.ai/";

const MONITOR_SLOTS = [
  { id: "slot-1", label: "Panel 1: Manager", role: "Koordinator Alur" },
  { id: "slot-2", label: "Panel 2: RnD", role: "Riset & Hook" },
  { id: "slot-3", label: "Panel 3: Eksekusi", role: "Naskah & Visual" },
  { id: "slot-4", label: "Panel 4: QA", role: "Audit & Kurasi" },
];

export default function StudioMonitor() {
  const [reloadKeys, setReloadKeys] = useState({
    "slot-1": 0,
    "slot-2": 0,
    "slot-3": 0,
    "slot-4": 0,
  });

  function reloadSlot(slotId) {
    setReloadKeys((prev) => ({ ...prev, [slotId]: (prev[slotId] || 0) + 1 }));
  }

  function reloadAll() {
    setReloadKeys((prev) => ({
      "slot-1": prev["slot-1"] + 1,
      "slot-2": prev["slot-2"] + 1,
      "slot-3": prev["slot-3"] + 1,
      "slot-4": prev["slot-4"] + 1,
    }));
  }

  return (
    <div className="flex flex-1 flex-col overflow-y-auto px-4 py-5 sm:px-6 lg:px-8">
      <div className="mx-auto flex w-full max-w-[1640px] flex-1 flex-col">
        {/* Header */}
        <div className="mb-4 flex flex-wrap items-start justify-between gap-3">
          <div>
            <h2 className="text-xl font-bold tracking-tight text-[#1A1917]">
              Studio Monitor (2x2)
            </h2>
            <p className="mt-0.5 text-[13px] text-[#5E5A53]">
              Pantau 4 ruang Muse secara bersamaan dalam satu layar kerja.
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={reloadAll}
              className="inline-flex min-h-9 items-center gap-1.5 rounded-md border border-[#CFCBC2] bg-white px-3 py-1.5 text-xs font-medium text-[#1A1917] hover:bg-[#F1EFE9]"
            >
              <RefreshCw className="h-3.5 w-3.5" />
              <span>Muat Ulang Semua</span>
            </button>
            <a
              href={DEFAULT_URL}
              target="_blank"
              rel="noopener noreferrer"
              className="inline-flex min-h-9 items-center gap-1.5 rounded-md bg-[#1E6B52] px-3 py-1.5 text-xs font-semibold text-white hover:bg-[#16533F]"
            >
              <ExternalLink className="h-3.5 w-3.5" />
              <span>Buka Muse di Tab Baru</span>
            </a>
          </div>
        </div>

        {/* Mandatory UI Notice */}
        <div
          role="note"
          className="mb-4 flex items-start gap-2.5 rounded-lg border border-[#D97706]/50 bg-[#FEF3C7]/70 px-3.5 py-2.5 text-xs text-[#78350F]"
        >
          <Info className="mt-0.5 h-4 w-4 shrink-0 text-[#B45309]" />
          <p className="font-medium leading-relaxed">
            Catatan: Login dilakukan manual per kotak karena keamanan lintas-domain. Jika layar putih atau menolak koneksi, situs tujuan memblokir iframe sehingga gunakan tombol Tab Baru.
          </p>
        </div>

        {/* 2x2 Iframe Grid */}
        <div className="grid flex-1 grid-cols-1 gap-4 lg:grid-cols-2">
          {MONITOR_SLOTS.map((slot) => (
            <section
              key={slot.id}
              aria-label={slot.label}
              className="flex min-h-[420px] flex-col overflow-hidden rounded-xl border border-[#E4E1DA] bg-white"
            >
              <div className="flex items-center justify-between gap-2 border-b border-[#E4E1DA] bg-[#F7F6F2] px-3.5 py-2">
                <div className="min-w-0">
                  <h3 className="truncate text-xs font-bold text-[#1A1917]">{slot.label}</h3>
                  <span className="block truncate text-[11px] text-[#5E5A53]">{slot.role}</span>
                </div>

                <div className="flex shrink-0 items-center gap-1.5">
                  <button
                    type="button"
                    onClick={() => reloadSlot(slot.id)}
                    aria-label={`Muat ulang ${slot.label}`}
                    title="Muat ulang kotak ini"
                    className="inline-flex min-h-8 items-center gap-1 rounded border border-[#CFCBC2] bg-white px-2 py-1 text-[11px] font-medium text-[#1A1917] hover:bg-[#F1EFE9]"
                  >
                    <RefreshCw className="h-3 w-3" />
                    <span>Muat Ulang</span>
                  </button>
                  <a
                    href={DEFAULT_URL}
                    target="_blank"
                    rel="noopener noreferrer"
                    aria-label={`Buka ${slot.label} di tab baru`}
                    title="Buka di tab baru jika diblokir browser"
                    className="inline-flex min-h-8 items-center gap-1 rounded border border-[#CFCBC2] bg-white px-2 py-1 text-[11px] font-medium text-[#1E6B52] hover:bg-[#EDF5F1]"
                  >
                    <ExternalLink className="h-3 w-3" />
                    <span>Tab Baru</span>
                  </a>
                </div>
              </div>

              <iframe
                key={`${slot.id}-${reloadKeys[slot.id]}`}
                src={DEFAULT_URL}
                title={`Studio Monitor ${slot.label}`}
                loading="lazy"
                referrerPolicy="no-referrer-when-downgrade"
                className="min-h-[360px] w-full flex-1 border-0 bg-white"
              />
            </section>
          ))}
        </div>
      </div>
    </div>
  );
}
