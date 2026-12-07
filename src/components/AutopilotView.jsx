import { useState } from "react";
import {
  SlidersHorizontal,
  FolderOpen,
  Download,
  Send,
  ShieldCheck,
  ExternalLink,
  CheckCircle2,
} from "lucide-react";
import {
  CONTENT_TRACKS,
  TARGET_COUNTRIES,
  OWNER_DISPLAY_NAME,
  formatDateTimeWIB,
} from "../lib/bridge";

const FREQ_OPTIONS = [
  { id: "paused", label: "Manual / Jeda (Tanpa Auto-Task)" },
  { id: "1x_daily", label: "1 Project per Hari" },
  { id: "2x_daily", label: "2 Project per Hari (Pagi & Sore)" },
  { id: "3x_daily", label: "3 Project per Hari" },
];

export function exportProjectMarkdown(project) {
  const lines = [
    `# Paket Produksi ${project.id}`,
    `- Jalur Konten: ${project.trackLabel}`,
    `- Target Negara: ${project.countryLabel}`,
    `- Status: ${project.isDone ? "Lolos Audit QA (Siap Review Manual)" : "Sedang Berjalan"}`,
    `- Total Durasi: ${project.totalDurationLabel}`,
    "",
    "---",
    "",
  ];
  project.chatMessages.forEach((m) => {
    lines.push(`## #${m.id} | ${m.sender} ke ${m.recipient} (${formatDateTimeWIB(m.created_at)})`);
    lines.push("");
    lines.push(m.body || "");
    lines.push("");
    lines.push("---");
    lines.push("");
  });

  const blob = new Blob([lines.join("\n")], { type: "text/markdown;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `${project.id}-paket-konten.md`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

export default function AutopilotView({
  config,
  onSaveConfig,
  projects,
  onSendMessage,
  onOpenProject,
}) {
  const [form, setForm] = useState(config);
  const [savedNote, setSavedNote] = useState("");
  const [syncBusy, setSyncBusy] = useState(false);
  const [syncNote, setSyncNote] = useState("");

  function handleSaveLocal(e) {
    e.preventDefault();
    onSaveConfig(form);
    setSavedNote("Pengaturan disimpan di browser.");
    setTimeout(() => setSavedNote(""), 3000);
  }

  async function handleSendToManager() {
    onSaveConfig(form);
    const freqLabel = FREQ_OPTIONS.find((f) => f.id === form.frequency)?.label || form.frequency;
    const trackLabel = CONTENT_TRACKS.find((t) => t.id === form.defaultTrack)?.label || form.defaultTrack;
    const countryLabel = TARGET_COUNTRIES.find((c) => c.id === form.defaultCountry)?.label || form.defaultCountry;

    const body = `[CONFIG: AUTOPILOT] Setelan baru dari ${OWNER_DISPLAY_NAME}: Frekuensi=${freqLabel}; JamMulai=${form.scheduleTime} WIB; JalurDefault=${trackLabel}; NegaraTarget=${countryLabel}; AutoPublish=OFF (selalu tunggu review manual). Mohon catat dan konfirmasi kesiapan ke Owner.`;

    setSyncBusy(true);
    setSyncNote("Mengirim setelan ke Manager...");
    const res = await onSendMessage("Manager", body, null);
    setSyncBusy(false);
    if (res.ok) {
      setSyncNote(`Terkirim ke Manager (#${res.id}). Catatan: untuk mengubah jadwal cron VM Manager secara permanen, konfirmasi sekali lagi di chat utama Manager.`);
    } else {
      setSyncNote(res.error);
    }
  }

  const readyProjects = projects.filter((p) => p.isDone || p.rolesDone.Eksekusi);

  return (
    <div className="flex-1 overflow-y-auto px-4 py-6 sm:px-6 lg:px-8">
      <div className="mx-auto w-full max-w-[1640px] space-y-6">
        <div>
          <h2 className="text-xl font-bold tracking-tight text-[#1A1917]">
            Autopilot Manager &amp; Arsip Google Drive
          </h2>
          <p className="mt-1 text-[13px] text-[#5E5A53]">
            Atur frekuensi tugas harian otomatis oleh Manager, negara target selera netizen, dan simpan hasil konten ke Drive sebelum review manual.
          </p>
        </div>

        <div className="grid grid-cols-1 gap-5 lg:grid-cols-2">
          {/* Card 1: Autopilot Manager Settings */}
          <form
            onSubmit={handleSaveLocal}
            className="rounded-2xl border border-[#E4E1DA] bg-white p-5"
          >
            <div className="mb-4 flex items-center gap-2">
              <SlidersHorizontal className="h-4 w-4 text-[#1E6B52]" />
              <h3 className="text-base font-bold text-[#1A1917]">Setelan Autopilot Manager</h3>
            </div>

            <div className="space-y-3.5">
              <div>
                <label htmlFor="cfg-freq" className="mb-1 block text-xs font-semibold text-[#5E5A53]">
                  Frekuensi Auto-Project Harian
                </label>
                <select
                  id="cfg-freq"
                  value={form.frequency}
                  onChange={(e) => setForm({ ...form, frequency: e.target.value })}
                  className="w-full rounded-md border border-[#CFCBC2] bg-white px-3 py-2 text-sm"
                >
                  {FREQ_OPTIONS.map((f) => (
                    <option key={f.id} value={f.id}>
                      {f.label}
                    </option>
                  ))}
                </select>
              </div>

              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                <div>
                  <label htmlFor="cfg-time" className="mb-1 block text-xs font-semibold text-[#5E5A53]">
                    Jam Mulai Harian (WIB)
                  </label>
                  <input
                    id="cfg-time"
                    type="time"
                    value={form.scheduleTime}
                    onChange={(e) => setForm({ ...form, scheduleTime: e.target.value })}
                    className="w-full rounded-md border border-[#CFCBC2] bg-white px-3 py-2 font-mono text-sm"
                  />
                </div>

                <div>
                  <label htmlFor="cfg-country" className="mb-1 block text-xs font-semibold text-[#5E5A53]">
                    Target Negara / Selera Netizen
                  </label>
                  <select
                    id="cfg-country"
                    value={form.defaultCountry}
                    onChange={(e) => setForm({ ...form, defaultCountry: e.target.value })}
                    className="w-full rounded-md border border-[#CFCBC2] bg-white px-3 py-2 text-sm"
                  >
                    {TARGET_COUNTRIES.map((c) => (
                      <option key={c.id} value={c.id}>
                        {c.label}
                      </option>
                    ))}
                  </select>
                </div>
              </div>

              <div>
                <label htmlFor="cfg-track" className="mb-1 block text-xs font-semibold text-[#5E5A53]">
                  Jalur Konten Default
                </label>
                <select
                  id="cfg-track"
                  value={form.defaultTrack}
                  onChange={(e) => setForm({ ...form, defaultTrack: e.target.value })}
                  className="w-full rounded-md border border-[#CFCBC2] bg-white px-3 py-2 text-sm"
                >
                  {CONTENT_TRACKS.map((t) => (
                    <option key={t.id} value={t.id}>
                      {t.label} ({t.hint})
                    </option>
                  ))}
                </select>
              </div>

              <div className="flex items-start gap-2 rounded-lg border border-[#C3DFD2] bg-[#EDF5F1] px-3 py-2.5 text-xs text-[#16533F]">
                <ShieldCheck className="mt-0.5 h-4 w-4 shrink-0" />
                <span>
                  <strong>Auto-Publish: NONAKTIF (Terkunci).</strong> Semua konten berhenti di tahap Lolos QA dan menunggu review manual {OWNER_DISPLAY_NAME}.
                </span>
              </div>
            </div>

            <div className="mt-4 flex flex-wrap items-center gap-2">
              <button
                type="submit"
                className="min-h-9 rounded-md border border-[#CFCBC2] bg-white px-3.5 py-1.5 text-xs font-semibold text-[#1A1917] hover:bg-[#F1EFE9]"
              >
                Simpan Setelan
              </button>
              <button
                type="button"
                disabled={syncBusy}
                onClick={handleSendToManager}
                className="inline-flex min-h-9 items-center gap-1.5 rounded-md bg-[#1E6B52] px-4 py-1.5 text-xs font-semibold text-white hover:bg-[#16533F] disabled:opacity-50"
              >
                <Send className="h-3.5 w-3.5" />
                <span>{syncBusy ? "Mengirim..." : "Kirim Setelan ke Manager"}</span>
              </button>
            </div>

            {savedNote && <p className="mt-2 text-xs text-[#1E6B52]">{savedNote}</p>}
            {syncNote && <p className="mt-2 text-xs text-[#5E5A53]">{syncNote}</p>}
          </form>

          {/* Card 2: Google Drive Hub */}
          <div className="flex flex-col justify-between rounded-2xl border border-[#E4E1DA] bg-white p-5">
            <div>
              <div className="mb-4 flex items-center gap-2">
                <FolderOpen className="h-4 w-4 text-[#1E6B52]" />
                <h3 className="text-base font-bold text-[#1A1917]">Folder Arsip Google Drive</h3>
              </div>

              <p className="mb-3 text-xs leading-relaxed text-[#5E5A53]">
                Tempel tautan folder Google Drive studio kamu di sini agar bisa dibuka 1 klik. Untuk sinkronisasi otomatis ke PC / Google Drive Desktop, jalankan skrip lokal <code className="rounded bg-[#F1EFE9] px-1 py-0.5 font-mono text-[11px]">scripts/sync-ke-drive.bat</code>.
              </p>

              <div>
                <label htmlFor="cfg-drive" className="mb-1 block text-xs font-semibold text-[#5E5A53]">
                  Link Folder Google Drive Utama
                </label>
                <input
                  id="cfg-drive"
                  type="url"
                  value={form.driveFolderUrl}
                  onChange={(e) => setForm({ ...form, driveFolderUrl: e.target.value })}
                  placeholder="https://drive.google.com/drive/folders/..."
                  className="w-full rounded-md border border-[#CFCBC2] bg-white px-3 py-2 text-sm"
                />
              </div>
            </div>

            <div className="mt-4 flex flex-wrap items-center gap-2">
              <button
                type="button"
                onClick={handleSaveLocal}
                className="min-h-9 rounded-md border border-[#CFCBC2] bg-white px-3.5 py-1.5 text-xs font-semibold text-[#1A1917] hover:bg-[#F1EFE9]"
              >
                Simpan Link Drive
              </button>
              {form.driveFolderUrl && /^https:\/\/drive\.google\.com\//i.test(form.driveFolderUrl) && (
                <a
                  href={form.driveFolderUrl}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="inline-flex min-h-9 items-center gap-1.5 rounded-md bg-[#1A1917] px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-[#33312D]"
                >
                  <ExternalLink className="h-3.5 w-3.5" />
                  <span>Buka Google Drive</span>
                </a>
              )}
            </div>
          </div>
        </div>

        {/* Review Queue & 1-Click Markdown Export for Drive */}
        <section className="rounded-2xl border border-[#E4E1DA] bg-white p-5">
          <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
            <div>
              <h3 className="text-base font-bold text-[#1A1917]">
                Antrean Review Konten &amp; Unduh ke Drive ({readyProjects.length})
              </h3>
              <p className="mt-0.5 text-xs text-[#5E5A53]">
                Buka ruang project untuk memberi catatan revisi/setuju, atau unduh paket draf (.md) untuk disimpan ke Google Drive.
              </p>
            </div>
          </div>

          {readyProjects.length === 0 ? (
            <div className="rounded-lg border border-dashed border-[#CFCBC2] bg-[#F7F6F2] p-6 text-center text-xs text-[#5E5A53]">
              Belum ada project yang mencapai tahap draf Eksekusi atau Lolos QA.
            </div>
          ) : (
            <div className="divide-y divide-[#E4E1DA]">
              {readyProjects.map((p) => (
                <div
                  key={p.id}
                  className="flex flex-wrap items-center justify-between gap-3 py-3.5 first:pt-0 last:pb-0"
                >
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="rounded bg-[#F1EFE9] px-2 py-0.5 font-mono text-xs font-semibold text-[#1A1917]">
                        #{p.id}
                      </span>
                      <span className="rounded bg-[#EDF5F1] px-2 py-0.5 text-[11px] font-semibold text-[#1E6B52]">
                        {p.trackLabel}
                      </span>
                      <span className="rounded bg-[#F7F6F2] px-2 py-0.5 text-[11px] font-medium text-[#5E5A53]">
                        Target: {p.countryLabel}
                      </span>
                      {p.isDone && (
                        <span className="inline-flex items-center gap-1 text-[11px] font-semibold text-[#1E6B52]">
                          <CheckCircle2 className="h-3.5 w-3.5" />
                          <span>Lolos QA</span>
                        </span>
                      )}
                    </div>
                    <p className="mt-1 truncate text-sm font-medium text-[#1A1917]">
                      {p.titleSnippet || `Project ${p.id}`}
                    </p>
                  </div>

                  <div className="flex shrink-0 flex-wrap items-center gap-2">
                    <button
                      type="button"
                      onClick={() => exportProjectMarkdown(p)}
                      className="inline-flex min-h-9 items-center gap-1.5 rounded-md border border-[#CFCBC2] bg-white px-3 py-1.5 text-xs font-medium text-[#1A1917] hover:bg-[#F1EFE9]"
                    >
                      <Download className="h-3.5 w-3.5" />
                      <span>Unduh Paket (.md)</span>
                    </button>
                    <button
                      type="button"
                      onClick={() => onOpenProject(p.id)}
                      className="min-h-9 rounded-md bg-[#1E6B52] px-3 py-1.5 text-xs font-semibold text-white hover:bg-[#16533F]"
                    >
                      Review &amp; Catatan
                    </button>
                  </div>
                </div>
              ))}
            </div>
          )}
        </section>
      </div>
    </div>
  );
}
