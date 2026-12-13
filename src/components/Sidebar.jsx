import { useState } from "react";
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
} from "lucide-react";
import { APP_NAME, APP_TAGLINE, OWNER_DISPLAY_NAME } from "../lib/bridge";

function extractProjectTopic(messages = []) {
  let keyword = "";
  let product = "";
  for (const m of messages) {
    const body = String(m.body || "");
    if (!keyword) {
      if (m.metadata && typeof m.metadata === "object" && m.metadata.keyword) {
        keyword = String(m.metadata.keyword).trim();
      } else {
        const kwJson = body.match(/"keyword"\s*:\s*"([^"]+)"/i);
        const kwText = body.match(/untuk keyword\s+['"]([^'"]+)['"]/i);
        if (kwJson) keyword = kwJson[1].trim();
        else if (kwText) keyword = kwText[1].trim();
      }
    }
    if (!product) {
      const mProd =
        body.match(/(?:PRODUK TERPILIH|Konsep terpilih)\s*:\s*([^\n|]+)/i) ||
        body.match(/(?:^|\n)\s*[-*]?\s*Produk\s*:\s*([^\n]+)/i);
      if (mProd) {
        product = mProd[1].replace(/[*`]/g, "").trim();
        if (product.length > 36) product = `${product.slice(0, 36).trim()}...`;
      }
    }
  }
  const cap = (s) => (s ? s.charAt(0).toUpperCase() + s.slice(1) : "");
  if (keyword && product) return `${cap(keyword)} • ${product}`;
  if (product) return product;
  if (keyword) return cap(keyword);
  return "";
}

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
  unreadMap,
  hasToken,
  onOpenSession,
  onOpenNewProject,
}) {
  const [projectsExpanded, setProjectsExpanded] = useState(true);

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
        } ${collapsed ? "w-64 lg:w-[72px]" : "w-64"}`}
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
              className="rounded-md p-1.5 text-[#5E5A53] hover:bg-[#F1EFE9] lg:hidden"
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
                className={`inline-block h-2.5 w-2.5 rounded-full ${
                  connected ? "bg-[#1E6B52]" : "bg-[#B91C1C]"
                }`}
              />
            </div>
          )}
        </div>

        {/* Navigation Items */}
        <nav className="flex-1 overflow-y-auto px-2.5 py-3">
          <NavButton
            collapsed={collapsed}
            active={activeView === "home"}
            onClick={() => onSwitchView("home")}
            icon={<Home className="h-4 w-4 shrink-0" />}
            label="Home Studio"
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
            active={activeView === "autopilot"}
            onClick={() => onSwitchView("autopilot")}
            icon={<SlidersHorizontal className="h-4 w-4 shrink-0" />}
            label="Autopilot & Drive"
            subtitle="Auto-Task & Review"
          />

          {/* Collapsible Project Section */}
          {!collapsed ? (
            <button
              type="button"
              onClick={() => setProjectsExpanded((v) => !v)}
              aria-expanded={projectsExpanded}
              className="mt-4 flex w-full items-center justify-between rounded px-2.5 py-1.5 text-[11px] font-semibold uppercase tracking-wider text-[#7A756C] hover:bg-[#F7F6F2]"
            >
              <span>Project UGC ({projects.length})</span>
              {projectsExpanded ? (
                <ChevronDown className="h-3.5 w-3.5" />
              ) : (
                <ChevronRight className="h-3.5 w-3.5" />
              )}
            </button>
          ) : (
            <div className="my-3 border-t border-[#E4E1DA]" />
          )}

          {(projectsExpanded || collapsed) && (
            <>
              {projects.length === 0 ? (
                !collapsed && (
                  <p className="px-2.5 py-1.5 text-xs text-[#7A756C]">Belum ada project.</p>
                )
              ) : (
                <div className="mt-1 space-y-0.5">
                  {projects.map((p) => {
                    const isAct = activeView === "project" && activeProjectId === p.id;
                    const hasAlert = alerts.some((a) => a.projectId === p.id);
                    const unread = unreadMap[p.id] || 0;
                    const topicLabel = extractProjectTopic(p.messages || []);

                    if (collapsed) {
                      return (
                        <button
                          key={p.id}
                          type="button"
                          onClick={() => onOpenProject(p.id)}
                          title={`#${p.id}${topicLabel ? ` - ${topicLabel}` : ""} (${p.isDone ? "Lolos QA" : `${p.chatMessages.length} pesan`})`}
                          aria-label={`Buka project ${p.id}`}
                          className={`relative flex min-h-10 w-full items-center justify-center rounded-md px-1 py-2 font-mono text-[11px] font-bold transition-colors ${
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
                    }

                    return (
                      <button
                        key={p.id}
                        type="button"
                        onClick={() => onOpenProject(p.id)}
                        aria-current={isAct ? "page" : undefined}
                        className={`flex min-h-10 w-full items-center justify-between gap-2 rounded-md px-2.5 py-2 text-left text-sm transition-colors ${
                          isAct
                            ? "bg-[#EDF5F1] font-semibold text-[#1E6B52]"
                            : "font-medium text-[#1A1917] hover:bg-[#F1EFE9]"
                        }`}
                      >
                        <span className="flex min-w-0 items-center gap-2">
                          <span className="font-mono text-xs text-[#7A756C]">#</span>
                          <span className="min-w-0">
                            <span className="block truncate font-mono text-[13px]">{p.id}</span>
                            {topicLabel && (
                              <span className="block truncate text-[11px] font-medium text-[#1E6B52]">
                                {topicLabel}
                              </span>
                            )}
                            <span className="block truncate text-[10px] font-normal text-[#7A756C]">
                              {p.isDone
                                ? `Lolos QA • ${p.totalDurationLabel}`
                                : `${p.chatMessages.length} pesan • ${p.totalDurationLabel}`}
                            </span>
                          </span>
                        </span>
                        <span className="flex shrink-0 items-center gap-1.5">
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
                    );
                  })}
                </div>
              )}

              <button
                type="button"
                onClick={onOpenNewProject}
                title="Racik Brief Project UGC Baru"
                className={`mt-2.5 flex min-h-9 w-full items-center justify-center gap-1.5 rounded-md border border-dashed border-[#CFCBC2] bg-white px-2.5 py-2 text-xs font-medium text-[#5E5A53] transition-colors hover:border-[#1E6B52] hover:text-[#1E6B52]`}
              >
                <Plus className="h-3.5 w-3.5 shrink-0" />
                {!collapsed && <span>Brief UGC Baru</span>}
              </button>
            </>
          )}
        </nav>

        {/* Footer Session */}
        <div className="border-t border-[#E4E1DA] bg-white p-2.5">
          <button
            type="button"
            onClick={onOpenSession}
            title={`Sesi ${OWNER_DISPLAY_NAME}: ${hasToken ? "Aktif" : "Belum Masuk"}`}
            className={`flex min-h-10 w-full items-center rounded-md border border-[#E4E1DA] bg-[#F7F6F2] px-2.5 py-2 text-xs font-medium text-[#1A1917] transition-colors hover:border-[#CFCBC2] ${
              collapsed ? "justify-center" : "justify-between"
            }`}
          >
            <span className="flex min-w-0 items-center gap-2">
              <span
                className={`h-2 w-2 shrink-0 rounded-full ${
                  hasToken ? "bg-[#1E6B52]" : "bg-[#D97706]"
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
            <KeyRound className="h-3.5 w-3.5 shrink-0 text-[#5E5A53]" />
          </button>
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
        <span className={active ? "text-[#1E6B52]" : "text-[#5E5A53]"}>{icon}</span>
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

      {!collapsed && typeof badge === "number" && (
        <span
          className={`shrink-0 rounded-full px-2 py-0.5 font-mono text-[11px] font-semibold ${
            badgeTone === "amber"
              ? "bg-[#D97706] text-white"
              : "bg-[#F1EFE9] text-[#5E5A53]"
          }`}
        >
          {badge}
        </span>
      )}

      {collapsed && typeof badge === "number" && badge > 0 && (
        <span
          className={`absolute right-1.5 top-1.5 h-2 w-2 rounded-full ${
            badgeTone === "amber" ? "bg-[#D97706]" : "bg-[#1E6B52]"
          }`}
        />
      )}
    </button>
  );
}
