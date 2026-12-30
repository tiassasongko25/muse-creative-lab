import { createClient } from "@supabase/supabase-js";

export const APP_NAME = "Muse Creative Lab";
export const APP_TAGLINE = "Agentic UGC Studio";
export const OWNER_DISPLAY_NAME = "Pak Bos Tias";

export const SUPABASE_URL = "https://ixirwysinvevhhrgcida.supabase.co";
export const SUPABASE_PUBLISHABLE_KEY = "sb_publishable_bQNqWf7LxrgDCiv4yAnnYw_dMSTDPJ_";
export const BRIDGE_URL = `${SUPABASE_URL}/functions/v1/bridge`;
export const LOCAL_SCOUT_URL = "http://127.0.0.1:8765";
export const LOCAL_TIKTOK_URL = "http://127.0.0.1:8768";

export const TOKEN_KEY = "bridge_owner_token";
export const DISMISSED_KEY = "bridge_dismissed_alerts_v3";
export const PUSH_ENABLED_KEY = "bridge_push_enabled_v3";
export const SOUND_ENABLED_KEY = "bridge_sound_enabled_v3";
export const LAST_SEEN_KEY = "bridge_last_seen_v3";
export const UI_PREFS_KEY = "bridge_ui_prefs_v3";
export const STUDIO_CONFIG_KEY = "mcl_studio_config_v4";
export const FOLDER_OVERRIDES_KEY = "mcl_folder_overrides_v1";
export const RENDER_TRIGGERED_TASKS_KEY = "mcl_render_triggered_tasks_v1";
export const PUBLISHED_TASKS_KEY = "mcl_published_tasks_v1";

export function getPublishedTasksSet() {
  try {
    const arr = JSON.parse(localStorage.getItem(PUBLISHED_TASKS_KEY) || "[]");
    return new Set(Array.isArray(arr) ? arr.map((x) => String(x || "").trim()).filter(Boolean) : []);
  } catch {
    return new Set();
  }
}

export function isTaskPublishedLocal(taskId) {
  if (!taskId) return false;
  return getPublishedTasksSet().has(String(taskId).trim());
}

export function setTaskPublishedLocal(taskId, published = true) {
  const clean = String(taskId || "").trim();
  if (!clean) return;
  try {
    const set = getPublishedTasksSet();
    if (published) set.add(clean);
    else set.delete(clean);
    localStorage.setItem(PUBLISHED_TASKS_KEY, JSON.stringify(Array.from(set).slice(-200)));
  } catch {
    // ignore storage errors
  }
}

export function getFlowRenderTriggeredSet() {
  try {
    const arr = JSON.parse(localStorage.getItem(RENDER_TRIGGERED_TASKS_KEY) || "[]");
    return new Set(Array.isArray(arr) ? arr.map((x) => String(x || "").trim()).filter(Boolean) : []);
  } catch {
    return new Set();
  }
}

export function isFlowRenderTriggeredForTask(taskId) {
  if (!taskId) return false;
  return getFlowRenderTriggeredSet().has(String(taskId).trim());
}

export function markFlowRenderTriggered(taskId) {
  const clean = String(taskId || "").trim();
  if (!clean || clean.toLowerCase() === "general") return;
  try {
    const set = getFlowRenderTriggeredSet();
    set.add(clean);
    const list = Array.from(set).slice(-120);
    localStorage.setItem(RENDER_TRIGGERED_TASKS_KEY, JSON.stringify(list));
  } catch {
    // ignore storage errors
  }
  if (typeof window !== "undefined") {
    window.dispatchEvent(new CustomEvent("mcl:flow-triggered", { detail: { taskId: clean } }));
  }
}

export const PROJECT_FOLDERS = [
  {
    id: "affiliate",
    label: "Video Affiliate",
    shortLabel: "Affiliate",
    defaultMonetization: "Komisi Affiliate Produk (Shopee / TikTok Shop)",
    desc: "Riset produk laris, review UGC realistis & komisi keranjang kuning",
  },
  {
    id: "short",
    label: "Video Short",
    shortLabel: "Video Short",
    defaultMonetization: "Traffic Views FB Pro / Shorts + Endorse Bayi & Ibu",
    desc: "Drama komedi keluarga Ayah, Ibu & Bayi lucu + endorse organik",
  },
  {
    id: "animation",
    label: "Video Animation",
    shortLabel: "Animasi 3D",
    defaultMonetization: "Pure Traffic Views (YouTube Shorts / FB Pro / Reels)",
    desc: "Animasi 3D ekspresif bergaya Pixar/CGI untuk monetisasi views",
  },
];

export function getProjectFolderMeta(type) {
  return PROJECT_FOLDERS.find((f) => f.id === type) || PROJECT_FOLDERS[0];
}

export function generateTimestampProjectId() {
  const now = new Date();
  const pad = (n) => String(n).padStart(2, "0");
  const y = now.getFullYear();
  const m = pad(now.getMonth() + 1);
  const d = pad(now.getDate());
  const hh = pad(now.getHours());
  const mm = pad(now.getMinutes());
  const ss = pad(now.getSeconds());
  return `PROJECT-${y}${m}${d}-${hh}${mm}${ss}`;
}

export function normalizeProjectType(raw) {
  const s = String(raw || "").trim().toLowerCase();
  if (s === "short" || s === "video_short" || s === "drama") return "short";
  if (s === "animation" || s === "animasi" || s === "3d" || s === "monetize_motion") return "animation";
  if (s === "affiliate" || s === "ugc_affiliate") return "affiliate";
  return "";
}

export function detectProjectTypeFromText(text = "") {
  const s = String(text || "");
  const explicit = s.match(/\[(?:KATEGORI|FOLDER|PROJECT_TYPE)\s*:\s*([^\]]+)\]/i);
  if (explicit) {
    const norm = normalizeProjectType(explicit[1]);
    if (norm) return norm;
    if (/animasi|animation|3d/i.test(explicit[1])) return "animation";
    if (/short|drama|komedi|bayi|keluarga/i.test(explicit[1])) return "short";
    if (/affiliate|produk|shopee/i.test(explicit[1])) return "affiliate";
  }
  if (/\[TRACK:\s*Animasi\s*&\s*Motion\]/i.test(s)) return "animation";
  if (/\b(animasi\s*3d|3d\s*animation|pixar|cgi\s*3d|karakter\s*3d|dunia\s*3d)\b/i.test(s)) {
    return "animation";
  }
  if (/\b(drama\s*komedi|video\s*short|ayah[,\s]+ibu|bayi\s*lucu|fb\s*pro|endorse\s*bayi|drama\s*keluarga)\b/i.test(s)) {
    return "short";
  }
  return "";
}

export function parseProposalMetadata(proposalMsg, allMessages = []) {
  const body = String(proposalMsg?.body || "");
  const catMatch = body.match(/\[KATEGORI\s*:\s*([^\]]+)\]/i);
  const monMatch = body.match(/\[MONETISASI\s*:\s*([^\]]+)\]/i);
  const ctxMatch = body.match(/\[RINGKASAN[-_ ]KONTEKS\s*:\s*([^\]]+)\]/i);
  const recMatch = body.match(/Usulan\s*penerima\s*:\s*([A-Za-z]+)/i);

  let detectedType = catMatch ? normalizeProjectType(catMatch[1]) || detectProjectTypeFromText(catMatch[1]) : "";
  if (!detectedType) detectedType = detectProjectTypeFromText(body);

  // Ambil konteks singkat 4 obrolan terakhir di #general sebelum usulan ini
  const generalRecent = allMessages
    .filter((m) => !isProjectTaskId(m.task_id) && !isStatusMessage(m) && (!proposalMsg?.id || m.id <= proposalMsg.id))
    .slice(-5);

  if (!detectedType) {
    const combinedGeneral = generalRecent.map((m) => m.body || "").join("\n");
    detectedType = detectProjectTypeFromText(combinedGeneral) || "affiliate";
  }

  const folderMeta = getProjectFolderMeta(detectedType);
  const cleanSummaryCore = body
    .replace(/^\[USUL-TASK\]\s*/i, "")
    .replace(/\[(?:KATEGORI|MONETISASI|RINGKASAN[-_ ]KONTEKS)\s*:[^\]]+\]\s*/gi, "")
    .split("|")[0]
    .trim();

  const contextSummary = ctxMatch
    ? ctxMatch[1].trim()
    : cleanSummaryCore ||
      generalRecent
        .filter((m) => m.sender === "Owner")
        .map((m) => cleanBody(m.body))
        .slice(-2)
        .join(" / ")
        .slice(0, 220) ||
      "Diskusi ide baru dari #general";

  const monetizationModel = monMatch ? monMatch[1].trim() : folderMeta.defaultMonetization;
  const suggestedRecipient =
    recMatch && ["Manager", "RnD", "Eksekusi", "QA"].includes(recMatch[1]) ? recMatch[1] : "Manager";

  return {
    projectType: detectedType,
    folderLabel: folderMeta.label,
    monetizationModel,
    contextSummary,
    suggestedRecipient,
    cleanCore: cleanSummaryCore || contextSummary,
  };
}

export function extractProjectTopic(messages = []) {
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
        body.match(/(?:PRODUK TERPILIH|Konsep terpilih|TOPIK CERITA|JUDUL ANIMASI)\s*:\s*([^\n|\]]+)/i) ||
        body.match(/\[RINGKASAN[-_ ]KONTEKS\s*:\s*([^\]]+)\]/i) ||
        body.match(/(?:^|\n)\s*[-*]?\s*Produk\s*:\s*([^\n]+)/i);
      if (mProd) {
        product = mProd[1].replace(/[*`]/g, "").trim();
        if (product.length > 48) product = `${product.slice(0, 48).trim()}...`;
      }
    }
  }
  const cap = (s) => (s ? s.charAt(0).toUpperCase() + s.slice(1) : "");
  if (keyword && product && !product.toLowerCase().includes(keyword.toLowerCase())) {
    return `${cap(keyword)} • ${product}`;
  }
  if (product) return product;
  if (keyword) return cap(keyword);
  return "";
}

export const CONTENT_TRACKS = [
  { id: "UGC_AFFILIATE", label: "Affiliate UGC", hint: "Produk laris Shopee, Tokopedia, TikTok Shop" },
  { id: "MONETIZE_MOTION", label: "Animasi & Motion", hint: "Konten viral Facebook Pro & YouTube Shorts" },
  { id: "SOCIAL_COPY", label: "Copywriting Sosmed", hint: "Postingan Threads, Instagram, & TikTok" },
];

export const TARGET_COUNTRIES = [
  { id: "ID", label: "Indonesia", tone: "Bahasa Indonesia santai, relatable, budaya netizen lokal" },
  { id: "US", label: "US / Global (EN)", tone: "Fast-paced English, punchy hook, global Shorts/Reels taste" },
  { id: "MY", label: "Malaysia", tone: "Bahasa Melayu santai, gaya penceritaan harian" },
  { id: "GLOBAL", label: "Lintas Negara (Visual)", tone: "Visual storytelling kuat dengan teks minimal" },
];

export const DEFAULT_STUDIO_CONFIG = {
  frequency: "1x_daily",
  scheduleTime: "09:00",
  defaultTrack: "UGC_AFFILIATE",
  defaultCountry: "ID",
  driveFolderUrl: "",
  autoPublish: false,
};

export function loadStudioConfig() {
  try {
    const raw = JSON.parse(localStorage.getItem(STUDIO_CONFIG_KEY) || "{}");
    return { ...DEFAULT_STUDIO_CONFIG, ...raw, autoPublish: false };
  } catch {
    return { ...DEFAULT_STUDIO_CONFIG };
  }
}

export function saveStudioConfig(cfg) {
  localStorage.setItem(STUDIO_CONFIG_KEY, JSON.stringify({ ...cfg, autoPublish: false }));
}

export const STALL_MINUTES = 5;
export const STALL_WINDOW_MINUTES = 90;
export const TYPING_WINDOW_MINUTES = 3.5;

export const supabase = createClient(SUPABASE_URL, SUPABASE_PUBLISHABLE_KEY, {
  auth: {
    persistSession: false,
    autoRefreshToken: false,
  },
});

export const MENTION_OPTIONS = [
  { handle: "@semua", recipient: "semua", hint: "Kirim ke seluruh tim" },
  { handle: "@Manager", recipient: "Manager", hint: "Koordinator Produksi" },
  { handle: "@RnD", recipient: "RnD", hint: "Riset Angle & Hook" },
  { handle: "@Eksekusi", recipient: "Eksekusi", hint: "Penulis Naskah & Visual" },
  { handle: "@QA", recipient: "QA", hint: "Kurator & Audit Klaim" },
];

export const AGENTS = [
  {
    name: "Manager",
    division: "Autopilot Producer & Koordinator",
    specialty: "Auto-Task Harian & Estafet",
    desc: "Pengganti Pak Bos Tias untuk memicu project harian terjadwal sesuai frekuensi, menjaga estafet 4 peran, dan mengirim laporan siap review.",
  },
  {
    name: "RnD",
    division: "Deep Market & Trend Scanner",
    specialty: "Marketplace & Viral Sosmed",
    desc: "Memindai produk terlaris Shopee/Tokopedia/TikTok Shop serta tren viral FB Pro & YouTube Shorts lengkap dengan angle, 3 hook, dan batas klaim.",
  },
  {
    name: "Eksekusi",
    division: "Copywriter & Video/Motion Creator",
    specialty: "Threads/IG/TikTok & Animasi",
    desc: "Menulis copywriting sosmed dan menyusun storyboard serta prompt video/animasi (klip 5-8 detik) siap produksi tanpa auto-publish.",
  },
  {
    name: "QA",
    division: "Kurator Selera Netizen & QC",
    specialty: "Budaya Negara Target & Klaim",
    desc: "Mengaudit daya tarik konten sesuai selera netizen negara target, retensi 3 detik pertama, disclosure #affiliate, dan akurasi klaim.",
  },
];

export function formatDisplayName(name) {
  if (!name) return "-";
  if (name === "Owner") return OWNER_DISPLAY_NAME;
  return name;
}

export function parseMentionRecipient(text, fallback = "semua") {
  const raw = text || "";
  const match = raw.match(/@(semua|manager|rnd|eksekusi|qa)\b/i);
  if (!match) return { recipient: fallback, explicit: false };
  const key = match[1].toLowerCase();
  const map = {
    semua: "semua",
    manager: "Manager",
    rnd: "RnD",
    eksekusi: "Eksekusi",
    qa: "QA",
  };
  return { recipient: map[key] || fallback, explicit: true };
}

export function formatBillionTokens(rawVal) {
  if (rawVal === null || rawVal === undefined) return { label: "-", numericB: null, isUnused: false };
  const str = String(rawVal).trim();
  if (!str || str === "-" || /^(tidak\s+ada|kosong|none|null|n\/a)$/i.test(str)) {
    return { label: "-", numericB: null, isUnused: false };
  }
  if (/^(?:belum\s+terpakai|0%\s*terpakai)$/i.test(str) || (/belum\s+terpakai/i.test(str) && !/\d+\s*(?:b|m|miliar|milyar|juta)/i.test(str))) {
    return { label: "Belum terpakai", numericB: null, isUnused: true };
  }
  if (str === "0") {
    return { label: "-", numericB: null, isUnused: false };
  }

  // Strip trailing parenthetical notes or "token" suffix so raw values like "30000000 (30 miliar)" parse cleanly
  const primary = str
    .replace(/\([^)]*\)/g, " ")
    .replace(/\btoken\b/gi, "")
    .trim();

  // Already has B / miliar suffix like "30B", "31B", "31.5 B", "31 miliar"
  const matchB = primary.match(/^(\d+(?:[.,]\d+)?)\s*(?:b|miliar|milyar)\b/i);
  if (matchB) {
    const num = parseFloat(matchB[1].replace(",", "."));
    if (Number.isFinite(num)) {
      const formatted = Number.isInteger(num) ? String(num) : String(Number(num.toFixed(1)));
      return { label: `${formatted}B Token`, numericB: num, isUnused: false };
    }
  }

  // Already has M / juta suffix like "31M" or "31.5 M"
  const matchM = primary.match(/^(\d+(?:[.,]\d+)?)\s*(?:m|juta)\b/i);
  if (matchM) {
    const num = parseFloat(matchM[1].replace(",", "."));
    if (Number.isFinite(num)) {
      const formatted = Number.isInteger(num) ? String(num) : String(Number(num.toFixed(1)));
      return { label: `${formatted}M Token`, numericB: num / 1000, isUnused: false };
    }
  }

  // Raw number like 31000000000 -> 31B, or typo 30000000 -> 30M Token (tetap tampil apa adanya tanpa crash)
  const leadingNum = primary.match(/^(\d[\d\s._,]*)/);
  const digitsOnly = leadingNum ? leadingNum[1].replace(/[\s._,]/g, "") : "";
  if (digitsOnly && /^\d+$/.test(digitsOnly)) {
    const num = Number(digitsOnly);
    if (Number.isFinite(num) && num > 0) {
      if (num >= 1_000_000_000) {
        const bVal = num / 1_000_000_000;
        const formatted = Number.isInteger(bVal) ? String(bVal) : bVal.toFixed(1);
        return { label: `${formatted}B Token`, numericB: bVal, isUnused: false };
      }
      if (num >= 1_000_000) {
        const mVal = num / 1_000_000;
        const formatted = Number.isInteger(mVal) ? String(mVal) : mVal.toFixed(1);
        return { label: `${formatted}M Token`, numericB: num / 1_000_000_000, isUnused: false };
      }
      return { label: `${num} Token`, numericB: num / 1_000_000_000, isUnused: false };
    }
  }

  return { label: "-", numericB: null, isUnused: false };
}

function parsePercentNumber(rawVal) {
  if (rawVal === null || rawVal === undefined || rawVal === "-") return null;
  const str = String(rawVal).trim();
  const m = str.match(/(\d+(?:[.,]\d+)?)/);
  if (!m) return null;
  const val = parseFloat(m[1].replace(",", "."));
  if (Number.isNaN(val)) return null;
  return Math.max(0, Math.min(100, val));
}

const SKILL_BLACKLIST_RE =
  /^(RULES\.md|BAGIAN|AFFILIATE|SHORT|ANIMATION|STATUS|METRICS|METRIKS|OWNER|MANAGER|RND|EKSEKUSI|QA|GENERAL|frame-by-frame|one-shot|split-layout|first-frame|real-time|anti-bot|auto-approve|follow-up|check-in|hand-off|voice-over|on-screen|ATURAN-[A-Z0-9_-]+|PROJECT-[A-Z0-9_-]+|TEST-[A-Z0-9_-]+)$/i;

function isTelemetryMessage(body) {
  const txt = String(body || "");
  if (/\[STATUS:\s*METRI[CK]S\]/i.test(txt)) return true;
  if (/\b(?:token[_ ]?terpakai|sisa[_ ]?limit|sisa[_ ]?token)\s*[:=]/i.test(txt)) return true;
  if (/\blimit\s+mingguan\b/i.test(txt)) return true;
  if (/\blimit\s*:\s*pemakaian\b/i.test(txt)) return true;
  if (/\bpemakaian(?:\s+saat\s+ini)?\s*[:=]?\s*\d+(?:[.,]\d+)?\s*%/i.test(txt)) return true;
  if (/\blimit\b[^.\n]{0,40}\b(?:terpakai|sisa)\s+\d+(?:[.,]\d+)?\s*%/i.test(txt)) return true;
  if (/\b(?:tersisa|sisa)\s+\d+(?:[.,]\d+)?\s*(?:b|m|miliar|milyar|juta)?\s*token\b/i.test(txt)) return true;
  return false;
}

function extractSkillsFromTelemetryBody(body) {
  const txt = String(body || "");
  const out = [];
  const seen = new Set();

  const pushSkill = (raw) => {
    const cleaned = String(raw || "")
      .trim()
      .replace(/^[`"'*•\-\s]+|[`"'.,;:\s]+$/g, "");
    if (!cleaned || cleaned === "-" || cleaned.length < 3) return;
    if (SKILL_BLACKLIST_RE.test(cleaned)) return;
    if (/\.md$/i.test(cleaned)) return;
    if (/^\d+(?:[-_]\d+)+$/.test(cleaned)) return;
    const key = cleaned.toLowerCase();
    if (!seen.has(key)) {
      seen.add(key);
      out.push(cleaned);
    }
  };

  const sanitizeRawSkillSource = (src) =>
    String(src || "")
      .replace(/\([^)]*\)/g, " ")
      .replace(/\([^)]*$/g, " ")
      .replace(/\b20\d{2}-\d{2}-\d{2}\b/g, " ")
      .replace(
        /\b\d{1,2}\s+(?:Jan(?:uari)?|Feb(?:ruari)?|Mar(?:et)?|Apr(?:il)?|Mei|May|Jun(?:i)?|Jul(?:i)?|Agu(?:stus)?|Ags|Aug|Sep(?:tember)?|Okt(?:ober)?|Oct|Nov(?:ember)?|Des(?:ember)?|Dec)\s+20\d{2}\b/gi,
        " "
      );

  const extractFromChunkList = (rawSrc) => {
    const cleanedSrc = sanitizeRawSkillSource(rawSrc);
    const parts = cleanedSrc.split(/[,;\n+]+/);
    for (const part of parts) {
      const seg = part.trim();
      if (!seg) continue;
      const upperSkills = seg.match(/\bSKILL-[A-Z0-9][A-Z0-9_-]*\b/g) || [];
      upperSkills.forEach(pushSkill);

      const slugSkills = seg.match(/\b[a-z0-9]+(?:[-_][a-z0-9]+)+\b/gi) || [];
      slugSkills.forEach((tok) => {
        if (/^SKILL-/i.test(tok)) return;
        pushSkill(tok);
      });
    }
  };

  // Prioritas 1: blok eksplisit [SKILLS: ...]
  const mSkillBlock = txt.match(/\[SKILLS:\s*([^\]]+)\]/i);
  if (mSkillBlock) {
    extractFromChunkList(mSkillBlock[1]);
    if (out.length > 0) return out;
  }

  // Prioritas 2: fallback bahasa natural setelah frasa daftar skill aktif/terbaru
  const secMatch = txt.match(
    /(?:skill(?:\s+[a-z0-9_-]+){0,6}\s+(?:aktif|terverifikasi(?:\s+aktif)?)|daftar\s+skill(?:\s+aktif)?)\s*:?\s*([\s\S]+)$/i
  );
  if (secMatch) {
    extractFromChunkList(secMatch[1]);
  }

  return out;
}

const MONTH_SHORT_MAP = {
  januari: "Jan",
  februari: "Feb",
  maret: "Mar",
  april: "Apr",
  mei: "Mei",
  juni: "Jun",
  juli: "Jul",
  agustus: "Agu",
  september: "Sep",
  oktober: "Okt",
  november: "Nov",
  desember: "Des",
  january: "Jan",
  february: "Feb",
  march: "Mar",
  may: "Mei",
  june: "Jun",
  july: "Jul",
  august: "Agu",
  october: "Okt",
  december: "Des",
};

function normalizeResetSchedule(raw) {
  let s = String(raw || "").trim();
  if (!s) return "";
  s = s.replace(/^(?:(?:jadwal\s+)?reset(?:\s+berikutnya)?\s*:?\s*)+/i, "").trim();
  s = s.replace(
    /\b(Januari|Februari|Maret|April|Mei|Juni|Juli|Agustus|September|Oktober|November|Desember|January|February|March|May|June|July|August|October|December)\b/gi,
    (m) => MONTH_SHORT_MAP[m.toLowerCase()] || m.slice(0, 3)
  );
  s = s.replace(/\b20\d{2}\b/g, "");
  s = s.replace(/\b(?:pukul|jam)\b/gi, ",");
  s = s.replace(/\b(\d{1,2})\.(\d{2})\b/g, "$1:$2");
  s = s.replace(/\s*,\s*/g, ", ");
  s = s.replace(/\s{2,}/g, " ");
  s = s.replace(/^[,.\s]+|[,.\s]+$/g, "");
  // Pastikan ada koma rapi sebelum jam jika format "26 Des 10:15 WIB"
  s = s.replace(/\b([A-Za-z]{3})\s+(\d{1,2}:\d{2})\b/, "$1, $2");
  return s.trim();
}

export function extractAgentTelemetry(messages, agentName) {
  if (!agentName || agentName === "Owner") {
    return {
      hasTelemetry: false,
      usedPct: null,
      leftPct: null,
      resetNote: "",
      tokenLeftLabel: "-",
      tokenNumericB: null,
      skills: [],
      messageCount: 0,
    };
  }

  const fromAgent = (messages || [])
    .filter((m) => m && m.sender === agentName)
    .slice()
    .sort((a, b) => {
      const idA = Number(a.id || 0);
      const idB = Number(b.id || 0);
      if (idA && idB && idA !== idB) return idA - idB;
      return new Date(a.created_at || 0).getTime() - new Date(b.created_at || 0).getTime();
    });

  let usedPct = null;
  let leftPct = null;
  let tokenInfo = { label: "-", numericB: null };
  let resetNote = "";
  let skills = [];

  for (const msg of fromAgent) {
    const body = String(msg.body || "");
    const hasSkillBlock = /\[SKILLS:\s*[^\]]+\]/i.test(body);
    const isTel = isTelemetryMessage(body);

    if (!isTel && !hasSkillBlock) continue;

    const extractedSkills = extractSkillsFromTelemetryBody(body);
    if (extractedSkills.length > 0) {
      skills = extractedSkills;
    }

    if (!isTel) continue;

    // Ekstrak token_terpakai (terstruktur & natural)
    const mUsedStruct = body.match(/token[_ ]?terpakai\s*[:=]\s*([^,;\n\]]+)/i);
    const mUsedNat = body.match(/(?:pemakaian(?:\s+saat\s+ini)?|terpakai)\s*[:=]?\s*(\d+(?:[.,]\d+)?)\s*%?/i);
    const msgUsed = parsePercentNumber(mUsedStruct ? mUsedStruct[1] : mUsedNat ? mUsedNat[1] : null);

    // Ekstrak sisa_limit (terstruktur & natural)
    const mLimStruct = body.match(/sisa[_ ]?limit\s*[:=]\s*([^,;\n\]]+)/i);
    const mLimNat = body.match(/\bsisa(?:\s+limit)?\s*[:=]?\s*(\d+(?:[.,]\d+)?)\s*%/i);
    const msgLeft = parsePercentNumber(mLimStruct ? mLimStruct[1] : mLimNat ? mLimNat[1] : null);

    if (msgUsed !== null || msgLeft !== null) {
      const nextUsed =
        msgUsed !== null
          ? msgUsed
          : Math.max(0, Math.min(100, Number((100 - msgLeft).toFixed(1))));
      const nextLeft =
        msgLeft !== null
          ? msgLeft
          : Math.max(0, Math.min(100, Number((100 - nextUsed).toFixed(1))));
      usedPct = nextUsed;
      leftPct = nextLeft;
    }

    // Ekstrak sisa_token: prioritaskan nominal eksplisit (30B / 31B / 30 miliar / 31000000000) sebelum "Belum terpakai"
    const mTokenStruct = body.match(/(?:sisa[_ ]?token|token[_ ]?tersisa)\s*[:=]\s*([^,;\n\]]+)/i);
    const mTokenNat = body.match(
      /\b(?:tersisa|sisa)\s*[:=]?\s*(\d+(?:[.,]\d+)?\s*(?:b|m|miliar|milyar|juta)\b|\d[\d._,]{5,}|\d+(?:[.,]\d+)?(?=\s+token\b))(?!\s*%)/i
    );
    const mTokenAnyNominal = body.match(
      /(?:token(?:\s+tambahan)?|cadangan\s+token)[^.\n]{0,55}\b(\d+(?:[.,]\d+)?\s*(?:b|m|miliar|milyar)\b|\d[\d._,]{7,})/i
    );
    const structParsed = mTokenStruct ? formatBillionTokens(mTokenStruct[1]) : null;
    if (structParsed && structParsed.numericB !== null) {
      tokenInfo = structParsed;
    } else if (mTokenNat) {
      tokenInfo = formatBillionTokens(mTokenNat[1]);
    } else if (mTokenAnyNominal) {
      tokenInfo = formatBillionTokens(mTokenAnyNominal[1]);
    } else if (structParsed && structParsed.label !== "-") {
      tokenInfo = structParsed;
    } else if (
      /(?:token(?:\s+tambahan)?[^.\n]{0,30}(?:belum\s+terpakai|0%\s*(?:terpakai|digunakan))|(?:belum\s+terpakai|0%\s*(?:terpakai|digunakan))[^.\n]{0,30}token)/i.test(
        body
      )
    ) {
      tokenInfo = { label: "Belum terpakai", numericB: null, isUnused: true };
    }

    // Ekstrak catatan reset (hanya dari pesan sender agen ini sendiri, tanpa baris kutipan >)
    const ownBodyLines = body
      .split("\n")
      .filter((line) => !line.trim().startsWith(">"))
      .join("\n");
    if (mLimStruct) {
      const parenReset = mLimStruct[1].match(/\(([^)]+)\)/);
      if (parenReset) resetNote = normalizeResetSchedule(parenReset[1]);
    }
    const natReset = ownBodyLines.match(/\b((?:jadwal\s+)?reset(?:\s+berikutnya)?\s*:?\s*[^,\n;()]{3,42}?(?:WIB|WITA|WIT))\b/i);
    if (natReset) {
      resetNote = normalizeResetSchedule(natReset[1]);
    }
  }

  return {
    hasTelemetry: usedPct !== null || tokenInfo.label !== "-",
    usedPct,
    leftPct,
    resetNote,
    tokenLeftLabel: tokenInfo.label,
    tokenNumericB: tokenInfo.numericB,
    skills,
    messageCount: fromAgent.length,
  };
}

export function formatTimeWIB(iso) {
  return (
    new Date(iso).toLocaleTimeString("id-ID", {
      timeZone: "Asia/Jakarta",
      hour: "2-digit",
      minute: "2-digit",
    }) + " WIB"
  );
}

export function formatDateTimeWIB(iso) {
  return (
    new Date(iso).toLocaleString("id-ID", {
      timeZone: "Asia/Jakarta",
      day: "2-digit",
      month: "short",
      hour: "2-digit",
      minute: "2-digit",
    }) + " WIB"
  );
}

export function formatDurationShort(ms) {
  if (ms === null || ms === undefined || ms < 0) return "-";
  const totalSec = Math.round(ms / 1000);
  if (totalSec < 60) return `${totalSec}d`;
  const mins = Math.floor(totalSec / 60);
  const secs = totalSec % 60;
  if (mins < 60) return secs > 0 ? `${mins}m ${secs}d` : `${mins}m`;
  const hrs = Math.floor(mins / 60);
  const remMins = mins % 60;
  return `${hrs}j ${remMins}m`;
}

export const REACTION_EMOJIS = ["\u{1F44D}", "\u2764\uFE0F", "\u{1F602}", "\u{1F525}", "\u{1F44F}", "\u{1F914}"];

export function isReactionMessage(m) {
  return /^\[REACT:\s*#\d+\]/i.test((m.body || "").trim());
}

export function isStatusMessage(m) {
  const b = (m.body || "").trim();
  const tid = (m.task_id || "").trim();
  return (
    /^\[(STATUS|LOG)\b/i.test(b) ||
    /^(METRICS|METRIKS)$/i.test(tid) ||
    isReactionMessage(m)
  );
}

// Hides the [OBROLAN] marker that the web adds so agents know a #general message is casual chat, not a task
export function cleanBody(body) {
  return (body || "").replace(/^\[OBROLAN\]\s*/i, "");
}

// Returns [{emoji, senders[]}] per target message id. Latest reaction per sender wins; "-" removes it.
export function computeReactions(messages) {
  const bySenderMap = {};
  messages.forEach((m) => {
    const r = (m.body || "").trim().match(/^\[REACT:\s*#(\d+)\]\s*(\S+)/i);
    if (!r) return;
    const target = Number(r[1]);
    if (!bySenderMap[target]) bySenderMap[target] = {};
    if (r[2] === "-") delete bySenderMap[target][m.sender];
    else bySenderMap[target][m.sender] = r[2];
  });
  const out = {};
  Object.entries(bySenderMap).forEach(([target, bySender]) => {
    const groups = {};
    Object.entries(bySender).forEach(([sender, emoji]) => {
      (groups[emoji] = groups[emoji] || []).push(sender);
    });
    out[target] = Object.entries(groups).map(([emoji, senders]) => ({ emoji, senders }));
  });
  return out;
}

// Owner decision that answers a given message id: [KEPUTUSAN: X] [RE: #id] ...
export function findDecision(messages, msgId) {
  const re = new RegExp(`^\\[KEPUTUSAN[^\\]]*\\]\\s*\\[RE:\\s*#${msgId}\\]`, "i");
  return messages.find((m) => m.sender === "Owner" && re.test((m.body || "").trim())) || null;
}

export function decisionLabel(m) {
  const b = (m.body || "").toUpperCase();
  if (b.includes("TIDAK SETUJU")) return "Tidak Setuju";
  if (b.includes("PERLU PENYESUAIAN")) return "Perlu Penyesuaian";
  if (b.includes("SETUJU")) return "Setuju";
  if (b.includes("LANJUT JADI TASK")) return "Dijadikan Task";
  if (b.includes("TIDAK DIJADIKAN TASK")) return "Cukup Obrolan";
  return "Sudah diputuskan";
}

export function isOwnerApprovalRequest(m) {
  return (
    m.sender !== "Owner" &&
    m.recipient === "Owner" &&
    /\[(APPROVAL|ESKALASI|BUTUH[- ]APPROVAL)\b/i.test((m.body || "").trim())
  );
}

export function isProposalMessage(m) {
  return m.sender !== "Owner" && /^\[USUL-TASK\]/i.test((m.body || "").trim());
}

export function isApprovalMessage(m) {
  if (m.sender === "Owner") return false;
  const b = (m.body || "").trim();
  return (
    /\[(APPROVAL|ESKALASI|BUTUH[- ]APPROVAL)\b/i.test(b) ||
    /needs review|perlu persetujuan owner/i.test(b)
  );
}

export function isUgcDraftMessage(m) {
  if (m.sender !== "Eksekusi") return false;
  if (!isProjectTaskId(m.task_id)) return false;
  const b = (m.body || "").trim();
  if (/^\[(USUL-TASK|STATUS|REACT|APPROVAL)\b/i.test(b)) return false;
  return b.length > 260 && /scene\s*1|storyboard|naskah|hook|vo:/i.test(b);
}

// Strict whitelist + system blacklist so CLI flags like "--task-id" never spawn fake projects
export function isProjectTaskId(tid) {
  if (!tid || typeof tid !== "string") return false;
  const clean = tid.trim();
  if (!clean) return false;
  // Must start with alphanumeric, contain only alphanumeric/-/_ (2-40 chars); rejects "--task-id", "-t", spaces
  if (!/^[A-Za-z0-9][A-Za-z0-9_-]{1,39}$/.test(clean)) return false;
  if (/^(GENERAL|METRICS|METRIKS|STATUS|LOG|NULL|NONE|UNDEFINED|TASK|TASK-ID|TASK_ID)$/i.test(clean)) {
    return false;
  }
  if (/^(ATURAN|METRIC|METRIK|SETUP|UPDATE)-/i.test(clean)) return false;
  return true;
}

export function isDoneMessage(m) {
  const b = (m.body || "").toLowerCase();
  return (
    m.sender === "Manager" &&
    (b.includes("lolos qa") ||
      b.includes("alur tes selesai") ||
      b.includes("selesai sampai tahap qa"))
  );
}

export function computeProjects(messages, tasksMap = {}, folderOverrides = {}) {
  const map = new Map();
  messages.forEach((m) => {
    if (!isProjectTaskId(m.task_id)) return;
    const tid = m.task_id.trim();
    if (!map.has(tid)) {
      map.set(tid, {
        id: tid,
        messages: [],
        chatMessages: [],
        statusMessages: [],
        rolesDone: { RnD: false, Manager: false, Eksekusi: false, QA: false },
        roleFirstTime: { RnD: null, Manager: null, Eksekusi: null, QA: null },
        startTimeIso: m.created_at,
        doneTimeIso: null,
        isDone: false,
        isRendered: false,
        isIncomplete: false,
        hasVisualBoard: false,
        hasEnriched: false,
        isOwnerApproved: false,
        hasPendingApproval: false,
        renderReadyMsgId: 0,
        lastMessage: null,
        titleSnippet: "",
        trackLabel: "Affiliate UGC",
        countryLabel: "Indonesia",
        explicitType: "",
        monetizationTag: "",
        contextSummaryTag: "",
      });
    }
    const p = map.get(tid);
    p.messages.push(m);
    const rawBody = m.body || "";
    const msgMeta = m.metadata && typeof m.metadata === "object" ? m.metadata : null;
    if (/FLOW_RENDER_INCOMPLETE/i.test(rawBody)) {
      p.isIncomplete = true;
    } else if (/FLOW_RENDER_READY/i.test(rawBody)) {
      if (msgMeta && msgMeta.video_saved === false) {
        p.isIncomplete = true;
      } else {
        p.isRendered = true;
        p.isIncomplete = false;
        if (!p.renderReadyMsgId) p.renderReadyMsgId = m.id;
      }
    } else if (/FLOW_VIDEO_QA_CHECK/i.test(rawBody)) {
      p.isRendered = true;
      p.isIncomplete = false;
      if (!p.renderReadyMsgId) p.renderReadyMsgId = m.id;
    }
    if (/FLOW_VISUAL_ASSETS_READY/i.test(rawBody)) {
      p.hasVisualBoard = true;
    }
    if (/SHOPEE_ENRICHED_FOR_EKSEKUSI|SHOPEE_PRODUCT_ENRICHED/i.test(rawBody)) {
      p.hasEnriched = true;
    }
    if (
      /\[RUN_FLOW_RENDER:/i.test(rawBody) ||
      (m.sender === "Owner" &&
        /\[KEPUTUSAN:/i.test(rawBody) &&
        /\bSETUJU\b/i.test(rawBody) &&
        !/TIDAK\s+SETUJU|PERLU\s+PENYESUAIAN/i.test(rawBody))
    ) {
      p.isOwnerApproved = true;
    }
    const detectedFromMsg = detectProjectTypeFromText(rawBody);
    if (detectedFromMsg) {
      // Latest explicit [KATEGORI: ...] / [FOLDER: ...] wins
      if (/\[(?:KATEGORI|FOLDER|PROJECT_TYPE)\s*:/i.test(rawBody) || !p.explicitType) {
        p.explicitType = detectedFromMsg;
      }
    }
    const monTag = rawBody.match(/\[MONETISASI\s*:\s*([^\]]+)\]/i);
    if (monTag) p.monetizationTag = monTag[1].trim();
    const ctxTag = rawBody.match(/\[RINGKASAN[-_ ]KONTEKS\s*:\s*([^\]]+)\]/i);
    if (ctxTag) p.contextSummaryTag = ctxTag[1].trim();

    if (isStatusMessage(m)) {
      p.statusMessages.push(m);
    } else {
      p.chatMessages.push(m);
      const trMatch = rawBody.match(/\[TRACK:\s*([^\]]+)\]/i);
      if (trMatch) p.trackLabel = trMatch[1].trim();
      const ctMatch = rawBody.match(/\[NEGARA:\s*([^\]]+)\]/i);
      if (ctMatch) p.countryLabel = ctMatch[1].trim();
    }
    if (!p.titleSnippet && !isStatusMessage(m)) {
      const cleaned = rawBody.replace(/^(\[[^\]]+\]\s*)+/, "").trim();
      p.titleSnippet = cleaned.length > 88 ? `${cleaned.slice(0, 88)}...` : cleaned;
    }
    if (Object.prototype.hasOwnProperty.call(p.rolesDone, m.sender) && !isStatusMessage(m)) {
      p.rolesDone[m.sender] = true;
      if (!p.roleFirstTime[m.sender]) {
        p.roleFirstTime[m.sender] = m.created_at;
      }
    }
    if (isOwnerApprovalRequest(m) && !findDecision(messages, m.id)) {
      p.hasPendingApproval = true;
    }
    if (isDoneMessage(m)) {
      p.isDone = true;
      p.doneTimeIso = m.created_at;
    }
    p.lastMessage = m;
  });

  // Compute step timing series + folder classification for each project
  return Array.from(map.values())
    .map((p) => {
      const taskRow = tasksMap[p.id] || null;
      const taskMeta = taskRow?.metadata && typeof taskRow.metadata === "object" ? taskRow.metadata : {};
      const overrideType = normalizeProjectType(folderOverrides[p.id]);
      const dbType =
        normalizeProjectType(taskRow?.project_type) ||
        normalizeProjectType(taskMeta.project_type);

      const projectType =
        overrideType ||
        p.explicitType ||
        dbType ||
        detectProjectTypeFromText(p.titleSnippet) ||
        "affiliate";

      const folderMeta = getProjectFolderMeta(projectType);
      const monetizationModel =
        p.monetizationTag ||
        taskRow?.monetization_model ||
        taskMeta.monetization_model ||
        folderMeta.defaultMonetization;
      const contextSummary =
        p.contextSummaryTag ||
        taskRow?.context_summary ||
        taskMeta.context_summary ||
        p.titleSnippet ||
        `Ruang produksi ${folderMeta.label}`;
      const topicLabel = extractProjectTopic(p.messages) || p.titleSnippet || p.id;

      const dbStatus = String(taskRow?.status || "").trim().toLowerCase();
      const dbLastEvent = String(taskRow?.last_event || "").trim().toUpperCase();
      const isEnrichedStage =
        p.hasEnriched ||
        dbStatus === "enriched" ||
        dbStatus === "enriched_for_eksekusi" ||
        dbLastEvent === "SHOPEE_ENRICHED_FOR_EKSEKUSI";
      const isRenderingStage =
        p.isOwnerApproved ||
        dbStatus === "rendering" ||
        dbStatus === "approved_ready_render" ||
        dbLastEvent === "OWNER_APPROVED" ||
        dbLastEvent === "RUN_FLOW_RENDER";

      let stageKey = "riset";
      let stageLabel = "Riset";
      if (dbStatus === "cancelled") {
        stageKey = "cancelled";
        stageLabel = "Dibatalkan";
      } else if (dbStatus === "archived") {
        stageKey = "archived";
        stageLabel = "Diarsipkan";
      } else if (dbStatus === "awaiting_tiktok_dna") {
        stageKey = "awaiting_tiktok_dna";
        stageLabel = "Beku: Scout TikTok";
      } else if (dbStatus === "tiktok_scout_failed") {
        stageKey = "tiktok_scout_failed";
        stageLabel = "Scout TikTok Gagal";
      } else if (
        dbStatus === "incomplete" ||
        (p.isIncomplete && !p.isRendered && !["completed", "ready_to_publish", "published", "awaiting_video_audit"].includes(dbStatus))
      ) {
        stageKey = "incomplete";
        stageLabel = "Render Belum Lengkap";
      } else if (dbStatus === "video_revision_needed") {
        stageKey = "video_revision_needed";
        stageLabel = "Perlu Revisi Video";
      } else if (dbStatus === "awaiting_video_audit" || dbStatus === "flow_video_qa_review") {
        stageKey = "awaiting_video_audit";
        stageLabel = "Audit Video QA";
      } else if (
        dbStatus === "published" ||
        dbLastEvent === "OWNER_PUBLISHED"
      ) {
        stageKey = "rendered";
        stageLabel = "Sudah Publish ✓";
      } else if (
        dbStatus === "ready_to_publish" ||
        dbStatus === "completed" ||
        dbLastEvent === "OWNER_PUBLISH_APPROVED" ||
        dbLastEvent === "QA_VIDEO_AUDIT_PASSED"
      ) {
        stageKey = "ready_to_publish";
        stageLabel = "Siap Publish ✓";
      } else if (p.isRendered || dbStatus === "flow_render_ready") {
        stageKey = "awaiting_video_audit";
        stageLabel = "Audit Video QA";
      } else if (p.hasVisualBoard || dbLastEvent === "FLOW_VISUAL_ASSETS_READY") {
        stageKey = "rendering";
        stageLabel = "Visual Board Siap • Rendering";
      } else if (isRenderingStage) {
        stageKey = "rendering";
        stageLabel = "Siap Render / Rendering";
      } else if (p.isDone) {
        stageKey = "done";
        stageLabel = "Lolos QA";
      } else if (p.hasPendingApproval || dbStatus === "awaiting_owner_approval") {
        stageKey = "approval";
        stageLabel = "Approval";
      } else if (p.rolesDone.Eksekusi) {
        if (dbStatus === "qa_review") {
          stageKey = "qa";
          stageLabel = "Audit QA";
        } else {
          stageKey = "naskah";
          stageLabel = "Naskah";
        }
      } else if (dbStatus === "tiktok_dna_ready") {
        stageKey = "tiktok_dna_ready";
        stageLabel = "Visual DNA Siap";
      } else if (isEnrichedStage) {
        stageKey = "curate";
        stageLabel = "Kurasi Manager";
      } else if (p.rolesDone.QA) {
        stageKey = "qa";
        stageLabel = "Audit QA";
      }

      const t0 = new Date(p.startTimeIso).getTime();
      const orderedRoles = ["RnD", "Manager", "Eksekusi", "QA"];
      let prevTime = t0;

      const stepTimings = orderedRoles.map((role) => {
        const doneIso = p.roleFirstTime[role];
        if (!doneIso) {
          return {
            role,
            done: false,
            timeLabel: "-",
            durationMs: null,
            durationLabel: "Menunggu",
            elapsedMin: null,
          };
        }
        const tRole = new Date(doneIso).getTime();
        const stepMs = Math.max(5000, tRole - prevTime);
        const elapsedMin = Math.max(0.2, (tRole - t0) / 60000);
        if (tRole > prevTime) prevTime = tRole;

        return {
          role,
          done: true,
          timeLabel: formatTimeWIB(doneIso).replace(" WIB", ""),
          durationMs: stepMs,
          durationLabel: formatDurationShort(stepMs),
          elapsedMin: Number(elapsedMin.toFixed(1)),
        };
      });

      const endMs = p.doneTimeIso
        ? new Date(p.doneTimeIso).getTime()
        : p.lastMessage
          ? new Date(p.lastMessage.created_at).getTime()
          : t0;
      const totalDurationLabel = formatDurationShort(Math.max(0, endMs - t0));

      return {
        ...p,
        dbStatus,
        dbLastEvent,
        isArchived: dbStatus === "archived" || dbStatus === "cancelled",
        isPublished:
          dbStatus === "published" ||
          dbLastEvent === "OWNER_PUBLISHED" ||
          isTaskPublishedLocal(p.id),
        projectType,
        folderLabel: folderMeta.label,
        monetizationModel,
        contextSummary,
        topicLabel,
        stageKey,
        stageLabel,
        dbStatus,
        isTiktokFrozen: dbStatus === "awaiting_tiktok_dna",
        stepTimings,
        totalDurationLabel,
      };
    })
    .sort((a, b) => (b.lastMessage ? b.lastMessage.id : 0) - (a.lastMessage ? a.lastMessage.id : 0));
}

// Detect which agents are currently "typing / working" in a given channel
export function computeTypingAgents(messages, isGeneral, projectId) {
  const now = Date.now();
  const maxAgeMs = TYPING_WINDOW_MINUTES * 60 * 1000;

  const relevant = messages.filter((m) => {
    if (isGeneral) return !isProjectTaskId(m.task_id) && !/^(METRICS|METRIKS)$/i.test(m.task_id || "");
    return (m.task_id || "").trim() === projectId;
  });

  if (relevant.length === 0) return [];

  const typingMap = new Map();

  relevant.forEach((m) => {
    if (isReactionMessage(m)) return;
    const age = now - new Date(m.created_at).getTime();
    if (age > maxAgeMs) return;

    if (isStatusMessage(m) && /diterima|sedang|mengerjakan/i.test(m.body || "")) {
      typingMap.set(m.sender, `${m.sender} sedang mengerjakan tugas...`);
    } else if (m.sender === "Owner") {
      if (m.recipient === "semua") {
        ["Manager", "RnD", "Eksekusi", "QA"].forEach((ag) => {
          typingMap.set(ag, `${ag} sedang menyiapkan balasan...`);
        });
      } else if (m.recipient && m.recipient !== "Owner") {
        typingMap.set(m.recipient, `${m.recipient} sedang mengetik...`);
      }
    } else if (!isStatusMessage(m)) {
      // Agent already replied with actual chat message -> remove typing state for that agent!
      typingMap.delete(m.sender);
      // If an agent handed off to another agent in a project, mark recipient as working
      if (!isGeneral && m.recipient && m.recipient !== "Owner" && m.recipient !== "semua" && !isDoneMessage(m)) {
        typingMap.set(m.recipient, `${m.recipient} sedang memproses operan dari ${m.sender}...`);
      }
    }
  });

  return Array.from(typingMap.entries()).map(([agent, label]) => ({ agent, label }));
}

const STALL_CLOSED_PHRASES_RE =
  /(?:selesai\s+di\s+tahap\s+approval|siap\s+untuk\s+produksi|keputusan\s+setuju\s+diterima|\bstopped\b|stop_semua_agent)/i;

const STALL_SUPPRESSED_STATUSES = new Set([
  "awaiting_owner_approval",
  "completed",
  "cancelled",
  "archived",
  "flow_video_qa_review",
]);

export function computeAlerts(messages, projects, dismissedSet, options = {}) {
  const { agentsPaused = false } = options || {};
  const alerts = [];
  const now = Date.now();
  const projMap = new Map((projects || []).map((p) => [p.id, p]));
  const triggeredSet = getFlowRenderTriggeredSet();

  const roomState = new Map();
  messages.forEach((m) => {
    const tid = isProjectTaskId(m.task_id) ? m.task_id.trim() : "";
    if (!tid) return;
    if (!roomState.has(tid)) {
      roomState.set(tid, {
        renderReadyMsgId: 0,
        flowStartedMsgId: 0,
        hasPreRenderSetuju: false,
        hasPostRenderSetuju: false,
      });
    }
    const st = roomState.get(tid);
    const b = String(m.body || "");
    const meta = m.metadata && typeof m.metadata === "object" ? m.metadata : null;
    if (
      (/FLOW_RENDER_READY/i.test(b) && (!meta || meta.video_saved !== false)) ||
      /FLOW_VIDEO_QA_CHECK/i.test(b)
    ) {
      if (!st.renderReadyMsgId) st.renderReadyMsgId = m.id;
    }
    if (/\[RUN_FLOW_RENDER:|FLOW_VISUAL_ASSETS_READY/i.test(b)) {
      if (!st.flowStartedMsgId) st.flowStartedMsgId = m.id;
    }
    if (
      m.sender === "Owner" &&
      /\[KEPUTUSAN:/i.test(b) &&
      /\bSETUJU\b/i.test(b) &&
      !/TIDAK\s+SETUJU|PERLU\s+PENYESUAIAN/i.test(b)
    ) {
      if (st.renderReadyMsgId > 0 && m.id > st.renderReadyMsgId) {
        st.hasPostRenderSetuju = true;
      } else {
        st.hasPreRenderSetuju = true;
      }
    }
  });

  const pendingApprovalByRoom = new Map();

  messages.forEach((m) => {
    // HANYA buat alert tindakan Owner untuk pesan yang recipient === "Owner"
    if (!isOwnerApprovalRequest(m)) return;
    const key = `msg-${m.id}`;
    if (dismissedSet.has(key)) return;
    if (findDecision(messages, m.id)) return;

    const projId = isProjectTaskId(m.task_id) ? m.task_id.trim() : null;
    if (projId) {
      const proj = projMap.get(projId);
      const dbSt = String(proj?.dbStatus || "").trim().toLowerCase();
      const dbLe = String(proj?.dbLastEvent || "").trim().toUpperCase();
      const st = roomState.get(projId) || {
        renderReadyMsgId: 0,
        flowStartedMsgId: 0,
        hasPreRenderSetuju: false,
        hasPostRenderSetuju: false,
      };

      // Abaikan proyek yang sudah selesai penuh / dibatalkan / publish disetujui
      if (
        dbSt === "cancelled" ||
        dbSt === "archived" ||
        dbSt === "published" ||
        dbSt === "ready_to_publish" ||
        dbLe === "OWNER_PUBLISH_APPROVED" ||
        dbLe === "OWNER_PUBLISHED" ||
        dbLe === "OWNER_REJECTED" ||
        st.hasPostRenderSetuju
      ) {
        return;
      }

      const isPostRenderMsg =
        (st.renderReadyMsgId > 0 && m.id > st.renderReadyMsgId) ||
        /video\s+final|04_video\.mp4|FLOW_VIDEO_QA_CHECK|siap\s+publish/i.test(String(m.body || ""));

      // Jika FLOW_RENDER_READY (video_saved: true) sudah masuk atau render sudah berjalan, anggap seluruh alert pra-render selesai
      if (!isPostRenderMsg) {
        if (
          proj?.isRendered ||
          st.renderReadyMsgId > 0 ||
          st.flowStartedMsgId > 0 ||
          st.hasPreRenderSetuju ||
          triggeredSet.has(projId) ||
          ["completed", "flow_render_ready", "flow_video_qa_review", "rendering"].includes(dbSt) ||
          dbLe === "OWNER_APPROVED"
        ) {
          return;
        }
      }

      if (proj?.isDone && (dbSt === "completed" || dbSt === "cancelled") && !isPostRenderMsg) {
        return;
      }

      const stageTag = isPostRenderMsg ? "Approval Final Publish" : "Approval Izin Render";
      pendingApprovalByRoom.set(projId, {
        key,
        type: "approval",
        projectId: projId,
        agent: m.sender,
        title: `${stageTag} ${OWNER_DISPLAY_NAME} dari ${m.sender} (${projId})`,
        desc: (m.body || "").slice(0, 150),
        timeIso: m.created_at,
        msgId: m.id,
      });
      return;
    }

    alerts.push({
      key,
      type: "approval",
      projectId: null,
      agent: m.sender,
      title: `Perlu Approval ${OWNER_DISPLAY_NAME} dari ${m.sender}`,
      desc: (m.body || "").slice(0, 150),
      timeIso: m.created_at,
      msgId: m.id,
    });
  });

  for (const al of pendingApprovalByRoom.values()) {
    alerts.push(al);
  }

  // Jangan tampilkan alarm watchdog stall saat Mode Hibernasi aktif
  if (!agentsPaused) {
    projects.forEach((p) => {
      if (p.isDone || p.isArchived || !p.lastMessage) return;
      const dbSt = String(p.dbStatus || "").trim().toLowerCase();
      if (STALL_SUPPRESSED_STATUSES.has(dbSt)) return;
      if (["approval", "rendered", "cancelled", "done", "flow_video_qa_review"].includes(p.stageKey)) {
        return;
      }
      const last = p.lastMessage;
      if (STALL_CLOSED_PHRASES_RE.test(String(last.body || ""))) return;

      const ageMin = (now - new Date(last.created_at).getTime()) / 60000;
      if (ageMin < STALL_MINUTES || ageMin > STALL_WINDOW_MINUTES) return;

      const targetAgent = isStatusMessage(last) ? last.sender : last.recipient;
      if (!AGENTS.some((a) => a.name === targetAgent)) return;

      const key = `stall-${p.id}-${last.id}`;
      if (dismissedSet.has(key)) return;

      alerts.push({
        key,
        type: "stall",
        projectId: p.id,
        agent: targetAgent,
        title: `${targetAgent} terhenti lebih dari ${Math.floor(ageMin)} menit di #${p.id}`,
        desc: `Belum ada lanjutan setelah pesan #${last.id}. Cek layar Needs review (Allow/Deny) di chat utama akun ${targetAgent}.`,
        timeIso: last.created_at,
        msgId: last.id,
      });
    });
  }

  return alerts.sort(
    (a, b) => new Date(b.timeIso).getTime() - new Date(a.timeIso).getTime()
  );
}

export async function fetchMessages(limit = 250) {
  const headers = {
    apikey: SUPABASE_PUBLISHABLE_KEY,
    Authorization: `Bearer ${SUPABASE_PUBLISHABLE_KEY}`,
  };
  let res = await fetch(
    `${SUPABASE_URL}/rest/v1/messages?select=id,sender,recipient,body,task_id,created_at,metadata&order=id.desc&limit=${limit}`,
    { headers }
  );
  if (!res.ok) {
    res = await fetch(
      `${SUPABASE_URL}/rest/v1/messages?select=id,sender,recipient,body,task_id,created_at&order=id.desc&limit=${limit}`,
      { headers }
    );
  }
  if (!res.ok) {
    throw new Error(`HTTP ${res.status}`);
  }
  const data = await res.json();
  return Array.isArray(data) ? data.reverse() : [];
}

export async function fetchTasksMap() {
  try {
    const { data, error } = await supabase.from("tasks").select("*").limit(100);
    if (error || !Array.isArray(data)) return {};
    const out = {};
    for (const row of data) {
      if (row.task_id) out[row.task_id] = row;
    }
    return out;
  } catch {
    return {};
  }
}

export async function upsertProjectTaskMeta({
  taskId,
  projectType = "affiliate",
  monetizationModel = "",
  contextSummary = "",
  status = "active",
}) {
  const token = sessionStorage.getItem(TOKEN_KEY);
  if (!token || !isProjectTaskId(taskId)) return { ok: false };
  try {
    const res = await fetch(BRIDGE_URL, {
      method: "POST",
      headers: {
        Authorization: `Bearer ${token}`,
        "Content-Type": "application/json",
      },
      body: JSON.stringify({
        action: "upsert_task",
        task_id: taskId.trim(),
        project_type: projectType,
        monetization_model: monetizationModel,
        context_summary: contextSummary,
        status,
      }),
    });
    const data = await res.json().catch(() => ({}));
    return { ok: res.ok, ...data };
  } catch {
    return { ok: false };
  }
}

export async function archiveProjectTask(taskId, archived = true) {
  const token = sessionStorage.getItem(TOKEN_KEY);
  if (!token) {
    return { ok: false, needToken: true, error: `Isi dan simpan Token ${OWNER_DISPLAY_NAME} dulu.` };
  }
  if (!isProjectTaskId(taskId)) return { ok: false, error: "task_id proyek tidak valid." };
  try {
    const res = await fetch(BRIDGE_URL, {
      method: "POST",
      headers: {
        Authorization: `Bearer ${token}`,
        "Content-Type": "application/json",
      },
      body: JSON.stringify({
        action: archived ? "archive_task" : "unarchive_task",
        task_id: taskId.trim(),
      }),
      signal: AbortSignal.timeout(8000),
    });
    const data = await res.json().catch(() => ({}));
    return { ok: res.ok && data.ok !== false, ...data };
  } catch {
    return { ok: false, error: "Gagal menghubungi Edge Function bridge untuk arsip proyek." };
  }
}

export async function unfreezeTiktokGate(taskId) {
  const cleanTid = String(taskId || "").trim();
  const token = getSavedToken();
  if (!cleanTid) return { ok: false, error: "task_id tidak valid." };
  if (!token) return { ok: false, error: "Token akses belum diatur." };
  try {
    const res = await fetch(BRIDGE_URL, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Authorization: `Bearer ${token}`,
      },
      body: JSON.stringify({ action: "unfreeze_tiktok_gate", task_id: cleanTid }),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok || data.ok === false) {
      return { ok: false, error: data.error || `Gagal buka kunci (HTTP ${res.status})` };
    }
    return { ok: true, data };
  } catch (err) {
    return { ok: false, error: err?.message || "Gagal menghubungi server bridge." };
  }
}

export async function markProjectPublished(taskId, published = true) {
  const clean = String(taskId || "").trim();
  if (!isProjectTaskId(clean)) return { ok: false, error: "task_id proyek tidak valid." };
  setTaskPublishedLocal(clean, published);
  const token = sessionStorage.getItem(TOKEN_KEY);
  if (!token) {
    return { ok: true, localOnly: true, task_id: clean, published };
  }
  try {
    const res = await fetch(BRIDGE_URL, {
      method: "POST",
      headers: {
        Authorization: `Bearer ${token}`,
        "Content-Type": "application/json",
      },
      body: JSON.stringify({
        action: published ? "mark_published" : "unmark_published",
        task_id: clean,
      }),
      signal: AbortSignal.timeout(8000),
    });
    const data = await res.json().catch(() => ({}));
    return { ok: res.ok && data.ok !== false, ...data };
  } catch {
    return { ok: true, localOnly: true, task_id: clean, published };
  }
}

export function findLatestEksekusiDraft(messages = [], taskId = "") {
  const cleanTid = String(taskId || "").trim().toLowerCase();
  if (!cleanTid) return null;
  const list = Array.isArray(messages) ? messages : [];
  for (let i = list.length - 1; i >= 0; i -= 1) {
    const m = list[i];
    if (!m || String(m.sender || "").trim() !== "Eksekusi") continue;
    const mtid = String(m.task_id || "").trim().toLowerCase();
    const b = String(m.body || "");
    if (mtid !== cleanTid && !b.toLowerCase().includes(cleanTid)) continue;
    if (/PROMPT\s+(?:GEMINI|FIRST\s+FRAME|GOOGLE\s+FLOW)|FLOW\s+MODE:|BAGIAN\s*(?:2|2A|2B|3)\b/i.test(b)) {
      return m;
    }
  }
  return null;
}

export function extractPublishKitData(taskId, messages = [], projectObj = null) {
  const cleanTid = String(taskId || "").trim();
  if (!cleanTid || cleanTid.toLowerCase() === "general") return null;

  const storageBase = (import.meta.env.VITE_SUPABASE_URL || SUPABASE_URL || "").replace(/\/$/, "");
  const roomMsgs = (Array.isArray(messages) ? messages : []).filter(
    (m) => m && String(m.task_id || "").trim() === cleanTid
  );
  if (roomMsgs.length === 0) return null;

  let videoUrl = "";
  let hasVideo = false;
  let latestRenderMsgId = 0;
  let qaPassMsgId = 0;
  let finalApprovalMsgId = 0;
  let latestRevisionMsgId = 0;
  let productName = "";
  let priceText = "";
  let productUrl = "";
  let formatAudio = "";
  let captionTiktok = "";
  let captionReels = "";
  let onScreenText = "";
  let managerHint = "";
  const enrichedProducts = [];

  for (const m of roomMsgs) {
    const b = String(m.body || "");
    const meta = m.metadata && typeof m.metadata === "object" ? m.metadata : null;

    if (m.sender === "Manager") {
      const mSel = b.match(/(?:Produk|PRODUK TERPILIH|Konsep terpilih)\s*:\s*([^\n|]+)/i);
      if (mSel) managerHint = mSel[1].replace(/[*`]/g, "").trim();
    }

    if (/FLOW_RENDER_READY/i.test(b) && (!meta || meta.video_saved !== false)) {
      hasVideo = true;
      if (m.id > latestRenderMsgId) latestRenderMsgId = m.id;
      const u = meta?.public_urls?.video;
      if (typeof u === "string" && u.startsWith("http")) videoUrl = u;
    }
    if (/FLOW_VIDEO_QA_CHECK/i.test(b)) {
      hasVideo = true;
      const u = meta?.public_urls?.video || b.match(/Video:\s*(https?:\/\/\S+\.mp4\S*)/i)?.[1];
      if (typeof u === "string" && u.startsWith("http")) videoUrl = u;
    }

    if (/SHOPEE_ENRICHED_FOR_EKSEKUSI|SHOPEE_PRODUCT_ENRICHED/i.test(b)) {
      let prods = Array.isArray(meta?.products) ? meta.products : null;
      if (!prods) {
        const jm = b.match(/```json\s*([\s\S]*?)```/i);
        if (jm) {
          try {
            const parsed = JSON.parse(jm[1]);
            if (Array.isArray(parsed?.products)) prods = parsed.products;
          } catch {
            // ignore
          }
        }
      }
      if (Array.isArray(prods)) {
        prods.forEach((pr) => enrichedProducts.push(pr));
      }
    }
  }

  if (!hasVideo) return null;

  // Hitung status Audit Video berdasarkan kronologi SETELAH FLOW_RENDER_READY terbaru (abaikan audit lama)
  for (const m of roomMsgs) {
    if (m.id <= latestRenderMsgId) continue;
    const b = String(m.body || "");
    const meta = m.metadata && typeof m.metadata === "object" ? m.metadata : null;
    if (/FLOW_VIDEO_QA_CHECK/i.test(b)) {
      const aSt = String(meta?.audit_status || "").toUpperCase();
      if (/FAIL|REVISI|GLITCH/.test(aSt)) {
        latestRevisionMsgId = Math.max(latestRevisionMsgId, m.id);
      }
      continue;
    }
    if (m.sender === "QA") {
      if (/\b(REVISI|TIDAK\s+LOLOS|PERLU\s+PERBAIKAN|VISUAL_FAIL|VISUAL_GLITCH)\b/i.test(b)) {
        latestRevisionMsgId = Math.max(latestRevisionMsgId, m.id);
      } else if (/\b(LOLOS|VISUAL_PASS|SIAP\s+PUBLISH)\b/i.test(b)) {
        qaPassMsgId = Math.max(qaPassMsgId, m.id);
      }
    } else if (m.sender === "Owner" && /\b(PERLU\s+PENYESUAIAN|TIDAK\s+SETUJU|REVISI)\b/i.test(b)) {
      latestRevisionMsgId = Math.max(latestRevisionMsgId, m.id);
    } else if (
      m.sender !== "Owner" &&
      m.recipient === "Owner" &&
      /\[(APPROVAL|ESKALASI|BUTUH[- ]APPROVAL)\b/i.test(b)
    ) {
      if (qaPassMsgId > latestRevisionMsgId) {
        finalApprovalMsgId = Math.max(finalApprovalMsgId, m.id);
      }
    }
  }

  const dbSt = String(projectObj?.dbStatus || "").toLowerCase();
  const latestPassId = Math.max(qaPassMsgId, finalApprovalMsgId);
  const isDbReady = dbSt === "ready_to_publish" || dbSt === "published";
  const isVideoAuditPassed =
    (latestPassId > 0 && latestPassId > latestRevisionMsgId) ||
    (isDbReady && latestRevisionMsgId === 0);
  const videoAuditState = isVideoAuditPassed
    ? "passed"
    : dbSt === "video_revision_needed" || latestRevisionMsgId > latestPassId
      ? "revision_needed"
      : "awaiting_audit";
  const anchorMessageId = finalApprovalMsgId || qaPassMsgId || latestRenderMsgId;

  if (!videoUrl && storageBase) {
    videoUrl = `${storageBase}/storage/v1/object/public/project-assets/${encodeURIComponent(cleanTid)}/04_video.mp4`;
  }

  // Cocokkan produk terpilih Manager dengan hasil enrichment Shopee
  if (enrichedProducts.length > 0) {
    const hintLow = managerHint.toLowerCase();
    const chosen =
      (hintLow &&
        enrichedProducts.find((pr) => {
          const t = String(pr.title || pr.name || "").toLowerCase();
          return t && (hintLow.includes(t.slice(0, 18)) || t.includes(hintLow.slice(0, 18)));
        })) ||
      enrichedProducts[0];
    if (chosen) {
      productName = String(chosen.title || chosen.name || "").trim();
      const numP = Number(chosen.price_idr || 0);
      if (numP > 0) priceText = `Rp${numP.toLocaleString("id-ID")}`;
      if (chosen.product_url) productUrl = String(chosen.product_url).trim();
    }
  }

  // Ambil draf Eksekusi terakhir untuk Caption TikTok/Shopee, Caption Reels, Teks Layar, dan FORMAT_AUDIO
  const draftMsg = findLatestEksekusiDraft(roomMsgs, cleanTid);
  const draftBody = String(draftMsg?.body || "");

  if (draftBody) {
    const mFmt = draftBody.match(/(?:^|\n)\s*[-*]?\s*(?:\*\*)?FORMAT_AUDIO(?:\*\*)?\s*:\s*`?\*?([A-Z_]+)\*?`?/i);
    if (mFmt) formatAudio = mFmt[1].trim().toUpperCase();

    if (!productName) {
      const mPr = draftBody.match(/(?:^|\n)\s*[-*]?\s*(?:\*\*)?(?:PRODUCT|Produk)(?:\*\*)?\s*:\s*([^\n,]+)/i);
      if (mPr) productName = mPr[1].replace(/[*`]/g, "").trim();
    }
    if (!priceText) {
      const mRp = draftBody.match(/Rp\s?[\d.,]+/i);
      if (mRp) priceText = mRp[0].replace(/\s+/g, "");
    }
    if (!productUrl) {
      const mUrl = draftBody.match(/https?:\/\/(?:www\.)?shopee\.co\.id\/[^\s)>\]"']+/i);
      if (mUrl) productUrl = mUrl[0].trim();
    }

    // Ekstrak Caption TikTok / Shopee (prioritas label eksplisit, lalu paragraf pertama ber-#affiliate)
    const cleanBlock = (s) =>
      String(s || "")
        .replace(/^```[a-z]*\s*/i, "")
        .replace(/\s*```$/i, "")
        .replace(/^\s*[-*]\s*/, "")
        .trim();

    const mCapTik = draftBody.match(
      /(?:^|\n)\s*(?:#+\s*)?(?:[-*]\s*)?(?:\*\*)?(?:Caption\s*(?:singkat|TikTok(?:\s*\/\s*Shopee)?|Shopee(?:\s*\/\s*TikTok)?|Utama)[^\n:]*)\s*:\s*([\s\S]+?)(?=(?:\n\s*(?:#+\s*)?(?:[-*]\s*)?(?:\*\*)?(?:Caption\s*(?:Reels|IG|Instagram)|Teks\s*layar|On-?screen|BAGIAN\s*\d|PROMPT\s+|CTA\b|Hashtag\s*cadangan|Catatan\b))|\n\n|$)/i
    );
    if (mCapTik) {
      captionTiktok = cleanBlock(mCapTik[1]);
    } else {
      const paras = draftBody.split(/\n{2,}/).map((p) => p.trim());
      const affPara = paras.find((p) => /#affiliate\b/i.test(p) && !/^\[KATEGORI:/i.test(p) && p.length < 700);
      if (affPara) captionTiktok = cleanBlock(affPara.replace(/^(?:Caption[^:\n]*:\s*)/i, ""));
    }

    // Jika hashtag ada di baris terpisah tepat setelah captionTiktok, ikutkan bila captionTiktok belum punya #affiliate
    if (captionTiktok && !/#affiliate\b/i.test(captionTiktok)) {
      const mHash = draftBody.match(/(?:^|\n)\s*(?:#+\s*)?(?:[-*]\s*)?(?:\*\*)?Hashtag[^\n:]*:\s*([^\n]+)/i);
      if (mHash) captionTiktok = `${captionTiktok}\n\n${mHash[1].trim()}`;
    }

    const mCapReels = draftBody.match(
      /(?:^|\n)\s*(?:#+\s*)?(?:[-*]\s*)?(?:\*\*)?(?:Caption\s*(?:IG\s*)?Reels[^\n:]*|Caption\s*Instagram[^\n:]*)\s*:\s*([\s\S]+?)(?=(?:\n\s*(?:#+\s*)?(?:[-*]\s*)?(?:\*\*)?(?:Caption\s+|Teks\s*layar|On-?screen|BAGIAN\s*\d|PROMPT\s+|Catatan\b))|\n\n|$)/i
    );
    if (mCapReels) {
      captionReels = cleanBlock(mCapReels[1]);
    }

    const mTeks = draftBody.match(
      /(?:^|\n)\s*(?:#+\s*)?(?:[-*]\s*)?(?:\*\*)?(?:Teks\s*layar|On-?screen\s*text|Overlay\s*teks)[^\n:]*:\s*([\s\S]+?)(?=(?:\n\s*(?:#+\s*)?(?:[-*]\s*)?(?:\*\*)?(?:Caption\b|Hashtag\b|BAGIAN\s*\d|PROMPT\s+|VO\b|Catatan\b))|\n\n|$)/i
    );
    if (mTeks) {
      onScreenText = cleanBlock(mTeks[1]);
    }
  }

  if (!productUrl) {
    for (const m of roomMsgs) {
      const mu = String(m.body || "").match(/https?:\/\/(?:www\.)?shopee\.co\.id\/[^\s)>\]"']+/i);
      if (mu) {
        productUrl = mu[0].trim();
        break;
      }
    }
  }
  if (!priceText) {
    for (const m of roomMsgs) {
      const mr = String(m.body || "").match(/Rp\s?[\d.,]+/i);
      if (mr) {
        priceText = mr[0].replace(/\s+/g, "");
        break;
      }
    }
  }

  return {
    taskId: cleanTid,
    videoUrl,
    productName: productName || managerHint || projectObj?.topicLabel || cleanTid,
    priceText: priceText || "Cek di Shopee",
    productUrl,
    formatAudio: formatAudio || (projectObj?.projectType === "affiliate" ? "SILENT_ACTION_BROLL" : "-"),
    captionTiktok,
    captionReels,
    onScreenText,
    isPublished: Boolean(projectObj?.isPublished || isTaskPublishedLocal(cleanTid)),
    isVideoAuditPassed,
    videoAuditState,
    anchorMessageId,
  };
}

export async function postBridgeMessage(recipient, body, taskId) {
  const token = sessionStorage.getItem(TOKEN_KEY);
  if (!token) {
    return {
      ok: false,
      needToken: true,
      error: `Isi dan simpan Token ${OWNER_DISPLAY_NAME} dulu di Sesi ${OWNER_DISPLAY_NAME}.`,
    };
  }
  try {
    const res = await fetch(`${BRIDGE_URL}/post`, {
      method: "POST",
      headers: {
        Authorization: `Bearer ${token}`,
        "Content-Type": "application/json",
      },
      body: JSON.stringify({
        recipient,
        body,
        task_id: taskId || null,
      }),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      return {
        ok: false,
        error: `Gagal terkirim: ${data.error || `HTTP ${res.status}`}. Periksa Token ${OWNER_DISPLAY_NAME}.`,
      };
    }
    return { ok: true, id: data.id };
  } catch {
    return { ok: false, error: "Gagal terkirim: tidak bisa menghubungi Edge Function bridge." };
  }
}

export async function triggerScoutDiscover({ keyword, limit = 20, taskId = null, postMessage }) {
  const cleanKw = (keyword || "").trim();
  const maxProducts = Math.max(1, Math.min(50, Number(limit) || 20));
  const cleanTid = isProjectTaskId(taskId) ? taskId.trim() : null;

  // Try direct local HTTP bridge (:8765/discover) first
  try {
    const res = await fetch(`${LOCAL_SCOUT_URL}/discover`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ keyword: cleanKw, max_products: maxProducts, task_id: cleanTid }),
      signal: AbortSignal.timeout(8000),
    });
    if (res.ok) {
      markFlowRenderTriggered(cleanTid);
      const data = await res.json().catch(() => ({}));
      return {
        ok: true,
        via: "local",
        message: `Scout Terlaris jalan langsung lewat bridge lokal (:8765) untuk "${cleanKw}".`,
        data,
      };
    }
  } catch {
    // Fall back to Supabase Bridge event [RUN_SHOPEE_SCOUT]
  }

  const payload = { keyword: cleanKw, limit: maxProducts };
  if (cleanTid) payload.task_id = cleanTid;
  const body = `[RUN_SHOPEE_SCOUT] ${JSON.stringify(payload)}`;
  const res = await postMessage("RnD", body, cleanTid);
  if (res.ok) {
    return {
      ok: true,
      via: "supabase",
      id: res.id,
      message: `Perintah [RUN_SHOPEE_SCOUT] terkirim ke bridge (#${res.id}). Worker lokal akan memprosesnya.`,
    };
  }
  return res;
}

export async function triggerQaApproveEnrich({ taskId = null, approvedProducts = [], postMessage }) {
  const cleanTid = isProjectTaskId(taskId) ? taskId.trim() : null;
  const items = approvedProducts.filter((p) => p && p.product_url);

  // Try direct local HTTP bridge (:8765/qa-approved) first
  try {
    const res = await fetch(`${LOCAL_SCOUT_URL}/qa-approved`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ task_id: cleanTid, approved_products: items }),
      signal: AbortSignal.timeout(8000),
    });
    if (res.ok) {
      markFlowRenderTriggered(cleanTid);
      const data = await res.json().catch(() => ({}));
      return {
        ok: true,
        via: "local",
        message: `Approve QA & Tarik Detail jalan langsung lewat bridge lokal (:8765) untuk ${items.length} produk.`,
        data,
      };
    }
  } catch {
    // Fall back to Supabase Bridge event [QA_APPROVED_PRODUCTS]
  }

  const payload = { approved_products: items };
  if (cleanTid) payload.task_id = cleanTid;
  const body = `[QA_APPROVED_PRODUCTS] ${JSON.stringify(payload)}`;
  const res = await postMessage("Eksekusi", body, cleanTid);
  if (res.ok) {
    return {
      ok: true,
      via: "supabase",
      id: res.id,
      message: `Perintah [QA_APPROVED_PRODUCTS] terkirim ke bridge (#${res.id}) untuk ${items.length} produk.`,
    };
  }
  return res;
}

export const LOCAL_FLOW_URL = "http://127.0.0.1:8766";
export const MUSE_WATCHER_URL = "http://127.0.0.1:8767";

export function resolveTaskIdFromMessage(taskId, rawText = "") {
  if (isProjectTaskId(taskId)) return taskId.trim();
  const text = String(rawText || "");
  const tagged = text.match(/\[TUGAS:\s*([A-Za-z0-9_-]{3,40})\]/i);
  if (tagged && isProjectTaskId(tagged[1])) return tagged[1].trim();
  const projMatch = text.match(/\b(PROJECT-\d{8}-\d{6})\b/i);
  if (projMatch && isProjectTaskId(projMatch[1])) return projMatch[1].trim();
  return null;
}

export async function triggerFlowStudioPipeline({
  taskId = null,
  rawDraft = "",
  projectType = "affiliate",
}) {
  const cleanTid = resolveTaskIdFromMessage(taskId, rawDraft) || "UGC-RENDER";
  const cleanType = normalizeProjectType(projectType) || detectProjectTypeFromText(rawDraft) || "affiliate";
  try {
    const res = await fetch(`${LOCAL_FLOW_URL}/render-pipeline`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        task_id: cleanTid,
        raw_draft: rawDraft,
        project_type: cleanType,
      }),
      signal: AbortSignal.timeout(8000),
    });
    if (res.ok) {
      markFlowRenderTriggered(cleanTid);
      const data = await res.json().catch(() => ({}));
      return {
        ok: true,
        message: `Pipeline Drive & Flow Studio jalan (:8766). Cek Chrome FlowStudio & folder G:\\My Drive\\Muse-Creative-Lab\\Projects\\${cleanTid}.`,
        data,
      };
    }
    return { ok: false, error: `Worker Flow Studio merespons HTTP ${res.status}` };
  } catch {
    return {
      ok: false,
      error: "Worker Flow Studio (:8766) belum aktif. Jalankan mulai-semua-worker.bat dulu.",
    };
  }
}

export async function retryFlowStage({
  taskId,
  stage,
  customPrompt = "",
  draftText = "",
  cascade = false,
  projectType = "",
}) {
  const cleanTid = resolveTaskIdFromMessage(taskId, draftText) || String(taskId || "").trim();
  const cleanStage = String(stage || "").trim().toLowerCase();
  if (!cleanTid || !["product_set", "storyboard", "first_frame", "video"].includes(cleanStage)) {
    return { ok: false, error: "task_id dan stage (product_set|storyboard|first_frame|video) wajib valid." };
  }
  try {
    const res = await fetch(`${LOCAL_FLOW_URL}/retry-stage`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        task_id: cleanTid,
        stage: cleanStage,
        custom_prompt: String(customPrompt || "").trim(),
        draft_text: String(draftText || ""),
        cascade: Boolean(cascade),
        project_type: String(projectType || "").trim(),
      }),
      signal: AbortSignal.timeout(10000),
    });
    const data = await res.json().catch(() => ({}));
    if (res.ok && data.ok !== false) {
      markFlowRenderTriggered(cleanTid);
      return {
        ok: true,
        message: `Retry tahap ${cleanStage} dimulai (:8766) dengan Smart Resume [SKIP].`,
        data,
      };
    }
    return { ok: false, error: data.error || `Worker Flow Studio merespons HTTP ${res.status}` };
  } catch {
    return {
      ok: false,
      error: "Worker Flow Studio (:8766) belum aktif di PC lokal.",
    };
  }
}

export function getProjectProductImageUrl(taskId, cacheBust = 0) {
  const cleanTid = String(taskId || "").trim();
  if (!cleanTid) return "";
  return `${LOCAL_FLOW_URL}/project-product-image?task_id=${encodeURIComponent(cleanTid)}&t=${cacheBust || Date.now()}`;
}

export async function selectProjectProductImage({
  taskId,
  imageUrl = "",
  imageBase64 = "",
}) {
  const cleanTid = resolveTaskIdFromMessage(taskId, "") || String(taskId || "").trim();
  if (!cleanTid || (!imageUrl && !imageBase64)) {
    return { ok: false, error: "task_id dan imageUrl atau imageBase64 wajib diisi." };
  }
  try {
    const res = await fetch(`${LOCAL_FLOW_URL}/select-product-image`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        task_id: cleanTid,
        image_url: String(imageUrl || "").trim(),
        image_base64: String(imageBase64 || "").trim(),
      }),
      signal: AbortSignal.timeout(20000),
    });
    const data = await res.json().catch(() => ({}));
    if (res.ok && data.ok !== false) {
      return {
        ok: true,
        message: "Foto produk 00_product_raw.jpg diperbarui — siap render bersih!",
        data,
      };
    }
    return { ok: false, error: data.error || `Worker Flow Studio merespons HTTP ${res.status}` };
  } catch {
    return {
      ok: false,
      error: "Worker Flow Studio (:8766) belum aktif di PC lokal.",
    };
  }
}

export async function refreshGeminiCookies() {
  try {
    const res = await fetch(`${LOCAL_FLOW_URL}/refresh-gemini-cookies`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: "{}",
      signal: AbortSignal.timeout(35000),
    });
    const data = await res.json().catch(() => ({}));
    if (res.ok && data.ok) {
      return {
        ok: true,
        message: `Cookie Gemini diperbarui (${data.cookie_count || 0} cookie). HTTP Hybrid siap!`,
        data,
      };
    }
    return { ok: false, error: data.error || `Gagal refresh cookie (HTTP ${res.status})` };
  } catch {
    return { ok: false, error: "Worker Flow Studio (:8766) belum aktif di PC lokal." };
  }
}

export async function fetchGeminiQuota() {
  try {
    const res = await fetch(`${LOCAL_FLOW_URL}/gemini-quota`, {
      method: "GET",
      signal: AbortSignal.timeout(20000),
    });
    const data = await res.json().catch(() => ({}));
    if (res.ok && data.ok) {
      return { ok: true, data };
    }
    return { ok: false, error: data.error || `Gagal cek kuota (HTTP ${res.status})` };
  } catch {
    return { ok: false, error: "Worker Flow Studio (:8766) belum aktif di PC lokal." };
  }
}

export async function scrapeMuseUsage(role = "semua") {
  const cleanRole = String(role || "semua").trim();
  const isAll = cleanRole.toLowerCase() === "semua";
  const timeoutMs = isAll ? 90000 : 45000;
  const startedAtMs = Date.now();

  async function tryRecoverFromCache() {
    const cacheRes = await fetchLocalUsageCache();
    if (!cacheRes?.ok || !cacheRes.agents) return null;
    if (!isAll) {
      const entry = cacheRes.agents[cleanRole];
      const ts = entry?.scraped_at ? new Date(entry.scraped_at).getTime() : 0;
      if (entry && ts >= startedAtMs - 3000) {
        return {
          ok: true,
          recoveredFromCache: true,
          data: { ok: true, role: cleanRole, data: entry },
        };
      }
      return null;
    }
    const freshResults = {};
    let anyFresh = false;
    for (const [r, entry] of Object.entries(cacheRes.agents)) {
      const ts = entry?.scraped_at ? new Date(entry.scraped_at).getTime() : 0;
      if (entry && ts >= startedAtMs - 3000) {
        freshResults[r] = { ok: true, role: r, data: entry };
        anyFresh = true;
      }
    }
    if (anyFresh) {
      return {
        ok: true,
        recoveredFromCache: true,
        data: { ok: true, role: "semua", results: freshResults, cache: cacheRes },
      };
    }
    return null;
  }

  try {
    const res = await fetch(`${MUSE_WATCHER_URL}/scrape-usage`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ role: cleanRole }),
      signal: AbortSignal.timeout(timeoutMs),
    });
    const data = await res.json().catch(() => ({}));
    if (res.ok && data.ok) {
      return { ok: true, data };
    }
    const rawErr = String(data.error || "").trim();
    if (res.status >= 500 || /timeout/i.test(rawErr)) {
      const recovered = await tryRecoverFromCache();
      if (recovered) return recovered;
    }
    const cleanErr =
      rawErr && !/:\s*$/.test(rawErr)
        ? rawErr
        : `Gagal memindai limit ${cleanRole} (HTTP ${res.status})`;
    return {
      ok: false,
      status: data.status || "",
      error: cleanErr,
      data,
    };
  } catch (err) {
    const errName = String(err?.name || "");
    const errMsg = String(err?.message || "").trim();
    const isTimeout = errName === "TimeoutError" || errName === "AbortError" || /timeout|aborted/i.test(errMsg);
    if (isTimeout) {
      const recovered = await tryRecoverFromCache();
      if (recovered) return recovered;
      return {
        ok: false,
        status: "timeout",
        error: `Timeout (>${Math.round(timeoutMs / 1000)}d) — worker masih memproses di latar belakang`,
      };
    }
    if (/failed to fetch|networkerror|load failed/i.test(errMsg)) {
      return {
        ok: false,
        status: "offline",
        error: "Worker lokal :8767 tidak terjangkau",
      };
    }
    return {
      ok: false,
      status: "error",
      error: errMsg || "Gagal menghubungi worker :8767",
    };
  }
}

export async function fetchLocalUsageCache() {
  try {
    const res = await fetch(`${MUSE_WATCHER_URL}/usage-cache`, {
      method: "GET",
      signal: AbortSignal.timeout(2500),
    });
    const data = await res.json().catch(() => ({}));
    if (res.ok && data.ok) {
      return { ok: true, agents: data.agents || {}, updated_at: data.updated_at || null };
    }
    return { ok: false, agents: {} };
  } catch {
    return { ok: false, agents: {} };
  }
}

export async function fetchCloudUsageSnapshot() {
  try {
    const token = getSavedToken();
    const headers = token ? { Authorization: `Bearer ${token}` } : {};
    const res = await fetch(`${BRIDGE_URL}/usage-snapshot`, {
      method: "GET",
      headers,
      signal: AbortSignal.timeout(8000),
    });
    const data = await res.json().catch(() => ({}));
    if (res.ok && data.ok) {
      return { ok: true, agents: data.agents || {}, updated_at: data.updated_at || null };
    }
    return { ok: false, agents: {} };
  } catch {
    return { ok: false, agents: {} };
  }
}

export async function triggerGenerateAsset({ type = "character", description = "", filename = "" }) {
  const cleanType = type === "environment" ? "environment" : "character";
  const cleanDesc = (description || "").trim();
  const cleanName = (filename || "").trim();
  if (!cleanDesc) {
    return { ok: false, error: "Deskripsi karakter atau lokasi wajib diisi." };
  }
  try {
    const res = await fetch(`${LOCAL_FLOW_URL}/generate-asset`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ type: cleanType, description: cleanDesc, filename: cleanName }),
      signal: AbortSignal.timeout(8000),
    });
    if (res.ok) {
      markFlowRenderTriggered(cleanTid);
      const data = await res.json().catch(() => ({}));
      const folderLabel = cleanType === "character" ? "Assets\\Character-Set" : "Assets\\Environment-Set";
      return {
        ok: true,
        message: `Generator 11-panel ${cleanType} jalan di Gemini Web (:8766). Hasil akan tersimpan ke G:\\My Drive\\Muse-Creative-Lab\\${folderLabel}\\`,
        data,
      };
    }
    const errBody = await res.json().catch(() => ({}));
    return { ok: false, error: errBody.error || `Worker Flow Studio merespons HTTP ${res.status}` };
  } catch {
    return {
      ok: false,
      error: "Worker Flow Studio (:8766) belum aktif. Jalankan mulai-semua-worker.bat dulu.",
    };
  }
}

async function probeWorkerHealth(name, url) {
  try {
    const res = await fetch(`${url}/health`, {
      method: "GET",
      signal: AbortSignal.timeout(3500),
    });
    if (!res.ok) {
      return { name, url, online: false, detail: `HTTP ${res.status}` };
    }
    const data = await res.json().catch(() => ({}));
    return { name, url, online: true, detail: JSON.stringify(data) };
  } catch (err) {
    return { name, url, online: false, detail: err?.message || "Gagal terhubung / timeout" };
  }
}

function summarizeMessageMetadata(m) {
  let meta = m.metadata && typeof m.metadata === "object" ? m.metadata : null;
  if (!meta && typeof m.body === "string") {
    const match = m.body.match(/```json\s*([\s\S]*?)```/i);
    if (match) {
      try {
        meta = JSON.parse(match[1]);
      } catch {
        meta = null;
      }
    }
  }
  const evMatch = (m.body || "").match(
    /\[(SHOPEE_CANDIDATES_READY|SHOPEE_ENRICHED_FOR_EKSEKUSI|FLOW_RENDER_READY|RUN_SHOPEE_SCOUT|QA_APPROVED_PRODUCTS)\]/i
  );
  const parts = [];
  if (evMatch) parts.push(`event_type=${evMatch[1].toUpperCase()}`);
  if (meta) {
    if (meta.event_type && !evMatch) parts.push(`event_type=${meta.event_type}`);
    if (meta.stage) parts.push(`stage=${meta.stage}`);
    if (meta.keyword) parts.push(`keyword="${meta.keyword}"`);
    if (typeof meta.total_candidates === "number") parts.push(`total_candidates=${meta.total_candidates}`);
    if (typeof meta.total_products === "number") parts.push(`total_products=${meta.total_products}`);
    if (Array.isArray(meta.approved_products)) parts.push(`approved_products=${meta.approved_products.length}`);
    if (Array.isArray(meta.files)) parts.push(`files=${meta.files.length}`);
    if (meta.raw_product_image) parts.push(`raw_product_image=OK`);
    if (meta.available_assets) {
      const cLen = (meta.available_assets.character_set || []).length;
      const eLen = (meta.available_assets.environment_set || []).length;
      parts.push(`stok_char=${cLen}, stok_env=${eLen}`);
    }
  }
  return parts.length > 0 ? parts.join(" | ") : "-";
}

export async function buildSupervisorSnapshot({ messages = [], projects = [], taskIdFilter = "" }) {
  const nowStr = formatDateTimeWIB(new Date().toISOString());
  const scopeLabel = taskIdFilter ? `Task #${taskIdFilter}` : "Semua Aktivitas Terbaru";

  const [scoutHealth, flowHealth, museHealth, tiktokHealth, dbTasksRes] = await Promise.all([
    probeWorkerHealth("Shopee Scout (:8765)", LOCAL_SCOUT_URL),
    probeWorkerHealth("Flow Studio (:8766)", LOCAL_FLOW_URL),
    probeWorkerHealth("Muse Wake Watcher (:8767)", MUSE_WATCHER_URL),
    probeWorkerHealth("TikTok Scout (:8768)", LOCAL_TIKTOK_URL),
    supabase
      .from("tasks")
      .select("task_id, status, last_event, updated_at")
      .order("updated_at", { ascending: false })
      .limit(20)
      .then((r) => r)
      .catch((err) => ({ data: null, error: err })),
  ]);

  const dbTaskMap = new Map();
  if (Array.isArray(dbTasksRes?.data)) {
    for (const row of dbTasksRes.data) {
      if (row.task_id) dbTaskMap.set(row.task_id, row);
    }
  }

  const targetProjects = taskIdFilter
    ? projects.filter((p) => p.id === taskIdFilter)
    : projects.slice(0, 15);

  const taskLines = [];
  const listedIds = new Set();
  for (const p of targetProjects) {
    listedIds.add(p.id);
    const dbRow = dbTaskMap.get(p.id);
    const stepDurations = (p.stepTimings || [])
      .map((s) => `${s.role || s.label || "-"}: ${s.durationLabel || "-"}`)
      .join(", ");
    const dbStatus = dbRow ? `${dbRow.status}${dbRow.last_event ? ` (${dbRow.last_event})` : ""}` : "-";
    taskLines.push(
      `- **#${p.id}** | Tahap UI: ${p.stageLabel || "-"} | Status DB tasks: ${dbStatus} | Total durasi: ${p.totalDurationLabel || "-"} | Rincian: ${stepDurations || "-"}`
    );
  }
  for (const [tid, row] of dbTaskMap.entries()) {
    if (listedIds.has(tid)) continue;
    if (taskIdFilter && tid !== taskIdFilter) continue;
    taskLines.push(
      `- **#${tid}** | Status DB tasks: ${row.status}${row.last_event ? ` (${row.last_event})` : ""} | Diperbarui: ${formatDateTimeWIB(row.updated_at)}`
    );
  }

  const filteredMessages = taskIdFilter
    ? messages.filter((m) => (m.task_id || "").trim() === taskIdFilter)
    : messages;
  const last30 = filteredMessages.slice(-30);

  const msgBlocks = last30.map((m) => {
    const tid = m.task_id || "general";
    const metaSummary = summarizeMessageMetadata(m);
    const bodyClean = (m.body || "").trim();
    return [
      `### #${m.id} | ${formatDateTimeWIB(m.created_at)} | ${m.sender} -> ${m.recipient} | task_id: ${tid}`,
      `- Metadata: ${metaSummary}`,
      bodyClean,
    ].join("\n");
  });

  const sections = [
    `# Laporan Snapshot Supervisor - ${APP_NAME}`,
    `- Waktu Snapshot: ${nowStr}`,
    `- Cakupan Filter: ${scopeLabel}`,
    "",
    "## 1. Status Koneksi Worker Lokal",
    `- ${scoutHealth.name}: **${scoutHealth.online ? "ONLINE" : "OFFLINE"}** (${scoutHealth.detail})`,
    `- ${flowHealth.name}: **${flowHealth.online ? "ONLINE" : "OFFLINE"}** (${flowHealth.detail})`,
    `- ${museHealth.name}: **${museHealth.online ? "ONLINE" : "OFFLINE"}** (${museHealth.detail})`,
    `- ${tiktokHealth.name}: **${tiktokHealth.online ? "ONLINE" : "OFFLINE"}** (${tiktokHealth.detail})`,
    "",
    "## 2. Status Tabel Tasks & Durasi Tahapan",
    ...(taskLines.length > 0
      ? taskLines
      : [
          dbTasksRes?.error
            ? `- Belum ada data tasks (catatan query: ${dbTasksRes.error.message || "tabel tasks belum tersedia"}).`
            : "- Belum ada task aktif pada filter ini.",
        ]),
    "",
    `## 3. Kronologi ${last30.length} Pesan Terakhir`,
    ...(msgBlocks.length > 0 ? msgBlocks : ["- Tidak ada pesan pada filter ini."]),
  ];

  return sections.join("\n");
}

export async function getHibernationStatus() {
  const token = sessionStorage.getItem(TOKEN_KEY);
  if (token) {
    try {
      const res = await fetch(`${BRIDGE_URL}/hibernation`, {
        method: "GET",
        headers: { Authorization: `Bearer ${token}` },
        signal: AbortSignal.timeout(6000),
      });
      if (res.ok) {
        const data = await res.json().catch(() => ({}));
        return {
          ok: true,
          paused: Boolean(data?.paused),
          reason: String(data?.reason || ""),
          updated_at: String(data?.updated_at || ""),
        };
      }
    } catch {
      // fallback ke baca tabel app_settings
    }
  }
  try {
    const { data, error } = await supabase
      .from("app_settings")
      .select("value, updated_at")
      .eq("key", "agent_hibernation")
      .maybeSingle();
    if (!error && data) {
      const val = data.value && typeof data.value === "object" ? data.value : {};
      return {
        ok: true,
        paused: val.paused === true || data.value === true,
        reason: String(val.reason || ""),
        updated_at: String(data.updated_at || ""),
      };
    }
  } catch {
    // ignore
  }
  return { ok: false, paused: false, reason: "", updated_at: "" };
}

export async function setHibernationStatus(paused, reason = "") {
  const token = sessionStorage.getItem(TOKEN_KEY);
  if (!token) {
    return {
      ok: false,
      needToken: true,
      error: `Isi dan simpan Token ${OWNER_DISPLAY_NAME} dulu di Sesi ${OWNER_DISPLAY_NAME}.`,
    };
  }
  try {
    const res = await fetch(`${BRIDGE_URL}/hibernation`, {
      method: "POST",
      headers: {
        Authorization: `Bearer ${token}`,
        "Content-Type": "application/json",
      },
      body: JSON.stringify({ paused: Boolean(paused), reason: String(reason || "") }),
      signal: AbortSignal.timeout(8000),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      return {
        ok: false,
        error: data?.error || `HTTP ${res.status}`,
      };
    }
    return {
      ok: true,
      paused: Boolean(data?.paused),
      reason: String(data?.reason || ""),
      updated_at: String(data?.updated_at || ""),
    };
  } catch {
    return { ok: false, error: "Gagal menghubungi endpoint /bridge/hibernation." };
  }
}

export async function fetchAllLocalWorkersHealth() {
  const probe = async (key, name, url) => {
    try {
      const res = await fetch(`${url}/health`, {
        method: "GET",
        signal: AbortSignal.timeout(2500),
      });
      if (!res.ok) {
        return {
          key,
          name,
          url,
          online: false,
          browser_state: "stopped",
          active_job: null,
          needs_manual_action: false,
          manual_reason: "",
          data: null,
        };
      }
      const data = await res.json().catch(() => ({}));
      return {
        key,
        name,
        url,
        online: true,
        browser_state: data?.browser_state || "stopped",
        active_job: data?.active_job || null,
        needs_manual_action: Boolean(data?.needs_manual_action),
        manual_reason: String(data?.manual_reason || ""),
        data,
      };
    } catch {
      return {
        key,
        name,
        url,
        online: false,
        browser_state: "stopped",
        active_job: null,
        needs_manual_action: false,
        manual_reason: "",
        data: null,
      };
    }
  };

  const [scout, flow, muse, tiktok] = await Promise.all([
    probe("scout", "Shopee Scout (:8765)", LOCAL_SCOUT_URL),
    probe("flow", "Flow Studio (:8766)", LOCAL_FLOW_URL),
    probe("muse", "Muse Wake Watcher (:8767)", MUSE_WATCHER_URL),
    probe("tiktok", "TikTok Scout (:8768)", LOCAL_TIKTOK_URL),
  ]);

  const manualAlerts = [];
  if (scout.online && scout.needs_manual_action) {
    manualAlerts.push({
      id: "scout-manual",
      workerName: "Shopee Scout",
      url: LOCAL_SCOUT_URL,
      role: null,
      reason: scout.manual_reason || "Login / CAPTCHA Shopee terdeteksi",
    });
  }
  if (flow.online && flow.needs_manual_action) {
    manualAlerts.push({
      id: "flow-manual",
      workerName: "Flow Studio",
      url: LOCAL_FLOW_URL,
      role: null,
      reason: flow.manual_reason || "Perlu verifikasi manual di Chrome FlowStudio",
    });
  }
  if (tiktok.online && tiktok.needs_manual_action) {
    manualAlerts.push({
      id: "tiktok-manual",
      workerName: "TikTok Scout",
      url: LOCAL_TIKTOK_URL,
      role: null,
      reason: tiktok.manual_reason || "TikTok meminta verifikasi CAPTCHA/Login di Chrome TikTokScout",
    });
  }
  if (muse.online && muse.data?.agents && typeof muse.data.agents === "object") {
    Object.entries(muse.data.agents).forEach(([role, info]) => {
      if (info?.status === "needs_login") {
        manualAlerts.push({
          id: `muse-${role}`,
          workerName: `Muse (${role})`,
          url: MUSE_WATCHER_URL,
          role,
          reason: info?.last_error || `Akun Muse ${role} perlu login ulang`,
        });
      }
    });
  }

  const onlineCount = [scout, flow, muse, tiktok].filter((w) => w.online).length;
  return { scout, flow, muse, tiktok, onlineCount, totalCount: 4, manualAlerts };
}

export function openWorkerLogStream(baseUrl, onEntry, onError) {
  if (typeof window === "undefined" || typeof window.EventSource === "undefined") {
    if (onError) onError(new Error("EventSource tidak didukung browser."));
    return () => {};
  }
  let es = null;
  try {
    es = new EventSource(`${baseUrl}/live-logs`);
    es.onmessage = (ev) => {
      try {
        const parsed = JSON.parse(ev.data);
        if (onEntry) onEntry(parsed);
      } catch {
        // abaikan komentar/keepalive
      }
    };
    es.onerror = (err) => {
      if (onError) onError(err);
    };
  } catch (err) {
    if (onError) onError(err);
  }
  return () => {
    try {
      if (es) es.close();
    } catch {
      // ignore
    }
  };
}

export async function controlWorkerBrowser(baseUrl, action, role = null) {
  const endpoint =
    action === "show" || action === "show-browser"
      ? "show-browser"
      : action === "hide" || action === "hide-browser"
        ? "hide-browser"
        : String(action || "").replace(/^\/+/, "");
  const payload = role ? { role } : {};
  try {
    const res = await fetch(`${baseUrl}/${endpoint}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
      signal: AbortSignal.timeout(10000),
    });
    const data = await res.json().catch(() => ({}));
    return { ok: res.ok, ...data };
  } catch (err) {
    return { ok: false, error: err?.message || "Worker tidak merespons" };
  }
}

export async function triggerManualWakeAgent(role = "semua") {
  try {
    const res = await fetch(`${MUSE_WATCHER_URL}/wake`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ role }),
      signal: AbortSignal.timeout(8000),
    });
    const data = await res.json().catch(() => ({}));
    return { ok: res.ok, ...data };
  } catch (err) {
    return { ok: false, error: err?.message || "Muse Wake Watcher (:8767) offline" };
  }
}

export function getWorkerScreenshotUrl(baseUrl, role = null) {
  const qs = new URLSearchParams({ t: String(Date.now()) });
  if (role) qs.set("role", role);
  return `${baseUrl}/screenshot?${qs.toString()}`;
}

export async function emergencyStopAllAgents() {
  const stopBody =
    "[DARURAT: STOP_SEMUA_AGENT] [DARI: Owner] [UNTUK: semua] Hentikan paksa semua antrean task yang sedang berjalan, pending, maupun error sekarang juga dan fokus standby untuk task selanjutnya.";

  const callLocalStop = async (url) => {
    try {
      const res = await fetch(`${url}/stop-all`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ reason: "emergency_stop_ui" }),
        signal: AbortSignal.timeout(3000),
      });
      return { ok: res.ok, status: res.status };
    } catch {
      return { ok: false, offline: true };
    }
  };

  const cancelPendingTasks = async () => {
    try {
      const { error } = await supabase
        .from("tasks")
        .update({
          status: "cancelled",
          last_event: "STOP_SEMUA_AGENT",
          updated_at: new Date().toISOString(),
        })
        .not("status", "in", "(completed,cancelled)");
      return { ok: !error, error: error?.message || null };
    } catch (err) {
      return { ok: false, error: err?.message || "skip" };
    }
  };

  const [bridgeRes, tasksRes, scoutStop, flowStop, museStop, tiktokStop] = await Promise.all([
    postBridgeMessage("semua", stopBody, null),
    cancelPendingTasks(),
    callLocalStop(LOCAL_SCOUT_URL),
    callLocalStop(LOCAL_FLOW_URL),
    callLocalStop(MUSE_WATCHER_URL),
    callLocalStop(LOCAL_TIKTOK_URL),
  ]);

  return {
    ok: Boolean(bridgeRes?.ok),
    bridge: bridgeRes,
    tasks: tasksRes,
    scout: scoutStop,
    flow: flowStop,
    muse: museStop,
    tiktok: tiktokStop,
  };
}

export async function checkTikTokScoutHealth() {
  try {
    const res = await fetch(`${LOCAL_TIKTOK_URL}/health`, {
      method: "GET",
      signal: AbortSignal.timeout(2500),
    });
    if (!res.ok) return { online: false, data: null };
    const data = await res.json().catch(() => ({}));
    return { online: true, data };
  } catch {
    return { online: false, data: null };
  }
}

export async function triggerTikTokScout({
  keyword = "",
  productCategory = "",
  maxVideos = 2,
  taskId = "general",
  videoUrls = [],
  postMessage = null,
}) {
  const cleanKw = String(keyword || "").trim();
  const cleanUrls = Array.isArray(videoUrls) ? videoUrls.map((u) => String(u).trim()).filter(Boolean) : [];
  const cleanTid = isProjectTaskId(taskId) ? taskId.trim() : "general";

  if (!cleanKw && cleanUrls.length === 0) {
    return { ok: false, error: "Masukkan keyword produk atau URL video TikTok terlebih dahulu." };
  }

  try {
    const res = await fetch(`${LOCAL_TIKTOK_URL}/discover-trend`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        keyword: cleanKw,
        product_category: productCategory || "",
        max_videos: Math.max(1, Math.min(5, Number(maxVideos) || 2)),
        task_id: cleanTid,
        video_urls: cleanUrls,
      }),
      signal: AbortSignal.timeout(8000),
    });
    if (res.ok) {
      markFlowRenderTriggered(cleanTid);
      const data = await res.json().catch(() => ({}));
      return { ok: true, mode: "local", ...data };
    }
  } catch {
    // Fallback kirim perintah ke Supabase agar worker PC lokal mengambilnya
  }

  const tagBody = `[SCOUT-TIKTOK: ${cleanKw || cleanUrls[0]}]${productCategory ? ` [KATEGORI: ${productCategory}]` : ""}`;
  const senderFn = typeof postMessage === "function" ? postMessage : postBridgeMessage;
  const fallbackRes = await senderFn("RnD", tagBody, cleanTid === "general" ? null : cleanTid);
  if (fallbackRes?.ok) {
    return { ok: true, mode: "bridge_fallback", id: fallbackRes.id };
  }
  return {
    ok: false,
    needToken: Boolean(fallbackRes?.needToken),
    error: fallbackRes?.error || "Worker TikTok Scout (:8768) offline & fallback Supabase gagal.",
  };
}

export async function triggerTikTokBatchScout(presets = [], taskId = "general") {
  try {
    const res = await fetch(`${LOCAL_TIKTOK_URL}/batch-scout`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ presets, task_id: taskId }),
      signal: AbortSignal.timeout(8000),
    });
    const data = await res.json().catch(() => ({}));
    if (res.ok) return { ok: true, ...data };
    return { ok: false, error: data?.error || `HTTP ${res.status}` };
  } catch {
    return {
      ok: false,
      error: "Worker TikTok Scout (:8768) offline. Jalankan start-background-studio.vbs di PC lokal.",
    };
  }
}

export async function fetchViralReferences({ category = "", keyword = "", goldOnly = false, limit = 40 } = {}) {
  const token = sessionStorage.getItem(TOKEN_KEY);
  const qs = new URLSearchParams();
  if (category && category !== "all") qs.set("category", category);
  if (keyword && keyword.trim()) qs.set("keyword", keyword.trim());
  if (goldOnly) qs.set("gold_only", "true");
  qs.set("limit", String(limit));

  if (token) {
    try {
      const res = await fetch(`${BRIDGE_URL}/references?${qs.toString()}`, {
        method: "GET",
        headers: { Authorization: `Bearer ${token}` },
        signal: AbortSignal.timeout(8000),
      });
      if (res.ok) {
        const data = await res.json().catch(() => ({}));
        return { ok: true, references: Array.isArray(data?.references) ? data.references : [] };
      }
    } catch {
      // fallback baca langsung via supabase anon client
    }
  }

  try {
    let q = supabase
      .from("viral_prompt_references")
      .select("*")
      .order("is_gold", { ascending: false })
      .order("views_count", { ascending: false })
      .order("created_at", { ascending: false })
      .limit(limit);
    if (category && category !== "all") q = q.eq("product_category", category);
    if (goldOnly) q = q.eq("is_gold", true);
    if (keyword && keyword.trim()) q = q.ilike("keyword", `%${keyword.trim()}%`);
    const { data, error } = await q;
    if (error) return { ok: false, error: error.message, references: [] };
    return { ok: true, references: data || [] };
  } catch (err) {
    return { ok: false, error: err?.message || "Gagal memuat referensi.", references: [] };
  }
}

export async function toggleGoldReference(id, isGold, ownerNotes = undefined) {
  const token = sessionStorage.getItem(TOKEN_KEY);
  if (!token) {
    return { ok: false, needToken: true, error: `Simpan Token ${OWNER_DISPLAY_NAME} dulu.` };
  }
  const payload = { action: "toggle_gold_reference", id, is_gold: Boolean(isGold) };
  if (typeof ownerNotes === "string") payload.owner_notes = ownerNotes;
  try {
    const res = await fetch(BRIDGE_URL, {
      method: "POST",
      headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
      body: JSON.stringify(payload),
      signal: AbortSignal.timeout(8000),
    });
    const data = await res.json().catch(() => ({}));
    return { ok: res.ok, ...data };
  } catch {
    return { ok: false, error: "Gagal mengubah status Gold Reference." };
  }
}

export async function deleteViralReference(id) {
  const token = sessionStorage.getItem(TOKEN_KEY);
  if (!token) {
    return { ok: false, needToken: true, error: `Simpan Token ${OWNER_DISPLAY_NAME} dulu.` };
  }
  try {
    const res = await fetch(BRIDGE_URL, {
      method: "POST",
      headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
      body: JSON.stringify({ action: "delete_viral_reference", id }),
      signal: AbortSignal.timeout(8000),
    });
    const data = await res.json().catch(() => ({}));
    return { ok: res.ok, ...data };
  } catch {
    return { ok: false, error: "Gagal menghapus referensi." };
  }
}

export async function uploadLocalReferenceVideo({
  file,
  keyword = "",
  productCategory = "fashion",
  sourceUrl = "",
  isGold = true,
}) {
  if (!file) {
    return { ok: false, error: "Pilih file video MP4/MOV terlebih dahulu." };
  }
  if (file.size > 60 * 1024 * 1024) {
    return { ok: false, error: "Ukuran file video maksimal 60 MB." };
  }
  try {
    const base64Data = await new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve(String(reader.result || ""));
      reader.onerror = () => reject(new Error("Gagal membaca file video."));
      reader.readAsDataURL(file);
    });
    const res = await fetch(`${LOCAL_TIKTOK_URL}/analyze-local-video`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        filename: file.name || "local.mp4",
        video_base64: base64Data,
        keyword: String(keyword || "").trim(),
        product_category: productCategory || "general",
        source_url: String(sourceUrl || "").trim(),
        is_gold: Boolean(isGold),
      }),
      signal: AbortSignal.timeout(240000),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      return { ok: false, error: data?.error || `HTTP ${res.status}` };
    }
    return { ok: true, ...data };
  } catch (err) {
    return {
      ok: false,
      error: err?.message || "Worker TikTok Scout (:8768) offline. Pastikan start-background-studio.vbs aktif.",
    };
  }
}

export async function restartBackgroundStudio() {
  const token = sessionStorage.getItem(TOKEN_KEY);
  const headers = { "Content-Type": "application/json" };
  if (token) {
    headers.Authorization = `Bearer ${token}`;
  }
  try {
    const res = await fetch(`${MUSE_WATCHER_URL}/restart-studio`, {
      method: "POST",
      headers,
      body: "{}",
      signal: AbortSignal.timeout(3000),
    });
    const data = await res.json().catch(() => ({}));
    if (res.ok || res.status === 202) {
      return { ok: true, status: data?.status || "restarting" };
    }
    return {
      ok: false,
      error: data?.error || `HTTP ${res.status}`,
      fallbackProtocol: res.status >= 500 ? "muse-studio://restart" : null,
    };
  } catch {
    return {
      ok: false,
      offline: true,
      fallbackProtocol: "muse-studio://restart",
    };
  }
}
