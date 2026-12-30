import { useEffect, useMemo, useRef, useState } from "react";
import {
  RefreshCw,
  Send,
  Search,
  Plus,
  Check,
  Volume2,
  VolumeX,
  Paperclip,
  X,
  FileText,
  Image as ImageIcon,
  Copy,
  ShoppingBag,
  Globe,
  CheckCircle2,
  Sparkles,
  FolderKanban,
  Users,
  Home as HomeIcon,
  Clapperboard,
  Activity,
  Lock,
  Flame,
} from "lucide-react";
import {
  OWNER_DISPLAY_NAME,
  MENTION_OPTIONS,
  PROJECT_FOLDERS,
  formatDisplayName,
  parseMentionRecipient,
  isStatusMessage,
  isProjectTaskId,
  computeTypingAgents,
  computeReactions,
  triggerScoutDiscover,
  triggerQaApproveEnrich,
  triggerGenerateAsset,
  triggerFlowStudioPipeline,
  triggerTikTokScout,
  extractPublishKitData,
  unfreezeTiktokGate,
} from "../lib/bridge";
import {
  ACCEPT_ATTR,
  MAX_ATTACHMENTS,
  BUCKET_SQL,
  prepareAttachment,
  buildAttachmentBlock,
} from "../lib/attachments";
import { ROLE_AVATARS } from "../lib/avatars";
import MessageBubble, { PublishKitCard } from "./MessageBubble";

function extractProjectTopicLabel(messages = []) {
  let keyword = "";
  let product = "";

  for (const m of messages || []) {
    const body = String(m?.body || "");
    if (!keyword) {
      if (m?.metadata && typeof m.metadata === "object" && m.metadata?.keyword) {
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
        if (product.length > 52) product = `${product.slice(0, 52).trim()}...`;
      }
    }
  }

  const formatTitle = (s) => (s ? s.charAt(0).toUpperCase() + s.slice(1) : "");
  if (keyword && product) return `${formatTitle(keyword)} • ${product}`;
  if (product) return product;
  if (keyword) return formatTitle(keyword);
  return "";
}

export default function ChatView({
  isGeneral,
  projectObj,
  allMessages,
  loading,
  draftText,
  soundEnabled,
  onToggleSound,
  onChangeDraft,
  onSendMessage,
  onRefresh,
  onOpenNewProject,
  onOpenProject,
  onMoveProjectFolder,
  onPreviewImage,
  onReact,
  onDecideApproval,
  onProposalDecision,
}) {
  const [roleFilter, setRoleFilter] = useState("");
  const [searchText, setSearchText] = useState("");
  const [showStatusLogs, setShowStatusLogs] = useState(false);
  const [expandedIds, setExpandedIds] = useState({});
  const [copiedId, setCopiedId] = useState(null);
  const [sending, setSending] = useState(false);
  const [sendFeedback, setSendFeedback] = useState("");
  const [mentionQuery, setMentionQuery] = useState(null);
  const [mentionIndex, setMentionIndex] = useState(0);
  const [pending, setPending] = useState([]);
  const [attachBusy, setAttachBusy] = useState(false);
  const [attachError, setAttachError] = useState("");
  const [needBucket, setNeedBucket] = useState(false);
  const [sqlCopied, setSqlCopied] = useState(false);
  const [scoutMode, setScoutMode] = useState(null); // null | "discover" | "qa-approve" | "url" | "asset"
  const [scoutInput, setScoutInput] = useState("");
  const [scoutLimit, setScoutLimit] = useState("20");
  const [qaNotes, setQaNotes] = useState("");
  const [assetType, setAssetType] = useState("character");
  const [assetFilename, setAssetFilename] = useState("");
  const [endorseMode, setEndorseMode] = useState(false);
  const [scoutBusy, setScoutBusy] = useState(false);
  const [unfreezeBusy, setUnfreezeBusy] = useState(false);
  const feedRef = useRef(null);
  const textareaRef = useRef(null);
  const fileInputRef = useRef(null);
  const prevCountRef = useRef(0);

  const fallbackRecipient = isGeneral ? "semua" : "Manager";
  const detected = useMemo(
    () => parseMentionRecipient(draftText, fallbackRecipient),
    [draftText, fallbackRecipient]
  );

  const typingAgents = useMemo(
    () => computeTypingAgents(allMessages, isGeneral, projectObj?.id),
    [allMessages, isGeneral, projectObj?.id]
  );

  const reactionsMap = useMemo(() => computeReactions(allMessages), [allMessages]);
  const publishKit = useMemo(
    () => (!isGeneral && projectObj ? extractPublishKitData(projectObj.id, allMessages, projectObj) : null),
    [isGeneral, projectObj, allMessages]
  );

  const filteredMentions = useMemo(() => {
    if (mentionQuery === null) return [];
    const q = mentionQuery.toLowerCase();
    return MENTION_OPTIONS.filter(
      (opt) =>
        opt.handle.toLowerCase().includes(q) ||
        opt.recipient.toLowerCase().includes(q) ||
        opt.hint.toLowerCase().includes(q)
    );
  }, [mentionQuery]);

  let visibleMessages = [];
  if (isGeneral) {
    visibleMessages = (allMessages || []).filter(
      (m) => m && !isProjectTaskId(m?.task_id) && (showStatusLogs || !isStatusMessage(m))
    );
  } else if (projectObj) {
    visibleMessages = showStatusLogs ? projectObj?.messages || [] : projectObj?.chatMessages || [];
  }

  if (roleFilter) {
    visibleMessages = visibleMessages.filter(
      (m) => m?.sender === roleFilter || m?.recipient === roleFilter || m?.recipient === "semua"
    );
  }

  if (searchText.trim()) {
    const q = searchText.trim().toLowerCase();
    visibleMessages = visibleMessages.filter(
      (m) =>
        (m?.body || "").toLowerCase().includes(q) ||
        (m?.sender || "").toLowerCase().includes(q) ||
        formatDisplayName(m?.sender).toLowerCase().includes(q) ||
        String(m?.id || "").includes(q)
    );
  }

  useEffect(() => {
    prevCountRef.current = 0;
    setSendFeedback("");
    setSearchText("");
    setRoleFilter("");
    setMentionQuery(null);
    setPending([]);
    setAttachError("");
    setNeedBucket(false);
    setScoutMode(null);
    setScoutInput("");
    setQaNotes("");
    setEndorseMode(false);
  }, [isGeneral, projectObj?.id]);

  useEffect(() => {
    if (!feedRef.current) return;
    if (visibleMessages.length > prevCountRef.current || typingAgents.length > 0) {
      feedRef.current.scrollTop = feedRef.current.scrollHeight;
    }
    prevCountRef.current = visibleMessages.length;
  }, [visibleMessages.length, typingAgents.length]);

  function updateMentionState(val, cursorPos) {
    const beforeCursor = val.slice(0, cursorPos);
    const match = beforeCursor.match(/(?:^|\s)@([a-zA-Z0-9_]*)$/);
    if (match) {
      setMentionQuery(match[1]);
      setMentionIndex(0);
    } else {
      setMentionQuery(null);
    }
  }

  function applyMention(handle) {
    const el = textareaRef.current;
    const val = draftText || "";
    const cursorPos = el ? el.selectionStart : val.length;
    const before = val.slice(0, cursorPos);
    const after = val.slice(cursorPos);

    let nextText;
    let nextCursor;
    const match = before.match(/(^|\s)@([a-zA-Z0-9_]*)$/);
    if (match) {
      const start = cursorPos - match[2].length - 1;
      nextText = `${val.slice(0, start)}${handle} ${after.replace(/^\s+/, "")}`;
      nextCursor = start + handle.length + 1;
    } else {
      const stripped = val.replace(/^@(semua|manager|rnd|eksekusi|qa)\b\s*/i, "");
      nextText = `${handle} ${stripped}`;
      nextCursor = handle.length + 1;
    }

    onChangeDraft(nextText);
    setMentionQuery(null);
    requestAnimationFrame(() => {
      if (textareaRef.current) {
        textareaRef.current.focus();
        textareaRef.current.setSelectionRange(nextCursor, nextCursor);
      }
    });
  }

  async function handleFilesChosen(e) {
    const files = Array.from(e.target.files || []);
    e.target.value = "";
    if (files.length === 0) return;
    setAttachError("");
    setNeedBucket(false);

    if (pending.length + files.length > MAX_ATTACHMENTS) {
      setAttachError(`Maksimal ${MAX_ATTACHMENTS} lampiran per pesan.`);
      return;
    }

    setAttachBusy(true);
    const added = [];
    for (const file of files) {
      const res = await prepareAttachment(file);
      if (res.ok) {
        added.push(res.item);
      } else {
        setAttachError(res.error);
        if (res.needBucket) setNeedBucket(true);
      }
    }
    setAttachBusy(false);
    if (added.length > 0) setPending((prev) => [...prev, ...added]);
  }

  async function handleCopySql() {
    try {
      await navigator.clipboard.writeText(BUCKET_SQL);
      setSqlCopied(true);
      setTimeout(() => setSqlCopied(false), 2000);
    } catch {
      // Ignore clipboard permission errors
    }
  }

  async function handleSendScout(e) {
    e.preventDefault();
    const val = scoutInput.trim();
    const tid = isGeneral ? null : projectObj?.id || null;

    if (scoutMode === "discover") {
      if (!val) {
        setSendFeedback("Isi kata kunci produk Shopee dulu.");
        return;
      }
      setScoutBusy(true);
      setSendFeedback(`Menjalankan Scout Terlaris untuk "${val}"...`);
      const res = await triggerScoutDiscover({
        keyword: val,
        limit: Number(scoutLimit) || 20,
        taskId: tid,
        postMessage: onSendMessage,
      });
      setScoutBusy(false);
      if (res.ok) {
        setScoutInput("");
        setScoutMode(null);
        setSendFeedback(res.message);
      } else {
        setSendFeedback(res.error);
      }
      return;
    }

    if (scoutMode === "qa-approve") {
      const urls = val
        .split(/[\r\n,]+/)
        .map((u) => u.trim())
        .filter((u) => /^https?:\/\//i.test(u))
        .slice(0, 3);
      if (urls.length === 0) {
        setSendFeedback("Tempel minimal 1 URL produk Shopee (diawali https://).");
        return;
      }
      const approvedProducts = urls.map((u) => ({
        product_url: u,
        qa_notes: qaNotes.trim() || "Lolos kurasi QA, tarik variasi dan detail untuk Eksekusi.",
      }));
      setScoutBusy(true);
      setSendFeedback(`Mengirim Approve QA & Tarik Detail untuk ${urls.length} produk...`);
      const res = await triggerQaApproveEnrich({
        taskId: tid,
        approvedProducts,
        postMessage: onSendMessage,
      });
      setScoutBusy(false);
      if (res.ok) {
        setScoutInput("");
        setQaNotes("");
        setScoutMode(null);
        setSendFeedback(res.message);
      } else {
        setSendFeedback(res.error);
      }
      return;
    }

    if (scoutMode === "asset") {
      if (!val) {
        setSendFeedback("Isi deskripsi karakter atau lokasi dulu.");
        return;
      }
      setScoutBusy(true);
      setSendFeedback(`Memicu Generator 11-panel ${assetType} di Gemini Web...`);
      const res = await triggerGenerateAsset({
        type: assetType,
        description: val,
        filename: assetFilename.trim(),
      });
      setScoutBusy(false);
      if (res.ok) {
        setScoutInput("");
        setAssetFilename("");
        setScoutMode(null);
        setSendFeedback(res.message);
      } else {
        setSendFeedback(res.error);
      }
      return;
    }

    if (scoutMode === "url") {
      if (!/^https?:\/\//i.test(val)) {
        setSendFeedback("URL harus diawali https:// atau http://");
        return;
      }
      setScoutBusy(true);
      setSendFeedback(`Mengirim [CEK-URL: ${val}] ke Scout lokal...`);
      const res = await onSendMessage("RnD", `[CEK-URL: ${val}]`, tid);
      setScoutBusy(false);
      if (res.ok) {
        setScoutInput("");
        setScoutMode(null);
        setSendFeedback(`Terkirim (#${res.id}).`);
      } else {
        setSendFeedback(res.error);
      }
    }
  }

  async function handleSend() {
    const raw = (draftText || "").trim();
    if (!raw && pending.length === 0) {
      setSendFeedback("Pesan masih kosong.");
      return;
    }
    const recipient = detected.recipient;
    const tid = isGeneral ? null : projectObj?.id || null;
    const blocks = pending.map(buildAttachmentBlock).join("\n");
    const core = raw && blocks ? `${raw}\n${blocks}` : raw || blocks;

    let finalBody = core;
    if (tid) {
      if (!/^\[TUGAS:/i.test(core)) {
        finalBody = `[TUGAS: ${tid}] [DARI: Owner] [UNTUK: ${recipient}] ${core}`;
      }
    } else {
      // Marker so agents know this is casual chat in #general, not a task
      finalBody = `[OBROLAN] ${core}`;
    }

    setSending(true);
    setSendFeedback(`Mengirim ke ${recipient}...`);
    const res = await onSendMessage(recipient, finalBody, tid);
    setSending(false);
    if (res.ok) {
      onChangeDraft("");
      setPending([]);
      setAttachError("");
      setMentionQuery(null);
      setSendFeedback(`Terkirim ke ${recipient} sebagai pesan #${res.id}.`);
    } else {
      setSendFeedback(res.error);
    }
  }

  async function handleCopyDraft(id, text) {
    try {
      await navigator.clipboard.writeText(text);
      setCopiedId(id);
      setTimeout(() => {
        setCopiedId((prev) => (prev === id ? null : prev));
      }, 2000);
    } catch {
      // Ignore clipboard permission errors
    }
  }

  function toggleExpand(id) {
    setExpandedIds((prev) => ({ ...prev, [id]: !prev[id] }));
  }

  const projectTopicLabel = useMemo(
    () => (isGeneral || !projectObj ? "" : projectObj.topicLabel || extractProjectTopicLabel(projectObj.messages || [])),
    [isGeneral, projectObj]
  );

  const currentProjectType = isGeneral ? "general" : projectObj?.projectType || "affiliate";

  function fillComposerTemplate(templateText) {
    onChangeDraft(templateText);
    requestAnimationFrame(() => {
      if (textareaRef.current) {
        textareaRef.current.focus();
        textareaRef.current.setSelectionRange(templateText.length, templateText.length);
      }
    });
  }

  function openPrefilledAssetGenerator(type, defaultName, defaultPrompt) {
    setAssetType(type);
    setAssetFilename(defaultName);
    setScoutInput(defaultPrompt);
    setScoutMode("asset");
  }

  async function handleQuickRenderAnimation() {
    if (!projectObj) return;
    const latestDraft = [...(projectObj.messages || [])]
      .reverse()
      .find((m) => m.sender === "Eksekusi" && /PROMPT GEMINI|PROMPT GOOGLE FLOW|FLOW MODE:|BAGIAN\s*2/i.test(m.body || ""));
    if (!latestDraft) {
      setSendFeedback("Belum ada draf prompt dari Eksekusi di ruang ini untuk dirender ke Flow.");
      return;
    }
    setScoutBusy(true);
    setSendFeedback("Mengirim paket Animasi 3D ke Flow Studio (:8766)...");
    const res = await triggerFlowStudioPipeline({
      taskId: projectObj.id,
      rawDraft: latestDraft.body,
      projectType: "animation",
    });
    setScoutBusy(false);
    setSendFeedback(res.ok ? res.message : res.error);
  }

  return (
    <div className="flex min-h-0 flex-1 flex-col overflow-hidden">
      {/* Sticky Header */}
      <div className="flex shrink-0 flex-wrap items-center justify-between gap-3 border-b border-[#E4E1DA] bg-white px-4 py-3 sm:px-6">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="truncate text-base font-bold text-[#1A1917]">
              {isGeneral ? "# general" : `# ${projectObj?.id || ""}`}
            </h2>
            {!isGeneral && projectObj && onMoveProjectFolder && (
              <label className="inline-flex items-center gap-1 rounded-md border border-[#C3DFD2] bg-[#EDF5F1] px-2 py-0.5 text-[11px] font-semibold text-[#16533F]">
                <FolderKanban className="h-3 w-3 text-[#1E6B52]" />
                <select
                  value={currentProjectType}
                  onChange={(e) => onMoveProjectFolder(projectObj?.id, e.target.value)}
                  aria-label="Pindahkan folder proyek"
                  className="cursor-pointer bg-transparent font-semibold text-[#16533F] focus:outline-none"
                >
                  {PROJECT_FOLDERS.map((f) => (
                    <option key={f.id} value={f.id}>
                      {f.label}
                    </option>
                  ))}
                </select>
              </label>
            )}
            {!isGeneral && projectObj?.stageKey === "incomplete" ? (
              <span className="rounded-full border border-[#FCA5A5] bg-[#FEE2E2] px-2.5 py-0.5 text-[11px] font-semibold text-[#991B1B]">
                Render Belum Lengkap
              </span>
            ) : !isGeneral && projectObj?.stageKey === "rendered" ? (
              <span className="rounded-full bg-[#EDF5F1] px-2.5 py-0.5 text-[11px] font-semibold text-[#1E6B52]">
                Rendered
              </span>
            ) : !isGeneral && projectObj?.isDone ? (
              <span className="rounded-full bg-[#EDF5F1] px-2.5 py-0.5 text-[11px] font-semibold text-[#1E6B52]">
                Lolos Audit QA
              </span>
            ) : null}
          </div>
          {!isGeneral && projectTopicLabel && (
            <p className="mt-0.5 truncate text-xs font-semibold text-[#1E6B52]">
              {projectTopicLabel}
            </p>
          )}
          {isGeneral && (
            <p className="mt-0.5 truncate text-xs text-[#5E5A53]">
              Obrolan santai &amp; brainstorming ide dengan kru Muse. Jika ide cocok, klik Lanjut Jadikan Task agar pindah ke ruang terisolasi.
            </p>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {!isGeneral && projectObj && (
            <div className="hidden items-center gap-1.5 xl:flex">
              {["RnD", "Manager", "Eksekusi", "QA"].map((role, i) => {
                const done = Boolean(projectObj?.rolesDone?.[role]);
                return (
                  <span
                    key={role}
                    className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-[11px] font-semibold ${
                      done ? "bg-[#EDF5F1] text-[#1E6B52]" : "bg-[#F1EFE9] text-[#5E5A53]"
                    }`}
                  >
                    {done && <Check className="h-3 w-3" />}
                    {i + 1}. {role}
                  </span>
                );
              })}
            </div>
          )}

          {isGeneral && (
            <button
              type="button"
              onClick={onOpenNewProject}
              className="inline-flex min-h-9 items-center gap-1.5 rounded-md bg-[#1E6B52] px-3 py-1.5 text-xs font-semibold text-white hover:bg-[#16533F]"
            >
              <Plus className="h-3.5 w-3.5" />
              <span>Racik Brief Baru</span>
            </button>
          )}

          <div className="relative">
            <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-[#7A756C]" />
            <input
              type="search"
              value={searchText}
              onChange={(e) => setSearchText(e.target.value)}
              placeholder="Cari pesan..."
              aria-label="Cari isi pesan"
              className="min-h-9 w-36 rounded-md border border-[#CFCBC2] bg-white pl-8 pr-2.5 text-xs text-[#1A1917] sm:w-44"
            />
          </div>

          <select
            value={roleFilter}
            onChange={(e) => setRoleFilter(e.target.value)}
            aria-label="Filter peran"
            className="min-h-9 rounded-md border border-[#CFCBC2] bg-white px-2.5 text-xs text-[#1A1917]"
          >
            <option value="">Semua Peran</option>
            <option value="Owner">{OWNER_DISPLAY_NAME}</option>
            <option value="Manager">Manager</option>
            <option value="RnD">RnD</option>
            <option value="Eksekusi">Eksekusi</option>
            <option value="QA">QA</option>
          </select>

          <button
            type="button"
            onClick={onToggleSound}
            title={soundEnabled ? "Suara notifikasi aktif" : "Suara notifikasi bisu"}
            aria-label={soundEnabled ? "Matikan suara notifikasi" : "Nyalakan suara notifikasi"}
            className="inline-flex min-h-9 items-center gap-1 rounded-md border border-[#CFCBC2] bg-white px-2.5 text-xs font-medium text-[#1A1917] hover:bg-[#F1EFE9]"
          >
            {soundEnabled ? (
              <Volume2 className="h-3.5 w-3.5 text-[#1E6B52]" />
            ) : (
              <VolumeX className="h-3.5 w-3.5 text-[#7A756C]" />
            )}
          </button>

          <button
            type="button"
            onClick={onRefresh}
            aria-label="Muat ulang pesan"
            className="inline-flex min-h-9 items-center gap-1.5 rounded-md border border-[#CFCBC2] bg-white px-2.5 text-xs font-medium text-[#1A1917] hover:bg-[#F1EFE9]"
          >
            <RefreshCw className="h-3.5 w-3.5" />
            <span className="hidden sm:inline">Muat Ulang</span>
          </button>
        </div>
      </div>

      {/* Sticky Locked Context Brief Bar (Project Rooms Only) */}
      {!isGeneral && projectObj && (
        <div className="flex shrink-0 flex-wrap items-center gap-x-3 gap-y-1 border-b border-[#E4E1DA] bg-[#FAF9F6] px-4 py-2 text-[11px] text-[#33312D] sm:px-6">
          <span className="inline-flex items-center gap-1 rounded bg-[#EDF5F1] px-2 py-0.5 font-bold text-[#16533F]">
            <Lock className="h-3 w-3 text-[#1E6B52]" />
            <span>{projectObj.folderLabel}</span>
          </span>
          <span className="truncate text-[#5E5A53]">
            <strong className="text-[#1A1917]">Monetisasi:</strong> {projectObj.monetizationModel}
          </span>
          <span className="hidden text-[#CFCBC2] sm:inline">|</span>
          <span className="min-w-0 flex-1 truncate text-[#5E5A53]" title={projectObj.contextSummary}>
            <strong className="text-[#1A1917]">Konteks:</strong> {projectObj.contextSummary}
          </span>
          {publishKit?.isVideoAuditPassed && (
            <button
              type="button"
              onClick={() => {
                document
                  .getElementById("publish-kit-card")
                  ?.scrollIntoView({ behavior: "smooth", block: "center" });
              }}
              className="inline-flex min-h-7 shrink-0 items-center gap-1 rounded-full bg-[#1E6B52] px-2.5 py-0.5 text-[11px] font-bold text-white shadow-xs transition-colors hover:bg-[#16533F]"
            >
              <span>📦 Publish Kit</span>
            </button>
          )}
        </div>
      )}

      {/* Banner Freeze TikTok Scout (ketika proyek berstatus awaiting_tiktok_dna) */}
      {!isGeneral && projectObj?.dbStatus === "awaiting_tiktok_dna" && (
        <div className="flex shrink-0 flex-wrap items-center justify-between gap-2 border-b border-[#F59E0B]/50 bg-[#FFFBEB] px-4 py-2 text-xs text-[#78350F] sm:px-6">
          <span className="font-semibold">
            🔒 Alur dibekukan — TikTok Scout sedang mencari &amp; menyimpan Visual DNA ke database...
          </span>
          <button
            type="button"
            disabled={unfreezeBusy}
            onClick={async () => {
              setUnfreezeBusy(true);
              const res = await unfreezeTiktokGate(projectObj.id);
              setUnfreezeBusy(false);
              if (res.ok) {
                setSendFeedback("Kunci TikTok Scout dibuka manual. Alur proyek aktif kembali.");
                if (onRefresh) onRefresh();
              } else {
                setSendFeedback(res.error || "Gagal membuka kunci manual.");
              }
            }}
            className="inline-flex min-h-8 shrink-0 items-center rounded-md border border-[#D97706] bg-white px-2.5 py-1 text-[11px] font-bold text-[#92400E] hover:bg-[#FEF3C7] disabled:opacity-60"
          >
            {unfreezeBusy ? "Membuka..." : "Buka Kunci Manual"}
          </button>
        </div>
      )}

      {/* Chat feed: Pak Bos Tias on the left, agents on the right */}
      <div ref={feedRef} className="flex-1 space-y-4 overflow-y-auto px-4 py-5 sm:px-6 lg:px-10">
        {loading && visibleMessages.length === 0 ? (
          <div className="mx-auto max-w-2xl rounded-xl border border-[#E4E1DA] bg-white p-8 text-center text-sm text-[#5E5A53]">
            Memuat percakapan studio...
          </div>
        ) : visibleMessages.length === 0 ? (
          <div className="mx-auto max-w-2xl rounded-xl border border-dashed border-[#CFCBC2] bg-white p-8 text-center text-sm text-[#5E5A53]">
            {searchText || roleFilter
              ? "Tidak ada pesan yang cocok dengan filter pencarian."
              : "Belum ada percakapan di ruang ini. Ketik @semua atau @Manager untuk memulai."}
          </div>
        ) : (
          visibleMessages.map((m) => (
            <div key={m.id} className="space-y-3">
              <MessageBubble
                m={m}
                allMessages={allMessages}
                reactions={reactionsMap[m.id] || []}
                expanded={Boolean(expandedIds[m.id])}
                onToggleExpand={toggleExpand}
                copied={copiedId === m.id}
                projectType={currentProjectType === "general" ? "affiliate" : currentProjectType}
                videoAuditState={publishKit?.videoAuditState || ""}
                onCopy={handleCopyDraft}
                onReact={onReact}
                onDecideApproval={onDecideApproval}
                onProposalDecision={onProposalDecision}
                onOpenProject={onOpenProject}
                onPreviewImage={onPreviewImage}
              />
              {publishKit?.isVideoAuditPassed && publishKit.anchorMessageId === m.id && (
                <div id="publish-kit-card">
                  <PublishKitCard
                    kit={publishKit}
                    allMessages={allMessages}
                    projectType={currentProjectType === "general" ? "affiliate" : currentProjectType}
                    onRefresh={onRefresh}
                  />
                </div>
              )}
            </div>
          ))
        )}

        {typingAgents.length > 0 && (
          <div className="space-y-2.5 pt-1" aria-live="polite">
            {typingAgents.slice(0, 2).map((item) => {
              const av = ROLE_AVATARS[item.agent];
              return (
                <div key={item.agent} className="flex items-center justify-end gap-3">
                  <div className="inline-flex items-center gap-2.5 rounded-2xl rounded-tr-xs border border-[#E4E1DA] bg-white px-4 py-2.5">
                    <span className="text-xs font-medium text-[#5E5A53]">{item.label}</span>
                    <span className="inline-flex items-center gap-1" aria-hidden="true">
                      <span className="typing-dot-1 h-1.5 w-1.5 rounded-full bg-[#1E6B52]" />
                      <span className="typing-dot-2 h-1.5 w-1.5 rounded-full bg-[#1E6B52]" />
                      <span className="typing-dot-3 h-1.5 w-1.5 rounded-full bg-[#1E6B52]" />
                    </span>
                  </div>
                  <div className="h-9 w-9 shrink-0 overflow-hidden rounded-full border border-[#E4E1DA] bg-white">
                    {av ? (
                      <img src={av} alt={`Avatar ${item.agent}`} width={36} height={36} className="h-full w-full object-cover" />
                    ) : null}
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </div>

      {/* Composer */}
      <div className="relative shrink-0 border-t border-[#E4E1DA] bg-white px-4 py-3 sm:px-6">
        {filteredMentions.length > 0 && (
          <div
            role="listbox"
            aria-label="Pilih agen yang ingin di-mention"
            className="absolute bottom-full left-4 z-30 mb-2 w-72 overflow-hidden rounded-lg border border-[#CFCBC2] bg-white shadow-lg sm:left-6"
          >
            <div className="border-b border-[#E4E1DA] bg-[#F7F6F2] px-3 py-1.5 text-[11px] font-semibold text-[#5E5A53]">
              Pilih tujuan @mention
            </div>
            {filteredMentions.map((opt, idx) => (
              <button
                key={opt.handle}
                type="button"
                role="option"
                aria-selected={idx === mentionIndex}
                onMouseDown={(e) => {
                  e.preventDefault();
                  applyMention(opt.handle);
                }}
                className={`flex w-full items-center justify-between px-3 py-2 text-left text-xs ${
                  idx === mentionIndex ? "bg-[#EDF5F1] text-[#1E6B52]" : "text-[#1A1917] hover:bg-[#F7F6F2]"
                }`}
              >
                <span className="font-mono font-semibold">{opt.handle}</span>
                <span className="text-[11px] text-[#5E5A53]">{opt.hint}</span>
              </button>
            ))}
          </div>
        )}

        <div className="mb-2 flex flex-wrap items-center justify-between gap-2 text-xs text-[#5E5A53]">
          <div className="flex flex-wrap items-center gap-1.5">
            <strong className="text-[#1A1917]">{OWNER_DISPLAY_NAME}</strong>
            <span className="text-[#7A756C]">{"\u2022"}</span>
            <span className="rounded bg-[#EDF5F1] px-2 py-0.5 font-mono text-[11px] font-semibold text-[#1E6B52]">
              Tujuan: {detected.recipient}
            </span>
            {isGeneral ? (
              <span className="rounded bg-[#F1EFE9] px-2 py-0.5 text-[11px] font-semibold text-[#5E5A53]">
                Mode obrolan (bukan task)
              </span>
            ) : (
              projectObj && (
                <span className="rounded bg-[#F1EFE9] px-2 py-0.5 font-mono text-[11px] font-semibold text-[#5E5A53]">
                  Task ID: {projectObj.id}
                </span>
              )
            )}
          </div>

          <div className="flex flex-wrap items-center gap-1.5">
            {MENTION_OPTIONS.map((opt) => (
              <button
                key={opt.handle}
                type="button"
                onClick={() => applyMention(opt.handle)}
                className={`rounded border px-2 py-0.5 font-mono text-[11px] transition-colors ${
                  detected.explicit && detected.recipient === opt.recipient
                    ? "border-[#1E6B52] bg-[#EDF5F1] font-semibold text-[#1E6B52]"
                    : "border-[#E4E1DA] bg-[#F7F6F2] text-[#5E5A53] hover:border-[#1E6B52] hover:text-[#1E6B52]"
                }`}
              >
                {opt.handle}
              </button>
            ))}

            {/* Contextual Quick Actions per Workspace Mode */}
            {isGeneral && (
              <>
                <button
                  type="button"
                  onClick={() =>
                    fillComposerTemplate(
                      "@RnD Kita brainstorming ide Video Affiliate produk Shopee yang lagi ramai minggu ini yuk: [isi kategori produk]. Kalau menarik usulkan dengan [KATEGORI: AFFILIATE]."
                    )
                  }
                  className="inline-flex items-center gap-1 rounded border border-[#C3DFD2] bg-[#EDF5F1] px-2 py-0.5 text-[11px] font-semibold text-[#1E6B52] hover:bg-[#E0EFE7]"
                >
                  <ShoppingBag className="h-3 w-3" />
                  <span>+ Brief Affiliate</span>
                </button>
                <button
                  type="button"
                  onClick={() =>
                    fillComposerTemplate(
                      "@RnD Bantu ide cerita pendek Video Short drama komedi keluarga (Ayah, Ibu & Bayi lucu) buat FB Pro/Shorts: [isi kejadian lucu]. Sertakan [KATEGORI: SHORT] bila diusulkan jadi task."
                    )
                  }
                  className="inline-flex items-center gap-1 rounded border border-[#C3DFD2] bg-[#EDF5F1] px-2 py-0.5 text-[11px] font-semibold text-[#1E6B52] hover:bg-[#E0EFE7]"
                >
                  <Users className="h-3 w-3" />
                  <span>+ Ide Drama Short Keluarga</span>
                </button>
                <button
                  type="button"
                  onClick={() =>
                    fillComposerTemplate(
                      "@RnD Bantu brainstorming konsep cerita Video Animation 3D ekspresif buat kejar pure views Shorts/Reels: [isi tema/karakter]. Sertakan [KATEGORI: ANIMATION] bila diusulkan jadi task."
                    )
                  }
                  className="inline-flex items-center gap-1 rounded border border-[#C3DFD2] bg-[#EDF5F1] px-2 py-0.5 text-[11px] font-semibold text-[#1E6B52] hover:bg-[#E0EFE7]"
                >
                  <Sparkles className="h-3 w-3" />
                  <span>+ Ide Animasi 3D</span>
                </button>
                <button
                  type="button"
                  onClick={() => {
                    setScoutMode((m) => (m === "asset" ? null : "asset"));
                    setScoutInput("");
                    setAssetFilename("");
                  }}
                  className={`inline-flex items-center gap-1 rounded border px-2 py-0.5 text-[11px] font-semibold transition-colors ${
                    scoutMode === "asset"
                      ? "border-[#1E6B52] bg-[#1E6B52] text-white"
                      : "border-[#C3DFD2] bg-[#EDF5F1] text-[#1E6B52] hover:bg-[#E0EFE7]"
                  }`}
                >
                  <Sparkles className="h-3 w-3" />
                  <span>Generator Stok Aset</span>
                </button>
                <button
                  type="button"
                  onClick={async () => {
                    const kw = window.prompt("Masukkan keyword produk untuk Scout TikTok viral:", "");
                    if (!kw || !kw.trim()) return;
                    setSendFeedback(`Menjalankan TikTok Scout untuk "${kw.trim()}"...`);
                    const res = await triggerTikTokScout({
                      keyword: kw.trim(),
                      maxVideos: 2,
                      taskId: "general",
                      postMessage: onSendMessage,
                    });
                    setSendFeedback(
                      res.ok
                        ? `TikTok Scout dipicu untuk "${kw.trim()}" (${res.mode === "bridge_fallback" ? "via antrean Supabase" : "worker :8768"}).`
                        : res.error || "Gagal memicu TikTok Scout."
                    );
                  }}
                  className="inline-flex items-center gap-1 rounded border border-[#F59E0B]/50 bg-[#FFFBEB] px-2 py-0.5 text-[11px] font-semibold text-[#92400E] hover:bg-[#FEF3C7]"
                >
                  <Flame className="h-3 w-3 text-[#D97706]" />
                  <span>Scout TikTok</span>
                </button>
              </>
            )}

            {!isGeneral && currentProjectType === "short" && (
              <>
                <button
                  type="button"
                  onClick={() =>
                    openPrefilledAssetGenerator(
                      "character",
                      "cast-keluarga-ayah-ibu-bayi",
                      "Keluarga muda Indonesia hangat & ekspresif untuk komedi short: Ayah 29 tahun kaus rumahan santai, Ibu 27 tahun daster/blouse rapi natural, dan Bayi lucu 10 bulan pipi chubby ekspresif."
                    )
                  }
                  className="inline-flex items-center gap-1 rounded border border-[#C3DFD2] bg-[#EDF5F1] px-2 py-0.5 text-[11px] font-semibold text-[#1E6B52] hover:bg-[#E0EFE7]"
                >
                  <Users className="h-3 w-3" />
                  <span>Generate Cast Keluarga (Ayah/Ibu/Bayi)</span>
                </button>
                <button
                  type="button"
                  onClick={() =>
                    openPrefilledAssetGenerator(
                      "environment",
                      "set-rumah-keluarga-hangat",
                      "Ruang keluarga & kamar bayi rumah minimalis modern Indonesia, sofa krem, karpet bermain bayi, pencahayaan pagi alami dari jendela besar, lived-in realistis."
                    )
                  }
                  className="inline-flex items-center gap-1 rounded border border-[#C3DFD2] bg-[#EDF5F1] px-2 py-0.5 text-[11px] font-semibold text-[#1E6B52] hover:bg-[#E0EFE7]"
                >
                  <HomeIcon className="h-3 w-3" />
                  <span>Generate Set Rumah</span>
                </button>
                <button
                  type="button"
                  onClick={() => {
                    setEndorseMode((v) => !v);
                    fillComposerTemplate(
                      "@Manager Sisipkan produk Endorse Perlengkapan Bayi/Ibu secara organik di tengah cerita komedi ini: [nama produk endorse & poin keunggulan halus]."
                    );
                  }}
                  className={`inline-flex items-center gap-1 rounded border px-2 py-0.5 text-[11px] font-semibold transition-colors ${
                    endorseMode
                      ? "border-[#1E6B52] bg-[#1E6B52] text-white"
                      : "border-[#C3DFD2] bg-[#EDF5F1] text-[#1E6B52] hover:bg-[#E0EFE7]"
                  }`}
                >
                  <ShoppingBag className="h-3 w-3" />
                  <span>{endorseMode ? "Mode Endorse: ON" : "Tambah Brief Endorse Bayi/Ibu"}</span>
                </button>
              </>
            )}

            {!isGeneral && currentProjectType === "animation" && (
              <>
                <button
                  type="button"
                  onClick={() =>
                    openPrefilledAssetGenerator(
                      "character",
                      "karakter-3d-stylized",
                      "3D stylized Pixar/Illumination inspired character sheet, expressive oversized eyes, appealing rounded proportions, rich subsurface scattering & fabric shader: [isi detail karakter 3D]."
                    )
                  }
                  className="inline-flex items-center gap-1 rounded border border-[#C3DFD2] bg-[#EDF5F1] px-2 py-0.5 text-[11px] font-semibold text-[#1E6B52] hover:bg-[#E0EFE7]"
                >
                  <Sparkles className="h-3 w-3" />
                  <span>Generate Karakter 3D</span>
                </button>
                <button
                  type="button"
                  onClick={() =>
                    openPrefilledAssetGenerator(
                      "environment",
                      "dunia-3d-stylized",
                      "3D stylized Pixar/Illumination inspired world environment, vibrant cinematic global illumination, volumetric light rays, charming miniature details: [isi detail lokasi dunia 3D]."
                    )
                  }
                  className="inline-flex items-center gap-1 rounded border border-[#C3DFD2] bg-[#EDF5F1] px-2 py-0.5 text-[11px] font-semibold text-[#1E6B52] hover:bg-[#E0EFE7]"
                >
                  <Globe className="h-3 w-3" />
                  <span>Generate Dunia 3D</span>
                </button>
                <button
                  type="button"
                  disabled={scoutBusy}
                  onClick={handleQuickRenderAnimation}
                  className="inline-flex items-center gap-1 rounded bg-[#1E6B52] px-2.5 py-0.5 text-[11px] font-semibold text-white hover:bg-[#16533F] disabled:opacity-60"
                >
                  <Clapperboard className="h-3 w-3" />
                  <span>Render Animasi ke Flow</span>
                </button>
              </>
            )}

            {!isGeneral && (currentProjectType === "affiliate" || (currentProjectType === "short" && endorseMode)) && (
              <>
                <button
                  type="button"
                  onClick={() => {
                    setScoutMode((m) => (m === "discover" ? null : "discover"));
                    setScoutInput("");
                  }}
                  className={`inline-flex items-center gap-1 rounded border px-2 py-0.5 text-[11px] font-semibold transition-colors ${
                    scoutMode === "discover"
                      ? "border-[#1E6B52] bg-[#1E6B52] text-white"
                      : "border-[#C3DFD2] bg-[#EDF5F1] text-[#1E6B52] hover:bg-[#E0EFE7]"
                  }`}
                >
                  <ShoppingBag className="h-3 w-3" />
                  <span>Scout Terlaris</span>
                </button>

                <button
                  type="button"
                  onClick={async () => {
                    const defaultKw = (projectObj?.topicLabel || projectObj?.titleSnippet || "").slice(0, 60);
                    const kw = window.prompt("Keyword produk untuk Scout TikTok viral:", defaultKw);
                    if (!kw || !kw.trim()) return;
                    setSendFeedback(`Menjalankan TikTok Scout untuk "${kw.trim()}"...`);
                    const res = await triggerTikTokScout({
                      keyword: kw.trim(),
                      maxVideos: 2,
                      taskId: projectObj?.id || "general",
                      postMessage: onSendMessage,
                    });
                    setSendFeedback(
                      res.ok
                        ? `TikTok Scout dipicu untuk "${kw.trim()}" (${res.mode === "bridge_fallback" ? "via antrean Supabase" : "worker :8768"}).`
                        : res.error || "Gagal memicu TikTok Scout."
                    );
                  }}
                  className="inline-flex items-center gap-1 rounded border border-[#F59E0B]/50 bg-[#FFFBEB] px-2 py-0.5 text-[11px] font-semibold text-[#92400E] hover:bg-[#FEF3C7]"
                >
                  <Flame className="h-3 w-3 text-[#D97706]" />
                  <span>Scout TikTok</span>
                </button>

                <button
                  type="button"
                  onClick={() => {
                    setScoutMode((m) => (m === "qa-approve" ? null : "qa-approve"));
                    setScoutInput("");
                    setQaNotes("");
                  }}
                  className={`inline-flex items-center gap-1 rounded border px-2 py-0.5 text-[11px] font-semibold transition-colors ${
                    scoutMode === "qa-approve"
                      ? "border-[#1E6B52] bg-[#1E6B52] text-white"
                      : "border-[#C3DFD2] bg-[#EDF5F1] text-[#1E6B52] hover:bg-[#E0EFE7]"
                  }`}
                >
                  <CheckCircle2 className="h-3 w-3" />
                  <span>Approve QA &amp; Tarik Detail</span>
                </button>

                <button
                  type="button"
                  onClick={() => {
                    setScoutMode((m) => (m === "url" ? null : "url"));
                    setScoutInput("");
                  }}
                  className={`inline-flex items-center gap-1 rounded border px-2 py-0.5 text-[11px] font-semibold transition-colors ${
                    scoutMode === "url"
                      ? "border-[#1E6B52] bg-[#1E6B52] text-white"
                      : "border-[#C3DFD2] bg-[#EDF5F1] text-[#1E6B52] hover:bg-[#E0EFE7]"
                  }`}
                >
                  <Globe className="h-3 w-3" />
                  <span>Cek URL</span>
                </button>

                <button
                  type="button"
                  onClick={() => {
                    setScoutMode((m) => (m === "asset" ? null : "asset"));
                    setScoutInput("");
                    setAssetFilename("");
                  }}
                  className={`inline-flex items-center gap-1 rounded border px-2 py-0.5 text-[11px] font-semibold transition-colors ${
                    scoutMode === "asset"
                      ? "border-[#1E6B52] bg-[#1E6B52] text-white"
                      : "border-[#C3DFD2] bg-[#EDF5F1] text-[#1E6B52] hover:bg-[#E0EFE7]"
                  }`}
                >
                  <Sparkles className="h-3 w-3" />
                  <span>Generator Stok Aset</span>
                </button>
              </>
            )}
          </div>
        </div>

        {scoutMode && (
          <form
            onSubmit={handleSendScout}
            onKeyDown={(e) => {
              if (e.key === "Escape") setScoutMode(null);
            }}
            className="mb-2.5 space-y-2 rounded-lg border border-[#C3DFD2] bg-[#F4F9F6] px-3 py-2.5"
          >
            {scoutMode === "asset" && (
              <div className="flex flex-wrap items-center gap-2">
                <span className="text-[11px] font-semibold text-[#16533F]">Jenis Aset 11-Panel:</span>
                <select
                  value={assetType}
                  onChange={(e) => setAssetType(e.target.value)}
                  aria-label="Jenis aset"
                  className="min-h-8 rounded-md border border-[#CFCBC2] bg-white px-2 py-1 text-xs font-medium text-[#1A1917]"
                >
                  <option value="character">Character-Set (Talent)</option>
                  <option value="environment">Environment-Set (Lokasi)</option>
                </select>
                <input
                  type="text"
                  value={assetFilename}
                  onChange={(e) => setAssetFilename(e.target.value)}
                  placeholder="Nama file opsional (misal: talent-hijab-casual)"
                  className="min-h-8 min-w-[200px] flex-1 rounded-md border border-[#CFCBC2] bg-white px-2.5 py-1 text-xs text-[#1A1917]"
                />
              </div>
            )}

            <div className="flex flex-wrap items-center gap-2">
              <label
                htmlFor="scout-quick-input"
                className="text-xs font-semibold text-[#16533F]"
              >
                {scoutMode === "discover"
                  ? "Keyword Terlaris:"
                  : scoutMode === "qa-approve"
                    ? "URL Produk Lolos QA (1-3 URL, pisah koma/baris):"
                    : scoutMode === "asset"
                      ? `Deskripsi ${assetType === "character" ? "Karakter" : "Lokasi"}:`
                      : "URL Artikel Publik:"}
              </label>

              {scoutMode === "qa-approve" || scoutMode === "asset" ? (
                <textarea
                  id="scout-quick-input"
                  rows={2}
                  autoFocus
                  value={scoutInput}
                  onChange={(e) => setScoutInput(e.target.value)}
                  placeholder={
                    scoutMode === "qa-approve"
                      ? "https://shopee.co.id/nama-produk-i.123.456"
                      : assetType === "character"
                        ? "Contoh: Wanita Indonesia 24 tahun, hijab pashmina beige, kaus katun sage, makeup natural"
                        : "Contoh: Meja kerja kayu minimalis dekat jendela cahaya pagi, rak buku rapi, tanaman kecil"
                  }
                  className="min-w-[220px] flex-1 rounded-md border border-[#CFCBC2] bg-white px-2.5 py-1.5 text-xs text-[#1A1917]"
                />
              ) : (
                <input
                  id="scout-quick-input"
                  type={scoutMode === "url" ? "url" : "text"}
                  autoFocus
                  value={scoutInput}
                  onChange={(e) => setScoutInput(e.target.value)}
                  placeholder={
                    scoutMode === "discover"
                      ? "Contoh: pashmina ceruty babydoll"
                      : "https://contoh-artikel-tren.com/..."
                  }
                  className="min-h-8 min-w-[200px] flex-1 rounded-md border border-[#CFCBC2] bg-white px-2.5 py-1 text-xs text-[#1A1917]"
                />
              )}

              {scoutMode === "discover" && (
                <input
                  type="number"
                  min={1}
                  max={50}
                  value={scoutLimit}
                  onChange={(e) => setScoutLimit(e.target.value)}
                  aria-label="Jumlah produk"
                  title="Batas produk"
                  className="min-h-8 w-16 rounded-md border border-[#CFCBC2] bg-white px-2 py-1 font-mono text-xs text-[#1A1917]"
                />
              )}

              <button
                type="submit"
                disabled={scoutBusy}
                className="min-h-8 rounded-md bg-[#1E6B52] px-3 py-1 text-xs font-semibold text-white hover:bg-[#16533F] disabled:opacity-50"
              >
                {scoutBusy
                  ? "Memproses..."
                  : scoutMode === "discover"
                    ? "Scout Terlaris"
                    : scoutMode === "qa-approve"
                      ? "Approve QA & Tarik Detail"
                      : scoutMode === "asset"
                        ? "Generate 11-Panel"
                        : "Jalankan Scout"}
              </button>
              <button
                type="button"
                onClick={() => setScoutMode(null)}
                aria-label="Tutup form scout"
                className="rounded p-1 text-[#5E5A53] hover:bg-[#E4E1DA]"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            </div>

            {scoutMode === "qa-approve" && (
              <div className="flex flex-wrap items-center gap-2">
                <label htmlFor="scout-qa-notes" className="text-[11px] font-semibold text-[#5E5A53]">
                  Catatan QA:
                </label>
                <input
                  id="scout-qa-notes"
                  type="text"
                  value={qaNotes}
                  onChange={(e) => setQaNotes(e.target.value)}
                  placeholder="Contoh: Rasio terjual tinggi & cocok untuk demo visual 9:16"
                  className="min-h-8 flex-1 rounded-md border border-[#CFCBC2] bg-white px-2.5 py-1 text-xs text-[#1A1917]"
                />
              </div>
            )}
          </form>
        )}

        {(pending.length > 0 || attachBusy) && (
          <div className="mb-2 flex flex-wrap items-center gap-2">
            {pending.map((a, i) => (
              <span
                key={`${a.name}-${i}`}
                className="inline-flex max-w-[220px] items-center gap-1.5 rounded-md border border-[#E4E1DA] bg-[#F7F6F2] py-1 pl-2 pr-1 text-xs text-[#1A1917]"
              >
                {a.kind === "text" ? (
                  <FileText className="h-3.5 w-3.5 shrink-0 text-[#1E6B52]" />
                ) : (
                  <ImageIcon className="h-3.5 w-3.5 shrink-0 text-[#1E6B52]" />
                )}
                <span className="truncate">{a.name}</span>
                <button
                  type="button"
                  aria-label={`Hapus lampiran ${a.name}`}
                  onClick={() => setPending((prev) => prev.filter((_, idx) => idx !== i))}
                  className="rounded p-0.5 text-[#5E5A53] hover:bg-[#E4E1DA]"
                >
                  <X className="h-3 w-3" />
                </button>
              </span>
            ))}
            {attachBusy && <span className="text-xs text-[#5E5A53]">Memproses lampiran...</span>}
          </div>
        )}

        {attachError && (
          <div role="alert" className="mb-2 rounded-md border border-[#FCA5A5] bg-[#FEE2E2] px-3 py-2 text-xs text-[#991B1B]">
            <p>{attachError}</p>
            {needBucket && (
              <button
                type="button"
                onClick={handleCopySql}
                className="mt-1.5 inline-flex items-center gap-1 rounded border border-[#991B1B] bg-white px-2 py-1 font-semibold hover:bg-[#FEE2E2]"
              >
                <Copy className="h-3 w-3" />
                <span>{sqlCopied ? "SQL tersalin" : "Salin SQL penyiapan bucket"}</span>
              </button>
            )}
          </div>
        )}

        <div className="flex items-end gap-2.5">
          <input
            ref={fileInputRef}
            type="file"
            multiple
            accept={ACCEPT_ATTR}
            onChange={handleFilesChosen}
            className="hidden"
            aria-label="Pilih file lampiran"
          />
          <button
            type="button"
            onClick={() => fileInputRef.current && fileInputRef.current.click()}
            disabled={attachBusy}
            title="Lampirkan contoh produk atau dokumen"
            aria-label="Lampirkan file"
            className="inline-flex min-h-11 shrink-0 items-center justify-center rounded-lg border border-[#CFCBC2] bg-white px-3 text-[#5E5A53] transition-colors hover:border-[#1E6B52] hover:text-[#1E6B52] disabled:opacity-50"
          >
            <Paperclip className="h-4 w-4" />
          </button>

          <textarea
            ref={textareaRef}
            value={draftText}
            onChange={(e) => {
              onChangeDraft(e.target.value);
              updateMentionState(e.target.value, e.target.selectionStart);
            }}
            onKeyDown={(e) => {
              if (filteredMentions.length > 0) {
                if (e.key === "ArrowDown") {
                  e.preventDefault();
                  setMentionIndex((i) => (i + 1) % filteredMentions.length);
                  return;
                }
                if (e.key === "ArrowUp") {
                  e.preventDefault();
                  setMentionIndex((i) => (i - 1 + filteredMentions.length) % filteredMentions.length);
                  return;
                }
                if (e.key === "Enter" || e.key === "Tab") {
                  e.preventDefault();
                  applyMention(filteredMentions[mentionIndex].handle);
                  return;
                }
                if (e.key === "Escape") {
                  e.preventDefault();
                  setMentionQuery(null);
                  return;
                }
              }
              if ((e.ctrlKey || e.metaKey) && e.key === "Enter") {
                e.preventDefault();
                handleSend();
              }
            }}
            rows={2}
            aria-label="Tulis pesan dengan mention"
            placeholder={
              isGeneral
                ? "Ketik @RnD, @Manager, @Eksekusi, @QA, atau @semua lalu tulis pesan... (Ctrl+Enter kirim)"
                : `Ketik @Manager atau peran tujuan di #${projectObj?.id || ""}... (default: @Manager)`
            }
            className="max-h-40 min-h-11 flex-1 resize-y rounded-lg border border-[#CFCBC2] bg-white px-3 py-2 text-sm text-[#1A1917]"
          />
          <button
            type="button"
            disabled={sending}
            onClick={handleSend}
            className="inline-flex min-h-11 shrink-0 items-center gap-1.5 rounded-lg bg-[#1E6B52] px-4 py-2 text-sm font-semibold text-white transition-colors hover:bg-[#16533F] disabled:opacity-50"
          >
            <Send className="h-4 w-4" />
            <span>Kirim</span>
          </button>
        </div>

        <div className="mt-1.5 flex flex-wrap items-center justify-between gap-2">
          <p className="text-xs text-[#5E5A53]" role="status">
            {sendFeedback}
          </p>
          <label className="inline-flex cursor-pointer items-center gap-1.5 text-[11px] text-[#7A756C]">
            <input
              type="checkbox"
              checked={showStatusLogs}
              onChange={(e) => setShowStatusLogs(e.target.checked)}
              className="accent-[#1E6B52]"
            />
            <span>Tampilkan log [STATUS] dan reaksi di sini</span>
          </label>
        </div>
      </div>
    </div>
  );
}
