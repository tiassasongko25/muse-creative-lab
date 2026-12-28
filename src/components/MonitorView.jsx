import { useEffect, useRef, useState } from "react";
import {
  Bell,
  BellOff,
  Volume2,
  VolumeX,
  Search,
  ClipboardCopy,
  Check,
  Eye,
  Monitor,
  EyeOff,
  RefreshCw,
  Terminal,
  Zap,
  X,
  Pause,
  Play,
  Trash2,
  AlertTriangle,
  RotateCw,
} from "lucide-react";
import {
  OWNER_DISPLAY_NAME,
  LOCAL_SCOUT_URL,
  LOCAL_FLOW_URL,
  MUSE_WATCHER_URL,
  LOCAL_TIKTOK_URL,
  formatDisplayName,
  formatTimeWIB,
  formatDateTimeWIB,
  isStatusMessage,
  isApprovalMessage,
  isDoneMessage,
  STALL_MINUTES,
  buildSupervisorSnapshot,
  fetchAllLocalWorkersHealth,
  openWorkerLogStream,
  controlWorkerBrowser,
  triggerManualWakeAgent,
  getWorkerScreenshotUrl,
  restartBackgroundStudio,
  refreshGeminiCookies,
} from "../lib/bridge";

function formatBrowserStateLabel(state) {
  if (state === "headless_running") return { text: "Headless Aktif", cls: "bg-[#EDF5F1] text-[#1E6B52]" };
  if (state === "visible_manual") return { text: "Mode Jendela Terlihat", cls: "bg-[#FEF3C7] text-[#78350F]" };
  return { text: "Tidur / Hemat RAM", cls: "bg-[#F1EFE9] text-[#5E5A53]" };
}

function formatMuseAgentStatus(status) {
  if (status === "warm_headless") return { text: "Aktif Headless", cls: "bg-[#EDF5F1] text-[#1E6B52]" };
  if (status === "waking") return { text: "Sedang Membangunkan", cls: "bg-[#FEF3C7] text-[#78350F]" };
  if (status === "visible_manual") return { text: "Jendela Terlihat", cls: "bg-[#DBEAFE] text-[#1E40AF]" };
  if (status === "needs_login") return { text: "Perlu Login", cls: "bg-[#FEE2E2] text-[#991B1B]" };
  return { text: "Tidur 0% RAM", cls: "bg-[#F1EFE9] text-[#5E5A53]" };
}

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
  workersHealth: externalWorkersHealth,
  onRefreshWorkersHealth,
}) {
  const [filterTab, setFilterTab] = useState("all");
  const [projectFilter, setProjectFilter] = useState("");
  const [agentFilter, setAgentFilter] = useState("");
  const [searchText, setSearchText] = useState("");
  const [snapshotTaskId, setSnapshotTaskId] = useState("");
  const [snapshotBusy, setSnapshotBusy] = useState(false);
  const [snapshotToast, setSnapshotToast] = useState("");

  // Live Background Studio state
  const [localHealth, setLocalHealth] = useState(null);
  const [workerActionBusy, setWorkerActionBusy] = useState("");
  const [restartStudioBusy, setRestartStudioBusy] = useState(false);
  const isMobileUa =
    typeof navigator !== "undefined" &&
    /Android|iPhone|iPad|iPod|Mobile/i.test(navigator.userAgent || "");
  const [liveLogs, setLiveLogs] = useState([]);
  const [logTab, setLogTab] = useState("all"); // all | shopee_scout | flow_studio | muse
  const [pauseScroll, setPauseScroll] = useState(false);
  const [peekModal, setPeekModal] = useState(null); // { title, baseUrl, role, imgUrl, error }
  const [peekAutoRefresh, setPeekAutoRefresh] = useState(false);
  const logBoxRef = useRef(null);

  const workersHealth = externalWorkersHealth || localHealth;

  async function refreshHealthNow() {
    if (onRefreshWorkersHealth) {
      await onRefreshWorkersHealth();
    } else {
      const h = await fetchAllLocalWorkersHealth();
      setLocalHealth(h);
    }
  }

  async function handleRestartStudioBg() {
    if (restartStudioBusy) return;
    if (isMobileUa) {
      setSnapshotToast("Restart Studio BG hanya berlaku saat dibuka dari browser PC lokal.");
      setTimeout(() => setSnapshotToast(""), 4000);
      return;
    }
    if (!window.confirm("Restart seluruh worker Background Studio (:8765-:8768) di PC lokal sekarang?")) {
      return;
    }
    setRestartStudioBusy(true);
    setSnapshotToast("Merestart Background Studio (:8765-:8768)...");
    try {
      const res = await restartBackgroundStudio();
      if (!res.ok && res.fallbackProtocol) {
        window.location.href = res.fallbackProtocol;
      }
      for (let i = 0; i < 10; i += 1) {
        await new Promise((r) => setTimeout(r, 2000));
        await refreshHealthNow();
        const h = await fetchAllLocalWorkersHealth();
        if (i >= 2 && h.onlineCount >= 3) {
          setSnapshotToast(`Background Studio kembali ONLINE (${h.onlineCount}/${h.totalCount} worker).`);
          break;
        }
      }
    } finally {
      setRestartStudioBusy(false);
      setTimeout(() => setSnapshotToast(""), 4500);
    }
  }

  useEffect(() => {
    if (!externalWorkersHealth && !onlyApprovals) {
      refreshHealthNow();
    }
  }, [externalWorkersHealth, onlyApprovals]);

  // Connect SSE EventSource streams for online workers when MonitorView is open
  useEffect(() => {
    if (onlyApprovals) return undefined;
    const cleanups = [];
    const seenKeys = new Set();

    const pushLog = (entry) => {
      if (!entry || !entry.message) return;
      const sig = `${entry.ts || ""}|${entry.worker || ""}|${entry.role || ""}|${entry.message}`;
      if (seenKeys.has(sig)) return;
      seenKeys.add(sig);
      if (seenKeys.size > 400) {
        const first = seenKeys.values().next().value;
        if (first) seenKeys.delete(first);
      }
      setLiveLogs((prev) => [...prev.slice(-249), entry]);
    };

    if (workersHealth?.scout?.online) {
      cleanups.push(openWorkerLogStream(LOCAL_SCOUT_URL, pushLog));
    }
    if (workersHealth?.flow?.online) {
      cleanups.push(openWorkerLogStream(LOCAL_FLOW_URL, pushLog));
    }
    if (workersHealth?.muse?.online) {
      cleanups.push(openWorkerLogStream(MUSE_WATCHER_URL, pushLog));
    }
    if (workersHealth?.tiktok?.online) {
      cleanups.push(openWorkerLogStream(LOCAL_TIKTOK_URL, pushLog));
    }

    return () => {
      cleanups.forEach((fn) => {
        try {
          fn();
        } catch {
          // ignore
        }
      });
    };
  }, [
    onlyApprovals,
    workersHealth?.scout?.online,
    workersHealth?.flow?.online,
    workersHealth?.muse?.online,
    workersHealth?.tiktok?.online,
  ]);

  useEffect(() => {
    if (!pauseScroll && logBoxRef.current) {
      logBoxRef.current.scrollTop = logBoxRef.current.scrollHeight;
    }
  }, [liveLogs.length, logTab, pauseScroll]);

  useEffect(() => {
    if (!peekModal || !peekAutoRefresh) return undefined;
    const timer = setInterval(() => {
      setPeekModal((prev) =>
        prev
          ? {
              ...prev,
              imgUrl: getWorkerScreenshotUrl(prev.baseUrl, prev.role),
              error: "",
            }
          : null
      );
    }, 3000);
    return () => clearInterval(timer);
  }, [Boolean(peekModal), peekAutoRefresh]);

  async function handleBrowserAction(key, baseUrl, action, role = null) {
    setWorkerActionBusy(`${key}-${action}-${role || ""}`);
    try {
      const res = await controlWorkerBrowser(baseUrl, action, role);
      setSnapshotToast(
        res.ok
          ? `${action === "show-browser" ? "Jendela Chrome dibuka" : "Chrome disembunyikan"} (${role || key}).`
          : `Gagal ${action}: ${res.error || "worker offline"}`
      );
      setTimeout(() => setSnapshotToast(""), 3500);
      await refreshHealthNow();
    } finally {
      setWorkerActionBusy("");
    }
  }

  async function handleManualWake(role) {
    setWorkerActionBusy(`wake-${role}`);
    try {
      const res = await triggerManualWakeAgent(role);
      setSnapshotToast(
        res.ok
          ? `Perintah bangun terkirim ke ${role}.`
          : `Gagal membangunkan ${role}: ${res.error || "watcher offline"}`
      );
      setTimeout(() => setSnapshotToast(""), 3500);
      await refreshHealthNow();
    } finally {
      setWorkerActionBusy("");
    }
  }

  function openPeekModal(title, baseUrl, role = null) {
    setPeekAutoRefresh(false);
    setPeekModal({
      title,
      baseUrl,
      role,
      imgUrl: getWorkerScreenshotUrl(baseUrl, role),
      error: "",
    });
  }

  const filteredLiveLogs =
    logTab === "all" ? liveLogs : liveLogs.filter((l) => l.worker === logTab);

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
            {/* LIVE BACKGROUND STUDIO (ZERO-WINDOW) */}
            <section
              aria-label="Live Background Studio"
              className="mb-6 rounded-2xl border border-[#E4E1DA] bg-white p-4 sm:p-5"
            >
              <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
                <div>
                  <div className="flex items-center gap-2">
                    <h3 className="text-sm font-extrabold text-[#1A1917]">
                      Live Background Studio (Zero-Window)
                    </h3>
                    <span
                      className={`rounded-full px-2 py-0.5 font-mono text-[11px] font-semibold ${
                        (workersHealth?.onlineCount || 0) > 0
                          ? "bg-[#EDF5F1] text-[#1E6B52]"
                          : "bg-[#F1EFE9] text-[#5E5A53]"
                      }`}
                    >
                      {workersHealth?.onlineCount || 0}/{workersHealth?.totalCount || 4} Worker Online
                    </span>
                  </div>
                  <p className="mt-0.5 text-xs text-[#5E5A53]">
                    Pantau proses latar belakang headless, streaming log SSE realtime, intip layar, dan kontrol jendela Chrome darurat.
                  </p>
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  <button
                    type="button"
                    disabled={restartStudioBusy}
                    onClick={handleRestartStudioBg}
                    title={isMobileUa ? "Hanya berlaku di PC lokal" : "Restart semua worker lokal (:8765-:8768)"}
                    className="inline-flex min-h-8 items-center gap-1.5 rounded-md border border-[#C3DFD2] bg-[#EDF5F1] px-2.5 py-1 text-xs font-semibold text-[#16533F] hover:bg-[#DCEEE4] disabled:opacity-60"
                  >
                    <RotateCw className={`h-3.5 w-3.5 ${restartStudioBusy ? "animate-spin" : ""}`} />
                    <span>{restartStudioBusy ? "Merestart..." : "Restart Studio BG"}</span>
                  </button>
                  <button
                    type="button"
                    onClick={refreshHealthNow}
                    className="inline-flex min-h-8 items-center gap-1.5 rounded-md border border-[#CFCBC2] bg-white px-2.5 py-1 text-xs font-medium text-[#1A1917] hover:bg-[#F1EFE9]"
                  >
                    <RefreshCw className="h-3.5 w-3.5" />
                    <span>Cek Status Worker</span>
                  </button>
                </div>
              </div>

              {/* 4 Worker Cards */}
              <div className="mb-4 grid grid-cols-1 gap-3.5 md:grid-cols-2 xl:grid-cols-4">
                {/* Card 1: Shopee Scout (:8765) */}
                {(() => {
                  const w = workersHealth?.scout;
                  const online = Boolean(w?.online);
                  const bState = formatBrowserStateLabel(w?.browser_state);
                  const job = w?.active_job;
                  const isVisible = w?.browser_state === "visible_manual";
                  return (
                    <div className="flex flex-col justify-between rounded-xl border border-[#E4E1DA] bg-[#FAF9F6] p-3.5">
                      <div>
                        <div className="flex items-center justify-between gap-2">
                          <strong className="text-xs font-bold text-[#1A1917]">Shopee Scout (:8765)</strong>
                          <span
                            className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${
                              online ? "bg-[#EDF5F1] text-[#1E6B52]" : "bg-[#FEE2E2] text-[#991B1B]"
                            }`}
                          >
                            {online ? "ONLINE" : "OFFLINE"}
                          </span>
                        </div>
                        <div className="mt-2 flex flex-wrap items-center gap-1.5">
                          <span className={`rounded px-2 py-0.5 text-[11px] font-semibold ${bState.cls}`}>
                            {bState.text}
                          </span>
                          {w?.needs_manual_action && (
                            <span className="inline-flex items-center gap-1 rounded bg-[#FEF3C7] px-2 py-0.5 text-[11px] font-semibold text-[#78350F]">
                              <AlertTriangle className="h-3 w-3" />
                              <span>{w.manual_reason || "Perlu Aksi Manual"}</span>
                            </span>
                          )}
                        </div>
                        {job && (
                          <div className="mt-2.5">
                            <div className="mb-1 flex items-center justify-between text-[11px] text-[#33312D]">
                              <span className="truncate font-medium">{job.detail || job.stage}</span>
                              <span className="font-mono font-semibold">{job.percent ?? 50}%</span>
                            </div>
                            <div className="h-1.5 w-full overflow-hidden rounded-full bg-[#E4E1DA]">
                              <div
                                style={{ width: `${Math.max(8, Math.min(100, Number(job.percent || 50)))}%` }}
                                className="h-full rounded-full bg-[#1E6B52] transition-all"
                              />
                            </div>
                          </div>
                        )}
                      </div>
                      <div className="mt-3 flex flex-wrap items-center gap-1.5 border-t border-[#E4E1DA] pt-2.5">
                        <button
                          type="button"
                          disabled={!online}
                          onClick={() => openPeekModal("Shopee Scout (:9222)", LOCAL_SCOUT_URL, null)}
                          className="inline-flex items-center gap-1 rounded border border-[#CFCBC2] bg-white px-2.5 py-1 text-[11px] font-semibold text-[#1A1917] hover:bg-[#F1EFE9] disabled:opacity-50"
                        >
                          <Eye className="h-3 w-3" />
                          <span>Intip Layar</span>
                        </button>
                        <button
                          type="button"
                          disabled={!online || Boolean(workerActionBusy)}
                          onClick={() =>
                            handleBrowserAction("scout", LOCAL_SCOUT_URL, isVisible ? "hide-browser" : "show-browser")
                          }
                          className="inline-flex items-center gap-1 rounded border border-[#C3DFD2] bg-[#EDF5F1] px-2.5 py-1 text-[11px] font-semibold text-[#16533F] hover:bg-[#E0EFE7] disabled:opacity-50"
                        >
                          {isVisible ? <EyeOff className="h-3 w-3" /> : <Monitor className="h-3 w-3" />}
                          <span>{isVisible ? "Sembunyikan" : "Buka Chrome"}</span>
                        </button>
                      </div>
                    </div>
                  );
                })()}

                {/* Card 2: Flow Studio (:8766) */}
                {(() => {
                  const w = workersHealth?.flow;
                  const online = Boolean(w?.online);
                  const bState = formatBrowserStateLabel(w?.browser_state);
                  const job = w?.active_job;
                  const isVisible = w?.browser_state === "visible_manual";
                  const httpStatus = w?.data?.http_engine_status || "";
                  const quota = w?.data?.gemini_quota || null;
                  const pctLeft = quota && quota.pct_left !== null && quota.pct_left !== undefined ? Number(quota.pct_left) : null;
                  const quotaBarCls =
                    pctLeft === null
                      ? "bg-[#1E6B52]"
                      : pctLeft <= 10
                        ? "bg-[#DC2626]"
                        : pctLeft <= 25
                          ? "bg-[#D97706]"
                          : "bg-[#1E6B52]";
                  return (
                    <div className="flex flex-col justify-between rounded-xl border border-[#E4E1DA] bg-[#FAF9F6] p-3.5">
                      <div>
                        <div className="flex items-center justify-between gap-2">
                          <strong className="text-xs font-bold text-[#1A1917]">Flow Studio (:8766)</strong>
                          <span
                            className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${
                              online ? "bg-[#EDF5F1] text-[#1E6B52]" : "bg-[#FEE2E2] text-[#991B1B]"
                            }`}
                          >
                            {online ? "ONLINE" : "OFFLINE"}
                          </span>
                        </div>
                        <div className="mt-2 flex flex-wrap items-center gap-1.5">
                          <span className={`rounded px-2 py-0.5 text-[11px] font-semibold ${bState.cls}`}>
                            {bState.text}
                          </span>
                          {online && (
                            w?.data?.ffmpeg_ready === false ? (
                              <span className="rounded bg-[#F1EFE9] px-2 py-0.5 text-[10px] font-semibold text-[#5E5A53]">
                                {w?.data?.cv2_ready ? "cv2 aktif (ffmpeg opsional)" : "ffmpeg opsional"}
                              </span>
                            ) : (
                              <span className="rounded bg-[#EDF5F1] px-2 py-0.5 font-mono text-[10px] font-semibold text-[#16533F]">
                                cv2:OK • ffmpeg:OK
                              </span>
                            )
                          )}
                          {online && w?.data?.self_heal_stats && (
                            <span
                              title={
                                w.data.self_heal_stats.last_healed_at
                                  ? `Terakhir sembuh: ${w.data.self_heal_stats.last_healed_at}`
                                  : "Mesin Self-Heal DOM aktif (menunggu pemakaian)"
                              }
                              className="rounded bg-[#EEF2FF] px-2 py-0.5 font-mono text-[10px] font-semibold text-[#3730A3]"
                            >
                              Self-Heal: {Number(w.data.self_heal_stats.cached_selectors_count || 0)} selector
                            </span>
                          )}
                          {online && httpStatus && (
                            <span
                              title={`Driver: ${w?.data?.image_driver || "hybrid"} (${httpStatus})`}
                              className={`rounded px-2 py-0.5 text-[10px] font-bold ${
                                httpStatus === "ready"
                                  ? "bg-[#EDF5F1] text-[#1E6B52]"
                                  : "bg-[#FEF3C7] text-[#92400E]"
                              }`}
                            >
                              {httpStatus === "ready"
                                ? "HTTP Hybrid"
                                : httpStatus === "cookie_missing" || httpStatus === "cookie_expired"
                                  ? "Cookie Perlu Refresh"
                                  : "Browser Fallback"}
                            </span>
                          )}
                        </div>
                        {online && pctLeft !== null && (
                          <div className="mt-2.5 rounded-lg border border-[#E4E1DA] bg-white px-2.5 py-2">
                            <div className="mb-1 flex items-center justify-between gap-2 text-[10px] font-semibold text-[#33312D]">
                              <span>Kuota Gemini Harian</span>
                              <span className="font-mono">
                                {pctLeft}%
                                {quota?.credits_left !== null && quota?.credits_total
                                  ? ` (${quota.credits_left}/${quota.credits_total})`
                                  : ""}
                                {quota?.reset_at ? ` • Reset ${String(quota.reset_at).slice(0, 16)}` : ""}
                              </span>
                            </div>
                            <div className="h-1.5 w-full overflow-hidden rounded-full bg-[#E4E1DA]">
                              <div
                                style={{ width: `${Math.max(2, Math.min(100, pctLeft))}%` }}
                                className={`h-full rounded-full transition-all ${quotaBarCls}`}
                              />
                            </div>
                          </div>
                        )}
                        {job && (
                          <div className="mt-2.5">
                            <div className="mb-1 flex items-center justify-between text-[11px] text-[#33312D]">
                              <span className="truncate font-medium">{job.detail || job.stage}</span>
                              <span className="font-mono font-semibold">{job.percent ?? 30}%</span>
                            </div>
                            <div className="h-1.5 w-full overflow-hidden rounded-full bg-[#E4E1DA]">
                              <div
                                style={{ width: `${Math.max(8, Math.min(100, Number(job.percent || 30)))}%` }}
                                className="h-full rounded-full bg-[#1E6B52] transition-all"
                              />
                            </div>
                          </div>
                        )}
                      </div>
                      <div className="mt-3 flex flex-wrap items-center gap-1.5 border-t border-[#E4E1DA] pt-2.5">
                        <button
                          type="button"
                          disabled={!online}
                          onClick={() => openPeekModal("Flow Studio (:9223)", LOCAL_FLOW_URL, null)}
                          className="inline-flex min-h-9 items-center gap-1 rounded border border-[#CFCBC2] bg-white px-2.5 py-1 text-[11px] font-semibold text-[#1A1917] hover:bg-[#F1EFE9] disabled:opacity-50"
                        >
                          <Eye className="h-3 w-3" />
                          <span>Intip Layar</span>
                        </button>
                        <button
                          type="button"
                          disabled={!online || Boolean(workerActionBusy)}
                          onClick={() =>
                            handleBrowserAction("flow", LOCAL_FLOW_URL, isVisible ? "hide-browser" : "show-browser")
                          }
                          className="inline-flex min-h-9 items-center gap-1 rounded border border-[#C3DFD2] bg-[#EDF5F1] px-2.5 py-1 text-[11px] font-semibold text-[#16533F] hover:bg-[#E0EFE7] disabled:opacity-50"
                        >
                          {isVisible ? <EyeOff className="h-3 w-3" /> : <Monitor className="h-3 w-3" />}
                          <span>{isVisible ? "Sembunyikan" : "Buka Chrome"}</span>
                        </button>
                        <button
                          type="button"
                          disabled={!online || Boolean(workerActionBusy)}
                          onClick={async () => {
                            setWorkerActionBusy("refresh-cookie");
                            const res = await refreshGeminiCookies();
                            setWorkerActionBusy("");
                            window.dispatchEvent(
                              new CustomEvent("mcl:toast", {
                                detail: {
                                  title: res.ok ? "Cookie Gemini Diperbarui" : "Gagal Refresh Cookie",
                                  desc: res.ok ? res.message : res.error,
                                },
                              })
                            );
                            if (res.ok) {
                              fetchAllLocalWorkersHealth().then(setWorkersHealth).catch(() => {});
                            }
                          }}
                          className="inline-flex min-h-9 items-center gap-1 rounded border border-[#CFCBC2] bg-white px-2.5 py-1 text-[11px] font-semibold text-[#1A1917] hover:bg-[#F1EFE9] disabled:opacity-50"
                        >
                          <RefreshCw className={`h-3 w-3 ${workerActionBusy === "refresh-cookie" ? "animate-spin" : ""}`} />
                          <span>{workerActionBusy === "refresh-cookie" ? "Refresh..." : "Refresh Cookie"}</span>
                        </button>
                      </div>
                    </div>
                  );
                })()}

                {/* Card 3: Muse Wake Watcher (:8767) + 4 Agents */}
                {(() => {
                  const w = workersHealth?.muse;
                  const online = Boolean(w?.online);
                  const agentsObj = w?.data?.agents || {};
                  return (
                    <div className="flex flex-col justify-between rounded-xl border border-[#E4E1DA] bg-[#FAF9F6] p-3.5">
                      <div>
                        <div className="flex items-center justify-between gap-2">
                          <strong className="text-xs font-bold text-[#1A1917]">Muse Wake Watcher (:8767)</strong>
                          <span
                            className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${
                              online ? "bg-[#EDF5F1] text-[#1E6B52]" : "bg-[#FEE2E2] text-[#991B1B]"
                            }`}
                          >
                            {online ? "ONLINE" : "OFFLINE"}
                          </span>
                        </div>
                        {online && (
                          <div className="mt-1.5 flex flex-wrap items-center gap-1.5">
                            {w?.data?.realtime_connected === true ? (
                              <span className="inline-flex items-center gap-1 rounded bg-[#EDF5F1] px-2 py-0.5 text-[10px] font-semibold text-[#1E6B52]">
                                <span className="h-1.5 w-1.5 rounded-full bg-[#16A34A]" />
                                <span>Realtime ON</span>
                              </span>
                            ) : (
                              <span className="inline-flex items-center gap-1 rounded bg-[#FEF3C7] px-2 py-0.5 text-[10px] font-semibold text-[#92400E]">
                                <AlertTriangle className="h-3 w-3 shrink-0" />
                                <span>Fallback Poll 10d (websockets off)</span>
                              </span>
                            )}
                          </div>
                        )}
                        <div className="mt-2.5 space-y-1.5">
                          {["Manager", "RnD", "Eksekusi", "QA"].map((role) => {
                            const info = agentsObj[role] || {};
                            const st = formatMuseAgentStatus(info.status);
                            const isVis = info.status === "visible_manual";
                            return (
                              <div
                                key={role}
                                className="flex flex-wrap items-center justify-between gap-1 rounded-lg border border-[#E4E1DA] bg-white px-2 py-1 text-[11px]"
                              >
                                <div className="flex items-center gap-1.5">
                                  <span className="font-bold text-[#1A1917]">{role}</span>
                                  <span className={`rounded px-1.5 py-0.5 text-[10px] font-semibold ${st.cls}`}>
                                    {st.text}
                                  </span>
                                </div>
                                <div className="flex items-center gap-1">
                                  <button
                                    type="button"
                                    disabled={!online || Boolean(workerActionBusy)}
                                    onClick={() => handleManualWake(role)}
                                    title={`Bangunkan ${role}`}
                                    className="inline-flex items-center gap-0.5 rounded bg-[#EDF5F1] px-1.5 py-0.5 text-[10px] font-semibold text-[#16533F] hover:bg-[#DCEEE4] disabled:opacity-40"
                                  >
                                    <Zap className="h-2.5 w-2.5" />
                                    <span>Bangunkan</span>
                                  </button>
                                  <button
                                    type="button"
                                    disabled={!online}
                                    onClick={() => openPeekModal(`Muse ${role}`, MUSE_WATCHER_URL, role)}
                                    title={`Intip layar ${role}`}
                                    className="rounded border border-[#E4E1DA] px-1.5 py-0.5 text-[10px] font-medium text-[#33312D] hover:bg-[#F1EFE9] disabled:opacity-40"
                                  >
                                    Intip
                                  </button>
                                  <button
                                    type="button"
                                    disabled={!online || Boolean(workerActionBusy)}
                                    onClick={() =>
                                      handleBrowserAction(
                                        "muse",
                                        MUSE_WATCHER_URL,
                                        isVis ? "hide-browser" : "show-browser",
                                        role
                                      )
                                    }
                                    className="rounded border border-[#CFCBC2] px-1.5 py-0.5 text-[10px] font-medium text-[#1A1917] hover:bg-[#F1EFE9] disabled:opacity-40"
                                  >
                                    {isVis ? "Tutup" : "Buka Chrome"}
                                  </button>
                                </div>
                              </div>
                            );
                          })}
                        </div>
                      </div>
                    </div>
                  );
                })()}

                {/* Card 4: TikTok Scout (:8768) */}
                {(() => {
                  const w = workersHealth?.tiktok;
                  const online = Boolean(w?.online);
                  const bState = formatBrowserStateLabel(w?.browser_state);
                  const job = w?.active_job;
                  const isVisible = w?.browser_state === "visible_manual";
                  return (
                    <div className="flex flex-col justify-between rounded-xl border border-[#E4E1DA] bg-[#FAF9F6] p-3.5">
                      <div>
                        <div className="flex items-center justify-between gap-2">
                          <strong className="text-xs font-bold text-[#1A1917]">TikTok Scout (:8768)</strong>
                          <span
                            className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${
                              online ? "bg-[#EDF5F1] text-[#1E6B52]" : "bg-[#FEE2E2] text-[#991B1B]"
                            }`}
                          >
                            {online ? "ONLINE" : "OFFLINE"}
                          </span>
                        </div>
                        <div className="mt-2 flex flex-wrap items-center gap-1.5">
                          <span className={`rounded px-2 py-0.5 text-[11px] font-semibold ${bState.cls}`}>
                            {bState.text}
                          </span>
                          {w?.needs_manual_action && (
                            <span className="inline-flex items-center gap-1 rounded bg-[#FEF3C7] px-2 py-0.5 text-[11px] font-semibold text-[#78350F]">
                              <AlertTriangle className="h-3 w-3" />
                              <span>{w.manual_reason || "CAPTCHA/Login TikTok"}</span>
                            </span>
                          )}
                        </div>
                        {job && (
                          <div className="mt-2.5">
                            <div className="mb-1 flex items-center justify-between text-[11px] text-[#33312D]">
                              <span className="truncate font-medium">{job.detail || job.stage}</span>
                              <span className="font-mono font-semibold">{job.percent ?? 40}%</span>
                            </div>
                            <div className="h-1.5 w-full overflow-hidden rounded-full bg-[#E4E1DA]">
                              <div
                                className="h-full rounded-full bg-[#D97706] transition-all"
                                style={{ width: `${Math.min(100, Math.max(10, Number(job.percent || 40)))}%` }}
                              />
                            </div>
                          </div>
                        )}
                      </div>
                      <div className="mt-3 flex flex-wrap items-center gap-1.5 pt-2">
                        <button
                          type="button"
                          disabled={!online}
                          onClick={() => openPeekModal("TikTok Scout (:8768)", LOCAL_TIKTOK_URL, null)}
                          className="inline-flex items-center gap-1 rounded border border-[#E4E1DA] bg-white px-2 py-1 text-[11px] font-medium text-[#1A1917] hover:bg-[#F1EFE9] disabled:opacity-40"
                        >
                          <Eye className="h-3 w-3" />
                          <span>Intip Screenshot</span>
                        </button>
                        <button
                          type="button"
                          disabled={!online || Boolean(workerActionBusy)}
                          onClick={() =>
                            handleBrowserAction(
                              "tiktok",
                              LOCAL_TIKTOK_URL,
                              isVisible ? "hide-browser" : "show-browser"
                            )
                          }
                          className="inline-flex items-center gap-1 rounded border border-[#CFCBC2] bg-white px-2 py-1 text-[11px] font-semibold text-[#1A1917] hover:bg-[#F1EFE9] disabled:opacity-40"
                        >
                          {isVisible ? <EyeOff className="h-3 w-3" /> : <Monitor className="h-3 w-3" />}
                          <span>{isVisible ? "Sembunyikan" : "Buka Chrome TikTok"}</span>
                        </button>
                      </div>
                    </div>
                  );
                })()}
              </div>

              {/* Live Streaming Log Terminal (SSE) */}
              <div className="overflow-hidden rounded-xl border border-[#2A2D32] bg-[#111315]">
                <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#2A2D32] bg-[#181B1F] px-3 py-2 text-[11px] text-[#D1D5DB]">
                  <div className="flex flex-wrap items-center gap-1.5">
                    <Terminal className="h-3.5 w-3.5 text-[#34D399]" />
                    <span className="font-semibold text-white">Live Log Stream (SSE)</span>
                    {[
                      { id: "all", label: "Semua" },
                      { id: "shopee_scout", label: "Shopee" },
                      { id: "flow_studio", label: "Flow Studio" },
                      { id: "muse", label: "4 Agen Muse" },
                      { id: "tiktok_scout", label: "TikTok Scout" },
                    ].map((t) => (
                      <button
                        key={t.id}
                        type="button"
                        onClick={() => setLogTab(t.id)}
                        className={`rounded px-2 py-0.5 text-[11px] font-medium ${
                          logTab === t.id
                            ? "bg-[#1E6B52] text-white"
                            : "bg-[#23272D] text-[#9CA3AF] hover:text-white"
                        }`}
                      >
                        {t.label}
                      </button>
                    ))}
                  </div>
                  <div className="flex items-center gap-1.5">
                    <button
                      type="button"
                      onClick={() => setPauseScroll((v) => !v)}
                      className="inline-flex items-center gap-1 rounded bg-[#23272D] px-2 py-0.5 text-[11px] text-[#D1D5DB] hover:bg-[#2F343C]"
                    >
                      {pauseScroll ? <Play className="h-3 w-3" /> : <Pause className="h-3 w-3" />}
                      <span>{pauseScroll ? "Lanjut Scroll" : "Pause Scroll"}</span>
                    </button>
                    <button
                      type="button"
                      onClick={() => setLiveLogs([])}
                      className="inline-flex items-center gap-1 rounded bg-[#23272D] px-2 py-0.5 text-[11px] text-[#D1D5DB] hover:bg-[#2F343C]"
                    >
                      <Trash2 className="h-3 w-3" />
                      <span>Bersihkan</span>
                    </button>
                  </div>
                </div>
                <div
                  ref={logBoxRef}
                  className="max-h-72 min-h-[140px] overflow-y-auto p-3 font-mono text-xs leading-relaxed text-[#E5E7EB]"
                >
                  {filteredLiveLogs.length === 0 ? (
                    <p className="text-[#9CA3AF]">
                      Belum ada stream log diterima. Pastikan Background Studio (:8765/:8766/:8767) aktif di PC lokal.
                    </p>
                  ) : (
                    filteredLiveLogs.map((l, idx) => (
                      <div key={`${l.ts}-${idx}`} className="whitespace-pre-wrap break-words">
                        <span className="text-[#6B7280]">
                          [{l.ts ? formatTimeWIB(l.ts).replace(" WIB", "") : "--:--"}]
                        </span>{" "}
                        <span className="text-[#34D399]">[{l.role || l.worker}]</span>{" "}
                        <span
                          className={
                            l.level === "error"
                              ? "text-[#F87171]"
                              : l.level === "warn"
                                ? "text-[#FBBF24]"
                                : "text-[#E5E7EB]"
                          }
                        >
                          {l.message}
                        </span>
                      </div>
                    ))
                  )}
                </div>
              </div>
            </section>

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

      {/* Modal Intip Layar (Live Screenshot) */}
      {peekModal && (
        <div
          role="dialog"
          aria-modal="true"
          aria-label={`Intip Layar ${peekModal.title}`}
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4"
        >
          <div className="flex max-h-[90vh] w-full max-w-4xl flex-col overflow-hidden rounded-2xl border border-[#E4E1DA] bg-white shadow-2xl">
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#E4E1DA] px-4 py-3">
              <div>
                <h3 className="text-sm font-bold text-[#1A1917]">Intip Layar: {peekModal.title}</h3>
                <p className="text-[11px] text-[#5E5A53]">Screenshot live langsung dari Chrome headless lokal.</p>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  onClick={() =>
                    setPeekModal((prev) =>
                      prev
                        ? { ...prev, imgUrl: getWorkerScreenshotUrl(prev.baseUrl, prev.role), error: "" }
                        : null
                    )
                  }
                  className="inline-flex min-h-8 items-center gap-1 rounded-md border border-[#CFCBC2] bg-white px-2.5 py-1 text-xs font-semibold text-[#1A1917] hover:bg-[#F1EFE9]"
                >
                  <RefreshCw className="h-3.5 w-3.5" />
                  <span>Refresh Gambar</span>
                </button>
                <button
                  type="button"
                  onClick={() => setPeekAutoRefresh((v) => !v)}
                  className={`inline-flex min-h-8 items-center gap-1 rounded-md px-2.5 py-1 text-xs font-semibold ${
                    peekAutoRefresh
                      ? "bg-[#1E6B52] text-white"
                      : "border border-[#CFCBC2] bg-[#F7F6F2] text-[#1A1917]"
                  }`}
                >
                  <span>Auto-Refresh 3 Detik: {peekAutoRefresh ? "ON" : "OFF"}</span>
                </button>
                <button
                  type="button"
                  onClick={() =>
                    handleBrowserAction(peekModal.title, peekModal.baseUrl, "show-browser", peekModal.role)
                  }
                  className="inline-flex min-h-8 items-center gap-1 rounded-md bg-[#D97706] px-2.5 py-1 text-xs font-semibold text-white hover:bg-[#B45309]"
                >
                  <Monitor className="h-3.5 w-3.5" />
                  <span>Buka Mode Jendela Chrome</span>
                </button>
                <button
                  type="button"
                  onClick={() => {
                    setPeekAutoRefresh(false);
                    setPeekModal(null);
                  }}
                  aria-label="Tutup pratinjau"
                  className="rounded-md p-1.5 text-[#5E5A53] hover:bg-[#F1EFE9]"
                >
                  <X className="h-4 w-4" />
                </button>
              </div>
            </div>
            <div className="flex flex-1 items-center justify-center overflow-auto bg-[#111315] p-4">
              {peekModal.error ? (
                <div className="rounded-lg border border-[#374151] bg-[#1F2937] px-5 py-4 text-center text-xs text-[#E5E7EB]">
                  <p className="font-semibold">{peekModal.error}</p>
                  <p className="mt-1 text-[#9CA3AF]">
                    Chrome headless mungkin sedang tidur (hemat RAM). Klik &ldquo;Buka Mode Jendela Chrome&rdquo; bila perlu akses manual.
                  </p>
                </div>
              ) : (
                <img
                  src={peekModal.imgUrl}
                  alt={`Screenshot ${peekModal.title}`}
                  onError={() =>
                    setPeekModal((prev) =>
                      prev ? { ...prev, error: `Layar ${prev.title} sedang tidur atau tidak merespons.` } : null
                    )
                  }
                  className="max-h-[70vh] w-auto rounded-lg border border-[#374151] object-contain"
                />
              )}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
