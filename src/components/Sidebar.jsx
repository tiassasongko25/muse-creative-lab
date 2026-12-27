import { useEffect, useMemo, useRef, useState } from "react";
import {
  Home,
  Hash,
  Activity,
  AlertCircle,
  Plus,
  KeyRound,
  X,
  PanelLeftClose,
  PanelLeftOpen,
  ChevronDown,
  ChevronRight,
  Clapperboard,
  SlidersHorizontal,
  ShoppingBag,
  Film,
  Sparkles,
  Search,
  Flame,
  Moon,
  Play,
  OctagonX,
  RotateCw,
  Archive,
  ArchiveRestore,
} from "lucide-react";
import {
  APP_NAME,
  APP_TAGLINE,
  OWNER_DISPLAY_NAME,
  PROJECT_FOLDERS,
  restartBackgroundStudio,
  fetchAllLocalWorkersHealth,
} from "../lib/bridge";

const FOLDER_ICONS = {
  affiliate: ShoppingBag,
  short: Film,
  animation: Sparkles,
};

const STAGE_DOT_STYLES = {
  riset: "bg-[#7A756C]",
  naskah: "bg-[#2563EB]",
  qa: "bg-[#0D9488]",
  approval: "bg-[#D97706]",
  done: "bg-[#1E6B52]",
  rendered: "bg-[#059669]",
};

export default function Sidebar({
  open,
  onClose,
  collapsed,
  onToggleCollapse,
  connected,
  realtimeLive,
  lastUpdatedText,
  activeView,
  activeProjectId,
  onSwitchView,
  onOpenProject,
  projects,
  alerts,
  monitorCount,
  trendRefCount = 0,
  unreadMap,
  hasToken,
  agentsPaused = false,
  hibernationBusy = false,
  stopBusy = false,
  onToggleHibernation,
  onEmergencyStop,
  onRefreshWorkersHealth,
  onOpenSession,
  onOpenNewProject,
  onArchiveProject,
}) {
  const [sessionMenuOpen, setSessionMenuOpen] = useState(false);
  const [menuStyle, setMenuStyle] = useState({});
  const [restartBusy, setRestartBusy] = useState(false);
  const sessionBtnRef = useRef(null);
  const sessionMenuRef = useRef(null);
  const isMobileUa =
    typeof navigator !== "undefined" &&
    /Android|iPhone|iPad|iPod|Mobile/i.test(navigator.userAgent || "");

  async function handleRestartStudio() {
    if (restartBusy) return;
    if (isMobileUa) {
      window.alert("Tombol Restart Studio BG hanya berlaku saat dibuka dari browser PC lokal.");
      return;
    }
    if (!window.confirm("Restart seluruh worker Background Studio (:8765-:8768) di PC lokal sekarang?")) {
      return;
    }
    setRestartBusy(true);
    try {
      const res = await restartBackgroundStudio();
      if (!res.ok && res.fallbackProtocol) {
        window.location.href = res.fallbackProtocol;
      }
      // Poll health tiap 2 detik (maks 20 detik) hingga worker kembali online
      for (let i = 0; i < 10; i += 1) {
        await new Promise((r) => setTimeout(r, 2000));
        const h = await fetchAllLocalWorkersHealth();
        if (onRefreshWorkersHealth) onRefreshWorkersHealth();
        if (i >= 2 && h.onlineCount >= 3) break;
      }
    } finally {
      setRestartBusy(false);
      setSessionMenuOpen(false);
    }
  }

  useEffect(() => {
    if (!sessionMenuOpen) return undefined;
    const updatePosition = () => {
      const btn = sessionBtnRef.current;
      if (!btn) return;
      const rect = btn.getBoundingClientRect();
      const isDesktop = window.innerWidth >= 1024;
      if (isDesktop) {
        setMenuStyle({
          position: "fixed",
          left: `${Math.round(rect.right + 8)}px`,
          bottom: `${Math.max(8, Math.round(window.innerHeight - rect.bottom))}px`,
          width: "260px",
          zIndex: 60,
        });
      } else {
        setMenuStyle({
          position: "fixed",
          left: `${Math.max(8, Math.round(rect.left))}px`,
          bottom: `${Math.max(8, Math.round(window.innerHeight - rect.top + 8))}px`,
          width: `${Math.min(280, Math.max(220, Math.round(rect.width)))}px`,
          zIndex: 60,
        });
      }
    };
    updatePosition();
    const onDocClick = (ev) => {
      if (
        sessionMenuRef.current?.contains(ev.target) ||
        sessionBtnRef.current?.contains(ev.target)
      ) {
        return;
      }
      setSessionMenuOpen(false);
    };
    const onKeyDown = (ev) => {
      if (ev.key === "Escape") setSessionMenuOpen(false);
    };
    window.addEventListener("resize", updatePosition);
    document.addEventListener("mousedown", onDocClick);
    document.addEventListener("keydown", onKeyDown);
    return () => {
      window.removeEventListener("resize", updatePosition);
      document.removeEventListener("mousedown", onDocClick);
      document.removeEventListener("keydown", onKeyDown);
    };
  }, [sessionMenuOpen]);
  const [openFolders, setOpenFolders] = useState({
    affiliate: true,
    short: true,
    animation: true,
  });
  const [roomQuery, setRoomQuery] = useState("");
  const [statusFilter, setStatusFilter] = useState("all"); // "all" | "active" | "done" | "archive"

  function toggleFolder(folderId) {
    setOpenFolders((prev) => ({ ...prev, [folderId]: !prev[folderId] }));
  }

  const activeProjectCount = useMemo(() => projects.filter((p) => !p.isArchived).length, [projects]);
  const archivedProjectCount = projects.length - activeProjectCount;

  const filteredProjects = useMemo(() => {
    const q = roomQuery.trim().toLowerCase();
    return projects.filter((p) => {
      if (statusFilter === "archive") {
        if (!p.isArchived) return false;
      } else {
        if (p.isArchived) return false;
        if (statusFilter === "active" && (p.isDone || p.isRendered)) return false;
        if (statusFilter === "done" && !p.isDone && !p.isRendered) return false;
      }
      if (!q) return true;
      return (
        p.id.toLowerCase().includes(q) ||
        (p.topicLabel || "").toLowerCase().includes(q) ||
        (p.titleSnippet || "").toLowerCase().includes(q) ||
        (p.contextSummary || "").toLowerCase().includes(q)
      );
    });
  }, [projects, roomQuery, statusFilter]);

  const groupedFolders = useMemo(() => {
    return PROJECT_FOLDERS.map((folder) => {
      const items = filteredProjects.filter((p) => (p.projectType || "affiliate") === folder.id);
      const totalInFolder = projects.filter(
        (p) => (p.projectType || "affiliate") === folder.id && (statusFilter === "archive" ? p.isArchived : !p.isArchived),
      ).length;
      const folderUnread = items.reduce((sum, p) => sum + (unreadMap[p.id] || 0), 0);
      const folderHasAlert = items.some((p) => alerts.some((a) => a.projectId === p.id));
      return {
        ...folder,
        items,
        totalInFolder,
        folderUnread,
        folderHasAlert,
      };
    });
  }, [filteredProjects, projects, unreadMap, alerts]);

  return (
    <>
      {open && (
        <div
          className="fixed inset-0 z-30 bg-[#1A1917]/35 lg:hidden"
          onClick={onClose}
          aria-hidden="true"
        />
      )}

      <aside
        aria-label="Navigasi utama"
        className={`fixed inset-y-0 left-0 z-40 flex shrink-0 flex-col border-r border-[#E4E1DA] bg-white transition-[width,transform] duration-200 lg:static lg:translate-x-0 ${
          open ? "translate-x-0" : "-translate-x-full"
        } ${collapsed ? "w-64 lg:w-[72px]" : "w-72"}`}
      >
        {/* Highlighted Studio Brand Header */}
        <div className="border-b border-[#E4E1DA] px-3.5 py-3.5">
          <div className="flex items-center justify-between gap-2">
            <div className="flex min-w-0 items-center gap-2.5">
              <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-[#1E6B52] text-white shadow-xs">
                <Clapperboard className="h-4.5 w-4.5" />
              </div>

              {!collapsed && (
                <div className="min-w-0">
                  <span className="block text-[10px] font-bold uppercase tracking-widest text-[#1E6B52]">
                    {APP_TAGLINE}
                  </span>
                  <h1 className="truncate text-[16px] font-extrabold tracking-tight text-[#1A1917]">
                    {APP_NAME}
                  </h1>
                </div>
              )}
            </div>

            <button
              type="button"
              onClick={onToggleCollapse}
              title={collapsed ? "Perlebar navigasi" : "Kecilkan navigasi"}
              aria-label={collapsed ? "Perlebar navigasi" : "Kecilkan navigasi"}
              className="hidden rounded-md p-1.5 text-[#5E5A53] hover:bg-[#F1EFE9] lg:inline-flex"
            >
              {collapsed ? (
                <PanelLeftOpen className="h-4 w-4" />
              ) : (
                <PanelLeftClose className="h-4 w-4" />
              )}
            </button>

            <button
              type="button"
              onClick={onClose}
              aria-label="Tutup menu"
              className="inline-flex h-9 w-9 items-center justify-center rounded-md text-[#5E5A53] hover:bg-[#F1EFE9] lg:hidden"
            >
              <X className="h-4 w-4" />
            </button>
          </div>

          {!collapsed ? (
            <div className="mt-2.5 flex items-center gap-1.5 rounded-md bg-[#F7F6F2] px-2.5 py-1 text-[11px] text-[#5E5A53]">
              <span
                className={`inline-block h-2 w-2 shrink-0 rounded-full ${
                  connected ? "bg-[#1E6B52]" : "bg-[#B91C1C]"
                }`}
              />
              <span className="truncate font-medium">
                {connected
                  ? `${realtimeLive ? "Live Sync" : "Terhubung"} • ${lastUpdatedText}`
                  : lastUpdatedText || "Menghubungkan..."}
              </span>
            </div>
          ) : (
            <div className="mt-2 flex justify-center" title={connected ? "Terhubung" : "Terputus"}>
              <span
                className={`inline-block h-2 w-2 rounded-full ${
                  connected ? "bg-[#1E6B52]" : "bg-[#B91C1C]"
                }`}
              />
            </div>
          )}
        </div>

        {/* Navigation Links + 3 Collapsible Folders */}
        <nav className="flex-1 overflow-y-auto px-2.5 py-3">
          {!collapsed && (
            <p className="mb-1.5 px-2.5 text-[11px] font-semibold uppercase tracking-wider text-[#7A756C]">
              Menu Utama
            </p>
          )}

          <NavButton
            collapsed={collapsed}
            active={activeView === "home"}
            onClick={() => onSwitchView("home")}
            icon={<Home className="h-4 w-4 shrink-0" />}
            label="Home Dashboard"
          />

          <NavButton
            collapsed={collapsed}
            active={activeView === "general"}
            onClick={() => onSwitchView("general")}
            icon={<Hash className="h-4 w-4 shrink-0" />}
            label="general"
            subtitle="Ide & Ruang Santai"
          />

          <NavButton
            collapsed={collapsed}
            active={activeView === "monitor"}
            onClick={() => onSwitchView("monitor")}
            icon={<Activity className="h-4 w-4 shrink-0" />}
            label="Monitor Progres"
            badge={monitorCount}
          />

          <NavButton
            collapsed={collapsed}
            active={activeView === "approvals"}
            onClick={() => onSwitchView("approvals")}
            icon={<AlertCircle className="h-4 w-4 shrink-0" />}
            label="Perlu Approval"
            badge={alerts.length}
            badgeTone={alerts.length > 0 ? "amber" : "neutral"}
          />

          <NavButton
            collapsed={collapsed}
            active={activeView === "trendlab"}
            onClick={() => onSwitchView("trendlab")}
            icon={<Flame className="h-4 w-4 shrink-0 text-[#D97706]" />}
            label="Trend & Prompt Lab"
            subtitle="TikTok Scout & Visual DNA"
            badge={trendRefCount}
            badgeTone={trendRefCount > 0 ? "amber" : "neutral"}
          />

          <NavButton
            collapsed={collapsed}
            active={activeView === "autopilot"}
            onClick={() => onSwitchView("autopilot")}
            icon={<SlidersHorizontal className="h-4 w-4 shrink-0" />}
            label="Autopilot & Drive"
            subtitle="Auto-Task & Review"
          />

          {/* Search + Status Filter for Project Folders */}
          {!collapsed ? (
            <div className="mt-4 space-y-2 border-t border-[#E4E1DA] pt-3">
              <div className="flex items-center justify-between px-1">
                <span className="text-[11px] font-semibold uppercase tracking-wider text-[#7A756C]">
                  Ruang Produksi ({activeProjectCount})
                </span>
                <button
                  type="button"
                  onClick={onOpenNewProject}
                  title="Buat Project Baru"
                  className="inline-flex min-h-9 items-center gap-0.5 rounded px-2 py-0.5 text-[11px] font-semibold text-[#1E6B52] hover:bg-[#EDF5F1] md:min-h-0 md:px-1.5"
                >
                  <Plus className="h-3 w-3" />
                  <span>Baru</span>
                </button>
              </div>

              <div className="relative">
                <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-[#7A756C]" />
                <input
                  type="search"
                  value={roomQuery}
                  onChange={(e) => setRoomQuery(e.target.value)}
                  placeholder="Cari produk, cerita, #ID..."
                  aria-label="Cari ruang project"
                  className="min-h-8 w-full rounded-md border border-[#E4E1DA] bg-[#F7F6F2] pl-8 pr-2.5 text-xs text-[#1A1917] placeholder:text-[#7A756C] focus:border-[#1E6B52] focus:bg-white focus:outline-none"
                />
              </div>

              <div className="grid grid-cols-4 gap-1 rounded-md bg-[#F7F6F2] p-0.5">
                {[
                  { id: "all", label: "Semua" },
                  { id: "active", label: "Aktif" },
                  { id: "done", label: "Selesai" },
                  { id: "archive", label: archivedProjectCount > 0 ? `Arsip ${archivedProjectCount}` : "Arsip" },
                ].map((st) => (
                  <button
                    key={st.id}
                    type="button"
                    onClick={() => setStatusFilter(st.id)}
                    className={`min-h-9 rounded py-1 text-[11px] font-semibold transition-colors md:min-h-7 ${
                      statusFilter === st.id
                        ? "bg-white text-[#1E6B52] shadow-2xs"
                        : "text-[#5E5A53] hover:text-[#1A1917]"
                    }`}
                  >
                    {st.label}
                  </button>
                ))}
              </div>
            </div>
          ) : (
            <div className="my-3 border-t border-[#E4E1DA]" />
          )}

          {/* 3 Accordion Folders */}
          <div className="mt-2.5 space-y-2">
            {groupedFolders.map((folder) => {
              const IconComp = FOLDER_ICONS[folder.id] || ShoppingBag;
              const isExpanded = Boolean(roomQuery.trim()) || openFolders[folder.id];

              if (collapsed) {
                return (
                  <div key={folder.id} className="space-y-1">
                    <div
                      title={`${folder.label} (${folder.items.length})`}
                      className="flex items-center justify-center py-1 text-[#7A756C]"
                    >
                      <IconComp className="h-3.5 w-3.5" />
                    </div>
                    {folder.items.map((p) => {
                      const isAct = activeView === "project" && activeProjectId === p.id;
                      const hasAlert = alerts.some((a) => a.projectId === p.id);
                      const unread = unreadMap[p.id] || 0;
                      return (
                        <button
                          key={p.id}
                          type="button"
                          onClick={() => onOpenProject(p.id)}
                          title={`[${folder.label}] #${p.id} - ${p.topicLabel} (${p.stageLabel})`}
                          aria-label={`Buka project ${p.id}`}
                          className={`relative flex min-h-9 w-full items-center justify-center rounded-md px-1 py-1.5 font-mono text-[10px] font-bold transition-colors ${
                            isAct
                              ? "bg-[#EDF5F1] text-[#1E6B52]"
                              : "text-[#5E5A53] hover:bg-[#F1EFE9]"
                          }`}
                        >
                          <span>#{p.id.slice(-3)}</span>
                          {(hasAlert || unread > 0) && (
                            <span
                              className={`absolute right-1.5 top-1.5 h-2 w-2 rounded-full ${
                                hasAlert ? "bg-[#D97706]" : "bg-[#1E6B52]"
                              }`}
                            />
                          )}
                        </button>
                      );
                    })}
                  </div>
                );
              }

              return (
                <div
                  key={folder.id}
                  className="rounded-lg border border-[#ECE9E2] bg-[#FAF9F6]/70"
                >
                  <button
                    type="button"
                    onClick={() => toggleFolder(folder.id)}
                    aria-expanded={isExpanded}
                    className="flex min-h-9 w-full items-center justify-between gap-2 rounded-lg px-2.5 py-2 text-left text-xs font-bold text-[#1A1917] hover:bg-[#F1EFE9]"
                  >
                    <span className="flex min-w-0 items-center gap-2">
                      {isExpanded ? (
                        <ChevronDown className="h-3.5 w-3.5 shrink-0 text-[#7A756C]" />
                      ) : (
                        <ChevronRight className="h-3.5 w-3.5 shrink-0 text-[#7A756C]" />
                      )}
                      <IconComp className="h-3.5 w-3.5 shrink-0 text-[#1E6B52]" />
                      <span className="truncate">{folder.label}</span>
                    </span>

                    <span className="flex shrink-0 items-center gap-1">
                      {folder.folderHasAlert && (
                        <span
                          className="h-2 w-2 rounded-full bg-[#D97706]"
                          title="Ada project perlu perhatian"
                        />
                      )}
                      {folder.folderUnread > 0 && (
                        <span className="rounded-full bg-[#1E6B52] px-1.5 py-0.5 font-mono text-[10px] font-semibold text-white">
                          {folder.folderUnread}
                        </span>
                      )}
                      <span className="rounded bg-[#E4E1DA]/80 px-1.5 py-0.5 font-mono text-[10px] font-semibold text-[#5E5A53]">
                        {folder.items.length}
                      </span>
                    </span>
                  </button>

                  {isExpanded && (
                    <div className="space-y-0.5 border-t border-[#ECE9E2] px-1.5 py-1.5">
                      {folder.items.length === 0 ? (
                        <p className="px-2 py-1.5 text-[11px] text-[#7A756C]">
                          {roomQuery || statusFilter !== "all"
                            ? "Tidak ada yang cocok."
                            : "Belum ada room di folder ini."}
                        </p>
                      ) : (
                        folder.items.map((p) => {
                          const isAct = activeView === "project" && activeProjectId === p.id;
                          const hasAlert = alerts.some((a) => a.projectId === p.id);
                          const unread = unreadMap[p.id] || 0;
                          const dotColor = STAGE_DOT_STYLES[p.stageKey] || STAGE_DOT_STYLES.riset;

                          return (
                            <div key={p.id} className="group relative">
                            <button
                              type="button"
                              onClick={() => onOpenProject(p.id)}
                              aria-current={isAct ? "page" : undefined}
                              className={`flex min-h-10 w-full items-start justify-between gap-2 rounded-md px-2 py-1.5 pr-10 text-left transition-colors ${
                                isAct
                                  ? "bg-[#EDF5F1] font-semibold text-[#1E6B52]"
                                  : "bg-white/80 font-medium text-[#1A1917] hover:bg-[#F1EFE9]"
                              }`}
                            >
                              <span className="flex min-w-0 items-start gap-2">
                                <span
                                  className={`mt-1.5 h-2 w-2 shrink-0 rounded-full ${dotColor}`}
                                  title={`Tahap: ${p.stageLabel}`}
                                />
                                <span className="min-w-0">
                                  <span className="flex items-center gap-1.5">
                                    <span className="truncate font-mono text-[12px] font-bold">
                                      #{p.id}
                                    </span>
                                    <span className="shrink-0 rounded bg-[#F1EFE9] px-1.5 py-0.2 text-[9px] font-semibold text-[#5E5A53]">
                                      {p.stageLabel}
                                    </span>
                                  </span>
                                  {p.topicLabel && (
                                    <span className="mt-0.5 block truncate text-[11px] font-medium text-[#1E6B52]">
                                      {p.topicLabel}
                                    </span>
                                  )}
                                  <span className="block truncate text-[10px] font-normal text-[#7A756C]">
                                    {p.chatMessages.length} pesan • {p.totalDurationLabel}
                                  </span>
                                </span>
                              </span>

                              <span className="mt-1 flex shrink-0 items-center gap-1">
                                {hasAlert && (
                                  <span
                                    className="h-2 w-2 rounded-full bg-[#D97706]"
                                    title={`Perlu perhatian ${OWNER_DISPLAY_NAME}`}
                                  />
                                )}
                                {unread > 0 && !isAct && (
                                  <span className="rounded-full bg-[#1E6B52] px-1.5 py-0.5 font-mono text-[10px] font-semibold text-white">
                                    {unread}
                                  </span>
                                )}
                              </span>
                            </button>
                            <button
                              type="button"
                              onClick={(ev) => {
                                ev.stopPropagation();
                                if (onArchiveProject) onArchiveProject(p.id, !p.isArchived);
                              }}
                              title={p.isArchived ? "Pulihkan proyek ke daftar aktif" : "Arsipkan proyek"}
                              aria-label={p.isArchived ? `Pulihkan proyek ${p.id}` : `Arsipkan proyek ${p.id}`}
                              className="absolute bottom-1 right-1 inline-flex h-9 w-9 items-center justify-center rounded-md text-[#7A756C] hover:bg-[#F1EFE9] hover:text-[#1E6B52] md:h-7 md:w-7"
                            >
                              {p.isArchived ? (
                                <ArchiveRestore className="h-3.5 w-3.5" />
                              ) : (
                                <Archive className="h-3.5 w-3.5" />
                              )}
                            </button>
                            </div>
                          );
                        })
                      )}
                    </div>
                  )}
                </div>
              );
            })}
          </div>

          <button
            type="button"
            onClick={onOpenNewProject}
            title="Racik Brief Project Baru"
            className="mt-3 flex min-h-9 w-full items-center justify-center gap-1.5 rounded-md border border-dashed border-[#CFCBC2] bg-white px-2.5 py-2 text-xs font-medium text-[#5E5A53] transition-colors hover:border-[#1E6B52] hover:text-[#1E6B52]"
          >
            <Plus className="h-3.5 w-3.5 shrink-0" />
            {!collapsed && <span>Brief Project Baru</span>}
          </button>
        </nav>

        {/* Footer Session + Drop-Side Menu Kontrol Global Agen */}
        <div className="relative border-t border-[#E4E1DA] bg-white p-2.5">
          <button
            ref={sessionBtnRef}
            type="button"
            aria-haspopup="menu"
            aria-expanded={sessionMenuOpen}
            onClick={() => setSessionMenuOpen((v) => !v)}
            title={`Sesi ${OWNER_DISPLAY_NAME}: ${hasToken ? "Aktif" : "Belum Masuk"}${agentsPaused ? " (Paused)" : ""}`}
            className={`flex min-h-10 w-full items-center rounded-md border px-2.5 py-2 text-xs font-medium text-[#1A1917] transition-colors ${
              sessionMenuOpen
                ? "border-[#1E6B52] bg-[#EDF5F1]"
                : "border-[#E4E1DA] bg-[#F7F6F2] hover:border-[#CFCBC2]"
            } ${collapsed ? "justify-center" : "justify-between gap-2"}`}
          >
            <span className="flex min-w-0 items-center gap-2">
              <span
                className={`h-2 w-2 shrink-0 rounded-full ${
                  agentsPaused
                    ? "bg-[#D97706]"
                    : hasToken
                      ? "bg-[#1E6B52]"
                      : "bg-[#D97706]"
                }`}
              />
              {!collapsed && (
                <span className="truncate">
                  {hasToken
                    ? `Sesi ${OWNER_DISPLAY_NAME}: Aktif`
                    : `Sesi ${OWNER_DISPLAY_NAME}: Belum Masuk`}
                </span>
              )}
            </span>
            <span className="flex shrink-0 items-center gap-1.5">
              {!collapsed && agentsPaused && (
                <span className="rounded bg-[#FEF3C7] px-1.5 py-0.5 text-[10px] font-bold text-[#92400E]">
                  Paused
                </span>
              )}
              <KeyRound className="h-3.5 w-3.5 text-[#5E5A53]" />
            </span>
          </button>

          {sessionMenuOpen && (
            <div
              ref={sessionMenuRef}
              role="menu"
              style={menuStyle}
              className="rounded-xl border border-[#E4E1DA] bg-white p-2 shadow-xl"
            >
              <button
                type="button"
                role="menuitem"
                onClick={() => {
                  setSessionMenuOpen(false);
                  if (onOpenSession) onOpenSession();
                }}
                className="flex min-h-9 w-full items-center gap-2 rounded-lg px-2.5 py-2 text-left text-xs font-semibold text-[#1A1917] hover:bg-[#F7F6F2]"
              >
                <KeyRound className="h-3.5 w-3.5 shrink-0 text-[#1E6B52]" />
                <span>Pengaturan Token &amp; Sesi {OWNER_DISPLAY_NAME}</span>
              </button>

              <div className="my-1.5 border-t border-[#ECEAE4]" />
              <div className="px-2.5 py-1 text-[10px] font-bold uppercase tracking-wider text-[#7A756C]">
                Kontrol Global Agen
              </div>

              <button
                type="button"
                role="menuitem"
                disabled={hibernationBusy}
                onClick={() => {
                  setSessionMenuOpen(false);
                  if (onToggleHibernation) onToggleHibernation();
                }}
                className={`mb-1.5 flex min-h-9 w-full items-center gap-2 rounded-lg px-2.5 py-2 text-left text-xs font-bold transition-colors disabled:opacity-60 ${
                  agentsPaused
                    ? "bg-[#6D28D9] text-white hover:bg-[#5B21B6]"
                    : "border border-[#D97706]/50 bg-[#FEF3C7] text-[#78350F] hover:bg-[#FDE68A]"
                }`}
              >
                {agentsPaused ? (
                  <Play className="h-3.5 w-3.5 shrink-0" />
                ) : (
                  <Moon className="h-3.5 w-3.5 shrink-0" />
                )}
                <span>
                  {hibernationBusy
                    ? "Menyimpan..."
                    : agentsPaused
                      ? "Resume Agent"
                      : "Pause Agent"}
                </span>
              </button>

              <button
                type="button"
                role="menuitem"
                disabled={stopBusy}
                onClick={() => {
                  setSessionMenuOpen(false);
                  if (onEmergencyStop) onEmergencyStop();
                }}
                className="mb-1.5 flex min-h-9 w-full items-center gap-2 rounded-lg bg-[#DC2626] px-2.5 py-2 text-left text-xs font-bold text-white transition-colors hover:bg-[#B91C1C] disabled:opacity-60"
              >
                <OctagonX className="h-3.5 w-3.5 shrink-0" />
                <span>{stopBusy ? "Menghentikan..." : "Stop Semua Agent"}</span>
              </button>

              <button
                type="button"
                role="menuitem"
                disabled={restartBusy}
                onClick={handleRestartStudio}
                title={isMobileUa ? "Hanya berlaku di PC lokal" : "Restart semua worker lokal (:8765-:8768)"}
                className="flex min-h-9 w-full items-center gap-2 rounded-lg border border-[#CFCBC2] bg-[#F7F6F2] px-2.5 py-2 text-left text-xs font-bold text-[#1A1917] transition-colors hover:bg-[#ECEAE4] disabled:opacity-60"
              >
                <RotateCw className={`h-3.5 w-3.5 shrink-0 text-[#1E6B52] ${restartBusy ? "animate-spin" : ""}`} />
                <span>{restartBusy ? "Merestart..." : "Restart Studio BG"}</span>
              </button>
              {isMobileUa && (
                <p className="mt-1 px-2 text-[10px] text-[#7A756C]">
                  Restart Studio BG hanya berlaku di PC lokal.
                </p>
              )}
            </div>
          )}
        </div>
      </aside>
    </>
  );
}

function NavButton({
  collapsed,
  active,
  onClick,
  icon,
  label,
  subtitle,
  badge,
  badgeTone = "neutral",
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      title={collapsed ? label : undefined}
      aria-label={collapsed ? label : undefined}
      aria-current={active ? "page" : undefined}
      className={`relative mb-0.5 flex min-h-10 w-full items-center rounded-md px-2.5 py-2 text-left text-sm transition-colors ${
        collapsed ? "justify-center" : "justify-between gap-2"
      } ${
        active
          ? "bg-[#EDF5F1] font-semibold text-[#1E6B52]"
          : "font-medium text-[#1A1917] hover:bg-[#F1EFE9]"
      }`}
    >
      <span className="flex min-w-0 items-center gap-2.5">
        {icon}
        {!collapsed && (
          <span className="min-w-0">
            <span className="block truncate">{label}</span>
            {subtitle && (
              <span className="block truncate text-[11px] font-normal text-[#7A756C]">
                {subtitle}
              </span>
            )}
          </span>
        )}
      </span>

      {!collapsed && badge > 0 && (
        <span
          className={`shrink-0 rounded-full px-2 py-0.5 font-mono text-[11px] font-semibold ${
            badgeTone === "amber"
              ? "bg-[#FEF3C7] text-[#78350F]"
              : "bg-[#F1EFE9] text-[#5E5A53]"
          }`}
        >
          {badge}
        </span>
      )}

      {collapsed && badge > 0 && (
        <span
          className={`absolute right-1.5 top-1.5 h-2 w-2 rounded-full ${
            badgeTone === "amber" ? "bg-[#D97706]" : "bg-[#1E6B52]"
          }`}
        />
      )}
    </button>
  );
}
