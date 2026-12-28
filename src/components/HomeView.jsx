import { useEffect, useState } from "react";
import {
  Bell,
  BellOff,
  Volume2,
  VolumeX,
  RefreshCw,
  MessageSquare,
  ChevronDown,
  ChevronRight,
  Plus,
  Shuffle,
  Film,
  FileCheck2,
  Layers,
  ShoppingBag,
  Sparkles,
  Check,
  Monitor,
} from "lucide-react";
import {
  APP_NAME,
  OWNER_DISPLAY_NAME,
  AGENTS,
  PROJECT_FOLDERS,
  UI_PREFS_KEY,
  MUSE_WATCHER_URL,
  formatTimeWIB,
  formatDateTimeWIB,
  extractAgentTelemetry,
  isUgcDraftMessage,
  scrapeMuseUsage,
  fetchLocalUsageCache,
  fetchCloudUsageSnapshot,
  controlWorkerBrowser,
} from "../lib/bridge";
import { ROLE_AVATARS, HOME_MUSE_POOL } from "../lib/avatars";
import ProjectTimelineChart from "./ProjectTimelineChart";
import { exportProjectMarkdown } from "./AutopilotView";

function loadUiPrefs() {
  try {
    const raw = JSON.parse(localStorage.getItem(UI_PREFS_KEY) || "{}");
    return {
      agentsOpen: raw.agentsOpen !== false,
      projectsOpen: raw.projectsOpen !== false,
    };
  } catch {
    return { agentsOpen: true, projectsOpen: true };
  }
}

export default function HomeView({
  messages,
  projects,
  alerts,
  loading,
  error,
  homeMuseIndex,
  onCycleHomeMuse,
  pushEnabled,
  onTogglePush,
  soundEnabled,
  onToggleSound,
  onRefresh,
  onOpenProject,
  onMessageAgent,
  onOpenNewProject,
}) {
  const [prefs, setPrefs] = useState(loadUiPrefs);
  const [expandedSkills, setExpandedSkills] = useState({});
  const [usageMap, setUsageMap] = useState({});
  const [scrapingRoles, setScrapingRoles] = useState({});
  const [scrapingAll, setScrapingAll] = useState(false);
  const [flashSuccess, setFlashSuccess] = useState({});
  const [scrapeErrors, setScrapeErrors] = useState({});

  function mergeNewerUsage(prev, incoming) {
    if (!incoming || typeof incoming !== "object") return prev;
    const next = { ...prev };
    for (const [role, entry] of Object.entries(incoming)) {
      if (!entry || typeof entry !== "object") continue;
      const curTs = next[role]?.scraped_at ? new Date(next[role].scraped_at).getTime() : 0;
      const newTs = entry.scraped_at ? new Date(entry.scraped_at).getTime() : 0;
      if (!next[role] || newTs >= curTs) {
        next[role] = entry;
      }
    }
    return next;
  }

  useEffect(() => {
    let alive = true;
    Promise.all([fetchCloudUsageSnapshot(), fetchLocalUsageCache()]).then(([cloudRes, localRes]) => {
      if (!alive) return;
      setUsageMap((prev) => {
        let merged = prev;
        if (cloudRes?.ok && cloudRes.agents) merged = mergeNewerUsage(merged, cloudRes.agents);
        if (localRes?.ok && localRes.agents) merged = mergeNewerUsage(merged, localRes.agents);
        return merged;
      });
    });
    return () => {
      alive = false;
    };
  }, []);

  function triggerSuccessFlash(roleList) {
    const addObj = {};
    roleList.forEach((r) => {
      addObj[r] = true;
    });
    setFlashSuccess((prev) => ({ ...prev, ...addObj }));
    setTimeout(() => {
      setFlashSuccess((prev) => {
        const next = { ...prev };
        roleList.forEach((r) => {
          delete next[r];
        });
        return next;
      });
    }, 1250);
  }

  async function handleScrapeSingleRole(role) {
    if (scrapingRoles[role] || scrapingAll) return;
    setScrapingRoles((prev) => ({ ...prev, [role]: true }));
    setScrapeErrors((prev) => {
      const next = { ...prev };
      delete next[role];
      return next;
    });
    try {
      const res = await scrapeMuseUsage(role);
      if (res.ok && res.data?.data) {
        setUsageMap((prev) => mergeNewerUsage(prev, { [role]: res.data.data }));
        triggerSuccessFlash([role]);
      } else {
        setScrapeErrors((prev) => ({
          ...prev,
          [role]: {
            message: res.error || "Gagal memindai limit.",
            needsLogin: res.status === "needs_login",
          },
        }));
      }
    } finally {
      setScrapingRoles((prev) => ({ ...prev, [role]: false }));
    }
  }

  async function handleScrapeAllRoles() {
    if (scrapingAll) return;
    setScrapingAll(true);
    const busyAll = {};
    AGENTS.forEach((a) => {
      busyAll[a.name] = true;
    });
    setScrapingRoles(busyAll);
    setScrapeErrors({});
    try {
      const res = await scrapeMuseUsage("semua");
      if (res.ok && res.data?.results) {
        const updates = {};
        const succeeded = [];
        const errs = {};
        for (const [r, val] of Object.entries(res.data.results)) {
          if (val?.ok && val.data) {
            updates[r] = val.data;
            succeeded.push(r);
          } else {
            errs[r] = {
              message: val?.error || "Gagal memindai limit.",
              needsLogin: val?.status === "needs_login",
            };
          }
        }
        if (Object.keys(updates).length > 0) {
          setUsageMap((prev) => mergeNewerUsage(prev, updates));
          triggerSuccessFlash(succeeded);
        }
        if (Object.keys(errs).length > 0) {
          setScrapeErrors(errs);
        }
      } else {
        const fallbackErr = {};
        AGENTS.forEach((a) => {
          fallbackErr[a.name] = {
            message: res.error || "Worker :8767 sedang offline.",
            needsLogin: res.status === "needs_login",
          };
        });
        setScrapeErrors(fallbackErr);
      }
    } finally {
      setScrapingAll(false);
      setScrapingRoles({});
    }
  }

  function toggleSection(key) {
    setPrefs((prev) => {
      const next = { ...prev, [key]: !prev[key] };
      localStorage.setItem(UI_PREFS_KEY, JSON.stringify(next));
      return next;
    });
  }

  const heroMuse = HOME_MUSE_POOL[homeMuseIndex % HOME_MUSE_POOL.length] || HOME_MUSE_POOL[0];
  const visibleProjects = projects.filter((p) => !p.isArchived);
  const approvedProjectsCount = visibleProjects.filter(
    (p) => (p.isDone || p.isRendered) && p.stageKey !== "incomplete"
  ).length;
  const ugcDraftCount = messages.filter(isUgcDraftMessage).length;

  return (
    <div className="flex-1 overflow-y-auto px-4 py-5 sm:px-6 lg:px-8">
      <div className="w-full max-w-[1640px] mx-auto">
        {/* Creative Studio Header Banner with Random Muse Mascot */}
        <section
          aria-label="Ruang Utama Muse Creative Lab"
          className="mb-6 flex flex-col justify-between gap-5 rounded-2xl border border-[#E4E1DA] bg-white p-5 lg:flex-row lg:items-center lg:p-6"
        >
          <div className="flex flex-col gap-4 sm:flex-row sm:items-center">
            <div className="relative flex h-24 w-24 shrink-0 items-center justify-center rounded-2xl border border-[#E4E1DA] bg-[#F7F6F2] p-1.5">
              <img
                src={heroMuse.src}
                alt="Karakter Muse Studio"
                width={88}
                height={88}
                fetchPriority="high"
                className="muse-float-gentle h-20 w-20 object-contain"
              />
              <button
                type="button"
                onClick={onCycleHomeMuse}
                title="Ganti ekspresi Muse"
                aria-label="Ganti ekspresi karakter Muse"
                className="absolute -bottom-2 -right-2 inline-flex h-9 w-9 items-center justify-center rounded-full border border-[#CFCBC2] bg-white text-[#5E5A53] shadow-xs hover:border-[#1E6B52] hover:text-[#1E6B52] md:h-7 md:w-7"
              >
                <Shuffle className="h-3.5 w-3.5 md:h-3 md:w-3" />
              </button>
            </div>

            <div>
              <div className="flex flex-wrap items-center gap-2">
                <span className="rounded bg-[#EDF5F1] px-2 py-0.5 font-mono text-[11px] font-semibold uppercase tracking-wider text-[#1E6B52]">
                  Agentic UGC Studio
                </span>
                <span className="text-xs text-[#7A756C]">• {heroMuse.mood}</span>
              </div>

              <h2 className="mt-1 text-xl font-extrabold tracking-tight text-[#1A1917] sm:text-2xl">
                Selamat datang di {APP_NAME}, {OWNER_DISPLAY_NAME}
              </h2>
              <p className="mt-1 max-w-2xl text-sm text-[#5E5A53]">
                Ruang kolaborasi 4 agen kreatif untuk meriset hook, menulis naskah video UGC afiliasi, dan mengaudit kepatuhan klaim dari satu meja produksi.
              </p>

              {/* Real Studio Counters */}
              <div className="mt-3 flex flex-wrap items-center gap-3 text-xs font-medium text-[#5E5A53]">
                <span className="inline-flex items-center gap-1.5 rounded-md bg-[#F7F6F2] px-2.5 py-1">
                  <Layers className="h-3.5 w-3.5 text-[#1E6B52]" />
                  <span>{visibleProjects.length} Project UGC</span>
                </span>
                <span className="inline-flex items-center gap-1.5 rounded-md bg-[#F7F6F2] px-2.5 py-1">
                  <Film className="h-3.5 w-3.5 text-[#1E6B52]" />
                  <span>{ugcDraftCount} Draf Naskah</span>
                </span>
                <span className="inline-flex items-center gap-1.5 rounded-md bg-[#F7F6F2] px-2.5 py-1">
                  <FileCheck2 className="h-3.5 w-3.5 text-[#1E6B52]" />
                  <span>{approvedProjectsCount} Lolos Audit QA</span>
                </span>
              </div>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2 lg:justify-end">
            <button
              type="button"
              onClick={onOpenNewProject}
              className="inline-flex min-h-10 items-center gap-1.5 rounded-lg bg-[#1E6B52] px-4 py-2 text-xs font-semibold text-white transition-colors hover:bg-[#16533F]"
            >
              <Plus className="h-4 w-4" />
              <span>Racik Brief UGC Baru</span>
            </button>

            <button
              type="button"
              onClick={onToggleSound}
              className="inline-flex min-h-10 items-center gap-1.5 rounded-lg border border-[#E4E1DA] bg-[#F7F6F2] px-3 py-2 text-xs font-medium text-[#1A1917] hover:border-[#CFCBC2]"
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
              className="inline-flex min-h-10 items-center gap-1.5 rounded-lg border border-[#E4E1DA] bg-[#F7F6F2] px-3 py-2 text-xs font-medium text-[#1A1917] hover:border-[#CFCBC2]"
            >
              {pushEnabled ? (
                <Bell className="h-3.5 w-3.5 text-[#1E6B52]" />
              ) : (
                <BellOff className="h-3.5 w-3.5 text-[#7A756C]" />
              )}
              <span>Push: {pushEnabled ? "Aktif" : "Nonaktif"}</span>
            </button>

            <button
              type="button"
              onClick={onRefresh}
              aria-label="Muat ulang data studio"
              className="inline-flex min-h-10 items-center gap-1.5 rounded-lg border border-[#CFCBC2] bg-white px-3 py-2 text-xs font-medium text-[#1A1917] hover:bg-[#F1EFE9]"
            >
              <RefreshCw className="h-3.5 w-3.5" />
              <span>Muat Ulang</span>
            </button>
          </div>
        </section>

        {error && (
          <div
            role="alert"
            className="mb-5 rounded-lg border border-[#FCA5A5] bg-[#FEE2E2] px-4 py-3 text-xs font-medium text-[#991B1B]"
          >
            Gagal memuat data dari Supabase ({error}). Periksa koneksi internet atau policy RLS tabel messages.
          </div>
        )}

        {/* 3 PILAR PROYEK STUDIO (Affiliate, Video Short, Video Animation) */}
        <section aria-label="Ringkasan 3 Pilar Proyek" className="mb-6 grid grid-cols-1 gap-3.5 md:grid-cols-3">
          {PROJECT_FOLDERS.map((folder) => {
            const list = visibleProjects.filter((p) => (p.projectType || "affiliate") === folder.id);
            const doneCount = list.filter((p) => (p.isDone || p.isRendered) && p.stageKey !== "incomplete").length;
            const activeCount = list.length - doneCount;
            const IconComp =
              folder.id === "short" ? Film : folder.id === "animation" ? Sparkles : ShoppingBag;

            return (
              <div
                key={folder.id}
                className="flex flex-col justify-between rounded-2xl border border-[#E4E1DA] bg-white p-4"
              >
                <div className="flex items-start justify-between gap-3">
                  <div className="flex items-center gap-2.5">
                    <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-[#EDF5F1] text-[#1E6B52]">
                      <IconComp className="h-4.5 w-4.5" />
                    </div>
                    <div>
                      <h3 className="text-sm font-bold text-[#1A1917]">{folder.label}</h3>
                      <p className="text-[11px] text-[#5E5A53]">{folder.desc}</p>
                    </div>
                  </div>
                  <span className="rounded-full bg-[#F7F6F2] px-2.5 py-0.5 font-mono text-xs font-bold text-[#1A1917]">
                    {list.length}
                  </span>
                </div>

                <div className="mt-3 flex flex-wrap items-center justify-between gap-2 border-t border-[#ECE9E2] pt-2.5 text-xs">
                  <div className="flex items-center gap-2">
                    <span className="rounded bg-[#FEF3C7] px-2 py-0.5 font-mono text-[11px] font-semibold text-[#78350F]">
                      {activeCount} Aktif
                    </span>
                    <span className="rounded bg-[#EDF5F1] px-2 py-0.5 font-mono text-[11px] font-semibold text-[#1E6B52]">
                      {doneCount} Selesai
                    </span>
                  </div>
                  <button
                    type="button"
                    onClick={() => onOpenNewProject(folder.id)}
                    className="text-[11px] font-semibold text-[#1E6B52] hover:underline"
                  >
                    + Buat {folder.shortLabel}
                  </button>
                </div>
              </div>
            );
          })}
        </section>

        {/* SECTION 1 (TOP, COLLAPSIBLE): PROFIL AGEN MUSE */}
        <section aria-labelledby="sec-agents" className="mb-7">
          <div className="mb-3.5 flex flex-wrap items-center justify-between gap-2">
            <button
              type="button"
              onClick={() => toggleSection("agentsOpen")}
              aria-expanded={prefs.agentsOpen}
              className="inline-flex items-center gap-2 rounded-md py-1 text-left text-base font-bold text-[#1A1917] hover:text-[#1E6B52]"
            >
              {prefs.agentsOpen ? (
                <ChevronDown className="h-4 w-4 text-[#5E5A53]" />
              ) : (
                <ChevronRight className="h-4 w-4 text-[#5E5A53]" />
              )}
              <span id="sec-agents">Kru Kreatif Agen Muse (4 Peran)</span>
            </button>
            <div className="flex items-center gap-2.5">
              {prefs.agentsOpen && (
                <button
                  type="button"
                  disabled={scrapingAll}
                  onClick={handleScrapeAllRoles}
                  title="Pindai limit Settings semua 4 akun Muse (0% token LLM)"
                  className="inline-flex min-h-9 items-center gap-1.5 rounded-lg border border-[#C3DFD2] bg-[#EDF5F1] px-3 py-1.5 text-xs font-semibold text-[#16533F] transition-colors hover:bg-[#DCEEE4] disabled:opacity-60"
                >
                  <RefreshCw className={`h-3.5 w-3.5 ${scrapingAll ? "animate-spin" : ""}`} />
                  <span>{scrapingAll ? "Memindai Semua..." : "Refresh Semua"}</span>
                </button>
              )}
              <span className="hidden text-xs text-[#7A756C] sm:inline">
                {prefs.agentsOpen ? "Klik judul untuk melipat" : "Dilipat • Klik judul untuk membuka"}
              </span>
            </div>
          </div>

          {prefs.agentsOpen && (
            <div className="grid grid-cols-1 gap-4 md:grid-cols-2 2xl:grid-cols-4">
              {AGENTS.map((ag) => {
                const agMsgs = messages.filter((m) => m.sender === ag.name);
                const lastMsg = agMsgs.length ? agMsgs[agMsgs.length - 1] : null;
                const hasAlert = alerts.some((a) => a.agent === ag.name);
                const tel = extractAgentTelemetry(messages, ag.name);
                const liveUsage = usageMap[ag.name] || null;
                const isScraping = Boolean(scrapingRoles[ag.name]);
                const isFlashed = Boolean(flashSuccess[ag.name]);
                const errObj = scrapeErrors[ag.name] || null;
                const avatarSrc = ROLE_AVATARS[ag.name];

                const hasLive = liveUsage && liveUsage.weekly_used_percent !== null && liveUsage.weekly_used_percent !== undefined;
                const usedPct = hasLive
                  ? Number(liveUsage.weekly_used_percent)
                  : Number.isFinite(tel.usedPct)
                    ? tel.usedPct
                    : 0;
                const hasUsedPct = hasLive || tel.usedPct !== null;
                const leftPct = hasLive
                  ? Number(liveUsage.weekly_remaining_percent ?? Math.max(0, 100 - usedPct))
                  : Number.isFinite(tel.leftPct)
                    ? tel.leftPct
                    : null;
                const resetNoteDisplay = hasLive
                  ? liveUsage.weekly_reset_short || liveUsage.weekly_reset_raw || tel.resetNote
                  : tel.resetNote;
                const tokenLeftDisplay = hasLive
                  ? liveUsage.additional_tokens_left || "Belum terpakai"
                  : tel.tokenLeftLabel;
                const tokenNumericParsed = (() => {
                  const m = String(tokenLeftDisplay || "").match(/(\d+(?:[.,]\d+)?)\s*B/i);
                  return m ? parseFloat(m[1].replace(",", ".")) : tel.tokenNumericB;
                })();
                const tokenFillPct =
                  Number.isFinite(tokenNumericParsed) && tokenNumericParsed > 0
                    ? Math.max(4, Math.min(100, Math.round((tokenNumericParsed / 31) * 100)))
                    : 0;
                const scrapedTimeLabel =
                  hasLive && liveUsage.scraped_at
                    ? `Settings • ${formatTimeWIB(liveUsage.scraped_at)} WIB`
                    : "";

                return (
                  <article
                    key={ag.name}
                    className={`flex flex-col justify-between rounded-2xl border bg-white p-5 transition-all duration-300 ${
                      isFlashed
                        ? "border-[#1E6B52] ring-2 ring-[#1E6B52]/25"
                        : "border-[#E4E1DA] hover:border-[#CFCBC2]"
                    }`}
                  >
                    <div>
                      <div className="flex items-start gap-4">
                        <div className="h-18 w-18 shrink-0 overflow-hidden rounded-2xl border border-[#E4E1DA] bg-[#F7F6F2]">
                          <img
                            src={avatarSrc}
                            alt={`Avatar agen ${ag.name}`}
                            width={72}
                            height={72}
                            className="h-full w-full object-cover"
                          />
                        </div>

                        <div className="min-w-0 flex-1">
                          <div className="flex items-center justify-between gap-1.5">
                            <h4 className="truncate text-[17px] font-bold text-[#1A1917]">{ag.name}</h4>
                            <div className="flex shrink-0 items-center gap-1.5">
                              <span
                                className={`rounded-full px-2.5 py-0.5 text-[11px] font-semibold ${
                                  hasAlert
                                    ? "bg-[#FEF3C7] text-[#78350F]"
                                    : lastMsg
                                      ? "bg-[#EDF5F1] text-[#1E6B52]"
                                      : "bg-[#F1EFE9] text-[#5E5A53]"
                                }`}
                              >
                                {hasAlert ? "Perlu Cek" : lastMsg ? "Siaga" : "Belum Aktif"}
                              </span>
                              <button
                                type="button"
                                disabled={isScraping || scrapingAll}
                                onClick={() => handleScrapeSingleRole(ag.name)}
                                title={`Refresh limit ${ag.name} dari Settings Muse (0% token)`}
                                aria-label={`Refresh limit ${ag.name}`}
                                className={`inline-flex h-9 w-9 items-center justify-center rounded-full border transition-colors disabled:opacity-60 ${
                                  isFlashed
                                    ? "border-[#1E6B52] bg-[#EDF5F1] text-[#1E6B52]"
                                    : "border-[#E4E1DA] bg-[#FAF9F6] text-[#5E5A53] hover:border-[#1E6B52] hover:text-[#1E6B52]"
                                }`}
                              >
                                {isFlashed ? (
                                  <Check className="h-3.5 w-3.5" />
                                ) : (
                                  <RefreshCw className={`h-3.5 w-3.5 ${isScraping ? "animate-spin text-[#1E6B52]" : ""}`} />
                                )}
                              </button>
                            </div>
                          </div>

                          <p className="text-xs font-semibold text-[#1E6B52]">{ag.division}</p>
                          <div className="mt-1 flex flex-wrap items-center gap-1.5">
                            <span className="inline-block rounded bg-[#F7F6F2] px-2 py-0.5 text-[11px] font-medium text-[#5E5A53]">
                              Fokus: {ag.specialty}
                            </span>
                            {isScraping && (
                              <span className="inline-block animate-pulse rounded bg-[#EDF5F1] px-2 py-0.5 text-[10px] font-semibold text-[#1E6B52]">
                                Memindai...
                              </span>
                            )}
                          </div>
                        </div>
                      </div>

                      <p className="mt-3.5 text-sm leading-relaxed text-[#33312D]">{ag.desc}</p>

                      {/* Animated Limit & Billion Token Progress Bars */}
                      <div className="mt-4 space-y-3 rounded-xl border border-[#E4E1DA] bg-[#F7F6F2] p-3.5">
                        {/* Weekly Limit Progress Bar */}
                        <div>
                          <div className="mb-1.5 flex items-center justify-between gap-2 text-xs">
                            <span className="font-semibold text-[#1A1917]">Limit Mingguan</span>
                            {hasUsedPct ? (
                              <span
                                className={`font-mono text-[11px] font-semibold text-[#1A1917] ${
                                  isScraping ? "animate-pulse opacity-60" : ""
                                }`}
                              >
                                {usedPct}% terpakai • Sisa {leftPct}%
                              </span>
                            ) : (
                              <span className="font-mono text-[11px] text-[#7A756C]">
                                Belum dipindai (-)
                              </span>
                            )}
                          </div>
                          <div
                            className={`h-2 w-full overflow-hidden rounded-full bg-[#E4E1DA] ${
                              isScraping ? "animate-pulse" : ""
                            }`}
                          >
                            <div
                              style={{ width: `${hasUsedPct ? Math.max(usedPct, 2) : 0}%` }}
                              className={`h-full rounded-full transition-all duration-500 ease-out ${
                                usedPct >= 80
                                  ? "bg-[#D97706]"
                                  : "bg-[#1E6B52]"
                              }`}
                            />
                          </div>
                          <div className="mt-1 flex items-center justify-between gap-2">
                            <p
                              title={resetNoteDisplay ? `Jadwal reset: ${resetNoteDisplay}` : ""}
                              className="min-h-[15px] truncate font-mono text-[10px] text-[#7A756C]"
                            >
                              {resetNoteDisplay ? `Jadwal reset: ${resetNoteDisplay}` : "\u00A0"}
                            </p>
                            {scrapedTimeLabel && (
                              <span className="shrink-0 font-mono text-[10px] font-medium text-[#1E6B52]">
                                {scrapedTimeLabel}
                              </span>
                            )}
                          </div>
                        </div>

                        {/* Billion Token Balance Bar */}
                        <div className="border-t border-[#E4E1DA] pt-2.5">
                          <div className="mb-1.5 flex items-center justify-between gap-2 text-xs">
                            <span className="font-semibold text-[#1A1917]">Cadangan Token</span>
                            <span
                              className={`font-mono text-[11px] font-semibold text-[#1E6B52] ${
                                isScraping ? "animate-pulse opacity-60" : ""
                              }`}
                            >
                              {tokenLeftDisplay === "Belum terpakai"
                                ? "Belum terpakai"
                                : tokenLeftDisplay !== "-"
                                  ? `Tersisa ${tokenLeftDisplay}`
                                  : "-"}
                            </span>
                          </div>
                          <div
                            className={`h-2 w-full overflow-hidden rounded-full bg-[#E4E1DA] ${
                              isScraping ? "animate-pulse" : ""
                            }`}
                          >
                            <div
                              style={{
                                width:
                                  tokenLeftDisplay === "Belum terpakai"
                                    ? "100%"
                                    : `${tokenLeftDisplay !== "-" ? Math.max(tokenFillPct, 100) : 0}%`,
                              }}
                              className={`h-full rounded-full transition-all duration-500 ease-out ${
                                tokenLeftDisplay === "Belum terpakai"
                                  ? "bg-[#D1CEC7]"
                                  : "bg-[#2B7A5E]"
                              }`}
                            />
                          </div>
                        </div>

                        {errObj && (
                          <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-[#FCA5A5] bg-[#FEE2E2] px-2.5 py-1.5 text-[11px] font-medium text-[#991B1B]">
                            <span className="min-w-0 flex-1">{errObj.message}</span>
                            {errObj.needsLogin && (
                              <button
                                type="button"
                                onClick={() => controlWorkerBrowser(MUSE_WATCHER_URL, "show-browser", ag.name)}
                                className="inline-flex min-h-8 shrink-0 items-center gap-1 rounded bg-[#991B1B] px-2 py-1 text-[10px] font-bold text-white hover:bg-[#7F1D1D]"
                              >
                                <Monitor className="h-3 w-3" />
                                <span>Buka Chrome</span>
                              </button>
                            )}
                          </div>
                        )}
                      </div>

                      {/* Installed Skills (max 4 default + interactive +N lainnya) */}
                      {(() => {
                        const isSkillExpanded = Boolean(expandedSkills[ag.name]);
                        const shownSkills = isSkillExpanded ? tel.skills : tel.skills.slice(0, 4);
                        const hiddenCount = Math.max(0, tel.skills.length - 4);
                        return (
                          <div className="mt-3.5 flex flex-wrap items-center gap-1.5">
                            <span className="text-xs font-semibold text-[#5E5A53]">Skill:</span>
                            {shownSkills.length > 0 ? (
                              <>
                                {shownSkills.map((sk) => (
                                  <span
                                    key={sk}
                                    className="rounded-md border border-[#E4E1DA] bg-[#F7F6F2] px-2 py-0.5 font-mono text-[11px] font-medium text-[#1A1917]"
                                  >
                                    {sk}
                                  </span>
                                ))}
                                {hiddenCount > 0 && (
                                  <button
                                    type="button"
                                    onClick={() =>
                                      setExpandedSkills((prev) => ({
                                        ...prev,
                                        [ag.name]: !prev[ag.name],
                                      }))
                                    }
                                    className="rounded-md border border-[#C3DFD2] bg-[#EDF5F1] px-2 py-0.5 font-mono text-[11px] font-semibold text-[#16533F] hover:bg-[#DCEEE4]"
                                  >
                                    {isSkillExpanded ? "Ringkas" : `+${hiddenCount} lainnya`}
                                  </button>
                                )}
                              </>
                            ) : (
                              <span className="font-mono text-xs text-[#7A756C]">-</span>
                            )}
                          </div>
                        );
                      })()}
                    </div>

                    <div className="mt-4 flex flex-wrap items-center justify-between gap-2 border-t border-[#E4E1DA] pt-3">
                      <span className="font-mono text-[11px] text-[#7A756C]">
                        {lastMsg
                          ? `Aktif: ${formatDateTimeWIB(lastMsg.created_at)} (${tel.messageCount} pesan)`
                          : "Aktif: data belum ada"}
                      </span>
                      <button
                        type="button"
                        onClick={() => onMessageAgent(ag.name)}
                        className="inline-flex items-center gap-1.5 text-xs font-semibold text-[#1E6B52] hover:underline"
                      >
                        <MessageSquare className="h-3.5 w-3.5" />
                        <span>Mention @{ag.name}</span>
                      </button>
                    </div>
                  </article>
                );
              })}
            </div>
          )}
        </section>

        {/* SECTION 2 (BELOW, COLLAPSIBLE): PROGRES PROJECT UGC */}
        <section aria-labelledby="sec-projects">
          <div className="mb-3.5 flex flex-wrap items-center justify-between gap-2">
            <button
              type="button"
              onClick={() => toggleSection("projectsOpen")}
              aria-expanded={prefs.projectsOpen}
              className="inline-flex items-center gap-2 rounded-md py-1 text-left text-base font-bold text-[#1A1917] hover:text-[#1E6B52]"
            >
              {prefs.projectsOpen ? (
                <ChevronDown className="h-4 w-4 text-[#5E5A53]" />
              ) : (
                <ChevronRight className="h-4 w-4 text-[#5E5A53]" />
              )}
              <span id="sec-projects">Meja Produksi &amp; Progres Project ({projects.length})</span>
            </button>

            <button
              type="button"
              onClick={onOpenNewProject}
              className="text-xs font-semibold text-[#1E6B52] hover:underline"
            >
              + Brief Project Baru
            </button>
          </div>

          {prefs.projectsOpen && (
            <>
              {loading && messages.length === 0 ? (
                <div className="rounded-xl border border-[#E4E1DA] bg-white p-8 text-center text-sm text-[#5E5A53]">
                  Memuat daftar project dari Supabase...
                </div>
              ) : projects.length === 0 ? (
                <div className="rounded-xl border border-dashed border-[#CFCBC2] bg-white p-8 text-center">
                  <p className="text-sm font-medium text-[#1A1917]">
                    Belum ada project produksi UGC aktif.
                  </p>
                  <p className="mt-1 text-xs text-[#5E5A53]">
                    Klik tombol Racik Brief UGC Baru untuk memulai riset produk bersama tim Muse.
                  </p>
                </div>
              ) : (
                <div className="grid grid-cols-1 gap-4 lg:grid-cols-2 2xl:grid-cols-3">
                  {projects.map((p) => {
                    const hasAlert = alerts.some((a) => a.projectId === p.id);
                    return (
                      <article
                        key={p.id}
                        className="flex flex-col justify-between rounded-2xl border border-[#E4E1DA] bg-white p-5 transition-colors hover:border-[#CFCBC2]"
                      >
                        <div>
                          <div className="mb-2.5 flex flex-wrap items-center justify-between gap-2">
                            <div className="flex flex-wrap items-center gap-1.5">
                              <span className="rounded-md bg-[#F1EFE9] px-2.5 py-0.5 font-mono text-xs font-semibold text-[#1A1917]">
                                #{p.id}
                              </span>
                              <span className="rounded bg-[#EDF5F1] px-2 py-0.5 text-[10px] font-semibold text-[#1E6B52]">
                                {p.folderLabel || p.trackLabel}
                              </span>
                              <span className="rounded bg-[#F7F6F2] px-2 py-0.5 text-[10px] font-medium text-[#5E5A53]">
                                {p.stageLabel || p.countryLabel}
                              </span>
                            </div>
                            {p.stageKey === "incomplete" || p.dbStatus === "incomplete" ? (
                              <span className="rounded-full border border-[#FCA5A5] bg-[#FEE2E2] px-2.5 py-0.5 text-[11px] font-semibold text-[#991B1B]">
                                Render Belum Lengkap
                              </span>
                            ) : p.stageKey === "rendered" ? (
                              <span className="rounded-full bg-[#EDF5F1] px-2.5 py-0.5 text-[11px] font-semibold text-[#1E6B52]">
                                Rendered
                              </span>
                            ) : p.isDone ? (
                              <span className="rounded-full bg-[#EDF5F1] px-2.5 py-0.5 text-[11px] font-semibold text-[#1E6B52]">
                                Lolos Audit QA
                              </span>
                            ) : hasAlert ? (
                              <span className="rounded-full bg-[#FEF3C7] px-2.5 py-0.5 text-[11px] font-semibold text-[#78350F]">
                                Perlu Cek
                              </span>
                            ) : (
                              <span className="rounded-full bg-[#F1EFE9] px-2.5 py-0.5 text-[11px] font-semibold text-[#5E5A53]">
                                Sedang Diproduksi
                              </span>
                            )}
                          </div>

                          <h4 className="mb-3.5 line-clamp-2 text-[15px] font-semibold text-[#1A1917]">
                            {p.titleSnippet || `Project ${p.id}`}
                          </h4>

                          {/* Step Completion Line Curve Chart */}
                          <ProjectTimelineChart
                            stepTimings={p.stepTimings}
                            totalDurationLabel={p.totalDurationLabel}
                            isDone={p.isDone}
                          />
                        </div>

                        <div className="flex items-center justify-between gap-2 border-t border-[#E4E1DA] pt-3 text-xs text-[#5E5A53]">
                          <span className="font-mono text-[11px]">
                            {p.lastMessage
                              ? `${p.chatMessages.length} pesan • Update ${formatTimeWIB(p.lastMessage.created_at)}`
                              : "Belum ada aktivitas"}
                          </span>
                          <div className="flex items-center gap-3">
                            <button
                              type="button"
                              onClick={() => exportProjectMarkdown(p)}
                              className="text-xs font-medium text-[#5E5A53] hover:text-[#1A1917] hover:underline"
                            >
                              Unduh .md
                            </button>
                            <button
                              type="button"
                              onClick={() => onOpenProject(p.id)}
                              className="font-semibold text-[#1E6B52] hover:underline"
                            >
                              Buka Ruang Produksi
                            </button>
                          </div>
                        </div>
                      </article>
                    );
                  })}
                </div>
              )}
            </>
          )}
        </section>
      </div>
    </div>
  );
}
