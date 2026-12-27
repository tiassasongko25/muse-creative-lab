import { Suspense, lazy, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Menu, RefreshCw, AlertTriangle, X, OctagonX, Moon, Play, Monitor, EyeOff, Bell } from "lucide-react";
import {
  supabase,
  APP_NAME,
  OWNER_DISPLAY_NAME,
  TOKEN_KEY,
  DISMISSED_KEY,
  PUSH_ENABLED_KEY,
  SOUND_ENABLED_KEY,
  LAST_SEEN_KEY,
  FOLDER_OVERRIDES_KEY,
  formatTimeWIB,
  isStatusMessage,
  isReactionMessage,
  isOwnerApprovalRequest,
  findDecision,
  cleanBody,
  computeProjects,
  computeAlerts,
  fetchMessages,
  fetchTasksMap,
  postBridgeMessage,
  upsertProjectTaskMeta,
  archiveProjectTask,
  parseProposalMetadata,
  getProjectFolderMeta,
  generateTimestampProjectId,
  emergencyStopAllAgents,
  getHibernationStatus,
  setHibernationStatus,
  fetchAllLocalWorkersHealth,
  controlWorkerBrowser,
  loadStudioConfig,
  saveStudioConfig,
} from "./lib/bridge";
import { pickNextHomeMuse } from "./lib/avatars";
import { unlockAudioOnce, playChatSound, playAlertSound } from "./lib/sound";
import Sidebar from "./components/Sidebar";
import HomeView from "./components/HomeView";
import { SessionModal, NewProjectModal, ImageLightboxModal } from "./components/Modals";

const ChatView = lazy(() => import("./components/ChatView"));
const MonitorView = lazy(() => import("./components/MonitorView"));
const AutopilotView = lazy(() => import("./components/AutopilotView"));
const TrendLabView = lazy(() => import("./components/TrendLabView"));

function LazyViewFallback() {
  return (
    <div className="flex flex-1 items-center justify-center bg-[#141413] p-6 text-center">
      <div className="rounded-2xl border border-[#2C2A27] bg-[#1C1B19] px-6 py-5 shadow-lg">
        <div className="mx-auto mb-3 h-7 w-7 animate-spin rounded-full border-2 border-[#1E6B52] border-t-transparent" />
        <p className="text-xs font-bold tracking-wide text-[#F7F6F2]">Memuat modul Muse Creative Lab...</p>
        <p className="mt-1 text-[11px] text-[#9E9A92]">Menyiapkan tampilan studio secara efisien</p>
      </div>
    </div>
  );
}

const SIDEBAR_COLLAPSED_KEY = "mcl_sidebar_collapsed_v1";

function loadJsonSet(key) {
  try {
    const arr = JSON.parse(localStorage.getItem(key) || "[]");
    return new Set(Array.isArray(arr) ? arr : []);
  } catch {
    return new Set();
  }
}

function loadJsonObj(key) {
  try {
    const obj = JSON.parse(localStorage.getItem(key) || "{}");
    return obj && typeof obj === "object" ? obj : {};
  } catch {
    return {};
  }
}

export default function App() {
  const [messages, setMessages] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [connected, setConnected] = useState(false);
  const [realtimeLive, setRealtimeLive] = useState(false);
  const [lastUpdatedText, setLastUpdatedText] = useState("");

  const [activeView, setActiveView] = useState("home");
  const [activeProjectId, setActiveProjectId] = useState(null);
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
  const [sidebarCollapsed, setSidebarCollapsed] = useState(
    () => localStorage.getItem(SIDEBAR_COLLAPSED_KEY) === "1"
  );
  const [homeMuseIndex, setHomeMuseIndex] = useState(() => pickNextHomeMuse(-1));

  const [hasToken, setHasToken] = useState(() => Boolean(sessionStorage.getItem(TOKEN_KEY)));
  const [sessionModalOpen, setSessionModalOpen] = useState(false);
  const [newProjModalOpen, setNewProjModalOpen] = useState(false);
  const [newProjDefaultType, setNewProjDefaultType] = useState("affiliate");
  const [newProjSuggestedId, setNewProjSuggestedId] = useState("");
  const [lightboxItem, setLightboxItem] = useState(null);
  const [tasksMap, setTasksMap] = useState({});
  const [folderOverrides, setFolderOverrides] = useState(() => loadJsonObj(FOLDER_OVERRIDES_KEY));

  const [drafts, setDrafts] = useState({});
  const [dismissedAlerts, setDismissedAlerts] = useState(() => loadJsonSet(DISMISSED_KEY));
  const [lastSeenByProj, setLastSeenByProj] = useState(() => loadJsonObj(LAST_SEEN_KEY));
  const [pushEnabled, setPushEnabled] = useState(
    () => localStorage.getItem(PUSH_ENABLED_KEY) === "1"
  );
  const [soundEnabled, setSoundEnabled] = useState(
    () => localStorage.getItem(SOUND_ENABLED_KEY) !== "0"
  );
  const [toasts, setToasts] = useState([]);
  const [stopBusy, setStopBusy] = useState(false);
  const [agentsPaused, setAgentsPaused] = useState(false);
  const [hibernationBusy, setHibernationBusy] = useState(false);
  const [workersHealth, setWorkersHealth] = useState(null);
  const [manualBannerBusy, setManualBannerBusy] = useState(false);
  const [pendingProposal, setPendingProposal] = useState(null);
  const [studioConfig, setStudioConfig] = useState(() => loadStudioConfig());
  const [trendRefCount, setTrendRefCount] = useState(0);
  const [flowTriggerTick, setFlowTriggerTick] = useState(0);

  const notifiedKeysRef = useRef(new Set());
  const initialLoadDoneRef = useRef(false);
  const maxSeenMsgIdRef = useRef(0);
  const soundEnabledRef = useRef(soundEnabled);
  const agentsPausedRef = useRef(agentsPaused);

  useEffect(() => {
    soundEnabledRef.current = soundEnabled;
  }, [soundEnabled]);

  useEffect(() => {
    agentsPausedRef.current = agentsPaused;
  }, [agentsPaused]);

  const refreshWorkersHealth = useCallback(async () => {
    const h = await fetchAllLocalWorkersHealth();
    setWorkersHealth(h);
    return h;
  }, []);

  useEffect(() => {
    let active = true;
    let timerId = null;

    const isLocalHost =
      typeof window !== "undefined" &&
      ["localhost", "127.0.0.1"].includes(window.location.hostname);

    const tick = async () => {
      if (!active) return;
      if (document.hidden) {
        timerId = setTimeout(tick, 20000);
        return;
      }
      const h = await fetchAllLocalWorkersHealth();
      if (!active) return;
      setWorkersHealth(h);
      const nextMs = !isLocalHost && h.onlineCount === 0 ? 20000 : 6000;
      timerId = setTimeout(tick, nextMs);
    };

    tick();
    return () => {
      active = false;
      if (timerId) clearTimeout(timerId);
    };
  }, []);

  useEffect(() => {
    let active = true;
    getHibernationStatus().then((st) => {
      if (active && st.ok) setAgentsPaused(Boolean(st.paused));
    });
    return () => {
      active = false;
    };
  }, [hasToken]);

  // Unlock Web Audio on first user interaction
  useEffect(() => {
    const handler = () => unlockAudioOnce();
    window.addEventListener("pointerdown", handler, { once: true });
    window.addEventListener("keydown", handler, { once: true });
    return () => {
      window.removeEventListener("pointerdown", handler);
      window.removeEventListener("keydown", handler);
    };
  }, []);

  const projects = useMemo(
    () => computeProjects(messages, tasksMap, folderOverrides),
    [messages, tasksMap, folderOverrides]
  );
  const alerts = useMemo(
    () => computeAlerts(messages, projects, dismissedAlerts, { agentsPaused, flowTriggerTick }),
    [messages, projects, dismissedAlerts, agentsPaused, flowTriggerTick]
  );

  const monitorCount = useMemo(() => {
    const statusOnly = messages.filter(isStatusMessage).length;
    return statusOnly || messages.length;
  }, [messages]);

  const unreadMap = useMemo(() => {
    const map = {};
    projects.forEach((p) => {
      const seenId = lastSeenByProj[p.id] || 0;
      if (seenId === 0) {
        map[p.id] = 0;
      } else {
        map[p.id] = p.chatMessages.filter((m) => m.id > seenId).length;
      }
    });
    return map;
  }, [projects, lastSeenByProj]);

  // Detect brand-new incoming messages and play chat chime
  const applyIncomingMessages = useCallback((nextList) => {
    if (nextList.length > 0) {
      const newestId = nextList[nextList.length - 1].id;
      if (!initialLoadDoneRef.current) {
        maxSeenMsgIdRef.current = newestId;
        initialLoadDoneRef.current = true;
      } else if (newestId > maxSeenMsgIdRef.current) {
        const newlyAdded = nextList.filter((m) => m.id > maxSeenMsgIdRef.current);
        maxSeenMsgIdRef.current = newestId;
        // Play chime when a new message from an agent arrives (ignore quiet METRICS background updates)
        const hasAgentChat = newlyAdded.some(
          (m) =>
            m.sender !== "Owner" &&
            !isReactionMessage(m) &&
            !/^(METRICS|METRIKS)$/i.test(m.task_id || "")
        );
        if (hasAgentChat && soundEnabledRef.current) {
          playChatSound();
        }
      }
    } else {
      initialLoadDoneRef.current = true;
    }
    setMessages(nextList);
  }, []);

  const loadAll = useCallback(async () => {
    try {
      const [data, tMap] = await Promise.all([fetchMessages(250), fetchTasksMap()]);
      setTasksMap(tMap);
      applyIncomingMessages(data);
      setConnected(true);
      setError("");
      setLastUpdatedText(formatTimeWIB(new Date().toISOString()));
    } catch (err) {
      setConnected(false);
      setError(err.message || "Gagal memuat");
      setLastUpdatedText("Gagal memuat");
    } finally {
      setLoading(false);
    }
  }, [applyIncomingMessages]);

  useEffect(() => {
    loadAll();
    const timer = setInterval(() => {
      if (document.hidden || agentsPausedRef.current) return;
      loadAll();
    }, 10000);

    const channel = supabase
      .channel("mcl-messages-live")
      .on(
        "postgres_changes",
        { event: "INSERT", schema: "public", table: "messages" },
        (payload) => {
          const incoming = payload.new;
          if (!incoming || !incoming.id) return;
          setMessages((prev) => {
            if (prev.some((m) => m.id === incoming.id)) return prev;
            const merged = [...prev, incoming];
            if (incoming.id > maxSeenMsgIdRef.current) {
              maxSeenMsgIdRef.current = incoming.id;
              if (
                incoming.sender !== "Owner" &&
                !isReactionMessage(incoming) &&
                !/^(METRICS|METRIKS)$/i.test(incoming.task_id || "") &&
                soundEnabledRef.current
              ) {
                playChatSound();
              }
            }
            return merged;
          });
          setConnected(true);
          setLastUpdatedText(formatTimeWIB(new Date().toISOString()));
        }
      )
      .subscribe((status) => {
        setRealtimeLive(status === "SUBSCRIBED");
      });

    return () => {
      clearInterval(timer);
      supabase.removeChannel(channel);
    };
  }, [loadAll]);

  // Mark active project as seen when viewing
  useEffect(() => {
    if (activeView !== "project" || !activeProjectId) return;
    const p = projects.find((item) => item.id === activeProjectId);
    if (!p || !p.lastMessage) return;
    const maxId = p.lastMessage.id;
    setLastSeenByProj((prev) => {
      if ((prev[activeProjectId] || 0) >= maxId) return prev;
      const next = { ...prev, [activeProjectId]: maxId };
      localStorage.setItem(LAST_SEEN_KEY, JSON.stringify(next));
      return next;
    });
  }, [activeView, activeProjectId, projects]);

  useEffect(() => {
    if (projects.length === 0) return;
    setLastSeenByProj((prev) => {
      let changed = false;
      const next = { ...prev };
      projects.forEach((p) => {
        if (!next[p.id] && p.lastMessage) {
          next[p.id] = p.lastMessage.id;
          changed = true;
        }
      });
      if (changed) localStorage.setItem(LAST_SEEN_KEY, JSON.stringify(next));
      return changed ? next : prev;
    });
  }, [projects]);

  // Sinkronisasi otomatis saat Owner klik "Kirim ke Flow Studio": kunci kartu approval pra-render di ruang tersebut
  useEffect(() => {
    const onFlowTriggered = async (ev) => {
      const tid = String(ev?.detail?.taskId || "").trim();
      setFlowTriggerTick((n) => n + 1);
      if (!tid) return;
      setToasts((prev) => prev.filter((t) => t.projectId !== tid));
      if (!sessionStorage.getItem(TOKEN_KEY)) return;
      const pendingPre = messages.filter(
        (m) =>
          String(m.task_id || "").trim() === tid &&
          isOwnerApprovalRequest(m) &&
          !findDecision(messages, m.id) &&
          !/video\s+final|04_video\.mp4|FLOW_VIDEO_QA_CHECK/i.test(String(m.body || ""))
      );
      if (pendingPre.length > 0) {
        const latestPre = pendingPre[pendingPre.length - 1];
        await postBridgeMessage(
          latestPre.sender,
          `[KEPUTUSAN: ${tid}] [RE: #${latestPre.id}] SETUJU. Catatan: Render langsung dijalankan via Flow Studio.`,
          tid
        );
        loadAll();
      }
    };
    window.addEventListener("mcl:flow-triggered", onFlowTriggered);
    return () => window.removeEventListener("mcl:flow-triggered", onFlowTriggered);
  }, [messages, loadAll]);

  // Dengarkan notifikasi status toast ringan dari aksi 1-klik (Setuju & Render / Tandai Publish)
  useEffect(() => {
    const onCustomToast = (ev) => {
      const det = ev?.detail;
      if (!det?.title) return;
      setToasts([
        {
          key: `custom-${Date.now()}`,
          title: det.title,
          desc: det.desc || "",
          projectId: det.projectId || null,
          isCustom: true,
        },
      ]);
    };
    window.addEventListener("mcl:toast", onCustomToast);
    return () => window.removeEventListener("mcl:toast", onCustomToast);
  }, []);

  // Auto-dismiss 1 toast aktif setelah 6 detik & bersihkan toast alert yang sudah tidak aktif
  useEffect(() => {
    const activeKeys = new Set(alerts.map((a) => a.key));
    setToasts((prev) => {
      const valid = prev.filter((t) => t.isCustom || activeKeys.has(t.key));
      return valid.length === prev.length ? prev : valid.slice(-1);
    });
  }, [alerts]);

  useEffect(() => {
    if (toasts.length === 0) return undefined;
    const timer = setTimeout(() => {
      setToasts([]);
    }, 6000);
    return () => clearTimeout(timer);
  }, [toasts]);

  // Trigger Push Notifications, Sound, & Maks 1 In-App Toast (6 detik) untuk alert baru
  useEffect(() => {
    let playedAlertThisBatch = false;
    let newestToast = null;
    alerts.forEach((al) => {
      if (notifiedKeysRef.current.has(al.key)) return;
      notifiedKeysRef.current.add(al.key);
      newestToast = al;

      if (!playedAlertThisBatch && initialLoadDoneRef.current && soundEnabledRef.current) {
        playAlertSound();
        playedAlertThisBatch = true;
      }

      if (pushEnabled && "Notification" in window && Notification.permission === "granted") {
        try {
          const n = new Notification(`${APP_NAME}: ${al.title}`, {
            body: al.desc,
            tag: al.key,
          });
          n.onclick = () => {
            window.focus();
            if (al.projectId) {
              setActiveView("project");
              setActiveProjectId(al.projectId);
            } else {
              setActiveView("approvals");
            }
            n.close();
          };
        } catch {
          // Ignore browser restrictions
        }
      }
    });
    if (newestToast) {
      setToasts([newestToast]);
    }
  }, [alerts, pushEnabled]);

  const handleTogglePush = async () => {
    if (!("Notification" in window)) {
      alert("Browser ini belum mendukung Notifikasi Push desktop. Banner peringatan di aplikasi tetap aktif.");
      return;
    }
    if (pushEnabled) {
      setPushEnabled(false);
      localStorage.setItem(PUSH_ENABLED_KEY, "0");
      return;
    }
    if (Notification.permission === "granted") {
      setPushEnabled(true);
      localStorage.setItem(PUSH_ENABLED_KEY, "1");
      return;
    }
    const perm = await Notification.requestPermission();
    if (perm === "granted") {
      setPushEnabled(true);
      localStorage.setItem(PUSH_ENABLED_KEY, "1");
      new Notification(APP_NAME, {
        body: "Notifikasi Push aktif. Kamu akan diberi tahu jika ada Approval atau agen tertahan.",
      });
    }
  };

  const handleToggleSound = () => {
    unlockAudioOnce();
    setSoundEnabled((prev) => {
      const next = !prev;
      localStorage.setItem(SOUND_ENABLED_KEY, next ? "1" : "0");
      if (next) playChatSound();
      return next;
    });
  };

  const handleToggleSidebarCollapse = () => {
    setSidebarCollapsed((prev) => {
      const next = !prev;
      localStorage.setItem(SIDEBAR_COLLAPSED_KEY, next ? "1" : "0");
      return next;
    });
  };

  // Every time user switches back to "home" from another view, rotate the random Home Muse avatar!
  const handleSwitchView = (view) => {
    if (view === "home" && activeView !== "home") {
      setHomeMuseIndex((prev) => pickNextHomeMuse(prev));
    }
    setActiveView(view);
    if (view !== "project") setActiveProjectId(null);
    setMobileMenuOpen(false);
  };

  const handleOpenProject = (pid) => {
    setActiveView("project");
    setActiveProjectId(pid);
    setMobileMenuOpen(false);
  };

  const handleMessageAgent = (agentName) => {
    setDrafts((prev) => {
      const existing = prev.general || "";
      const stripped = existing.replace(/^@(semua|manager|rnd|eksekusi|qa)\b\s*/i, "");
      return {
        ...prev,
        general: `@${agentName} ${stripped}`,
      };
    });
    handleSwitchView("general");
  };

  const handleDismissAlert = (key) => {
    setDismissedAlerts((prev) => {
      const next = new Set(prev);
      next.add(key);
      localStorage.setItem(DISMISSED_KEY, JSON.stringify(Array.from(next)));
      return next;
    });
    setToasts((prev) => prev.filter((t) => t.key !== key));
  };

  const handleSendBridge = async (recipient, body, taskId) => {
    const res = await postBridgeMessage(recipient, body, taskId);
    if (res.needToken) {
      setSessionModalOpen(true);
      return res;
    }
    if (res.ok) {
      await loadAll();
    }
    return res;
  };

  const handleOpenNewProjectModal = useCallback((defaultType = "affiliate") => {
    const valid =
      typeof defaultType === "string" && ["affiliate", "short", "animation"].includes(defaultType)
        ? defaultType
        : "affiliate";
    setNewProjDefaultType(valid);
    setNewProjSuggestedId(generateTimestampProjectId());
    setNewProjModalOpen(true);
  }, []);

  const handleCreateProject = async (tid, recipient, formattedBody, metaInfo = {}) => {
    const pType = metaInfo.projectType || newProjDefaultType || "affiliate";
    setFolderOverrides((prev) => {
      const next = { ...prev, [tid]: pType };
      localStorage.setItem(FOLDER_OVERRIDES_KEY, JSON.stringify(next));
      return next;
    });
    const res = await handleSendBridge(recipient, formattedBody, tid);
    if (res.ok) {
      await upsertProjectTaskMeta({
        taskId: tid,
        projectType: pType,
        monetizationModel: metaInfo.monetizationModel || "",
        contextSummary: metaInfo.contextSummary || "",
      });
      if (pendingProposal) {
        const folderMeta = getProjectFolderMeta(pType);
        await postBridgeMessage(
          pendingProposal.sender,
          `[KEPUTUSAN: USUL-TASK] [RE: #${pendingProposal.id}] LANJUT JADI TASK ${tid} (${folderMeta.label}). Diskusi resmi dipindahkan ke ruang #${tid}.`,
          null
        );
        setPendingProposal(null);
      }
      handleOpenProject(tid);
      loadAll();
    }
    return res;
  };

  const handleArchiveProject = async (taskId, archived = true) => {
    const res = await archiveProjectTask(taskId, archived);
    if (res.needToken) {
      setSessionModalOpen(true);
      return res;
    }
    if (res.ok) {
      if (archived && activeView === "project" && activeProjectId === taskId) {
        handleSwitchView("home");
      }
      await loadAll();
    } else if (res.error) {
      window.alert(res.error);
    }
    return res;
  };

  const handleMoveProjectFolder = async (taskId, nextType) => {
    if (!taskId || !["affiliate", "short", "animation"].includes(nextType)) return;
    const folderMeta = getProjectFolderMeta(nextType);
    setFolderOverrides((prev) => {
      const next = { ...prev, [taskId]: nextType };
      localStorage.setItem(FOLDER_OVERRIDES_KEY, JSON.stringify(next));
      return next;
    });
    const proj = projects.find((p) => p.id === taskId);
    await Promise.all([
      upsertProjectTaskMeta({
        taskId,
        projectType: nextType,
        monetizationModel: folderMeta.defaultMonetization,
        contextSummary: proj?.contextSummary || "",
      }),
      postBridgeMessage(
        "Owner",
        `[STATUS: ${taskId}] [KATEGORI: ${nextType.toUpperCase()}] [MONETISASI: ${folderMeta.defaultMonetization}] Folder proyek dipindahkan ke ${folderMeta.label}.`,
        taskId
      ),
    ]);
    loadAll();
  };

  const closeNewProject = useCallback(() => {
    setNewProjModalOpen(false);
    setPendingProposal(null);
  }, []);

  const closeSessionModal = useCallback(() => {
    setSessionModalOpen(false);
  }, []);

  // Emoji reaction. Clicking your own active emoji again removes it ("-").
  const handleReact = async (m, emoji, mine) => {
    const value = mine ? "-" : emoji;
    const res = await handleSendBridge(m.sender, `[REACT: #${m.id}] ${value}`, m.task_id || null);
    return res;
  };

  // Approval buttons: Setuju / Tidak Setuju / Perlu Penyesuaian (+ notes)
  const handleDecideApproval = async (m, choice, note) => {
    const tid = (m.task_id || "").trim();
    const body = `[KEPUTUSAN: ${tid || "APPROVAL"}] [RE: #${m.id}] ${choice}.${note ? ` Catatan: ${note}` : ""}`;
    return handleSendBridge(m.sender, body, tid || null);
  };

  // Agent suggests turning a #general chat into an isolated #PROJECT-YYYYMMDD-HHMMSS room
  const handleProposalDecision = async (m, action, chosenType) => {
    if (action === "lanjut") {
      const meta = parseProposalMetadata(m, messages);
      const pType = chosenType || meta.projectType || "affiliate";
      const folderMeta = getProjectFolderMeta(pType);
      const newTid = generateTimestampProjectId();
      const targetRec = meta.suggestedRecipient || "Manager";

      setFolderOverrides((prev) => {
        const next = { ...prev, [newTid]: pType };
        localStorage.setItem(FOLDER_OVERRIDES_KEY, JSON.stringify(next));
        return next;
      });

      const openingBrief = [
        `[TUGAS: ${newTid}] [DARI: Owner] [UNTUK: ${targetRec}] [KATEGORI: ${pType.toUpperCase()}] [TRACK: ${folderMeta.label}] [MONETISASI: ${meta.monetizationModel}] [RINGKASAN-KONTEKS: ${meta.contextSummary}]`,
        `BRIEF KONTEKS TERKUNCI (Dipindahkan dari diskusi #general pesan #${m.id}):`,
        `- Folder Proyek: ${folderMeta.label}`,
        `- Model Monetisasi: ${meta.monetizationModel}`,
        `- Ringkasan Konteks & Ide: ${meta.contextSummary}`,
        `- Usulan Awal (${m.sender}): ${meta.cleanCore}`,
        ``,
        `Instruksi: Jalankan alur produksi proyek ini secara terisolasi di ruang #${newTid} sesuai standar folder ${folderMeta.label} tanpa mencampur obrolan #general lainnya.`,
      ].join("\n");

      const sendRes = await handleSendBridge(targetRec, openingBrief, newTid);
      if (!sendRes.ok) {
        return sendRes;
      }

      await Promise.all([
        upsertProjectTaskMeta({
          taskId: newTid,
          projectType: pType,
          monetizationModel: meta.monetizationModel,
          contextSummary: meta.contextSummary,
          status: "active",
        }),
        postBridgeMessage(
          m.sender,
          `[KEPUTUSAN: USUL-TASK] [RE: #${m.id}] LANJUT JADI TASK ${newTid} (${folderMeta.label}). Diskusi resmi sudah dipindahkan ke ruang #${newTid}.`,
          null
        ),
      ]);

      await loadAll();
      handleOpenProject(newTid);
      return { ok: true, taskId: newTid };
    }
    return handleSendBridge(
      m.sender,
      `[KEPUTUSAN: USUL-TASK] [RE: #${m.id}] TIDAK DIJADIKAN TASK. Jawab langsung pertanyaan saya sebelumnya sebagai obrolan santai saja ke Owner, tanpa membuat task_id dan tanpa meneruskan ke agen lain.`,
      null
    );
  };

  const handleToggleHibernation = async () => {
    if (hibernationBusy) return;
    const nextPaused = !agentsPaused;
    setHibernationBusy(true);
    try {
      const res = await setHibernationStatus(
        nextPaused,
        nextPaused ? "Mode Hibernasi Hemat Kuota dari Dashboard Owner" : ""
      );
      if (res.needToken) {
        setSessionModalOpen(true);
        return;
      }
      const id = `hib-${Date.now()}`;
      if (res.ok) {
        setAgentsPaused(res.paused);
        const toastMsg = res.paused
          ? "Mode Hibernasi ON: seluruh agen tidur hemat kuota 0% token."
          : "Mode Hibernasi OFF: seluruh agen aktif kembali.";
        setToasts((prev) => [
          ...prev.slice(-2),
          { key: id, id, title: res.paused ? "HIBERNASI AGENT ON" : "AGENT AKTIF KEMBALI", desc: toastMsg, projectId: null },
        ]);
        setTimeout(() => {
          setToasts((prev) => prev.filter((t) => t.id !== id));
        }, 4500);
      } else {
        setToasts((prev) => [
          ...prev.slice(-2),
          { key: id, id, title: "GAGAL UBAH HIBERNASI", desc: res.error || "Periksa endpoint /bridge/hibernation.", projectId: null },
        ]);
        setTimeout(() => {
          setToasts((prev) => prev.filter((t) => t.id !== id));
        }, 5000);
      }
    } finally {
      setHibernationBusy(false);
    }
  };

  const handleManualActionBanner = async (alertItem, action) => {
    if (!alertItem || manualBannerBusy) return;
    setManualBannerBusy(true);
    try {
      await controlWorkerBrowser(alertItem.url, action, alertItem.role);
      await refreshWorkersHealth();
    } finally {
      setManualBannerBusy(false);
    }
  };

  const activeBgJobLabel = useMemo(() => {
    const fJob = workersHealth?.flow?.active_job;
    if (fJob) return `Flow: ${fJob.stage || "Render"} ${fJob.percent ? `${fJob.percent}%` : ""}`.trim();
    const tJob = workersHealth?.tiktok?.active_job;
    if (tJob) return `TikTok: ${tJob.stage || "Scout"} ${tJob.percent ? `${tJob.percent}%` : ""}`.trim();
    const sJob = workersHealth?.scout?.active_job;
    if (sJob) return `Shopee: ${sJob.stage || "Scout"} ${sJob.percent ? `${sJob.percent}%` : ""}`.trim();
    return "";
  }, [workersHealth]);

  const handleEmergencyStop = async () => {
    if (stopBusy) return;
    setStopBusy(true);
    try {
      const res = await emergencyStopAllAgents();
      const id = `stop-${Date.now()}`;
      const toastMsg = res.ok
        ? "Perintah STOP terkirim ke seluruh agent & worker lokal."
        : `Perintah STOP lokal dikirim; bridge gagal (${res.bridge?.error || "cek token Owner"}).`;
      setToasts((prev) => [
        ...prev.slice(-2),
        { id, title: "STOP SEMUA AGENT", desc: toastMsg, projectId: null },
      ]);
      setTimeout(() => {
        setToasts((prev) => prev.filter((t) => t.id !== id));
      }, 5000);
      if (res.ok) {
        loadAll();
      } else if (res.bridge?.needToken) {
        setSessionModalOpen(true);
      }
    } finally {
      setStopBusy(false);
    }
  };

  const currentProjectObj = useMemo(
    () => projects.find((p) => p.id === activeProjectId) || null,
    [projects, activeProjectId]
  );

  const viewKey = activeView === "project" ? `project:${activeProjectId}` : "general";
  const currentDraftText = typeof drafts[viewKey] === "string" ? drafts[viewKey] : "";

  const mobileTitle =
    activeView === "project" && activeProjectId
      ? `#${activeProjectId}`
      : activeView === "general"
        ? "#general"
        : activeView === "monitor"
          ? "Monitor Progres"
          : activeView === "approvals"
            ? "Perlu Approval"
            : activeView === "autopilot"
              ? "Autopilot & Drive"
              : APP_NAME;

  const newProjInitialBody = useMemo(
    () => (pendingProposal ? cleanBody(pendingProposal.body).replace(/^\[USUL-TASK\]\s*/i, "") : ""),
    [pendingProposal]
  );

  return (
    <div className="flex h-screen flex-col overflow-hidden bg-[#F7F6F2] text-[#1A1917] lg:flex-row">
      {/* Mobile Header */}
      <header className="flex shrink-0 items-center justify-between border-b border-[#E4E1DA] bg-white px-4 py-2.5 lg:hidden">
        <button
          type="button"
          onClick={() => setMobileMenuOpen(true)}
          aria-label="Buka menu navigasi"
          className="inline-flex min-h-10 items-center gap-1.5 rounded-md border border-[#E4E1DA] px-3 text-xs font-semibold"
        >
          <Menu className="h-4 w-4" />
          <span>Menu</span>
        </button>
        <strong className="truncate px-2 text-sm font-extrabold">{mobileTitle}</strong>
        <div className="flex items-center gap-1.5">
          <button
            type="button"
            onClick={() => handleSwitchView("approvals")}
            aria-label={`Notifikasi Approval (${alerts.length})`}
            className="relative inline-flex min-h-10 min-w-10 items-center justify-center rounded-md border border-[#E4E1DA] px-2.5 text-xs font-medium"
          >
            <Bell className="h-4 w-4 text-[#1A1917]" />
            {alerts.length > 0 && (
              <span className="absolute -top-1 -right-1 inline-flex min-w-[18px] items-center justify-center rounded-full bg-[#D97706] px-1 py-0.5 font-mono text-[10px] font-bold leading-none text-white">
                {alerts.length}
              </span>
            )}
          </button>
          <button
            type="button"
            onClick={loadAll}
            aria-label="Muat ulang"
            className="inline-flex min-h-10 min-w-10 items-center justify-center rounded-md border border-[#E4E1DA] px-2.5 text-xs font-medium"
          >
            <RefreshCw className="h-4 w-4" />
          </button>
        </div>
      </header>

      <Sidebar
        open={mobileMenuOpen}
        onClose={() => setMobileMenuOpen(false)}
        collapsed={sidebarCollapsed}
        onToggleCollapse={handleToggleSidebarCollapse}
        connected={connected}
        realtimeLive={realtimeLive}
        lastUpdatedText={lastUpdatedText}
        activeView={activeView}
        activeProjectId={activeProjectId}
        onSwitchView={handleSwitchView}
        onOpenProject={handleOpenProject}
        projects={projects}
        alerts={alerts}
        monitorCount={monitorCount}
        trendRefCount={trendRefCount}
        unreadMap={unreadMap}
        hasToken={hasToken}
        agentsPaused={agentsPaused}
        hibernationBusy={hibernationBusy}
        stopBusy={stopBusy}
        onToggleHibernation={handleToggleHibernation}
        onEmergencyStop={handleEmergencyStop}
        onRefreshWorkersHealth={refreshWorkersHealth}
        onOpenSession={() => setSessionModalOpen(true)}
        onOpenNewProject={() => handleOpenNewProjectModal("affiliate")}
        onArchiveProject={handleArchiveProject}
      />

      <div className="flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden">
        {/* Global Control Strip (Studio Title + Live Background Studio Pill) */}
        <div className="flex shrink-0 flex-wrap items-center justify-between gap-2 border-b border-[#E4E1DA] bg-white px-4 py-1.5 sm:px-6">
          <div className="flex flex-wrap items-center gap-2">
            <span className="truncate text-[11px] font-medium text-[#5E5A53]">
              {APP_NAME} &bull; Kontrol Global Agen
            </span>
            <button
              type="button"
              onClick={() => handleSwitchView("monitor")}
              title="Buka Live Background Studio di Monitor Progres"
              className={`inline-flex min-h-9 items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-[11px] font-semibold transition-colors md:min-h-0 ${
                activeBgJobLabel
                  ? "border-[#D97706] bg-[#FEF3C7] text-[#78350F]"
                  : (workersHealth?.onlineCount || 0) > 0
                    ? "border-[#C3DFD2] bg-[#EDF5F1] text-[#16533F] hover:bg-[#E0EFE7]"
                    : "border-[#E4E1DA] bg-[#F7F6F2] text-[#5E5A53] hover:bg-[#ECE9E2]"
              }`}
            >
              <span
                className={`h-2 w-2 rounded-full ${
                  activeBgJobLabel
                    ? "animate-pulse bg-[#D97706]"
                    : (workersHealth?.onlineCount || 0) > 0
                      ? "bg-[#16A34A]"
                      : "bg-[#9CA3AF]"
                }`}
              />
              <span>
                {activeBgJobLabel || `Studio BG: ${workersHealth?.onlineCount || 0}/${workersHealth?.totalCount || 4}`}
              </span>
            </button>
          </div>

          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => handleSwitchView("approvals")}
              title={`Daftar Approval Aktif (${alerts.length})`}
              aria-label={`Notifikasi Approval (${alerts.length})`}
              className={`relative inline-flex min-h-9 items-center gap-1.5 rounded-lg border px-2.5 py-1 text-xs font-semibold transition-colors ${
                alerts.length > 0
                  ? "border-[#D97706] bg-[#FFFBEB] text-[#78350F] hover:bg-[#FEF3C7]"
                  : "border-[#E4E1DA] bg-[#F7F6F2] text-[#5E5A53] hover:bg-[#ECE9E2]"
              }`}
            >
              <Bell className="h-3.5 w-3.5" />
              <span className="hidden sm:inline">Notifikasi</span>
              <span
                className={`rounded-full px-1.5 py-0.5 font-mono text-[10px] font-bold leading-none ${
                  alerts.length > 0 ? "bg-[#D97706] text-white" : "bg-[#E4E1DA] text-[#5E5A53]"
                }`}
              >
                {alerts.length}
              </span>
            </button>
          </div>
        </div>

        {/* Thin Hibernation Banner */}
        {agentsPaused && (
          <div
            role="status"
            className="flex shrink-0 flex-wrap items-center justify-between gap-2 border-b border-[#C4B5FD] bg-[#F5F3FF] px-4 py-1.5 text-xs font-medium text-[#4C1D95] sm:px-6"
          >
            <div className="flex items-center gap-2">
              <Moon className="h-3.5 w-3.5 shrink-0 text-[#6D28D9]" />
              <span>
                <strong>Mode Hibernasi Aktif:</strong> Seluruh agen sedang tidur hemat kuota 0% token &amp; polling latar belakang dijeda.
              </span>
            </div>
            <button
              type="button"
              disabled={hibernationBusy}
              onClick={handleToggleHibernation}
              className="rounded bg-[#6D28D9] px-2.5 py-0.5 text-[11px] font-semibold text-white hover:bg-[#5B21B6]"
            >
              Bangunkan Agent
            </button>
          </div>
        )}

        {/* Automatic Manual Action Banner (CAPTCHA / Login Detected) */}
        {(workersHealth?.manualAlerts?.length || 0) > 0 && (
          <div
            role="alert"
            className="flex shrink-0 flex-wrap items-center justify-between gap-2 border-b border-[#EA580C] bg-[#FFEDD5] px-4 py-2 text-xs font-medium text-[#7C2D12] sm:px-6"
          >
            <div className="flex items-center gap-2">
              <AlertTriangle className="h-4 w-4 shrink-0 text-[#C2410C]" />
              <span>
                <strong>Perlu Aksi Manual ({workersHealth.manualAlerts[0].workerName}):</strong>{" "}
                {workersHealth.manualAlerts[0].reason}
              </span>
            </div>
            <div className="flex flex-wrap items-center gap-1.5">
              <button
                type="button"
                disabled={manualBannerBusy}
                onClick={() => handleManualActionBanner(workersHealth.manualAlerts[0], "show-browser")}
                className="inline-flex min-h-7 items-center gap-1 rounded-md bg-[#C2410C] px-2.5 py-1 text-[11px] font-bold text-white hover:bg-[#9A3412] disabled:opacity-60"
              >
                <Monitor className="h-3 w-3" />
                <span>Buka Jendela Chrome Sebentar</span>
              </button>
              <button
                type="button"
                disabled={manualBannerBusy}
                onClick={() => handleManualActionBanner(workersHealth.manualAlerts[0], "hide-browser")}
                className="inline-flex min-h-7 items-center gap-1 rounded-md border border-[#C2410C] bg-white px-2.5 py-1 text-[11px] font-semibold text-[#7C2D12] hover:bg-[#FFF7ED] disabled:opacity-60"
              >
                <EyeOff className="h-3 w-3" />
                <span>Sudah Beres, Sembunyikan Lagi</span>
              </button>
            </div>
          </div>
        )}

        {/* Global Alert Banner */}
        {alerts.length > 0 && (
          <div
            role="alert"
            className="flex shrink-0 flex-wrap items-center justify-between gap-2 border-b border-[#D97706] bg-[#FEF3C7] px-4 py-2.5 text-[#78350F] sm:px-6"
          >
            <div className="flex items-center gap-2 text-xs font-medium">
              <AlertTriangle className="h-4 w-4 shrink-0 text-[#B45309]" />
              <span>
                <strong>
                  {alerts.length} Perlu Perhatian {OWNER_DISPLAY_NAME}:
                </strong>{" "}
                {alerts[0].title}
              </span>
            </div>
            <button
              type="button"
              onClick={() => {
                if (alerts[0].projectId) handleOpenProject(alerts[0].projectId);
                else handleSwitchView("approvals");
              }}
              className="min-h-8 rounded-md bg-[#1A1917] px-3 py-1 text-xs font-semibold text-white hover:bg-[#33312D]"
            >
              {alerts[0].projectId ? `Buka #${alerts[0].projectId}` : "Buka Approval"}
            </button>
          </div>
        )}

        <main className="flex min-h-0 flex-1 flex-col overflow-hidden">
          {activeView === "home" && (
            <HomeView
              messages={messages}
              projects={projects}
              alerts={alerts}
              loading={loading}
              error={error}
              homeMuseIndex={homeMuseIndex}
              onCycleHomeMuse={() => setHomeMuseIndex((prev) => pickNextHomeMuse(prev))}
              pushEnabled={pushEnabled}
              onTogglePush={handleTogglePush}
              soundEnabled={soundEnabled}
              onToggleSound={handleToggleSound}
              onRefresh={loadAll}
              onOpenProject={handleOpenProject}
              onMessageAgent={handleMessageAgent}
              onOpenNewProject={handleOpenNewProjectModal}
            />
          )}

          {activeView !== "home" && (
            <Suspense fallback={<LazyViewFallback />}>
              {activeView === "general" && (
                <ChatView
                  isGeneral={true}
                  projectObj={null}
                  allMessages={messages}
                  loading={loading}
                  draftText={currentDraftText}
                  soundEnabled={soundEnabled}
                  onToggleSound={handleToggleSound}
                  onChangeDraft={(text) => setDrafts((prev) => ({ ...prev, [viewKey]: text }))}
                  onSendMessage={handleSendBridge}
                  onRefresh={loadAll}
                  onOpenNewProject={() => handleOpenNewProjectModal("affiliate")}
                  onOpenProject={handleOpenProject}
                  onPreviewImage={setLightboxItem}
                  onReact={handleReact}
                  onDecideApproval={handleDecideApproval}
                  onProposalDecision={handleProposalDecision}
                />
              )}

              {activeView === "project" && currentProjectObj && (
                <ChatView
                  isGeneral={false}
                  projectObj={currentProjectObj}
                  allMessages={messages}
                  loading={loading}
                  draftText={currentDraftText}
                  soundEnabled={soundEnabled}
                  onToggleSound={handleToggleSound}
                  onChangeDraft={(text) => setDrafts((prev) => ({ ...prev, [viewKey]: text }))}
                  onSendMessage={handleSendBridge}
                  onRefresh={loadAll}
                  onOpenNewProject={() => handleOpenNewProjectModal(currentProjectObj.projectType)}
                  onOpenProject={handleOpenProject}
                  onMoveProjectFolder={handleMoveProjectFolder}
                  onPreviewImage={setLightboxItem}
                  onReact={handleReact}
                  onDecideApproval={handleDecideApproval}
                  onProposalDecision={handleProposalDecision}
                />
              )}

              {(activeView === "monitor" || activeView === "approvals") && (
                <MonitorView
                  onlyApprovals={activeView === "approvals"}
                  messages={messages}
                  projects={projects}
                  alerts={alerts}
                  pushEnabled={pushEnabled}
                  onTogglePush={handleTogglePush}
                  soundEnabled={soundEnabled}
                  onToggleSound={handleToggleSound}
                  onOpenProject={handleOpenProject}
                  onDismissAlert={handleDismissAlert}
                  workersHealth={workersHealth}
                  onRefreshWorkersHealth={refreshWorkersHealth}
                />
              )}
              {activeView === "trendlab" && (
                <TrendLabView
                  workersHealth={workersHealth}
                  onRefreshWorkersHealth={refreshWorkersHealth}
                  onPreviewImage={setLightboxItem}
                  onReferencesCountChange={setTrendRefCount}
                  onNeedToken={() => setSessionModalOpen(true)}
                />
              )}
              {activeView === "autopilot" && (
                <AutopilotView
                  config={studioConfig}
                  onSaveConfig={(next) => {
                    setStudioConfig(next);
                    saveStudioConfig(next);
                  }}
                  projects={projects}
                  onSendMessage={handleSendBridge}
                  onOpenProject={handleOpenProject}
                />
              )}
            </Suspense>
          )}
        </main>
      </div>

      {/* In-App Floating Toast (Maksimal 1 terbaru, auto-dismiss 6 detik, z-20/z-30 aman di bawah Sidebar mobile z-40) */}
      {toasts.length > 0 && !mobileMenuOpen && (
        <div
          aria-live="polite"
          className="fixed right-4 bottom-4 z-20 flex w-[calc(100vw-2rem)] max-w-sm flex-col gap-2 lg:z-30"
        >
          {toasts.slice(-1).map((t) => (
            <div
              key={t.key}
              className="rounded-xl border border-[#D97706] bg-white p-3.5 shadow-lg"
            >
              <div className="mb-1 flex items-center justify-between gap-2 text-[11px] font-semibold text-[#78350F]">
                <span>PERLU TINDAKAN {OWNER_DISPLAY_NAME.toUpperCase()}</span>
                <button
                  type="button"
                  onClick={() => setToasts([])}
                  aria-label="Tutup notifikasi"
                  className="inline-flex h-9 w-9 shrink-0 items-center justify-center rounded-md text-[#5E5A53] hover:bg-[#F1EFE9]"
                >
                  <X className="h-4 w-4" />
                </button>
              </div>
              <p className="text-sm font-bold text-[#1A1917]">{t.title}</p>
              <p className="mt-0.5 line-clamp-2 text-xs text-[#5E5A53]">{t.desc}</p>
              <button
                type="button"
                onClick={() => {
                  if (t.projectId) handleOpenProject(t.projectId);
                  else handleSwitchView("approvals");
                  setToasts([]);
                }}
                className="mt-2.5 min-h-9 rounded-md bg-[#1A1917] px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-[#33312D]"
              >
                {t.projectId ? `Buka #${t.projectId}` : "Lihat Detail"}
              </button>
            </div>
          ))}
        </div>
      )}

      <SessionModal
        open={sessionModalOpen}
        hasToken={hasToken}
        onClose={closeSessionModal}
        onSaveToken={(val) => {
          sessionStorage.setItem(TOKEN_KEY, val);
          setHasToken(true);
        }}
        onClearToken={() => {
          sessionStorage.removeItem(TOKEN_KEY);
          setHasToken(false);
        }}
      />

      <NewProjectModal
        open={newProjModalOpen}
        suggestedId={newProjSuggestedId}
        initialBody={newProjInitialBody}
        defaultProjectType={newProjDefaultType}
        defaultCountry={studioConfig.defaultCountry}
        onClose={closeNewProject}
        onCreateProject={handleCreateProject}
      />

      <ImageLightboxModal item={lightboxItem} onClose={() => setLightboxItem(null)} />
    </div>
  );
}
