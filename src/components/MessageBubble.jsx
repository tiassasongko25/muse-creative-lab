import { useState } from "react";
import {
  ChevronDown,
  ChevronUp,
  Copy,
  Film,
  SmilePlus,
  FileText,
  Paperclip,
  Lightbulb,
  Clapperboard,
  ExternalLink,
  Download,
  Code2,
  Star,
  MapPin,
  Check,
  FolderKanban,
  ArrowRight,
  ZoomIn,
  ShieldCheck,
  CheckCircle2,
  Volume2,
  Heart,
  MessageCircle,
  Bookmark,
  Share2,
  ShoppingBag,
  RefreshCw,
  Upload,
  AlertTriangle,
  Pencil,
} from "lucide-react";
import {
  OWNER_DISPLAY_NAME,
  SUPABASE_URL,
  REACTION_EMOJIS,
  PROJECT_FOLDERS,
  formatDisplayName,
  formatDateTimeWIB,
  isApprovalMessage,
  isDoneMessage,
  isUgcDraftMessage,
  isProposalMessage,
  isOwnerApprovalRequest,
  cleanBody,
  findDecision,
  decisionLabel,
  triggerFlowStudioPipeline,
  retryFlowStage,
  selectProjectProductImage,
  getProjectProductImageUrl,
  resolveTaskIdFromMessage,
  parseProposalMetadata,
  isFlowRenderTriggeredForTask,
  markFlowRenderTriggered,
  findLatestEksekusiDraft,
  markProjectPublished,
} from "../lib/bridge";
import { parseAttachments } from "../lib/attachments";
import { ROLE_AVATARS } from "../lib/avatars";

const LONG_MSG_LIMIT = 460;
const STORAGE_BASE_URL = (import.meta.env.VITE_SUPABASE_URL || SUPABASE_URL || "").replace(/\/$/, "");

async function downloadFileViaBlob(url, filename) {
  try {
    const res = await fetch(url);
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const blob = await res.blob();
    const objUrl = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = objUrl;
    a.download = filename || "download";
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(objUrl), 4000);
  } catch {
    window.open(url, "_blank", "noopener,noreferrer");
  }
}

function formatRupiah(val) {
  const num = Number(val || 0);
  if (!num || Number.isNaN(num)) return "Harga cek di Shopee";
  return `Rp ${num.toLocaleString("id-ID")}`;
}

function sanitizeHistoricalAuditArtifacts(text) {
  if (!text || typeof text !== "string") return text;
  if (!/Copy path/i.test(text) && !/05_video_audit_frames/i.test(text)) return text;
  return text
    .split(/\r?\n/)
    .filter((ln) => {
      const t = ln.trim();
      if (/^(?:JSON|Tree|Code|Copy path|Copy code)$/i.test(t)) return false;
      if (/^\.?\s*05_video_audit_frames\S*(?:\s*\+\s*\d+)?$/i.test(t)) return false;
      return true;
    })
    .join("\n")
    .replace(/\n([a-zA-Z0-9_]+)\n:\n/g, "\n$1: ")
    .replace(/\n{3,}/g, "\n\n")
    .trim();
}

function isValidImageAssetFilename(val) {
  if (!val || typeof val !== "string") return false;
  const clean = val.trim().split("?")[0];
  if (!clean || /^(?:-|none|null|undefined|candid_auto|hands_only|text_concrete)$/i.test(clean)) {
    return false;
  }
  return /\.(?:png|jpe?g|webp|gif)$/i.test(clean);
}

function isCleanThumbUrl(url) {
  if (!url || typeof url !== "string" || !url.startsWith("http")) return false;
  const low = url.split("?")[0].toLowerCase();
  if (low.includes("11134233-") || /avatar|icon|badge|flag/.test(low)) return false;
  if (low.endsWith("_tn") || /_tn(?:@|\.[a-z0-9]+)?$/.test(low)) return false;
  return true;
}

function extractStructuredMessage(m) {
  const raw = String(m.body || "");
  const jsonBlocks = [];
  let parsedJson = null;

  const textWithoutJson = raw
    .replace(/```json\s*([\s\S]*?)```/gi, (_, inner) => {
      const trimmed = (inner || "").trim();
      if (trimmed) {
        jsonBlocks.push(trimmed);
        if (!parsedJson) {
          try {
            parsedJson = JSON.parse(trimmed);
          } catch {
            // Keep raw JSON string for technical viewer
          }
        }
      }
      return "";
    })
    .replace(/^\s*@(?:semua|owner|manager|rnd|eksekusi|qa)\s+/i, "")
    .replace(
      /^\s*(?:\[(?:FLOW_VISUAL_ASSETS_READY|FLOW_RENDER_READY|FLOW_VIDEO_QA_CHECK|SHOPEE_CANDIDATES_READY|SHOPEE_ENRICHED_FOR_EKSEKUSI|SHOPEE_SCOUT_CANDIDATES|SHOPEE_PRODUCT_ENRICHED|SHOPEE_SCOUT_ERROR|TUGAS:[^\]]+|DARI:[^\]]+|UNTUK:[^\]]+|STATUS:[^\]]+)\]\s*)+/i,
      ""
    )
    .replace(/\n{3,}/g, "\n\n")
    .trim();

  let incomingMeta = null;
  if (m.metadata && typeof m.metadata === "object") {
    incomingMeta = m.metadata;
  } else if (typeof m.metadata === "string") {
    try {
      const pm = JSON.parse(m.metadata);
      if (pm && typeof pm === "object") incomingMeta = pm;
    } catch {
      // ignore invalid string metadata
    }
  }

  const metaObj = incomingMeta
    ? { ...(parsedJson && typeof parsedJson === "object" ? parsedJson : {}), ...incomingMeta }
    : parsedJson && typeof parsedJson === "object"
      ? parsedJson
      : null;

  const rawJsonText =
    jsonBlocks.length > 0
      ? jsonBlocks.join("\n\n")
      : metaObj
        ? JSON.stringify(metaObj, null, 2)
        : "";

  return { cleanText: sanitizeHistoricalAuditArtifacts(textWithoutJson), meta: metaObj, rawJsonText };
}

function ProductCardsGrid({ items, isEnriched, isGeneralRoom = false }) {
  const [showAllGeneral, setShowAllGeneral] = useState(false);
  if (!Array.isArray(items) || items.length === 0) return null;

  const maxSlice = isGeneralRoom && !showAllGeneral ? 6 : 20;
  const visibleItems = items.slice(0, maxSlice);
  const hiddenCount = Math.min(items.length, 20) - visibleItems.length;

  return (
    <div className="mt-3 space-y-2.5">
      <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
        {visibleItems.map((item, idx) => {
        const title = item.title || item.name || `Produk #${idx + 1}`;
        const gallery = Array.isArray(item.gallery_images) ? item.gallery_images : [];
        const thumb =
          gallery.find(isCleanThumbUrl) ||
          (isCleanThumbUrl(item.thumbnail_url) ? item.thumbnail_url : "") ||
          item.thumbnail_url ||
          "";
        const sold = Number(item.historical_sold || 0);
        const soldText = sold > 0 ? `${sold.toLocaleString("id-ID")} terjual` : "";
        const rating = Number(item.rating || 0);
        const specs = item.specifications && typeof item.specifications === "object" ? item.specifications : {};
        const varList = Array.isArray(item.variations) ? item.variations : [];

        const specPills = [];
        if (isEnriched) {
          if (item.brand) specPills.push(`Merek: ${item.brand}`);
          const bahan = specs.Bahan || specs.Material || specs["Bahan Utama"];
          if (bahan) specPills.push(`Bahan: ${bahan}`);
          if (varList.length > 0) {
            const firstOpts = (varList[0].options || []).slice(0, 3).join(", ");
            if (firstOpts) specPills.push(`${varList[0].name || "Varian"}: ${firstOpts}`);
          }
          if (typeof item.stock_total === "number" && item.stock_total > 0) {
            specPills.push(`Stok: ${item.stock_total >= 99 ? "Tersedia" : item.stock_total}`);
          }
        }

        return (
          <div
            key={`${item.item_id || idx}-${idx}`}
            className="flex flex-col justify-between gap-2 rounded-xl border border-[#E4E1DA] bg-[#FAF9F6] p-2.5"
          >
            <div className="flex gap-2.5">
              {thumb ? (
                <img
                  src={thumb}
                  alt={title}
                  loading="lazy"
                  className="h-16 w-16 shrink-0 rounded-lg border border-[#E4E1DA] bg-white object-cover"
                />
              ) : (
                <div className="flex h-16 w-16 shrink-0 items-center justify-center rounded-lg border border-[#E4E1DA] bg-[#F1EFE9] text-[10px] text-[#7A756C]">
                  No Foto
                </div>
              )}
              <div className="min-w-0 flex-1">
                <p className="line-clamp-2 text-xs font-semibold leading-snug text-[#1A1917]">{title}</p>
                <p className="mt-1 font-mono text-xs font-bold text-[#1E6B52]">{formatRupiah(item.price_idr)}</p>
                <div className="mt-1 flex flex-wrap items-center gap-1.5 text-[10px] text-[#5E5A53]">
                  {rating > 0 && (
                    <span className="inline-flex items-center gap-0.5 rounded bg-[#FEF3C7] px-1.5 py-0.5 font-semibold text-[#78350F]">
                      <Star className="h-2.5 w-2.5 fill-current" />
                      {rating}
                    </span>
                  )}
                  {soldText && (
                    <span className="rounded bg-[#EDF5F1] px-1.5 py-0.5 font-medium text-[#16533F]">{soldText}</span>
                  )}
                  {item.shop_location && (
                    <span className="inline-flex items-center gap-0.5 truncate text-[#7A756C]">
                      <MapPin className="h-2.5 w-2.5 shrink-0" />
                      <span className="truncate">{item.shop_location}</span>
                    </span>
                  )}
                </div>
              </div>
            </div>

            {specPills.length > 0 && (
              <div className="flex flex-wrap gap-1">
                {specPills.slice(0, 4).map((sp, i) => (
                  <span
                    key={i}
                    className="rounded border border-[#E4E1DA] bg-white px-1.5 py-0.5 text-[10px] text-[#33312D]"
                  >
                    {sp}
                  </span>
                ))}
              </div>
            )}

            {isEnriched && item.qa_notes && (
              <p className="rounded bg-[#EDF5F1] px-2 py-1 text-[11px] text-[#16533F]">
                <strong>QA:</strong> {item.qa_notes}
              </p>
            )}

            {item.product_url && (
              <a
                href={item.product_url}
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex w-fit items-center gap-1 rounded-md border border-[#C3DFD2] bg-white px-2.5 py-1 text-[11px] font-semibold text-[#1E6B52] hover:bg-[#EDF5F1]"
              >
                <ExternalLink className="h-3 w-3" />
                <span>Buka di Shopee</span>
              </a>
            )}
          </div>
        );
      })}
      </div>
      {isGeneralRoom && Math.min(items.length, 20) > 6 && (
        <button
          type="button"
          onClick={() => setShowAllGeneral((v) => !v)}
          className="inline-flex items-center gap-1 rounded-md border border-[#C3DFD2] bg-white px-3 py-1 text-xs font-semibold text-[#1E6B52] hover:bg-[#EDF5F1]"
        >
          {showAllGeneral ? (
            <>
              <ChevronUp className="h-3.5 w-3.5" />
              <span>Ringkas ke 6 Produk Teratas</span>
            </>
          ) : (
            <>
              <ChevronDown className="h-3.5 w-3.5" />
              <span>Lihat {hiddenCount} Produk Terlaris Lainnya (Total {Math.min(items.length, 20)})</span>
            </>
          )}
        </button>
      )}
    </div>
  );
}

function RenderAssetsGrid({ meta, taskId, rawBody, onPreviewImage }) {
  const [brokenMap, setBrokenMap] = useState({});
  const [dlBusy, setDlBusy] = useState("");

  const safeMeta = meta && typeof meta === "object" ? meta : {};
  const explicitUrls =
    safeMeta.public_urls && typeof safeMeta.public_urls === "object" ? safeMeta.public_urls : {};

  // Kumpulkan daftar file dari metadata.files atau hasil parsing teks body
  const fileNames = [];
  if (Array.isArray(safeMeta.files)) {
    for (const f of safeMeta.files) {
      if (typeof f === "string" && f.trim()) fileNames.push(f.trim());
    }
  }
  const fileLineMatch = String(rawBody || "").match(/File tersimpan:\s*([^\n]+)/i);
  if (fileLineMatch) {
    for (const f of fileLineMatch[1].split(",")) {
      const clean = f.trim();
      if (clean && !fileNames.includes(clean)) fileNames.push(clean);
    }
  }

  const baseName = (val) => {
    if (!val || typeof val !== "string") return "";
    return val.split(/[\\/]/).pop().trim();
  };

  const buildStorageUrl = (fname) => {
    if (!STORAGE_BASE_URL || !taskId || String(taskId).toLowerCase() === "general" || !fname) return "";
    return `${STORAGE_BASE_URL}/storage/v1/object/public/project-assets/${encodeURIComponent(taskId)}/${encodeURIComponent(fname)}`;
  };

  const charFile =
    baseName(safeMeta.character_asset) ||
    (String(rawBody || "").match(/Character=([^,\n]+)/i)?.[1] || "").trim();
  const envFile =
    baseName(safeMeta.environment_asset) ||
    (String(rawBody || "").match(/Environment=([^,\n]+)/i)?.[1] || "").trim();

  const resolvedUrls = {};
  for (const [k, u] of Object.entries(explicitUrls)) {
    if (typeof u !== "string" || !u.startsWith("http")) continue;
    if ((k === "character" || k === "environment") && !isValidImageAssetFilename(baseName(u))) {
      continue;
    }
    resolvedUrls[k] = u;
  }
  if (taskId) {
    if (!resolvedUrls.character && isValidImageAssetFilename(charFile)) {
      resolvedUrls.character = buildStorageUrl(charFile);
    }
    if (!resolvedUrls.environment && isValidImageAssetFilename(envFile)) {
      resolvedUrls.environment = buildStorageUrl(envFile);
    }
    const knownSlots = [
      ["product_set", "01_product_set.png"],
      ["storyboard", "02_storyboard.png"],
      ["first_frame", "03_first_frame.png"],
      ["video", "04_video.mp4"],
      ["audit_frames", "05_video_audit_frames.png"],
    ];
    for (const [k, fname] of knownSlots) {
      if (!resolvedUrls[k] && fileNames.some((f) => f.toLowerCase() === fname)) {
        resolvedUrls[k] = buildStorageUrl(fname);
      }
    }
  }

  const imageSlots = [
    { key: "character", label: "Character Set", fname: charFile || "character_set.png" },
    { key: "environment", label: "Environment Set", fname: envFile || "environment_set.png" },
    { key: "product_set", label: "Product Set", fname: "01_product_set.png" },
    { key: "storyboard", label: "Storyboard 9:16", fname: "02_storyboard.png" },
    { key: "first_frame", label: "First Frame", fname: "03_first_frame.png" },
    { key: "audit_frames", label: "Audit Frames Video", fname: "05_video_audit_frames.png" },
  ].filter((s) => typeof resolvedUrls[s.key] === "string" && resolvedUrls[s.key].startsWith("http"));

  const videoUrl =
    typeof resolvedUrls.video === "string" && resolvedUrls.video.startsWith("http")
      ? resolvedUrls.video
      : "";

  const handleDownload = async (key, url, fname) => {
    setDlBusy(key);
    await downloadFileViaBlob(url, fname);
    setDlBusy("");
  };

  if (!videoUrl && imageSlots.length === 0) {
    if (fileNames.length === 0) return null;
    return (
      <div className="mt-3 rounded-xl border border-[#E4E1DA] bg-[#FAF9F6] p-3">
        <p className="text-[11px] font-semibold text-[#5E5A53]">File Tersimpan di Drive PC Lokal:</p>
        <div className="mt-1.5 flex flex-wrap gap-1.5">
          {fileNames.map((fname, i) => (
            <span
              key={`${fname}-${i}`}
              className="rounded-md border border-[#E4E1DA] bg-white px-2 py-0.5 font-mono text-[11px] text-[#1A1917]"
            >
              {fname}
            </span>
          ))}
        </div>
      </div>
    );
  }

  return (
    <div className="mt-3 space-y-3">
      {videoUrl && (
        <div className="overflow-hidden rounded-xl border border-[#C3DFD2] bg-[#FAF9F6] p-2.5">
          <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
            <span className="text-xs font-semibold text-[#16533F]">Video Final (04_video.mp4)</span>
            {!brokenMap.video && (
              <button
                type="button"
                disabled={dlBusy === "video"}
                onClick={() => handleDownload("video", videoUrl, `${taskId || "muse"}_04_video.mp4`)}
                className="inline-flex items-center gap-1 rounded-md bg-[#1E6B52] px-2.5 py-1 text-[11px] font-semibold text-white hover:bg-[#16533F] disabled:opacity-60"
              >
                <Download className="h-3 w-3" />
                <span>{dlBusy === "video" ? "Mengunduh..." : "Download MP4"}</span>
              </button>
            )}
          </div>
          {brokenMap.video ? (
            <p className="rounded-lg border border-dashed border-[#CFCBC2] bg-white px-3 py-4 text-center text-xs text-[#7A756C]">
              Belum diunggah ke cloud (hanya tersimpan di Drive PC lokal)
            </p>
          ) : (
            <div className="flex justify-center">
              <video
                src={videoUrl}
                controls
                playsInline
                preload="metadata"
                onError={() => setBrokenMap((prev) => ({ ...prev, video: true }))}
                className="mx-auto max-h-[460px] w-auto max-w-[300px] rounded-lg bg-black object-contain shadow-xs"
              />
            </div>
          )}
        </div>
      )}

      {imageSlots.length > 0 && (
        <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-3">
          {imageSlots.map((slot) => {
            const isBroken = Boolean(brokenMap[slot.key]);
            const url = resolvedUrls[slot.key];
            return (
              <div
                key={slot.key}
                className="flex flex-col overflow-hidden rounded-xl border border-[#E4E1DA] bg-[#FAF9F6]"
              >
                {isBroken ? (
                  <div className="flex aspect-square items-center justify-center bg-white p-3 text-center text-[11px] leading-snug text-[#7A756C]">
                    Belum diunggah ke cloud (hanya tersimpan di Drive PC lokal)
                  </div>
                ) : (
                  <button
                    type="button"
                    onClick={() =>
                      onPreviewImage
                        ? onPreviewImage({ url, label: slot.label, fname: slot.fname })
                        : window.open(url, "_blank", "noopener,noreferrer")
                    }
                    className="group relative block aspect-square w-full overflow-hidden bg-white text-left"
                    title={`Pratinjau ${slot.label}`}
                  >
                    <img
                      src={url}
                      alt={slot.label}
                      loading="lazy"
                      onError={() => setBrokenMap((prev) => ({ ...prev, [slot.key]: true }))}
                      className="h-full w-full object-cover transition-transform group-hover:scale-105"
                    />
                    <span className="absolute bottom-1.5 right-1.5 inline-flex items-center gap-0.5 rounded bg-[#1A1917]/75 px-1.5 py-0.5 text-[10px] font-semibold text-white opacity-0 transition-opacity group-hover:opacity-100">
                      <ZoomIn className="h-2.5 w-2.5" />
                      <span>Zoom</span>
                    </span>
                  </button>
                )}
                <div className="flex items-center justify-between gap-1 border-t border-[#E4E1DA] px-2 py-1.5">
                  <span className="truncate text-[11px] font-semibold text-[#1A1917]">{slot.label}</span>
                  {!isBroken && (
                    <button
                      type="button"
                      disabled={dlBusy === slot.key}
                      onClick={() => handleDownload(slot.key, url, slot.fname)}
                      className="inline-flex shrink-0 items-center gap-0.5 rounded border border-[#C3DFD2] bg-white px-1.5 py-0.5 text-[10px] font-semibold text-[#1E6B52] hover:bg-[#EDF5F1] disabled:opacity-60"
                    >
                      <Download className="h-2.5 w-2.5" />
                      <span>{dlBusy === slot.key ? "..." : "Download"}</span>
                    </button>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}

function ReactionRow({ reactions, onPick, side }) {
  const [open, setOpen] = useState(false);
  const canReact = typeof onPick === "function";

  return (
    <div
      className={`mt-2 flex flex-wrap items-center gap-1.5 ${side === "right" ? "justify-end" : ""}`}
      onKeyDown={(e) => {
        if (e.key === "Escape") setOpen(false);
      }}
    >
      {reactions.map((r) => {
        const mine = r.senders.includes("Owner");
        const names = r.senders.map(formatDisplayName).join(", ");
        const chipClass = `inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-xs ${
          mine ? "border-[#1E6B52] bg-[#EDF5F1]" : "border-[#E4E1DA] bg-[#F7F6F2]"
        }`;
        return canReact ? (
          <button
            key={r.emoji}
            type="button"
            title={names}
            aria-label={`Reaksi ${r.emoji} dari ${names}`}
            onClick={() => onPick(r.emoji, mine)}
            className={chipClass}
          >
            <span>{r.emoji}</span>
            <span className="font-mono text-[11px] text-[#5E5A53]">{r.senders.length}</span>
          </button>
        ) : (
          <span key={r.emoji} title={names} className={chipClass}>
            <span>{r.emoji}</span>
            <span className="font-mono text-[11px] text-[#5E5A53]">{r.senders.length}</span>
          </span>
        );
      })}

      {canReact && (
        <div className="relative">
          <button
            type="button"
            aria-label="Beri reaksi"
            aria-expanded={open}
            onClick={() => setOpen((v) => !v)}
            className="inline-flex h-6 w-6 items-center justify-center rounded-full border border-[#E4E1DA] bg-white text-[#5E5A53] hover:border-[#1E6B52] hover:text-[#1E6B52]"
          >
            <SmilePlus className="h-3.5 w-3.5" />
          </button>
          {open && (
            <div
              role="menu"
              className={`absolute bottom-full z-20 mb-1.5 flex gap-1 rounded-full border border-[#CFCBC2] bg-white px-2 py-1 shadow-lg ${
                side === "right" ? "right-0" : "left-0"
              }`}
            >
              {REACTION_EMOJIS.map((emoji) => {
                const mine = reactions.find((r) => r.emoji === emoji)?.senders.includes("Owner");
                return (
                  <button
                    key={emoji}
                    type="button"
                    role="menuitem"
                    aria-label={`Reaksi ${emoji}`}
                    onClick={() => {
                      onPick(emoji, Boolean(mine));
                      setOpen(false);
                    }}
                    className="rounded-full px-1 text-base hover:bg-[#F1EFE9]"
                  >
                    {emoji}
                  </button>
                );
              })}
            </div>
          )}
        </div>
      )}
    </div>
  );
}

function AttachmentList({ items }) {
  return (
    <div className="mt-2.5 space-y-2">
      {items.map((a, i) =>
        a.kind === "text" ? (
          <details key={`${a.name}-${i}`} className="rounded-lg border border-[#E4E1DA] bg-[#F7F6F2] px-3 py-2">
            <summary className="flex cursor-pointer items-center gap-1.5 text-xs font-semibold text-[#1A1917]">
              <FileText className="h-3.5 w-3.5 text-[#1E6B52]" />
              <span className="truncate">{a.name}</span>
              <span className="font-mono text-[10px] font-normal text-[#7A756C]">
                ({a.text.length} karakter)
              </span>
            </summary>
            <pre className="mt-2 max-h-56 overflow-auto whitespace-pre-wrap break-words font-mono text-[11px] leading-relaxed text-[#33312D]">
              {a.text}
            </pre>
          </details>
        ) : a.isImage ? (
          <a
            key={`${a.name}-${i}`}
            href={a.url}
            target="_blank"
            rel="noopener noreferrer"
            className="block w-fit overflow-hidden rounded-lg border border-[#E4E1DA] bg-white"
          >
            <img
              src={a.url}
              alt={`Lampiran ${a.name}`}
              width={260}
              height={170}
              loading="lazy"
              className="max-h-44 w-auto max-w-full object-contain"
            />
            <span className="block border-t border-[#E4E1DA] px-2.5 py-1 font-mono text-[10px] text-[#5E5A53]">
              {a.name}
            </span>
          </a>
        ) : (
          <a
            key={`${a.name}-${i}`}
            href={a.url}
            target="_blank"
            rel="noopener noreferrer"
            className="inline-flex items-center gap-1.5 rounded-lg border border-[#E4E1DA] bg-[#F7F6F2] px-3 py-1.5 text-xs font-semibold text-[#1E6B52] hover:underline"
          >
            <Paperclip className="h-3.5 w-3.5" />
            <span className="truncate">{a.name}</span>
          </a>
        )
      )}
    </div>
  );
}

function cleanShopeeGalleryUrls(urls = []) {
  const out = [];
  const seen = new Set();
  for (const raw of urls || []) {
    const s = String(raw || "").trim();
    if (!s || !s.startsWith("http")) continue;
    const [base, query] = s.split("?");
    const cleanBase = base
      .replace(/@resize_w\d+_nl(?:\.[a-z0-9]+)?/gi, "")
      .replace(/_tn(?=@|\.[a-z0-9]+|$)/gi, "");
    const cleanUrl = query ? `${cleanBase}?${query}` : cleanBase;
    if (seen.has(cleanUrl)) continue;
    seen.add(cleanUrl);
    out.push(cleanUrl);
  }
  return out;
}

function extractSelectedProductGallery(messages = [], taskId = "", contextText = "") {
  const cleanTid = String(taskId || "").trim();
  if (!cleanTid || !Array.isArray(messages)) {
    return { productTitle: "", galleryImages: [] };
  }
  const roomMsgs = messages.filter((msg) => msg && String(msg.task_id || "").trim() === cleanTid);
  let enrichedProducts = [];
  for (let i = roomMsgs.length - 1; i >= 0; i -= 1) {
    const meta = roomMsgs[i].metadata && typeof roomMsgs[i].metadata === "object" ? roomMsgs[i].metadata : null;
    if (Array.isArray(meta?.products) && meta.products.length > 0) {
      enrichedProducts = meta.products;
      break;
    }
  }
  if (enrichedProducts.length === 0) {
    return { productTitle: "", galleryImages: [] };
  }

  // Kumpulkan petunjuk produk terpilih dari kartu Approval 1 + draf Eksekusi terakhir + kurasi Manager terakhir
  const draftMsg = findLatestEksekusiDraft(roomMsgs, cleanTid);
  const managerCurMsg = [...roomMsgs]
    .reverse()
    .find((rm) => rm.sender === "Manager" && /eksekusi/i.test(String(rm.recipient || "")));
  const combinedHint = [contextText, draftMsg?.body || "", managerCurMsg?.body || ""].join("\n").toLowerCase();

  let chosenProd = enrichedProducts[0];
  let bestScore = -1;
  for (const prod of enrichedProducts) {
    if (!prod || typeof prod !== "object") continue;
    let score = 0;
    const itemId = String(prod.item_id || "").trim();
    const pUrl = String(prod.product_url || "").split("?")[0].toLowerCase();
    const title = String(prod.title || prod.name || "").trim();
    const titleLow = title.toLowerCase();
    if (itemId && combinedHint.includes(itemId)) score += 100;
    if (pUrl && pUrl.length > 12 && combinedHint.includes(pUrl)) score += 100;
    if (titleLow && combinedHint.includes(titleLow.slice(0, 28))) score += 60;
    const titleWords = titleLow
      .split(/[^a-z0-9]+/)
      .filter((w) => w.length >= 3 && !["yang", "untuk", "dengan", "dan", "murah", "promo", "original", "cod"].includes(w));
    for (const w of titleWords.slice(0, 8)) {
      if (combinedHint.includes(w)) score += 5;
    }
    if (score > bestScore) {
      bestScore = score;
      chosenProd = prod;
    }
  }

  const rawUrls = [];
  if (Array.isArray(chosenProd?.gallery_images)) rawUrls.push(...chosenProd.gallery_images);
  if (chosenProd?.thumbnail_url) rawUrls.push(chosenProd.thumbnail_url);
  return {
    productTitle: String(chosenProd?.title || chosenProd?.name || "").trim(),
    galleryImages: cleanShopeeGalleryUrls(rawUrls).slice(0, 6),
  };
}

function extractFlowPromptFromDraft(draftText = "") {
  const txt = String(draftText || "");
  if (!txt) return "";
  const m = txt.match(/(?:BAGIAN\s*3[^\n]*|PROMPT\s+GOOGLE\s+FLOW[^\n]*)\n+([\s\S]+?)(?:\n+#{1,3}\s+BAGIAN\s*4|\n+\*{0,2}BAGIAN\s*4|$)/i);
  if (m && m[1]) {
    return m[1].replace(/^```[a-z]*\n?/i, "").replace(/\n?```$/i, "").trim().slice(0, 2000);
  }
  return "";
}

function ProductPhotoPicker({ taskId, galleryImages = [], productTitle = "" }) {
  const [activeUrl, setActiveUrl] = useState("");
  const [customThumb, setCustomThumb] = useState("");
  const [refreshKey, setRefreshKey] = useState(() => Date.now());
  const [drivePreviewErr, setDrivePreviewErr] = useState(false);
  const [savedInfo, setSavedInfo] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");

  if (!taskId || (galleryImages.length === 0 && !customThumb)) return null;

  async function handlePickUrl(url) {
    if (busy || !url) return;
    setBusy(true);
    setErr("");
    setSavedInfo("");
    const res = await selectProjectProductImage({ taskId, imageUrl: url });
    setBusy(false);
    if (res.ok && res.data?.ok !== false) {
      setActiveUrl(url);
      setCustomThumb("");
      setDrivePreviewErr(false);
      setRefreshKey(Date.now());
      const w = res.data?.width || 0;
      const h = res.data?.height || 0;
      const kb = Math.max(1, Math.round(Number(res.data?.bytes || 0) / 1024));
      const infoTxt = w && h ? `Tersimpan di Drive: ${w}x${h} px (${kb} KB)` : `Tersimpan di Drive (${kb} KB)`;
      setSavedInfo(infoTxt);
      window.dispatchEvent(
        new CustomEvent("mcl:toast", {
          detail: {
            title: `Foto Produk Diperbarui (#${taskId})`,
            desc: `${infoTxt} — siap render bersih!`,
            projectId: taskId,
          },
        })
      );
    } else {
      setErr(res.error || "Gagal mengganti foto produk.");
    }
  }

  function handleUploadFile(e) {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file || busy) return;
    const reader = new FileReader();
    reader.onload = async () => {
      const dataUrl = String(reader.result || "");
      if (!dataUrl) return;
      setBusy(true);
      setErr("");
      setSavedInfo("");
      const res = await selectProjectProductImage({ taskId, imageBase64: dataUrl });
      setBusy(false);
      if (res.ok && res.data?.ok !== false) {
        setCustomThumb(dataUrl);
        setActiveUrl("__custom__");
        setDrivePreviewErr(false);
        setRefreshKey(Date.now());
        const w = res.data?.width || 0;
        const h = res.data?.height || 0;
        const kb = Math.max(1, Math.round(Number(res.data?.bytes || 0) / 1024));
        const infoTxt = w && h ? `Tersimpan di Drive: ${w}x${h} px (${kb} KB)` : `Tersimpan di Drive (${kb} KB)`;
        setSavedInfo(infoTxt);
        window.dispatchEvent(
          new CustomEvent("mcl:toast", {
            detail: {
              title: `Foto Produk Diunggah (#${taskId})`,
              desc: `${infoTxt} — siap render bersih!`,
              projectId: taskId,
            },
          })
        );
      } else {
        setErr(res.error || "Gagal mengunggah foto produk.");
      }
    };
    reader.readAsDataURL(file);
  }

  const driveImgUrl = getProjectProductImageUrl(taskId, refreshKey);

  return (
    <div className="mt-2.5 rounded-lg border border-[#DCECE3] bg-[#FAF9F6] px-3 py-2.5">
      <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
        <div className="min-w-0">
          <span className="block text-[11px] font-bold text-[#1A1917]">
            Foto Produk untuk Render (Klik untuk ganti)
          </span>
          {productTitle && (
            <span className="block truncate text-[10px] font-medium text-[#5E5A53]" title={productTitle}>
              Produk terpilih: {productTitle}
            </span>
          )}
        </div>
        {busy && <span className="text-[10px] font-semibold text-[#1E6B52]">Menyimpan ke Drive...</span>}
      </div>
      <div className="flex flex-wrap items-center gap-2">
        {/* Pratinjau file nyata 00_product_raw.jpg dari Drive lokal (:8766) */}
        <div className="flex items-center gap-2 border-r border-[#E4E1DA] pr-2.5">
          <div className="relative h-12 w-12 min-h-[44px] min-w-[44px] shrink-0 overflow-hidden rounded-lg border-2 border-[#1E6B52] bg-white">
            {drivePreviewErr ? (
              <div className="flex h-full w-full items-center justify-center bg-[#EDF5F1] px-1 text-center text-[8px] font-bold text-[#16533F]">
                Drive Lokal
              </div>
            ) : (
              <img
                src={driveImgUrl}
                alt="Aktif di Drive"
                onError={() => setDrivePreviewErr(true)}
                className="h-full w-full object-cover"
              />
            )}
            <span className="absolute inset-x-0 bottom-0 bg-[#1E6B52]/95 py-0.5 text-center text-[7px] font-bold text-white">
              Drive
            </span>
          </div>
          <span className="text-[10px] font-semibold leading-tight text-[#16533F]">
            Aktif di<br />Drive
          </span>
        </div>

        {galleryImages.slice(0, 6).map((url, idx) => {
          const isActive = activeUrl === url;
          return (
            <button
              key={`${url}-${idx}`}
              type="button"
              disabled={busy}
              onClick={() => handlePickUrl(url)}
              title={`Pilih foto produk #${idx + 1}`}
              className={`relative h-12 w-12 min-h-[44px] min-w-[44px] shrink-0 overflow-hidden rounded-lg bg-white transition-all disabled:opacity-60 ${
                isActive
                  ? "border-2 border-[#1E6B52] ring-2 ring-[#1E6B52]/25"
                  : "border border-[#CFCBC2] hover:border-[#1E6B52]"
              }`}
            >
              <img src={url} alt={`Foto produk ${idx + 1}`} className="h-full w-full object-cover" />
              {isActive && (
                <span className="absolute inset-x-0 bottom-0 bg-[#1E6B52]/90 py-0.5 text-center text-[8px] font-bold text-white">
                  Aktif
                </span>
              )}
            </button>
          );
        })}
        {customThumb && (
          <div className="relative h-12 w-12 min-h-[44px] min-w-[44px] shrink-0 overflow-hidden rounded-lg border-2 border-[#1E6B52] bg-white ring-2 ring-[#1E6B52]/25">
            <img src={customThumb} alt="Foto produk pilihan sendiri" className="h-full w-full object-cover" />
            <span className="absolute inset-x-0 bottom-0 bg-[#1E6B52]/90 py-0.5 text-center text-[8px] font-bold text-white">
              Aktif
            </span>
          </div>
        )}
        <label className="inline-flex min-h-[44px] cursor-pointer items-center gap-1.5 rounded-lg border border-dashed border-[#1E6B52] bg-white px-2.5 py-1.5 text-[11px] font-semibold text-[#1E6B52] hover:bg-[#EDF5F1]">
          <Upload className="h-3.5 w-3.5" />
          <span>Upload Foto Sendiri</span>
          <input
            type="file"
            accept="image/*"
            disabled={busy}
            onChange={handleUploadFile}
            className="hidden"
          />
        </label>
      </div>
      {savedInfo && <p className="mt-1.5 text-[11px] font-semibold text-[#16533F]">{savedInfo}</p>}
      {err && <p className="mt-1.5 text-[11px] font-medium text-[#991B1B]">{err}</p>}
    </div>
  );
}

function PartialRegenerateBar({ taskId, allMessages = [], projectType = "affiliate" }) {
  const [busyStage, setBusyStage] = useState("");
  const [showVideoEdit, setShowVideoEdit] = useState(false);
  const [videoPrompt, setVideoPrompt] = useState("");
  const [statusMsg, setStatusMsg] = useState("");
  const [errMsg, setErrMsg] = useState("");

  if (!taskId) return null;

  const latestDraft = findLatestEksekusiDraft(allMessages, taskId);

  async function runRetry(stage, customPrompt = "") {
    if (busyStage) return;
    setBusyStage(stage);
    setErrMsg("");
    setStatusMsg("");
    const res = await retryFlowStage({
      taskId,
      stage,
      customPrompt,
      draftText: latestDraft?.body || "",
      projectType,
    });
    setBusyStage("");
    if (res.ok) {
      setShowVideoEdit(false);
      setStatusMsg(res.message);
      window.dispatchEvent(
        new CustomEvent("mcl:toast", {
          detail: {
            title: `Retry ${stage} (#${taskId})`,
            desc: res.message,
            projectId: taskId,
          },
        })
      );
    } else {
      setErrMsg(res.error || `Gagal mengulang tahap ${stage}.`);
    }
  }

  function handleOpenVideoEdit() {
    if (!showVideoEdit && !videoPrompt) {
      setVideoPrompt(extractFlowPromptFromDraft(latestDraft?.body || ""));
    }
    setShowVideoEdit((v) => !v);
  }

  return (
    <div className="mt-2.5 rounded-lg border border-[#E4E1DA] bg-[#FAF9F6] p-2.5">
      <div className="flex flex-wrap items-center gap-1.5">
        <button
          type="button"
          disabled={Boolean(busyStage)}
          onClick={() => runRetry("storyboard")}
          className="inline-flex min-h-9 items-center gap-1.5 rounded-lg border border-[#CFCBC2] bg-white px-2.5 py-1.5 text-[11px] font-semibold text-[#1A1917] hover:bg-[#F1EFE9] disabled:opacity-55"
        >
          <RefreshCw className={`h-3 w-3 ${busyStage === "storyboard" ? "animate-spin" : ""}`} />
          <span>{busyStage === "storyboard" ? "Mengulang..." : "Ulang Storyboard"}</span>
        </button>
        <button
          type="button"
          disabled={Boolean(busyStage)}
          onClick={() => runRetry("first_frame")}
          className="inline-flex min-h-9 items-center gap-1.5 rounded-lg border border-[#CFCBC2] bg-white px-2.5 py-1.5 text-[11px] font-semibold text-[#1A1917] hover:bg-[#F1EFE9] disabled:opacity-55"
        >
          <RefreshCw className={`h-3 w-3 ${busyStage === "first_frame" ? "animate-spin" : ""}`} />
          <span>{busyStage === "first_frame" ? "Mengulang..." : "Ulang First Frame"}</span>
        </button>
        <button
          type="button"
          disabled={Boolean(busyStage)}
          onClick={handleOpenVideoEdit}
          className="inline-flex min-h-9 items-center gap-1.5 rounded-lg border border-[#1E6B52] bg-[#EDF5F1] px-2.5 py-1.5 text-[11px] font-semibold text-[#16533F] hover:bg-[#DCEEE4] disabled:opacity-55"
        >
          <Pencil className="h-3 w-3" />
          <span>Ulang Video Flow (Edit Prompt)</span>
        </button>
      </div>

      {showVideoEdit && (
        <div className="mt-2.5 space-y-2 border-t border-[#E4E1DA] pt-2.5">
          <label className="block text-[11px] font-semibold text-[#33312D]">
            Edit Prompt Google Flow (opsional — kosongkan untuk pakai draf asli):
          </label>
          <textarea
            rows={4}
            value={videoPrompt}
            onChange={(e) => setVideoPrompt(e.target.value)}
            placeholder="Tempel atau edit 1-2 kalimat gerakan kamera / aksi produk..."
            className="w-full rounded-lg border border-[#CFCBC2] bg-white p-2 font-mono text-[11px] text-[#1A1917] focus:border-[#1E6B52] focus:outline-none"
          />
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              disabled={Boolean(busyStage)}
              onClick={() => runRetry("video", videoPrompt)}
              className="inline-flex min-h-9 items-center gap-1.5 rounded-lg bg-[#1E6B52] px-3 py-1.5 text-xs font-bold text-white hover:bg-[#16533F] disabled:opacity-60"
            >
              <Clapperboard className="h-3.5 w-3.5" />
              <span>{busyStage === "video" ? "Mengirim..." : "Render Ulang Video Saja"}</span>
            </button>
            <button
              type="button"
              onClick={() => setShowVideoEdit(false)}
              className="inline-flex min-h-9 items-center rounded-lg border border-[#CFCBC2] bg-white px-3 py-1.5 text-xs font-medium text-[#5E5A53] hover:bg-[#F1EFE9]"
            >
              Batal
            </button>
          </div>
        </div>
      )}

      {statusMsg && <p className="mt-1.5 text-[11px] font-medium text-[#16533F]">{statusMsg}</p>}
      {errMsg && <p className="mt-1.5 text-[11px] font-medium text-[#991B1B]">{errMsg}</p>}
    </div>
  );
}

function RetryFailedStageBar({ taskId, failedStage, allMessages = [], projectType = "affiliate" }) {
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState("");

  if (!taskId || !failedStage) return null;

  async function handleRetryFailed() {
    if (busy) return;
    setBusy(true);
    setMsg("");
    setErr("");
    const latestDraft = findLatestEksekusiDraft(allMessages, taskId);
    const res = await retryFlowStage({
      taskId,
      stage: failedStage,
      draftText: latestDraft?.body || "",
      projectType,
    });
    setBusy(false);
    if (res.ok) {
      setMsg(res.message);
      window.dispatchEvent(
        new CustomEvent("mcl:toast", {
          detail: {
            title: `Ulang Tahap ${failedStage} (#${taskId})`,
            desc: res.message,
            projectId: taskId,
          },
        })
      );
    } else {
      setErr(res.error || "Gagal memicu ulang tahap gagal.");
    }
  }

  return (
    <div className="mt-2.5 rounded-lg border border-[#F59E0B]/60 bg-[#FFFBEB] p-2.5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="inline-flex items-center gap-1.5 text-xs font-bold text-[#92400E]">
          <AlertTriangle className="h-3.5 w-3.5" />
          <span>Tahap gagal: {failedStage}</span>
        </span>
        <button
          type="button"
          disabled={busy}
          onClick={handleRetryFailed}
          className="inline-flex min-h-9 items-center gap-1.5 rounded-lg bg-[#D97706] px-3 py-1.5 text-xs font-bold text-white hover:bg-[#B45309] disabled:opacity-60"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${busy ? "animate-spin" : ""}`} />
          <span>{busy ? "Mengulang..." : `Ulang Tahap Gagal (${failedStage})`}</span>
        </button>
      </div>
      {msg && <p className="mt-1.5 text-[11px] font-medium text-[#16533F]">{msg}</p>}
      {err && <p className="mt-1.5 text-[11px] font-medium text-[#991B1B]">{err}</p>}
    </div>
  );
}

function ApprovalActions({
  m,
  decision,
  onDecide,
  stage = "pre_render",
  autoLockedLabel = "",
  allMessages = [],
  taskId = "",
  projectType = "affiliate",
}) {
  const [choice, setChoice] = useState(null);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [renderNowBusy, setRenderNowBusy] = useState(false);
  const [statusNote, setStatusNote] = useState("");
  const [err, setErr] = useState("");

  const stageTitle =
    stage === "final_publish"
      ? "Approval 2: Siap Publish Final"
      : "Approval 1: Izin Render (Flow Studio)";

  if (decision) {
    const label = decisionLabel(decision);
    const isApproved = label === "Setuju";
    const noteMatch = (decision.body || "").match(/Catatan:\s*([\s\S]*)$/i);
    return (
      <div className="mt-3 rounded-lg border border-[#C3DFD2] bg-[#EDF5F1] px-3 py-2.5 text-xs text-[#16533F]">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <span className="font-bold text-[#1A1917]">{stageTitle}</span>
          <span className="inline-flex items-center gap-1 rounded-full bg-[#1E6B52] px-2.5 py-0.5 text-[11px] font-bold text-white">
            <span>{isApproved ? "Sudah Disetujui ✓" : label}</span>
          </span>
        </div>
        {noteMatch && noteMatch[1].trim() && (
          <p className="mt-1 text-[#33312D]">Catatan: {noteMatch[1].trim()}</p>
        )}
      </div>
    );
  }

  if (autoLockedLabel) {
    return (
      <div className="mt-3 rounded-lg border border-[#C3DFD2] bg-[#EDF5F1] px-3 py-2.5 text-xs text-[#16533F]">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <span className="font-bold text-[#1A1917]">{stageTitle}</span>
          <span className="inline-flex items-center gap-1 rounded-full bg-[#1E6B52] px-2.5 py-0.5 text-[11px] font-bold text-white">
            <span>{autoLockedLabel}</span>
          </span>
        </div>
      </div>
    );
  }

  const options = [
    {
      id: "SETUJU",
      label: stage === "pre_render" ? "Setuju Saja" : "Setuju",
      active: "border-[#1E6B52] bg-[#1E6B52] text-white",
      idle: "border-[#1E6B52] text-[#1E6B52] hover:bg-[#EDF5F1]",
    },
    { id: "PERLU PENYESUAIAN", label: "Perlu Penyesuaian", active: "border-[#92400E] bg-[#92400E] text-white", idle: "border-[#92400E] text-[#92400E] hover:bg-[#FEF3C7]" },
    { id: "TIDAK SETUJU", label: "Tidak Setuju", active: "border-[#991B1B] bg-[#991B1B] text-white", idle: "border-[#991B1B] text-[#991B1B] hover:bg-[#FEE2E2]" },
  ];

  async function handleApproveAndRenderNow() {
    if (renderNowBusy || busy) return;
    setRenderNowBusy(true);
    setErr("");
    setStatusNote("Mengirim persetujuan SETUJU ke bridge...");
    try {
      const decRes = await onDecide(m, "SETUJU", "Disetujui & langsung render via Flow Studio");
      if (!decRes?.ok) {
        setErr(decRes?.error || "Gagal mengirim keputusan SETUJU.");
        setStatusNote("");
        return;
      }

      const targetTid = taskId || resolveTaskIdFromMessage(m.task_id, m.body);
      markFlowRenderTriggered(targetTid);

      const draftMsg = findLatestEksekusiDraft(allMessages, targetTid);
      if (!draftMsg) {
        const warnMsg = "Persetujuan SETUJU tersimpan, namun draf Eksekusi belum ditemukan di ruang ini untuk langsung dirender.";
        setStatusNote(warnMsg);
        window.dispatchEvent(
          new CustomEvent("mcl:toast", {
            detail: { title: `SETUJU Tersimpan (#${targetTid})`, desc: warnMsg, projectId: targetTid },
          })
        );
        return;
      }

      setStatusNote("Memicu Flow Studio (:8766/render-pipeline)...");
      const flRes = await triggerFlowStudioPipeline({
        taskId: targetTid,
        rawDraft: draftMsg.body,
        projectType,
      });
      if (flRes.ok) {
        setStatusNote("Disetujui & Render Flow Studio sedang berjalan.");
        window.dispatchEvent(
          new CustomEvent("mcl:toast", {
            detail: {
              title: `Setuju & Render Jalan (#${targetTid})`,
              desc: flRes.message || "Pipeline Drive & Flow Studio (:8766) mulai merender.",
              projectId: targetTid,
            },
          })
        );
      } else {
        setErr(flRes.error || "SETUJU tersimpan, tetapi Flow Studio (:8766) gagal dihubungi.");
        setStatusNote("");
      }
    } finally {
      setRenderNowBusy(false);
    }
  }

  async function submit() {
    if (!choice) return;
    if (choice === "PERLU PENYESUAIAN" && !note.trim()) {
      setErr("Tulis catatan penyesuaian dulu.");
      return;
    }
    setBusy(true);
    setErr("");
    const res = await onDecide(m, choice, note.trim());
    setBusy(false);
    if (!res.ok) setErr(res.error);
  }

  const targetTidForPicker = taskId || resolveTaskIdFromMessage(m.task_id, m.body);
  const pickerData =
    stage === "pre_render" && projectType === "affiliate"
      ? extractSelectedProductGallery(allMessages, targetTidForPicker, m.body)
      : { productTitle: "", galleryImages: [] };

  return (
    <div className="mt-3 rounded-lg border border-[#D97706] bg-[#FFFBEB] p-3">
      <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
        <p className="text-xs font-bold text-[#78350F]">{stageTitle}</p>
        <span className="rounded-full bg-[#FEF3C7] px-2 py-0.5 text-[10px] font-semibold text-[#92400E]">
          Keputusan {OWNER_DISPLAY_NAME}
        </span>
      </div>
      {pickerData.galleryImages.length > 0 && (
        <div className="mb-2.5">
          <ProductPhotoPicker
            taskId={targetTidForPicker}
            galleryImages={pickerData.galleryImages}
            productTitle={pickerData.productTitle}
          />
        </div>
      )}
      <div className="flex flex-wrap gap-2">
        {stage === "pre_render" && (
          <button
            type="button"
            disabled={renderNowBusy || busy}
            onClick={handleApproveAndRenderNow}
            className="inline-flex min-h-9 items-center gap-1.5 rounded-md bg-[#1E6B52] px-3.5 py-1.5 text-xs font-bold text-white shadow-xs transition-colors hover:bg-[#16533F] disabled:opacity-60"
          >
            <Clapperboard className="h-3.5 w-3.5" />
            <span>{renderNowBusy ? "Menyetujui & Memicu Render..." : "Setuju & Render Sekarang"}</span>
          </button>
        )}
        {options.map((o) => (
          <button
            key={o.id}
            type="button"
            disabled={renderNowBusy}
            aria-pressed={choice === o.id}
            onClick={() => {
              setChoice(o.id);
              setErr("");
            }}
            className={`min-h-9 rounded-md border px-3 py-1.5 text-xs font-semibold transition-colors disabled:opacity-60 ${
              choice === o.id ? o.active : `bg-white ${o.idle}`
            }`}
          >
            {o.label}
          </button>
        ))}
      </div>
      {statusNote && (
        <p className="mt-2 text-xs font-medium text-[#16533F]">{statusNote}</p>
      )}
      {!choice && err && (
        <p role="alert" className="mt-2 text-xs font-medium text-[#991B1B]">{err}</p>
      )}

      {choice && (
        <div className="mt-2.5">
          <label htmlFor={`note-${m.id}`} className="mb-1 block text-[11px] font-semibold text-[#5E5A53]">
            Catatan {choice === "PERLU PENYESUAIAN" ? "(wajib)" : "(opsional)"}
          </label>
          <textarea
            id={`note-${m.id}`}
            rows={2}
            value={note}
            onChange={(e) => setNote(e.target.value)}
            placeholder="Contoh: ganti hook jadi versi ke-2, hapus klaim harga."
            className="w-full rounded-md border border-[#CFCBC2] bg-white px-2.5 py-2 text-xs"
          />
          <div className="mt-2 flex flex-wrap items-center gap-2">
            <button
              type="button"
              disabled={busy}
              onClick={submit}
              className="min-h-9 rounded-md bg-[#1A1917] px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-[#33312D] disabled:opacity-50"
            >
              {busy ? "Mengirim..." : "Kirim Keputusan"}
            </button>
            {err && (
              <span role="alert" className="text-xs text-[#991B1B]">
                {err}
              </span>
            )}
          </div>
        </div>
      )}
    </div>
  );
}

function FormattedTextWithPromptBlocks({ text }) {
  const [copiedIdx, setCopiedIdx] = useState(null);
  if (!text) return null;

  const parts = [];
  const regex = /```([a-zA-Z0-9_-]*)\n?([\s\S]*?)```/g;
  let lastIndex = 0;
  let match;
  while ((match = regex.exec(text)) !== null) {
    if (match.index > lastIndex) {
      parts.push({ type: "text", content: text.slice(lastIndex, match.index) });
    }
    parts.push({ type: "code", lang: match[1] || "prompt", content: (match[2] || "").trim() });
    lastIndex = regex.lastIndex;
  }
  if (lastIndex < text.length) {
    parts.push({ type: "text", content: text.slice(lastIndex) });
  }

  if (parts.length === 1 && parts[0].type === "text") {
    return (
      <p className="whitespace-pre-wrap break-words text-sm leading-relaxed text-[#1A1917]">
        {text}
      </p>
    );
  }

  async function copyPrompt(idx, val) {
    try {
      await navigator.clipboard.writeText(val);
      setCopiedIdx(idx);
      setTimeout(() => setCopiedIdx((cur) => (cur === idx ? null : cur)), 2000);
    } catch {
      // Ignore clipboard failure
    }
  }

  return (
    <div className="space-y-2.5">
      {parts.map((part, idx) => {
        if (part.type === "text") {
          const trimmed = part.content.replace(/^\n+|\n+$/g, "");
          if (!trimmed) return null;
          return (
            <p
              key={idx}
              className="whitespace-pre-wrap break-words text-sm leading-relaxed text-[#1A1917]"
            >
              {trimmed}
            </p>
          );
        }
        return (
          <div
            key={idx}
            className="overflow-hidden rounded-xl border border-[#CFCBC2] bg-[#FAF9F6]"
          >
            <div className="flex items-center justify-between gap-2 border-b border-[#E4E1DA] bg-[#F1EFE9] px-3 py-1.5">
              <span className="font-mono text-[11px] font-semibold uppercase text-[#5E5A53]">
                {/FLOW MODE|CLIP PART/i.test(part.content)
                  ? "Prompt Google Flow"
                  : /storyboard|panel/i.test(part.content)
                    ? "Prompt Storyboard Gemini"
                    : `Prompt (${part.lang})`}
              </span>
              <button
                type="button"
                onClick={() => copyPrompt(idx, part.content)}
                className="inline-flex items-center gap-1 rounded-md border border-[#C3DFD2] bg-white px-2.5 py-0.5 text-[11px] font-semibold text-[#1E6B52] hover:bg-[#EDF5F1]"
              >
                {copiedIdx === idx ? <Check className="h-3 w-3" /> : <Copy className="h-3 w-3" />}
                <span>{copiedIdx === idx ? "Prompt Tersalin" : "Salin Prompt"}</span>
              </button>
            </div>
            <pre className="max-h-72 overflow-auto whitespace-pre-wrap break-words p-3 font-mono text-xs leading-relaxed text-[#1A1917]">
              {part.content}
            </pre>
          </div>
        );
      })}
    </div>
  );
}

function ProposalActions({ m, allMessages, decision, onProposal, onOpenProject }) {
  const meta = parseProposalMetadata(m, allMessages);
  const [selectedType, setSelectedType] = useState(meta.projectType || "affiliate");
  const [busy, setBusy] = useState(false);

  if (decision) {
    const movedMatch = (decision.body || "").match(/LANJUT JADI TASK\s+([A-Za-z0-9_-]+)/i);
    const movedTaskId = movedMatch ? movedMatch[1] : null;
    return (
      <div className="mt-3 flex flex-wrap items-center justify-between gap-2 rounded-lg border border-[#C3DFD2] bg-[#EDF5F1] px-3 py-2 text-xs text-[#16533F]">
        <span>
          Keputusan {OWNER_DISPLAY_NAME}: <strong>{decisionLabel(decision)}</strong>
          {movedTaskId ? ` (Dipindahkan ke #${movedTaskId})` : ""}
        </span>
        {movedTaskId && onOpenProject && (
          <button
            type="button"
            onClick={() => onOpenProject(movedTaskId)}
            className="inline-flex items-center gap-1 rounded-md bg-[#1E6B52] px-2.5 py-1 text-[11px] font-semibold text-white hover:bg-[#16533F]"
          >
            <span>Buka #{movedTaskId}</span>
            <ArrowRight className="h-3 w-3" />
          </button>
        )}
      </div>
    );
  }

  const chosenFolder = PROJECT_FOLDERS.find((f) => f.id === selectedType) || PROJECT_FOLDERS[0];

  async function handleRun(action) {
    setBusy(true);
    try {
      await onProposal(m, action, selectedType);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="mt-3 space-y-2.5 rounded-xl border border-[#C3DFD2] bg-[#F4F9F6] p-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="inline-flex items-center gap-1.5 text-xs font-bold text-[#16533F]">
          <Lightbulb className="h-3.5 w-3.5" />
          <span>Usulan Ruang Produksi Baru</span>
        </p>
        <span className="inline-flex items-center gap-1 rounded-full bg-[#1E6B52] px-2.5 py-0.5 text-[10px] font-bold text-white">
          <FolderKanban className="h-3 w-3" />
          <span>Folder: {chosenFolder.label}</span>
        </span>
      </div>

      <div className="space-y-1 rounded-lg border border-[#DCECE3] bg-white p-2.5 text-[11px] text-[#33312D]">
        <p>
          <strong>Target Monetisasi:</strong> {meta.monetizationModel}
        </p>
        <p>
          <strong>Ringkasan Konteks:</strong> {meta.contextSummary}
        </p>
      </div>

      <div className="flex flex-wrap items-center gap-1.5">
        <span className="text-[11px] font-semibold text-[#5E5A53]">Folder Tujuan:</span>
        {PROJECT_FOLDERS.map((f) => (
          <button
            key={f.id}
            type="button"
            onClick={() => setSelectedType(f.id)}
            className={`rounded-md border px-2 py-0.5 text-[11px] font-semibold transition-colors ${
              selectedType === f.id
                ? "border-[#1E6B52] bg-[#1E6B52] text-white"
                : "border-[#CFCBC2] bg-white text-[#5E5A53] hover:bg-[#EDF5F1]"
            }`}
          >
            {f.label}
          </button>
        ))}
      </div>

      <div className="flex flex-wrap gap-2 pt-0.5">
        <button
          type="button"
          disabled={busy}
          onClick={() => handleRun("lanjut")}
          className="min-h-9 rounded-md bg-[#1E6B52] px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-[#16533F] disabled:opacity-60"
        >
          {busy ? "Membuat Ruang #PROJECT..." : `Lanjut Jadikan Task (${chosenFolder.shortLabel})`}
        </button>
        <button
          type="button"
          disabled={busy}
          onClick={() => handleRun("tolak")}
          className="min-h-9 rounded-md border border-[#CFCBC2] bg-white px-3 py-1.5 text-xs font-semibold text-[#1A1917] hover:bg-[#F1EFE9] disabled:opacity-60"
        >
          Cukup Obrolan
        </button>
      </div>
    </div>
  );
}

export default function MessageBubble({
  m,
  allMessages,
  reactions,
  expanded,
  onToggleExpand,
  copied,
  projectType = "affiliate",
  videoAuditState = "",
  onCopy,
  onReact,
  onDecideApproval,
  onProposalDecision,
  onOpenProject,
  onPreviewImage,
}) {
  const [flowState, setFlowState] = useState({ busy: false, note: "", err: "" });
  const isOwner = m.sender === "Owner";
  const isAlert = isApprovalMessage(m);
  const isDone = isDoneMessage(m);
  const isUgc = isUgcDraftMessage(m);
  const rawTrimmed = (m.body || "").trim();
  const structured = extractStructuredMessage(m);
  const isGeneralTask = !m.task_id || String(m.task_id).trim().toLowerCase() === "general";
  const isScoutResult = /^\[HASIL-(SHOPEE|URL)\b/i.test(rawTrimmed);
  const isScoutError =
    /SHOPEE_SCOUT_ERROR|TIKTOK_SCOUT_ERROR/i.test(rawTrimmed) ||
    structured.meta?.stage === "SCOUT_ERROR" ||
    structured.meta?.stage === "captcha_blocked";
  const isTikTokTrendReady =
    /TIKTOK_TREND_READY/i.test(rawTrimmed) ||
    Array.isArray(structured.meta?.references);
  const tiktokTrendRefs = isTikTokTrendReady && Array.isArray(structured.meta?.references)
    ? structured.meta.references
    : [];
  const isCandidatesReady =
    /SHOPEE_CANDIDATES_READY|SHOPEE_SCOUT_CANDIDATES/i.test(rawTrimmed) ||
    Array.isArray(structured.meta?.candidates);
  const isEnrichedReady =
    /SHOPEE_ENRICHED_FOR_EKSEKUSI|SHOPEE_PRODUCT_ENRICHED/i.test(rawTrimmed) ||
    Array.isArray(structured.meta?.products);
  const isFlowRenderReady = /FLOW_RENDER_READY/i.test(rawTrimmed);
  const isFlowRenderIncomplete =
    /FLOW_RENDER_INCOMPLETE/i.test(rawTrimmed) || structured.meta?.stage === "incomplete";
  const isFlowVisualReady = /FLOW_VISUAL_ASSETS_READY/i.test(rawTrimmed) || structured.meta?.stage === "visual_board_ready";
  const isFlowVideoQa = /FLOW_VIDEO_QA_CHECK/i.test(rawTrimmed);
  let failedStageName = String(structured.meta?.failed_stage || "").trim().toLowerCase();
  if (isFlowRenderIncomplete && !failedStageName) {
    const fsMatch = rawTrimmed.match(/Failed stage:\s*(product_set|storyboard|first_frame|video)/i);
    if (fsMatch) {
      failedStageName = fsMatch[1].toLowerCase();
    } else if (/02_storyboard/i.test(rawTrimmed)) {
      failedStageName = "storyboard";
    } else if (/03_first_frame/i.test(rawTrimmed)) {
      failedStageName = "first_frame";
    } else if (/04_video/i.test(rawTrimmed)) {
      failedStageName = "video";
    } else if (/01_product_set/i.test(rawTrimmed)) {
      failedStageName = "product_set";
    }
  }
  const hasFlowPrompts = /PROMPT GEMINI|PROMPT GOOGLE FLOW|FLOW MODE:|BAGIAN\s*2|BAGIAN\s*3/i.test(rawTrimmed);
  const showUgcBar = isUgc || (m.sender === "Eksekusi" && hasFlowPrompts);
  const resolvedTaskId = resolveTaskIdFromMessage(m.task_id, m.body);
  const isScoutTrigger =
    /\[CEK-SHOPEE:\s*[^\]]+\]/i.test(rawTrimmed) ||
    /^\[(RUN_SHOPEE_SCOUT|QA_APPROVED_PRODUCTS)\]/i.test(rawTrimmed);

  async function handleSendToFlow() {
    setFlowState({ busy: true, note: "", err: "" });
    const res = await triggerFlowStudioPipeline({
      taskId: resolvedTaskId,
      rawDraft: m.body,
      projectType,
    });
    if (res.ok) {
      markFlowRenderTriggered(resolvedTaskId);
      setFlowState({ busy: false, note: res.message, err: "" });
    } else {
      setFlowState({ busy: false, note: "", err: res.error || "Gagal memicu Flow Studio." });
    }
  }
  const parsed = parseAttachments(cleanBody(structured.cleanText));
  const isLong = parsed.text.length > LONG_MSG_LIMIT;
  const shownText = isLong && !expanded ? `${parsed.text.slice(0, LONG_MSG_LIMIT)}...` : parsed.text;
  const rawProductList =
    isCandidatesReady || isEnrichedReady
      ? structured.meta?.products || structured.meta?.candidates || []
      : [];
  const productItems = Array.isArray(rawProductList) ? rawProductList : [];
  const showRenderAssets = isFlowRenderReady || isFlowVisualReady || isFlowVideoQa;
  const agentAvatar = ROLE_AVATARS[m.sender];
  const showApproval = isOwnerApprovalRequest(m);
  const showProposal = isProposalMessage(m);
  const decision = showApproval || showProposal ? findDecision(allMessages, m.id) : null;

  let approvalStage = "pre_render";
  let autoLockedLabel = "";
  if (showApproval) {
    const roomMsgs = resolvedTaskId
      ? (allMessages || []).filter((rm) => String(rm.task_id || "").trim() === resolvedTaskId)
      : [];
    const firstVideoMsg = roomMsgs.find((rm) => {
      const rb = String(rm.body || "");
      const rmeta = rm.metadata && typeof rm.metadata === "object" ? rm.metadata : null;
      return (
        (/FLOW_RENDER_READY/i.test(rb) && (!rmeta || rmeta.video_saved !== false)) ||
        /FLOW_VIDEO_QA_CHECK/i.test(rb)
      );
    });
    const firstVideoId = firstVideoMsg ? firstVideoMsg.id : 0;
    const isPostRender =
      (firstVideoId > 0 && m.id > firstVideoId) ||
      /video\s+final|04_video\.mp4|FLOW_VIDEO_QA_CHECK|siap\s+publish/i.test(rawTrimmed);
    approvalStage = isPostRender ? "final_publish" : "pre_render";

    if (!decision) {
      const sameStageApproved = roomMsgs.some((rm) => {
        if (rm.sender !== "Owner") return false;
        const rb = String(rm.body || "");
        if (!/\[KEPUTUSAN:/i.test(rb) || !/\bSETUJU\b/i.test(rb)) return false;
        if (/TIDAK\s+SETUJU|PERLU\s+PENYESUAIAN/i.test(rb)) return false;
        return isPostRender ? firstVideoId > 0 && rm.id > firstVideoId : firstVideoId === 0 || rm.id < firstVideoId;
      });
      if (sameStageApproved) {
        autoLockedLabel = "Sudah Disetujui ✓";
      } else if (!isPostRender) {
        const flowStarted =
          firstVideoId > 0 ||
          isFlowRenderTriggeredForTask(resolvedTaskId) ||
          roomMsgs.some((rm) => /\[RUN_FLOW_RENDER:|FLOW_VISUAL_ASSETS_READY/i.test(String(rm.body || "")));
        if (flowStarted) {
          autoLockedLabel = "Render Sudah Berjalan ✓";
        }
      }
    }
  }

  const pick = isOwner ? null : (emoji, mine) => onReact(m, emoji, mine);

  const body = (
    <>
      {shownText && <FormattedTextWithPromptBlocks text={shownText} />}
      {isLong && (
        <button
          type="button"
          onClick={() => onToggleExpand(m.id)}
          className="mt-2 inline-flex items-center gap-1 text-xs font-semibold text-[#1E6B52] hover:underline"
        >
          {expanded ? (
            <>
              <ChevronUp className="h-3.5 w-3.5" />
              <span>Ringkas pesan</span>
            </>
          ) : (
            <>
              <ChevronDown className="h-3.5 w-3.5" />
              <span>Baca selengkapnya ({parsed.text.length} karakter)</span>
            </>
          )}
        </button>
      )}
      {parsed.attachments.length > 0 && <AttachmentList items={parsed.attachments} />}
      {productItems.length > 0 && (
        <ProductCardsGrid
          items={productItems}
          isEnriched={isEnrichedReady}
          isGeneralRoom={isGeneralTask}
        />
      )}
      {showRenderAssets && (
        <RenderAssetsGrid
          meta={structured.meta}
          taskId={resolvedTaskId}
          rawBody={m.body}
          onPreviewImage={onPreviewImage}
        />
      )}
      {isFlowVisualReady && resolvedTaskId && (
        <PartialRegenerateBar
          taskId={resolvedTaskId}
          allMessages={allMessages}
          projectType={projectType}
        />
      )}
      {isFlowRenderIncomplete && resolvedTaskId && failedStageName && (
        <RetryFailedStageBar
          taskId={resolvedTaskId}
          failedStage={failedStageName}
          allMessages={allMessages}
          projectType={projectType}
        />
      )}
      {tiktokTrendRefs.length > 0 && (
        <div className="mt-2.5 grid grid-cols-1 gap-2.5 sm:grid-cols-2">
          {tiktokTrendRefs.map((ref, idx) => {
            const dna = ref?.visual_dna && typeof ref.visual_dna === "object" ? ref.visual_dna : {};
            const cues = Array.isArray(ref?.anti_animation_cues) ? ref.anti_animation_cues : [];
            return (
              <div
                key={ref?.video_id || idx}
                className="flex gap-2.5 rounded-xl border border-[#F59E0B]/40 bg-[#FFFDF7] p-2.5"
              >
                {(ref?.thumb_url || ref?.contact_sheet_url) && (
                  <button
                    type="button"
                    onClick={() =>
                      onPreviewImage &&
                      onPreviewImage({
                        url: ref.contact_sheet_url || ref.thumb_url,
                        title: `TikTok Contact Sheet — ${ref.keyword || ref.video_id}`,
                      })
                    }
                    className="relative h-24 w-16 shrink-0 overflow-hidden rounded-lg border border-[#E4E1DA] bg-black"
                  >
                    <img
                      src={ref.thumb_url || ref.contact_sheet_url}
                      alt={ref.keyword || "TikTok Ref"}
                      className="h-full w-full object-cover"
                    />
                    <span className="absolute inset-x-0 bottom-0 bg-black/70 py-0.5 text-center text-[9px] font-bold text-white">
                      3x3 Grid
                    </span>
                  </button>
                )}
                <div className="min-w-0 flex-1 text-[11px] text-[#33312D]">
                  <div className="flex flex-wrap items-center gap-1">
                    <span className="rounded bg-[#FEF3C7] px-1.5 py-0.5 text-[10px] font-bold text-[#92400E]">
                      {ref?.views_text || "Viral"}
                    </span>
                    {ref?.author && (
                      <span className="truncate font-semibold text-[#1A1917]">@{ref.author}</span>
                    )}
                  </div>
                  {dna.camera_lens_feel && (
                    <p className="mt-1 line-clamp-2">
                      <strong>Lensa:</strong> {dna.camera_lens_feel}
                    </p>
                  )}
                  {dna.viral_hook_0_3s && (
                    <p className="mt-0.5 line-clamp-2">
                      <strong>Hook 0-3s:</strong> {dna.viral_hook_0_3s}
                    </p>
                  )}
                  {cues.length > 0 && (
                    <p className="mt-0.5 line-clamp-2 text-[10px] text-[#5E5A53]">
                      <strong>Anti-Animasi:</strong> {cues.slice(0, 2).join(" • ")}
                    </p>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      )}
      {structured.rawJsonText && (
        <details className="mt-2.5 rounded-lg border border-[#E4E1DA] bg-[#F7F6F2] px-2.5 py-1.5">
          <summary className="flex cursor-pointer items-center gap-1.5 text-[11px] font-semibold text-[#5E5A53] hover:text-[#1A1917]">
            <Code2 className="h-3.5 w-3.5 text-[#1E6B52]" />
            <span>Lihat Data JSON (Teknis)</span>
          </summary>
          <pre className="mt-2 max-h-60 overflow-auto whitespace-pre-wrap break-all rounded bg-white p-2 font-mono text-[10px] leading-relaxed text-[#33312D]">
            {structured.rawJsonText}
          </pre>
        </details>
      )}
      {showApproval && (
        <ApprovalActions
          m={m}
          decision={decision}
          onDecide={onDecideApproval}
          stage={approvalStage}
          autoLockedLabel={autoLockedLabel}
          allMessages={allMessages}
          taskId={resolvedTaskId}
          projectType={projectType}
        />
      )}
      {showProposal && (
        <ProposalActions
          m={m}
          allMessages={allMessages}
          decision={decision}
          onProposal={onProposalDecision}
          onOpenProject={onOpenProject}
        />
      )}
      <ReactionRow reactions={reactions} onPick={pick} side={isOwner ? "left" : "right"} />
    </>
  );

  if (isOwner) {
    return (
      <div className="flex items-start justify-start gap-3">
        <div
          aria-hidden="true"
          className="mt-0.5 flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-[#1E6B52] font-mono text-xs font-bold text-white"
        >
          BT
        </div>
        <article className="max-w-[85%] rounded-2xl rounded-tl-xs border border-[#B8D9C9] bg-[#EBF4EF] px-4 py-3 sm:max-w-[72%]">
          <div className="mb-1.5 flex flex-wrap items-center gap-2 text-xs">
            <span className="font-bold text-[#16533F]">{OWNER_DISPLAY_NAME}</span>
            <span className="text-[#5E5A53]">
              ke <strong className="font-semibold">{formatDisplayName(m.recipient)}</strong>
            </span>
            <span className="font-mono text-[11px] text-[#5E5A53]">
              {"\u2022"} #{m.id} {"\u2022"} {formatDateTimeWIB(m.created_at)}
            </span>
            {(isScoutResult || isScoutTrigger) && (
              <span className="rounded-full bg-[#1E6B52] px-2 py-0.5 text-[10px] font-semibold text-white">
                {isScoutTrigger ? "Trigger Scout" : "Hasil RnD Scout"}
              </span>
            )}
          </div>
          {body}
        </article>
      </div>
    );
  }

  return (
    <div className="flex items-start justify-end gap-3">
      <article
        className={`max-w-[85%] rounded-2xl rounded-tr-xs border px-4 py-3.5 sm:max-w-[74%] ${
          isScoutError
            ? "border-[#D97706] bg-[#FFFBEB]"
            : isAlert
              ? "border-[#D97706] bg-[#FFFDF7]"
              : "border-[#E4E1DA] bg-white"
        }`}
      >
        {showUgcBar && (
          <div className="mb-2.5 space-y-1.5 rounded-lg border border-[#E4E1DA] bg-[#F7F6F2] px-3 py-1.5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="inline-flex items-center gap-1.5 text-[11px] font-semibold text-[#1E6B52]">
                <Film className="h-3.5 w-3.5" />
                <span>Draf Naskah &amp; Storyboard UGC</span>
              </span>
              <div className="flex flex-wrap items-center gap-1.5">
                {hasFlowPrompts && (
                  <button
                    type="button"
                    disabled={flowState.busy}
                    onClick={handleSendToFlow}
                    className="inline-flex items-center gap-1 rounded bg-[#1E6B52] px-2.5 py-0.5 text-[11px] font-semibold text-white hover:bg-[#16533F] disabled:opacity-60"
                  >
                    <Clapperboard className="h-3 w-3" />
                    <span>{flowState.busy ? "Mengirim..." : "Kirim ke Flow Studio"}</span>
                  </button>
                )}
                <button
                  type="button"
                  onClick={() => onCopy(m.id, m.body)}
                  className="inline-flex items-center gap-1 rounded border border-[#CFCBC2] bg-white px-2 py-0.5 text-[11px] font-medium text-[#1A1917] hover:bg-[#F1EFE9]"
                >
                  <Copy className="h-3 w-3" />
                  <span>{copied ? "Tersalin!" : "Salin Naskah"}</span>
                </button>
              </div>
            </div>
            {flowState.note && (
              <p className="text-[11px] font-medium text-[#16533F]">{flowState.note}</p>
            )}
            {flowState.err && (
              <p className="text-[11px] font-medium text-[#991B1B]">{flowState.err}</p>
            )}
          </div>
        )}

        <div className="mb-1.5 flex flex-wrap items-center justify-between gap-2 text-xs">
          <div className="flex flex-wrap items-center gap-2">
            <span className="rounded bg-[#F1EFE9] px-2 py-0.5 font-semibold text-[#1A1917]">
              {formatDisplayName(m.sender)}
            </span>
            <span className="text-[#5E5A53]">
              ke <strong className="font-semibold">{formatDisplayName(m.recipient)}</strong>
            </span>
            <span className="font-mono text-[11px] text-[#7A756C]">
              {"\u2022"} #{m.id} {"\u2022"} {formatDateTimeWIB(m.created_at)}
            </span>
          </div>
          <div className="flex items-center gap-1.5">
            {isScoutError && (
              <span className="rounded-full bg-[#FEF3C7] px-2.5 py-0.5 text-[11px] font-semibold text-[#92400E]">
                Kendala Shopee Scout
              </span>
            )}
            {isCandidatesReady && (
              <span className="rounded-full bg-[#EDF5F1] px-2.5 py-0.5 text-[11px] font-semibold text-[#1E6B52]">
                {isGeneralTask ? "Riset Shopee (#general)" : "Kandidat Shopee Siap"}
              </span>
            )}
            {isEnrichedReady && (
              <span className="rounded-full bg-[#EDF5F1] px-2.5 py-0.5 text-[11px] font-semibold text-[#1E6B52]">
                Detail Siap Eksekusi
              </span>
            )}
            {isFlowVisualReady && (
              <span className="rounded-full bg-[#EDF5F1] px-2.5 py-0.5 text-[11px] font-semibold text-[#1E6B52]">
                Visual Board &amp; Aset Siap
              </span>
            )}
            {isFlowRenderReady && (
              <span
                className={`rounded-full px-2.5 py-0.5 text-[11px] font-semibold ${
                  videoAuditState === "revision_needed"
                    ? "bg-[#FEE2E2] text-[#991B1B]"
                    : videoAuditState === "awaiting_audit"
                      ? "bg-[#FEF3C7] text-[#92400E]"
                      : "bg-[#EDF5F1] text-[#1E6B52]"
                }`}
              >
                {videoAuditState === "revision_needed"
                  ? "⚠️ Perlu Revisi Audit"
                  : videoAuditState === "awaiting_audit"
                    ? "⏳ Pratinjau Video — Menunggu Audit Final QA"
                    : "Render Flow Selesai"}
              </span>
            )}
            {isFlowRenderIncomplete && (
              <span className="rounded-full bg-[#FEF3C7] px-2.5 py-0.5 text-[11px] font-semibold text-[#92400E]">
                Render Belum Lengkap
              </span>
            )}
            {isFlowVideoQa && (
              <span className="rounded-full bg-[#FEF3C7] px-2.5 py-0.5 text-[11px] font-semibold text-[#78350F]">
                Audit Visual Video
              </span>
            )}
            {isDone && (
              <span className="rounded-full bg-[#EDF5F1] px-2.5 py-0.5 text-[11px] font-semibold text-[#1E6B52]">
                QA Lolos
              </span>
            )}
            {isAlert && !decision && !autoLockedLabel && (
              <span className="rounded-full bg-[#FEF3C7] px-2.5 py-0.5 text-[11px] font-semibold text-[#78350F]">
                {approvalStage === "final_publish" ? "Approval 2: Publish" : "Approval 1: Render"}
              </span>
            )}
          </div>
        </div>
        {body}
      </article>

      <div className="mt-0.5 h-10 w-10 shrink-0 overflow-hidden rounded-full border border-[#E4E1DA] bg-white">
        {agentAvatar ? (
          <img src={agentAvatar} alt={`Avatar ${m.sender}`} width={40} height={40} className="h-full w-full object-cover" />
        ) : (
          <div className="flex h-full w-full items-center justify-center bg-[#F1EFE9] font-mono text-xs font-bold text-[#1A1917]">
            {m.sender.slice(0, 2).toUpperCase()}
          </div>
        )}
      </div>
    </div>
  );
}

export function PublishKitCard({ kit, allMessages = [], projectType = "affiliate", onRefresh }) {
  const [showSafeZone, setShowSafeZone] = useState(false);
  const [copiedKey, setCopiedKey] = useState("");
  const [dlBusy, setDlBusy] = useState(false);
  const [pubBusy, setPubBusy] = useState(false);
  const [published, setPublished] = useState(Boolean(kit?.isPublished));
  const [videoErr, setVideoErr] = useState(false);

  if (!kit || !kit.videoUrl) return null;

  async function copyText(key, text) {
    if (!text) return;
    try {
      await navigator.clipboard.writeText(text);
      setCopiedKey(key);
      setTimeout(() => setCopiedKey((cur) => (cur === key ? "" : cur)), 2200);
    } catch {
      // ignore clipboard errors
    }
  }

  async function handleDownloadMp4() {
    setDlBusy(true);
    await downloadFileViaBlob(kit.videoUrl, `${kit.taskId}_04_video.mp4`);
    setDlBusy(false);
  }

  async function handleTogglePublished() {
    if (pubBusy) return;
    setPubBusy(true);
    const nextVal = !published;
    try {
      const res = await markProjectPublished(kit.taskId, nextVal);
      if (res.ok) {
        setPublished(nextVal);
        window.dispatchEvent(
          new CustomEvent("mcl:toast", {
            detail: {
              title: nextVal ? `Ditandai Sudah Publish (#${kit.taskId})` : `Status Publish Dibatalkan (#${kit.taskId})`,
              desc: nextVal
                ? "Status tayang tersimpan untuk proyek ini."
                : "Proyek kembali ke status siap posting.",
              projectId: kit.taskId,
            },
          })
        );
        if (onRefresh) onRefresh();
      }
    } finally {
      setPubBusy(false);
    }
  }

  return (
    <section
      aria-label="Kartu Siap Posting Publish Kit"
      className="mx-auto mt-4 w-full max-w-4xl overflow-hidden rounded-2xl border-2 border-[#1E6B52]/40 bg-white shadow-sm"
    >
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#DCECE3] bg-[#EDF5F1] px-4 py-3">
        <div className="flex min-w-0 items-center gap-2">
          <CheckCircle2 className="h-4.5 w-4.5 shrink-0 text-[#1E6B52]" />
          <div className="min-w-0">
            <p className="text-[11px] font-extrabold uppercase tracking-wider text-[#16533F]">
              {published ? "Sudah Publish ✓ • Publish Kit" : "Siap Posting • Publish Kit"}
            </p>
            <h3 className="truncate text-sm font-bold text-[#1A1917]">{kit.productName}</h3>
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-1.5">
          {kit.formatAudio && kit.formatAudio !== "-" && (
            <span className="inline-flex items-center gap-1 rounded-full bg-white px-2.5 py-0.5 font-mono text-[10px] font-bold text-[#16533F] ring-1 ring-[#C3DFD2]">
              <Volume2 className="h-3 w-3" />
              <span>{kit.formatAudio}</span>
            </span>
          )}
          <span className="rounded-full bg-[#1E6B52] px-2.5 py-0.5 font-mono text-[11px] font-bold text-white">
            {kit.priceText}
          </span>
        </div>
      </div>

      {/* Body: Left Video 9:16 + Safe-Zone, Right Copy & Publish Controls */}
      <div className="grid grid-cols-1 gap-5 p-4 md:grid-cols-[260px_1fr] md:p-5">
        {/* Left: 9:16 Video Player + Safe-Zone Overlay */}
        <div className="flex flex-col items-center">
          <div className="relative w-full max-w-[260px] overflow-hidden rounded-xl border border-[#E4E1DA] bg-black shadow-xs">
            {videoErr ? (
              <div className="flex aspect-[9/16] items-center justify-center p-4 text-center text-xs text-[#CFCBC2]">
                Video belum tersedia di cloud (cek folder Drive lokal).
              </div>
            ) : (
              <video
                src={kit.videoUrl}
                controls
                playsInline
                preload="metadata"
                onError={() => setVideoErr(true)}
                className="aspect-[9/16] max-h-[450px] w-full bg-black object-contain"
              />
            )}

            {/* Semi-transparent TikTok / Reels Safe-Zone Overlay */}
            {showSafeZone && !videoErr && (
              <div
                aria-hidden="true"
                className="pointer-events-none absolute inset-0 flex flex-col justify-between"
              >
                {/* Top Navigation Zone */}
                <div className="border-b border-dashed border-amber-400/90 bg-amber-500/20 px-2 py-2 text-center text-[9px] font-bold uppercase tracking-wider text-amber-100">
                  Top UI (Following / For You)
                </div>

                {/* Middle Right Action Icons Zone */}
                <div className="relative flex flex-1 justify-end px-1.5 py-3">
                  <div className="flex w-11 flex-col items-center justify-end gap-2.5 rounded-lg border border-dashed border-rose-400/90 bg-rose-500/25 py-3 text-white">
                    <Heart className="h-4 w-4 opacity-90" />
                    <MessageCircle className="h-4 w-4 opacity-90" />
                    <Bookmark className="h-4 w-4 opacity-90" />
                    <Share2 className="h-4 w-4 opacity-90" />
                    <span className="text-[8px] font-bold">UI</span>
                  </div>
                </div>

                {/* Bottom Caption + Keranjang Kuning Zone */}
                <div className="border-t border-dashed border-rose-400/90 bg-rose-600/30 px-2.5 py-3 text-left text-[9px] font-bold leading-snug text-white">
                  <div className="mb-1 inline-flex items-center gap-1 rounded bg-amber-400/90 px-1.5 py-0.5 text-[8px] font-extrabold text-[#1A1917]">
                    <ShoppingBag className="h-2.5 w-2.5" />
                    <span>Keranjang Kuning</span>
                  </div>
                  <p className="opacity-95">Area Caption &amp; Hashtag — jaga teks/produk di atas garis ini</p>
                </div>
              </div>
            )}
          </div>

          <div className="mt-2.5 flex w-full max-w-[260px] flex-wrap gap-2">
            <button
              type="button"
              onClick={() => setShowSafeZone((v) => !v)}
              aria-pressed={showSafeZone}
              className={`inline-flex min-h-9 flex-1 items-center justify-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-xs font-semibold transition-colors ${
                showSafeZone
                  ? "border-[#D97706] bg-[#FEF3C7] text-[#78350F]"
                  : "border-[#CFCBC2] bg-[#FAF9F6] text-[#1A1917] hover:bg-[#F1EFE9]"
              }`}
            >
              <ShieldCheck className="h-3.5 w-3.5" />
              <span>{showSafeZone ? "Safe-Zone: ON" : "Cek Safe-Zone"}</span>
            </button>
            <button
              type="button"
              disabled={dlBusy || videoErr}
              onClick={handleDownloadMp4}
              className="inline-flex min-h-9 flex-1 items-center justify-center gap-1.5 rounded-lg bg-[#1E6B52] px-2.5 py-1.5 text-xs font-bold text-white hover:bg-[#16533F] disabled:opacity-60"
            >
              <Download className="h-3.5 w-3.5" />
              <span>{dlBusy ? "Unduh..." : "Download MP4"}</span>
            </button>
          </div>
        </div>

        {/* Right: Quick Summary + 1-Click Copy + Shopee & Published Toggle */}
        <div className="flex min-w-0 flex-col justify-between gap-4">
          <div className="space-y-3">
            {/* Ringkasan Cepat */}
            <div className="grid grid-cols-1 gap-2 rounded-xl border border-[#E4E1DA] bg-[#FAF9F6] p-3 text-xs sm:grid-cols-2">
              <div>
                <span className="block text-[10px] font-bold uppercase tracking-wider text-[#7A756C]">
                  Harga Enrichment
                </span>
                <span className="font-mono text-sm font-extrabold text-[#1E6B52]">{kit.priceText}</span>
                <span className="ml-1.5 text-[10px] italic text-[#92400E]">(cek ulang sebelum post)</span>
              </div>
              <div>
                <span className="block text-[10px] font-bold uppercase tracking-wider text-[#7A756C]">
                  Mode Audio
                </span>
                <span className="font-mono text-xs font-bold text-[#1A1917]">{kit.formatAudio}</span>
              </div>
            </div>

            {/* 1-Click Copy Blocks */}
            <div className="space-y-2">
              <p className="text-[11px] font-bold uppercase tracking-wider text-[#5E5A53]">
                Salin 1-Klik dari Draf Eksekusi Terakhir
              </p>

              <div className="flex flex-wrap gap-2">
                <button
                  type="button"
                  disabled={!kit.captionTiktok}
                  onClick={() => copyText("tiktok", kit.captionTiktok)}
                  className="inline-flex min-h-9 items-center gap-1.5 rounded-lg border border-[#1E6B52] bg-[#EDF5F1] px-3 py-1.5 text-xs font-bold text-[#16533F] hover:bg-[#DCEEE4] disabled:cursor-not-allowed disabled:opacity-45"
                >
                  {copiedKey === "tiktok" ? <Check className="h-3.5 w-3.5" /> : <Copy className="h-3.5 w-3.5" />}
                  <span>{copiedKey === "tiktok" ? "Caption TikTok Tersalin ✓" : "Salin Caption TikTok/Shopee"}</span>
                </button>

                {kit.captionReels && (
                  <button
                    type="button"
                    onClick={() => copyText("reels", kit.captionReels)}
                    className="inline-flex min-h-9 items-center gap-1.5 rounded-lg border border-[#CFCBC2] bg-white px-3 py-1.5 text-xs font-semibold text-[#1A1917] hover:bg-[#F1EFE9]"
                  >
                    {copiedKey === "reels" ? <Check className="h-3.5 w-3.5 text-[#1E6B52]" /> : <Copy className="h-3.5 w-3.5" />}
                    <span>{copiedKey === "reels" ? "Caption Reels Tersalin ✓" : "Salin Caption Reels"}</span>
                  </button>
                )}

                {kit.onScreenText && (
                  <button
                    type="button"
                    onClick={() => copyText("screen", kit.onScreenText)}
                    className="inline-flex min-h-9 items-center gap-1.5 rounded-lg border border-[#CFCBC2] bg-white px-3 py-1.5 text-xs font-semibold text-[#1A1917] hover:bg-[#F1EFE9]"
                  >
                    {copiedKey === "screen" ? <Check className="h-3.5 w-3.5 text-[#1E6B52]" /> : <Copy className="h-3.5 w-3.5" />}
                    <span>{copiedKey === "screen" ? "Teks Layar Tersalin ✓" : "Salin Teks Layar"}</span>
                  </button>
                )}
              </div>

              {kit.captionTiktok && (
                <div className="rounded-lg border border-[#E4E1DA] bg-[#FAF9F6] p-2.5 text-xs leading-relaxed text-[#33312D]">
                  <span className="mb-1 block text-[10px] font-bold uppercase text-[#7A756C]">
                    Pratinjau Caption TikTok/Shopee
                  </span>
                  <p className="whitespace-pre-wrap break-words">{kit.captionTiktok}</p>
                </div>
              )}

              {kit.onScreenText && (
                <div className="rounded-lg border border-[#E4E1DA] bg-[#FAF9F6] p-2.5 text-xs leading-relaxed text-[#33312D]">
                  <span className="mb-1 block text-[10px] font-bold uppercase text-[#7A756C]">
                    Teks Layar
                  </span>
                  <p className="whitespace-pre-wrap break-words">{kit.onScreenText}</p>
                </div>
              )}
            </div>
          </div>

          {/* Partial Regenerate 1-Klik */}
          <PartialRegenerateBar
            taskId={kit.taskId}
            allMessages={allMessages}
            projectType={projectType}
          />

          {/* Bottom Actions: Shopee Link + Tandai Sudah Publish */}
          <div className="flex flex-wrap items-center gap-2 border-t border-[#E4E1DA] pt-3">
            {kit.productUrl && (
              <a
                href={kit.productUrl}
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex min-h-10 items-center gap-1.5 rounded-lg border border-[#C3DFD2] bg-white px-3.5 py-2 text-xs font-bold text-[#1E6B52] hover:bg-[#EDF5F1]"
              >
                <ExternalLink className="h-3.5 w-3.5" />
                <span>Buka Produk Shopee</span>
              </a>
            )}
            <button
              type="button"
              disabled={pubBusy}
              onClick={handleTogglePublished}
              className={`inline-flex min-h-10 items-center gap-1.5 rounded-lg px-4 py-2 text-xs font-bold transition-colors disabled:opacity-60 ${
                published
                  ? "border border-[#1E6B52] bg-[#EDF5F1] text-[#16533F] hover:bg-[#DCEEE4]"
                  : "bg-[#1A1917] text-white hover:bg-[#33312D]"
              }`}
            >
              <CheckCircle2 className="h-4 w-4" />
              <span>
                {pubBusy
                  ? "Menyimpan..."
                  : published
                    ? "Sudah Publish ✓ (Klik untuk batal)"
                    : "Tandai Sudah Publish"}
              </span>
            </button>
          </div>
        </div>
      </div>
    </section>
  );
}
