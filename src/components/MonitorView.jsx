import { useState } from "react";
import { Bell, BellOff, Volume2, VolumeX, Search, ClipboardCopy, Check } from "lucide-react";
import {
  OWNER_DISPLAY_NAME,
  formatDisplayName,
  formatTimeWIB,
  formatDateTimeWIB,
  isStatusMessage,
  isApprovalMessage,
  isDoneMessage,
  STALL_MINUTES,
  buildSupervisorSnapshot,
} from "../lib/bridge";

export default function MonitorView({
  onlyApprovals,
  messages,
  projects,
  alerts,
  pushEnabled,
  onTogglePush,
  soundEnabled,
  onToggleSound,
  onOpenProject,
  onDismissAlert,
}) {
  const [filterTab, setFilterTab] = useState("all");
  const [projectFilter, setProjectFilter] = useState("");
  const [agentFilter, setAgentFilter] = useState("");
  const [searchText, setSearchText] = useState("");
  const [snapshotTaskId, setSnapshotTaskId] = useState("");
  const [snapshotBusy, setSnapshotBusy] = useState(false);
  const [snapshotToast, setSnapshotToast] = useState("");

  async function handleCopySupervisorSnapshot() {
    setSnapshotBusy(true);
    setSnapshotToast("");
    try {
      const report = await buildSupervisorSnapshot({
        messages,
        projects,
        taskIdFilter: snapshotTaskId,
      });
      await navigator.clipboard.writeText(report);
      setSnapshotToast("Laporan Supervisor tersalin ke clipboard");
      setTimeout(() => setSnapshotToast(""), 3500);
    } catch (err) {
      setSnapshotToast(`Gagal menyalin laporan: ${err?.message || "izin clipboard ditolak"}`);
      setTimeout(() => setSnapshotToast(""), 4000);
    } finally {
      setSnapshotBusy(false);
    }
  }

  let rows = messages.slice().reverse();
  if (filterTab === "status") {
    rows = rows.filter(isStatusMessage);
  } else if (filterTab === "done") {
    rows = rows.filter(isDoneMessage);
  }
  if (projectFilter) {
    rows = rows.filter((m) => (m.task_id || "").trim() === projectFilter);
  }
  if (agentFilter) {
    rows = rows.filter((m) => m.sender === agentFilter);
  }
  if (searchText.trim()) {
    const q = searchText.trim().toLowerCase();
    rows = rows.filter(
      (m) =>
        (m.body || "").toLowerCase().includes(q) ||
        (m.sender || "").toLowerCase().includes(q) ||
        String(m.id).includes(q)
    );
  }

  return (
    <div className="flex-1 overflow-y-auto px-4 py-6 sm:px-6 lg:px-8">
      <div className="mx-auto w-full max-w-[1640px]">
        <div className="mb-5 flex flex-wrap items-start justify-between gap-4">
          <div>
            <h2 className="text-xl font-bold tracking-tight text-[#1A1917]">
              {onlyApprovals ? "Perlu Approval & Troubleshooting" : "Monitor Progres & Log Agen"}
            </h2>
            <p className="mt-1 text-[13px] text-[#5E5A53]">
              {onlyApprovals
                ? `Daftar permintaan persetujuan ${OWNER_DISPLAY_NAME} atau agen yang terhenti lebih dari 5 menit.`
                : "Log proses latar belakang dan metrik agen dipisahkan dari ruang chat agar obrolan tetap bersih."}
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <select
              value={snapshotTaskId}
              onChange={(e) => setSnapshotTaskId(e.target.value)}
              aria-label="Cakupan Snapshot Supervisor"
              className="min-h-9 rounded-md border border-[#C3DFD2] bg-white px-2.5 text-xs font-medium text-[#1A1917]"
            >
              <option value="">Snapshot: Semua Aktivitas Terbaru</option>
              {projects.map((p) => (
                <option key={p.id} value={p.id}>
                  Snapshot: #{p.id}
                </option>
              ))}
            </select>

            <button
              type="button"
              disabled={snapshotBusy}
              onClick={handleCopySupervisorSnapshot}
              className="inline-flex min-h-9 items-center gap-1.5 rounded-md bg-[#1E6B52] px-3 py-1.5 text-xs font-semibold text-white hover:bg-[#16533F] disabled:opacity-60"
            >
              {snapshotToast.startsWith("Laporan Supervisor") ? (
                <Check className="h-3.5 w-3.5" />
              ) : (
                <ClipboardCopy className="h-3.5 w-3.5" />
              )}
              <span>{snapshotBusy ? "Menyiapkan..." : "Salin Snapshot Supervisor"}</span>
            </button>

            <button
              type="button"
              onClick={onToggleSound}
              className="inline-flex min-h-9 items-center gap-2 rounded-md border border-[#E4E1DA] bg-white px-3 py-1.5 text-xs font-medium text-[#1A1917] hover:border-[#CFCBC2]"
            >
              {soundEnabled ? (
                <Volume2 className="h-3.5 w-3.5 text-[#1E6B52]" />
              ) : (
                <VolumeX className="h-3.5 w-3.5 text-[#7A756C]" />
              )}
              <span>Suara: {soundEnabled ? "Aktif" : "Bisu"}</span>
            </button>

            <button
              type="button"
              onClick={onTogglePush}
              className="inline-flex min-h-9 items-center gap-2 rounded-md border border-[#E4E1DA] bg-white px-3 py-1.5 text-xs font-medium text-[#1A1917] hover:border-[#CFCBC2]"
            >
              {pushEnabled ? (
                <Bell className="h-3.5 w-3.5 text-[#1E6B52]" />
              ) : (
                <BellOff className="h-3.5 w-3.5 text-[#7A756C]" />
              )}
              <span>Notifikasi Push: {pushEnabled ? "Aktif" : "Nonaktif"}</span>
            </button>
          </div>
        </div>

        {snapshotToast && (
          <div
            role="status"
            className="mb-4 rounded-lg border border-[#C3DFD2] bg-[#EDF5F1] px-3.5 py-2 text-xs font-semibold text-[#16533F]"
          >
            {snapshotToast}
          </div>
        )}

        {/* Active Alerts */}
        {alerts.length > 0 ? (
          <div className="mb-6 space-y-3">
            {alerts.map((al) => (
              <article
                key={al.key}
                className="overflow-hidden rounded-xl border border-[#D97706] bg-white"
              >
                <div className="flex flex-wrap items-center justify-between gap-2 bg-[#FEF3C7] px-4 py-2 text-xs font-semibold text-[#78350F]">
                  <span>
                    {al.type === "stall"
                      ? `TERTAHAN > ${STALL_MINUTES} MENIT`
                      : `PERLU APPROVAL ${OWNER_DISPLAY_NAME.toUpperCase()}`}
                    {al.projectId ? ` • #${al.projectId}` : ""} • Agen: {al.agent}
                  </span>
                  <span className="font-mono">{formatDateTimeWIB(al.timeIso)}</span>
                </div>
                <div className="flex flex-wrap items-center justify-between gap-4 px-4 py-3.5">
                  <div className="min-w-0 flex-1">
                    <h3 className="text-[15px] font-semibold text-[#1A1917]">{al.title}</h3>
                    <p className="mt-1 text-xs text-[#5E5A53]">{al.desc}</p>
                  </div>
                  <div className="flex flex-wrap items-center gap-2">
                    {al.projectId && (
                      <button
                        type="button"
                        onClick={() => onOpenProject(al.projectId)}
                        className="min-h-8 rounded-md bg-[#1A1917] px-3 py-1.5 text-xs font-semibold text-white hover:bg-[#33312D]"
                      >
                        Buka #{al.projectId}
                      </button>
                    )}
                    <button
                      type="button"
                      onClick={() => onDismissAlert(al.key)}
                      className="min-h-8 rounded-md border border-[#CFCBC2] bg-white px-3 py-1.5 text-xs font-medium text-[#1A1917] hover:bg-[#F1EFE9]"
                    >
                      Tandai Sudah Dicek
                    </button>
                  </div>
                </div>
              </article>
            ))}
          </div>
        ) : (
          onlyApprovals && (
            <div className="rounded-xl border border-dashed border-[#CFCBC2] bg-white p-8 text-center">
              <p className="text-sm font-medium text-[#1A1917]">Semua aman.</p>
              <p className="mt-1 text-xs text-[#5E5A53]">
                Tidak ada permintaan approval atau agen yang tertahan saat ini.
              </p>
            </div>
          )
        )}

        {!onlyApprovals && (
          <>
            {/* Filter Controls */}
            <div className="mb-4 flex flex-wrap items-center justify-between gap-2.5">
              <div className="flex flex-wrap items-center gap-1.5">
                {[
                  { id: "all", label: "Semua Aktivitas" },
                  { id: "status", label: "Khusus [STATUS] & Metrik" },
                  { id: "done", label: "Selesai / Lolos QA" },
                ].map((tab) => (
                  <button
                    key={tab.id}
                    type="button"
                    onClick={() => setFilterTab(tab.id)}
                    className={`min-h-9 rounded-md border px-3 py-1.5 text-xs font-medium transition-colors ${
                      filterTab === tab.id
                        ? "border-[#1A1917] bg-[#1A1917] text-white"
                        : "border-[#E4E1DA] bg-white text-[#1A1917] hover:bg-[#F1EFE9]"
                    }`}
                  >
                    {tab.label}
                  </button>
                ))}
              </div>

              <div className="flex flex-wrap items-center gap-2">
                <div className="relative">
                  <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-[#7A756C]" />
                  <input
                    type="search"
                    value={searchText}
                    onChange={(e) => setSearchText(e.target.value)}
                    placeholder="Cari log..."
                    aria-label="Cari keterangan log"
                    className="min-h-9 w-40 rounded-md border border-[#CFCBC2] bg-white pl-8 pr-2.5 text-xs"
                  />
                </div>

                <select
                  value={projectFilter}
                  onChange={(e) => setProjectFilter(e.target.value)}
                  aria-label="Filter project"
                  className="min-h-9 rounded-md border border-[#CFCBC2] bg-white px-2.5 text-xs"
                >
                  <option value="">Project: Semua</option>
                  {projects.map((p) => (
                    <option key={p.id} value={p.id}>
                      #{p.id}
                    </option>
                  ))}
                </select>

                <select
                  value={agentFilter}
                  onChange={(e) => setAgentFilter(e.target.value)}
                  aria-label="Filter agen"
                  className="min-h-9 rounded-md border border-[#CFCBC2] bg-white px-2.5 text-xs"
                >
                  <option value="">Agen: Semua</option>
                  {["Owner", "Manager", "RnD", "Eksekusi", "QA"].map((a) => (
                    <option key={a} value={a}>
                      {formatDisplayName(a)}
                    </option>
                  ))}
                </select>
              </div>
            </div>

            {/* Table */}
            <div className="overflow-x-auto rounded-xl border border-[#E4E1DA] bg-white">
              <table className="w-full border-collapse text-left text-[13px]">
                <thead>
                  <tr className="border-b border-[#E4E1DA] bg-[#F7F6F2] text-xs font-semibold text-[#5E5A53]">
                    <th className="whitespace-nowrap px-3.5 py-2.5">Waktu</th>
                    <th className="whitespace-nowrap px-3.5 py-2.5">Kategori / ID</th>
                    <th className="whitespace-nowrap px-3.5 py-2.5">Alur Agen</th>
                    <th className="whitespace-nowrap px-3.5 py-2.5">Status</th>
                    <th className="px-3.5 py-2.5">Keterangan Proses</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#E4E1DA]">
                  {rows.length === 0 ? (
                    <tr>
                      <td colSpan={5} className="px-4 py-8 text-center text-xs text-[#7A756C]">
                        Tidak ada log yang cocok dengan filter ini.
                      </td>
                    </tr>
                  ) : (
                    rows.slice(0, 80).map((m) => {
                      const snippet = (m.body || "").replace(/\s+/g, " ").trim();
                      const shortText =
                        snippet.length > 145 ? `${snippet.slice(0, 145)}...` : snippet;

                      let pillClass = "bg-[#EDF5F1] text-[#1E6B52]";
                      let pillLabel = "Terkirim";
                      if (isApprovalMessage(m)) {
                        pillClass = "bg-[#FEF3C7] text-[#78350F]";
                        pillLabel = "Approval";
                      } else if (isDoneMessage(m)) {
                        pillClass = "bg-[#EDF5F1] text-[#1E6B52]";
                        pillLabel = "Selesai";
                      } else if (isStatusMessage(m)) {
                        pillClass = "bg-[#F1EFE9] text-[#5E5A53]";
                        pillLabel = "Sistem/Progres";
                      }

                      return (
                        <tr key={m.id} className="hover:bg-[#F7F6F2]/60">
                          <td className="whitespace-nowrap px-3.5 py-2.5 font-mono text-xs text-[#5E5A53]">
                            {formatTimeWIB(m.created_at)}
                          </td>
                          <td className="whitespace-nowrap px-3.5 py-2.5 font-mono text-xs text-[#1A1917]">
                            {m.task_id ? m.task_id : "general"}
                          </td>
                          <td className="whitespace-nowrap px-3.5 py-2.5 text-xs text-[#1A1917]">
                            {formatDisplayName(m.sender)} ke {formatDisplayName(m.recipient)}
                          </td>
                          <td className="whitespace-nowrap px-3.5 py-2.5">
                            <span
                              className={`inline-block rounded-full px-2.5 py-0.5 text-[11px] font-semibold ${pillClass}`}
                            >
                              {pillLabel}
                            </span>
                          </td>
                          <td className="px-3.5 py-2.5 text-xs text-[#1A1917]">
                            <span className="font-mono text-[#7A756C]">#{m.id}</span> {shortText}
                          </td>
                        </tr>
                      );
                    })
                  )}
                </tbody>
              </table>
            </div>
          </>
        )}
      </div>
    </div>
  );
}
