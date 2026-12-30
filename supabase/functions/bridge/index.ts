import { createClient } from "https://esm.sh/@supabase/supabase-js@2";

const corsHeaders = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Headers": "authorization, content-type, apikey",
  "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
};

const EVENT_STATUS_MAP: Record<string, string> = {
  SHOPEE_CANDIDATES_READY: "drafting",
  SHOPEE_ENRICHED_FOR_EKSEKUSI: "enriched",
  TIKTOK_SCOUT_STARTED: "awaiting_tiktok_dna",
  TIKTOK_SCOUT_ERROR: "tiktok_scout_failed",
  FLOW_VISUAL_ASSETS_READY: "rendering",
  FLOW_VIDEO_QA_CHECK: "awaiting_video_audit",
  FLOW_RENDER_READY: "awaiting_video_audit",
  FLOW_RENDER_INCOMPLETE: "incomplete",
};

interface HibernationState {
  paused: boolean;
  reason: string;
  updated_at: string;
}

async function getHibernationState(
  // deno-lint-ignore no-explicit-any
  supabase: any,
): Promise<HibernationState> {
  try {
    const { data, error } = await supabase
      .from("app_settings")
      .select("value, updated_at")
      .eq("key", "agent_hibernation")
      .maybeSingle();
    if (error || !data) {
      return { paused: false, reason: "", updated_at: "" };
    }
    const rawVal = data.value;
    let paused = false;
    let reason = "";
    if (typeof rawVal === "boolean") {
      paused = rawVal;
    } else if (rawVal && typeof rawVal === "object") {
      const obj = rawVal as Record<string, unknown>;
      paused = obj.paused === true;
      reason = typeof obj.reason === "string" ? obj.reason : "";
    } else if (typeof rawVal === "string") {
      try {
        const parsed = JSON.parse(rawVal);
        if (typeof parsed === "boolean") paused = parsed;
        else if (parsed && typeof parsed === "object") {
          paused = (parsed as Record<string, unknown>).paused === true;
          reason = String((parsed as Record<string, unknown>).reason || "");
        }
      } catch {
        paused = rawVal.toLowerCase() === "true";
      }
    }
    return {
      paused,
      reason,
      updated_at: typeof data.updated_at === "string" ? data.updated_at : "",
    };
  } catch {
    return { paused: false, reason: "", updated_at: "" };
  }
}

function escapeRegExp(str: string): string {
  return str.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

function buildRoleGuidance(
  role: string,
  projectType: string,
  hasAdaptiveRefs = false,
): string {
  const r = (role || "").trim().toLowerCase();
  const pt = (projectType || "affiliate").trim().toLowerCase();
  const refHint = hasAdaptiveRefs
    ? " PRIORITAS VISUAL V2: adaptive_visual_references tersedia — serap vibe, pencahayaan nyata Indonesia, optik HP deep-focus (~26mm NO DSLR bokeh), audio_format_recommendation, dan ritmenya, NAMUN jarak framing WAJIB mengikuti anatomi fisik produk (required_framing_for_product: jangan menyalin buta chest-up untuk dress/celana/sepatu!)."
    : "";

  if (pt === "general") {
    return `Mode brainstorming #general: jawab singkat sesuai jobdesc, jangan otomatis membuat task; ajukan [USUL-TASK] bila ide siap diproduksi.${refHint}`;
  }

  const modeHint =
    pt === "animation"
      ? "Mode ANIMATION (3D Pixar/CGI, 60fps, tanpa #affiliate dan tanpa gaya iPhone/vlog)."
      : pt === "short"
        ? "Mode SHORT (drama komedi keluarga 9:16 raw iPhone 18 Pro, dukung multi-cast, produk opsional jika endorse)."
        : "Mode AFFILIATE V2 + ATURAN-017 (Real-TikTok Adaptive Engine: optik HP ~26mm deep focus tanpa DSLR bokeh; dukung DURASI_MODE: 8S_1CLIP | 16S_2CLIPS | 24S_3CLIPS | 32S_4CLIPS dan FORMAT_AUDIO: AMBIENT_PLUS_AUTO_VO sebagai default review informatif, atau SILENT_ACTION_BROLL / HANDS_ONLY_POV / CASUAL_NATIVE_TALK; boleh memakai ENVIRONMENT: TEXT_CONCRETE: <ruang nyata Indonesia> dan CHARACTER: HANDS_ONLY atau CANDID_AUTO: <orang Indonesia biasa> tanpa terpaksa memakai stok IKEA/salon lama; wajib #affiliate).";

  if (r === "manager") {
    return `${modeHint} Manager: jaga estafet tanpa hilang konteks, cek task.render_completed, task.pipeline_frozen, & task.pending_approval_stage (JANGAN menagih ulang approval pra-render jika render_completed=true atau last_event=OWNER_PUBLISH_APPROVED). Jika mode AFFILIATE, brief belum punya arahan visual spesifik, dan adaptive_visual_references belum punya referensi relevan untuk produk terpilih, WAJIB kirim [SCOUT-TIKTOK: <keyword bersih 1 produk>] dulu (JANGAN langsung ke Eksekusi sampai TIKTOK_TREND_READY masuk). Kunci 1 konsep/produk + rekomendasikan DURASI_MODE (8S_1CLIP/16S_2CLIPS/24S_3CLIPS/32S_4CLIPS) & FORMAT_AUDIO (AMBIENT_PLUS_AUTO_VO / SILENT_ACTION_BROLL / HANDS_ONLY_POV / CASUAL_NATIVE_TALK) + framing sesuai fisik produk, kirim ringkasan 3 baris + [APPROVAL] ke Owner setelah QA lolos.${refHint}`;
  }
  if (r === "rnd") {
    return `${modeHint} RnD: fokus riset pasar nyata, kirim [CEK-SHOPEE: <keyword>], [RUN_SHOPEE_SCOUT], atau [SCOUT-TIKTOK: <keyword>], susun angle, rekomendasi DURASI_MODE & FORMAT_AUDIO, & 3 hook aksi fisik berbasis fakta.${refHint}`;
  }
  if (r === "eksekusi") {
    return `${modeHint} Eksekusi V2 (ATURAN-017): wajib tulis FORMAT_AUDIO: (AMBIENT_PLUS_AUTO_VO | SILENT_ACTION_BROLL | HANDS_ONLY_POV | CASUAL_NATIVE_TALK) dan opsional DURASI_MODE: (8S_1CLIP..32S_4CLIPS) + VOICE_GENDER: (wanita|pria), boleh pakai CHARACTER: HANDS_ONLY / CANDID_AUTO: dan ENVIRONMENT: TEXT_CONCRETE:, pisahkan BAGIAN 2 (Storyboard 3 frame vertikal 9:16), BAGIAN 2B atau [SCENE 1..N FIRST FRAME] (Prompt First Frame tunggal bersih), dan BAGIAN 3 atau [SCENE 1..N FLOW] (Prompt Google Flow dengan interaksi fisik produk konkret + blok Audio: tegas, TANPA kata hyper-realistic/photorealistic/8k/iPhone 18 Pro/ProRes/Rec.709/shallow depth of field/bokeh/filmic warmth), kirim ke QA.${refHint}`;
  }
  if (r === "qa") {
    return `${modeHint} QA V2 (ATURAN-017): audit kelayakan produk, pastikan FORMAT_AUDIO (termasuk AMBIENT_PLUS_AUTO_VO) + BAGIAN 2B/[SCENE 1 FIRST FRAME] + blok Audio: di BAGIAN 3/[SCENE 1 FLOW] patuh standar V2 (bebas istilah DSLR/bokeh/AI sintetis, framing cocok dengan fisik produk, ada aksi sentuh/gerak produk nyata), sebelum mengembalikan ke Manager.${refHint}`;
  }
  return `${modeHint} Ikuti estafet Manager -> RnD -> Eksekusi -> QA dan tunggu persetujuan Owner sebelum render/publish.${refHint}`;
}

function detectCategoryFromProductName(text: string): string {
  const low = String(text || "").toLowerCase();
  if (/motor|jok|handgrip|spion|helm|plat\s+nomor|knalpot|lampu\s+motor|otomotif|mobil|stang|velg|ban\s+motor/.test(low)) return "automotive";
  if (/sepatu|sandal|sneaker|loafer|boots|heels|footwear|selop/.test(low)) return "footwear";
  if (/\b(?:tanktop|tank top|daster|outer|celana|rok|blouse|dress|kemeja|kaos|cardigan|hoodie|sweater|kulot|gamis|hijab|baju|atasan|jaket|tas|dompet|fashion)\b/.test(low)) return "fashion";
  if (/serum|sunscreen|skincare|toner|moisturizer|lip|cushion|parfum|sabun|facial|cream/.test(low)) return "skincare";
  if (/tws|earbuds|powerbank|charger|kabel|hp|casing|tripod|mic|smartwatch|gadget|lampu/.test(low)) return "gadget";
  if (/tumbler|botol|panci|wajan|blender|rak|sprei|bantal|dapur|home|vacuum|kipas/.test(low)) return "home_living";
  return "general";
}

function hasValidQaApprovedProductsPayload(
  rawText: string,
  meta: Record<string, unknown> | null,
): boolean {
  if (
    meta &&
    Array.isArray(meta.approved_products) &&
    meta.approved_products.length > 0
  ) {
    return true;
  }
  const text = String(rawText || "");
  if (!/\[QA_APPROVED_PRODUCTS\]/i.test(text)) {
    return false;
  }
  const jsonCandidates: string[] = [];
  const fenced = text.match(/```json\s*([\s\S]*?)```/i);
  if (fenced && fenced[1]) jsonCandidates.push(fenced[1].trim());

  const tagIdx = text.search(/\[QA_APPROVED_PRODUCTS\]/i);
  const searchRegion = tagIdx >= 0 ? text.slice(tagIdx) : text;
  const braceStart = searchRegion.indexOf("{");
  const braceEnd = searchRegion.lastIndexOf("}");
  if (braceStart >= 0 && braceEnd > braceStart) {
    jsonCandidates.push(searchRegion.slice(braceStart, braceEnd + 1));
  }

  for (const cand of jsonCandidates) {
    try {
      const parsed = JSON.parse(cand);
      if (
        parsed &&
        typeof parsed === "object" &&
        Array.isArray((parsed as Record<string, unknown>).approved_products) &&
        ((parsed as Record<string, unknown>).approved_products as unknown[]).length > 0
      ) {
        return true;
      }
    } catch {
      // ignore non-JSON text
    }
  }
  return false;
}

function extractMessageEventType(row: Record<string, unknown>, meta: Record<string, unknown> | null): string | null {
  const body = String(row.body || "").trim();
  let detected: string | null = null;
  if (meta && typeof meta.event_type === "string" && meta.event_type.trim()) {
    detected = meta.event_type.trim();
  } else {
    const m = body.match(/^\[([A-Z0-9_-]{3,40})\]/);
    detected = m ? m[1] : null;
  }
  if (
    detected &&
    detected.toUpperCase() === "QA_APPROVED_PRODUCTS" &&
    !hasValidQaApprovedProductsPayload(body, meta)
  ) {
    return null;
  }
  return detected;
}

function normalizeTriggerMessage(rawText: string): {
  text: string;
  scoutTrigger: { type: string; keyword: string } | null;
} {
  let text = rawText;
  let scoutTrigger: { type: string; keyword: string } | null = null;

  const cekMatch = text.match(/\[CEK-SHOPEE:\s*([^\]]+)\]/i);
  if (cekMatch) {
    const cleanKw = cekMatch[1].replace(/\s+/g, " ").trim();
    if (cleanKw) {
      text = text.replace(/\[CEK-SHOPEE:\s*[^\]]+\]/i, `[CEK-SHOPEE: ${cleanKw}]`);
      scoutTrigger = { type: "CEK-SHOPEE", keyword: cleanKw };
    }
  }

  if (/\[RUN_SHOPEE_SCOUT\]/i.test(text)) {
    text = text.replace(/\[RUN_SHOPEE_SCOUT\]/i, "[RUN_SHOPEE_SCOUT]");
    const kwMatch = text.match(/"keyword"\s*:\s*"([^"]+)"/i);
    scoutTrigger = {
      type: "RUN_SHOPEE_SCOUT",
      keyword: kwMatch ? kwMatch[1].replace(/\s+/g, " ").trim() : "",
    };
  }

  return { text, scoutTrigger };
}

function isProductionDraftPayload(
  sender: string,
  eventType: string,
  rawText: string,
): boolean {
  if (sender.trim().toLowerCase() !== "eksekusi") return false;
  if (eventType) return false;
  const trimmed = (rawText || "").trim();
  if (!trimmed) return false;
  if (/^\[(?:STATUS|REACT|OBROLAN|USUL-TASK|APPROVAL)\b/i.test(trimmed)) {
    return false;
  }
  return (
    /PROMPT\s+GEMINI|PROMPT\s+FIRST\s+FRAME|PROMPT\s+GOOGLE\s+FLOW|FLOW\s+MODE\s*:|FORMAT_AUDIO\s*:|BAGIAN\s*(?:[123]|2B)\b|STORYBOARD\s*9:16/i.test(
      trimmed,
    ) ||
    (trimmed.includes("```") &&
      /(?:^|\n)\s*[-*]?\s*(?:CHARACTER|ENVIRONMENT)\s*:/i.test(trimmed))
  );
}

async function sha256Hex(text: string) {
  const data = await crypto.subtle.digest(
    "SHA-256",
    new TextEncoder().encode(text),
  );
  return [...new Uint8Array(data)]
    .map((b) => b.toString(16).padStart(2, "0"))
    .join("");
}

function json(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { ...corsHeaders, "Content-Type": "application/json" },
  });
}

function sanitizeTaskId(raw: unknown): string | null {
  if (typeof raw !== "string") return null;
  const trimmed = raw.trim();
  if (!trimmed || trimmed.startsWith("--") || trimmed.toLowerCase() === "null") {
    return null;
  }
  return trimmed;
}

function buildMessageBody(
  rawText: string,
  eventType?: string,
  metadata?: unknown,
): string {
  let text = rawText.trim();
  if (eventType && !text.includes(eventType)) {
    text = `[${eventType}] ${text}`.trim();
  }
  if (
    eventType &&
    metadata !== undefined &&
    metadata !== null &&
    !text.includes("```json")
  ) {
    const metaJson = JSON.stringify(metadata);
    text = `${text}\n\n\`\`\`json\n${metaJson}\n\`\`\``;
  }
  return text;
}

function extractMetaFromRow(row: Record<string, unknown>): Record<string, unknown> | null {
  if (row.metadata && typeof row.metadata === "object") {
    return row.metadata as Record<string, unknown>;
  }
  if (typeof row.metadata === "string") {
    try {
      const parsed = JSON.parse(row.metadata);
      if (parsed && typeof parsed === "object") return parsed;
    } catch {
      // ignore invalid JSON string
    }
  }
  const body = typeof row.body === "string" ? row.body : "";
  const m = body.match(/```json\s*([\s\S]*?)```/i);
  if (m && m[1]) {
    try {
      const parsed = JSON.parse(m[1].trim());
      if (parsed && typeof parsed === "object") return parsed;
    } catch {
      // ignore malformed JSON block
    }
  }
  return null;
}

function cleanRecentMessageBody(rawBody: string, maxLen = 600): string {
  const withoutJson = (rawBody || "")
    .replace(/```json\s*[\s\S]*?```/gi, "")
    .replace(/\bBearer\s+[A-Za-z0-9._-]{16,}\b/gi, "Bearer [REDACTED]")
    .replace(/\n{3,}/g, "\n\n")
    .trim();
  if (withoutJson.length <= maxLen) return withoutJson;
  return `${withoutJson.slice(0, maxLen)}... [dipotong]`;
}

function detectCategoryFromText(text: string): string | null {
  const m = (text || "").match(/\[KATEGORI:\s*(AFFILIATE|SHORT|ANIMATION)\]/i);
  if (m) return m[1].toLowerCase();
  return null;
}

function isFinalEksekusiProductionDraft(
  sender: string,
  taskId: string | null,
  eventType: string,
  rawText: string,
): boolean {
  if (sender.trim().toLowerCase() !== "eksekusi") return false;
  if (eventType) return false;
  if (!taskId || !/^PROJECT-/i.test(taskId)) return false;
  const trimmed = (rawText || "").trim();
  if (!trimmed) return false;
  if (/^\[(?:STATUS|REACT|OBROLAN|USUL-TASK|APPROVAL)\b/i.test(trimmed)) {
    return false;
  }
  const hasDraftSections =
    /PROMPT\s+GEMINI|PROMPT\s+FIRST\s+FRAME|PROMPT\s+GOOGLE\s+FLOW|FLOW\s+MODE\s*:|FORMAT_AUDIO\s*:|BAGIAN\s*(?:[123]|2B)\b|STORYBOARD\s*9:16/i.test(
      trimmed,
    ) ||
    (trimmed.includes("```") &&
      /(?:^|\n)\s*[-*]?\s*(?:CHARACTER|ENVIRONMENT)\s*:/i.test(trimmed));
  return hasDraftSections;
}

Deno.serve(async (req) => {
  if (req.method === "OPTIONS") {
    return new Response(null, { headers: corsHeaders });
  }

  const auth = req.headers.get("Authorization") ?? "";
  const token = auth.replace(/^Bearer\s+/i, "").trim();
  if (!token) return json({ error: "token kosong" }, 401);

  const supabaseUrl = Deno.env.get("SUPABASE_URL")!;
  const secretKey = Deno.env.get("SUPABASE_SECRET_KEY") ?? "";
  const serviceRoleKey = Deno.env.get("SUPABASE_SERVICE_ROLE_KEY") ?? "";
  const serverKey = secretKey || serviceRoleKey;

  const supabase = createClient(supabaseUrl, serverKey, {
    auth: { persistSession: false },
  });

  const isServiceAuth =
    (secretKey !== "" && token === secretKey) ||
    (serviceRoleKey !== "" && token === serviceRoleKey);

  let member: { name: string; division: string } | null = null;

  if (!isServiceAuth) {
    const { data, error } = await supabase
      .from("members")
      .select("name, division")
      .eq("token_hash", await sha256Hex(token))
      .eq("is_active", true)
      .single();

    if (error || !data) return json({ error: "token tidak valid" }, 401);
    member = data;
  }

  const urlObj = new URL(req.url);
  const path = urlObj.pathname.replace(/\/+$/, "");
  const isOwnerCaller =
    isServiceAuth || member?.name?.trim().toLowerCase() === "owner";

  // 1) Route Saklar Pause / Hibernasi Global (public.app_settings, key = agent_hibernation)
  if (req.method === "GET" && path.endsWith("/hibernation")) {
    const state = await getHibernationState(supabase);
    return json({
      ok: true,
      paused: state.paused,
      reason: state.reason,
      updated_at: state.updated_at,
    });
  }

  if (req.method === "POST" && path.endsWith("/hibernation")) {
    if (!isOwnerCaller) {
      return json(
        {
          ok: false,
          error: "Akses ditolak: hanya Owner yang dapat mengubah status hibernasi global.",
        },
        403,
      );
    }
    const body = await req.json().catch(() => ({}));
    if (typeof body.paused !== "boolean") {
      return json(
        { ok: false, error: "Field 'paused' (boolean) wajib diisi." },
        400,
      );
    }
    const reason = typeof body.reason === "string" ? body.reason.trim() : "";
    const nowIso = new Date().toISOString();
    const { error: upErr } = await supabase.from("app_settings").upsert(
      {
        key: "agent_hibernation",
        value: { paused: body.paused, reason },
        updated_at: nowIso,
      },
      { onConflict: "key" },
    );
    if (upErr) {
      return json({ ok: false, error: upErr.message }, 500);
    }
    return json({
      ok: true,
      paused: body.paused,
      reason,
      updated_at: nowIso,
    });
  }

  // 1b) Route Snapshot Limit Akun Muse (public.app_settings, key = muse_usage_snapshot)
  if (req.method === "GET" && path.endsWith("/usage-snapshot")) {
    const { data: row } = await supabase
      .from("app_settings")
      .select("value, updated_at")
      .eq("key", "muse_usage_snapshot")
      .maybeSingle();
    const val = (row?.value && typeof row.value === "object")
      ? (row.value as Record<string, unknown>)
      : {};
    return json({
      ok: true,
      agents: val,
      updated_at: row?.updated_at ?? null,
    });
  }

  if (req.method === "POST" && path.endsWith("/usage-snapshot")) {
    const body = await req.json().catch(() => ({}));
    const { data: existing } = await supabase
      .from("app_settings")
      .select("value")
      .eq("key", "muse_usage_snapshot")
      .maybeSingle();
    const merged: Record<string, unknown> =
      existing?.value && typeof existing.value === "object"
        ? { ...(existing.value as Record<string, unknown>) }
        : {};

    if (body.agents && typeof body.agents === "object") {
      for (const [k, v] of Object.entries(body.agents as Record<string, unknown>)) {
        if (k && v && typeof v === "object") {
          merged[k] = v;
        }
      }
    } else if (typeof body.role === "string" && body.role.trim() && body.data && typeof body.data === "object") {
      merged[body.role.trim()] = body.data;
    } else {
      return json({ ok: false, error: "Payload wajib berisi { role, data } atau { agents: {...} }." }, 400);
    }

    const nowIso = new Date().toISOString();
    const { error: upErr } = await supabase.from("app_settings").upsert(
      {
        key: "muse_usage_snapshot",
        value: merged,
        updated_at: nowIso,
      },
      { onConflict: "key" },
    );
    if (upErr) {
      return json({ ok: false, error: upErr.message }, 500);
    }
    return json({ ok: true, agents: merged, updated_at: nowIso });
  }

  // 1b) Route Bank Memori Referensi Visual Viral (public.viral_prompt_references)
  if (req.method === "GET" && path.endsWith("/references")) {
    const catParam = (urlObj.searchParams.get("category") ?? "").trim().toLowerCase();
    const kwParam = (urlObj.searchParams.get("keyword") ?? "").trim();
    const goldOnly = urlObj.searchParams.get("gold_only") === "true";
    const limitParam = Math.max(1, Math.min(100, Number(urlObj.searchParams.get("limit") ?? 20) || 20));

    try {
      let query = supabase
        .from("viral_prompt_references")
        .select("*")
        .order("is_gold", { ascending: false })
        .order("views_count", { ascending: false })
        .order("created_at", { ascending: false })
        .limit(limitParam);

      if (catParam && catParam !== "all") {
        query = query.eq("product_category", catParam);
      }
      if (goldOnly) {
        query = query.eq("is_gold", true);
      }
      if (kwParam) {
        query = query.or(`keyword.ilike.%${kwParam}%,caption.ilike.%${kwParam}%,creator_handle.ilike.%${kwParam}%`);
      }

      const { data, error } = await query;
      if (error) {
        return json({ ok: false, error: error.message, references: [] }, 500);
      }
      return json({ ok: true, references: data ?? [] });
    } catch (err) {
      return json({ ok: false, error: String(err), references: [] }, 500);
    }
  }

  if (req.method === "GET" && path.endsWith("/context")) {
    // Jika hibernasi global aktif & pemanggil adalah agen (bukan Owner), langsung kembalikan respons super ringkas
    if (!isOwnerCaller) {
      const hib = await getHibernationState(supabase);
      if (hib.paused) {
        return json({
          ok: true,
          paused: true,
          reason: hib.reason,
          messages: [],
        });
      }
    }
    const rawTidParam = urlObj.searchParams.get("task_id");
    if (!rawTidParam || !rawTidParam.trim()) {
      return json(
        {
          ok: false,
          error: "Query parameter task_id wajib diisi (mis. PROJECT-... atau general).",
        },
        400,
      );
    }
    const queryTaskId = sanitizeTaskId(rawTidParam);
    if (!queryTaskId) {
      return json(
        { ok: false, error: "Format query parameter task_id tidak valid." },
        400,
      );
    }
    const isGeneral = queryTaskId.toLowerCase() === "general";
    const roleParam = (urlObj.searchParams.get("role") ?? member?.name ?? "").trim();

    let taskInfo: {
      task_id: string;
      project_type: string;
      monetization_model: string;
      status: string;
      last_event: string;
      pipeline_frozen: boolean;
      freeze_reason: string;
      render_completed: boolean;
      pending_approval_stage: "none" | "pre_render" | "final_publish";
      context_summary: string;
    } = {
      task_id: isGeneral ? "general" : queryTaskId,
      project_type: isGeneral ? "general" : "affiliate",
      monetization_model: isGeneral ? "Brainstorming / Eksplorasi" : "",
      status: isGeneral ? "discussion" : "drafting",
      last_event: "",
      pipeline_frozen: false,
      freeze_reason: "",
      render_completed: false,
      pending_approval_stage: "none",
      context_summary: isGeneral
        ? "Mode brainstorming #general. Belum menjadi ruang proyek; gunakan [USUL-TASK] bila ide siap diproduksi."
        : "",
    };

    if (!isGeneral) {
      const { data: taskRow } = await supabase
        .from("tasks")
        .select("*")
        .eq("task_id", queryTaskId)
        .maybeSingle();

      if (taskRow) {
        const tMeta =
          taskRow.metadata && typeof taskRow.metadata === "object"
            ? (taskRow.metadata as Record<string, unknown>)
            : {};
        const rawSt = String(taskRow.status || "drafting").toLowerCase();
        const rawLe = String(taskRow.last_event || "").toUpperCase();
        const isFrozen = rawSt === "awaiting_tiktok_dna";
        taskInfo = {
          task_id: queryTaskId,
          project_type: String(
            taskRow.project_type || tMeta.project_type || "affiliate",
          ).toLowerCase(),
          monetization_model: String(
            taskRow.monetization_model || tMeta.monetization_model || "",
          ),
          status: rawSt,
          last_event: rawLe,
          pipeline_frozen: isFrozen,
          freeze_reason: isFrozen
            ? "TikTok Scout sedang mengambil & menyimpan Visual DNA ke database."
            : "",
          render_completed:
            ["completed", "ready_to_publish", "published", "awaiting_video_audit"].includes(rawSt) ||
            ["FLOW_RENDER_READY", "OWNER_PUBLISH_APPROVED", "QA_VIDEO_AUDIT_PASSED"].includes(rawLe),
          pending_approval_stage: "none",
          context_summary: String(
            taskRow.context_summary || tMeta.context_summary || "",
          ),
        };
      }
    }

    let roomRows: Record<string, unknown>[] = [];
    if (isGeneral) {
      const res = await supabase
        .from("messages")
        .select("id, sender, recipient, body, task_id, created_at, metadata")
        .or("task_id.is.null,task_id.eq.general")
        .order("id", { ascending: false })
        .limit(25);
      if (!res.error && res.data) {
        roomRows = res.data as Record<string, unknown>[];
      } else {
        const fb = await supabase
          .from("messages")
          .select("id, sender, recipient, body, task_id, created_at")
          .or("task_id.is.null,task_id.eq.general")
          .order("id", { ascending: false })
          .limit(25);
        roomRows = (fb.data ?? []) as Record<string, unknown>[];
      }
    } else {
      const res = await supabase
        .from("messages")
        .select("id, sender, recipient, body, task_id, created_at, metadata")
        .eq("task_id", queryTaskId)
        .order("id", { ascending: false })
        .limit(30);
      if (!res.error && res.data) {
        roomRows = res.data as Record<string, unknown>[];
      } else {
        const fb = await supabase
          .from("messages")
          .select("id, sender, recipient, body, task_id, created_at")
          .eq("task_id", queryTaskId)
          .order("id", { ascending: false })
          .limit(30);
        roomRows = (fb.data ?? []) as Record<string, unknown>[];
      }
    }

    // Hitung render_completed & pending_approval_stage dari riwayat pesan ruang proyek
    if (!isGeneral) {
      const ascRows = [...roomRows].reverse();
      let renderReadyMsgId = 0;
      const answeredIds = new Set<number>();
      let hasOwnerPreRenderSetuju = false;
      let hasOwnerPostRenderSetuju = false;

      for (const r of ascRows) {
        const mid = Number(r.id || 0);
        const sdr = String(r.sender || "").trim();
        const b = String(r.body || "");
        const m = extractMetaFromRow(r);
        if (
          (/FLOW_RENDER_READY/i.test(b) && (!m || m.video_saved !== false)) ||
          /FLOW_VIDEO_QA_CHECK/i.test(b)
        ) {
          if (!renderReadyMsgId) renderReadyMsgId = mid;
        }
        if (sdr === "Owner" && /\[KEPUTUSAN:/i.test(b)) {
          const reMatch = b.match(/\[RE:\s*#(\d+)\]/i);
          if (reMatch) answeredIds.add(Number(reMatch[1]));
          if (/\bSETUJU\b/i.test(b) && !/TIDAK\s+SETUJU|PERLU\s+PENYESUAIAN/i.test(b)) {
            if (renderReadyMsgId > 0 && mid > renderReadyMsgId) {
              hasOwnerPostRenderSetuju = true;
            } else {
              hasOwnerPreRenderSetuju = true;
            }
          }
        }
        if (/\[RUN_FLOW_RENDER:|FLOW_VISUAL_ASSETS_READY/i.test(b)) {
          hasOwnerPreRenderSetuju = true;
        }
      }

      if (renderReadyMsgId > 0) {
        taskInfo.render_completed = true;
      }

      if (
        taskInfo.status === "cancelled" ||
        taskInfo.last_event === "OWNER_PUBLISH_APPROVED" ||
        hasOwnerPostRenderSetuju
      ) {
        taskInfo.pending_approval_stage = "none";
      } else if (taskInfo.render_completed) {
        const hasUnansweredPostRender = ascRows.some((r) => {
          const mid = Number(r.id || 0);
          return (
            mid > renderReadyMsgId &&
            String(r.sender || "") !== "Owner" &&
            String(r.recipient || "") === "Owner" &&
            /\[(APPROVAL|ESKALASI|BUTUH[- ]APPROVAL)\b/i.test(String(r.body || "")) &&
            !answeredIds.has(mid)
          );
        });
        taskInfo.pending_approval_stage = hasUnansweredPostRender ? "final_publish" : "none";
      } else {
        const hasUnansweredPreRender =
          !hasOwnerPreRenderSetuju &&
          taskInfo.last_event !== "OWNER_APPROVED" &&
          taskInfo.status !== "rendering" &&
          ascRows.some((r) => {
            const mid = Number(r.id || 0);
            return (
              String(r.sender || "") !== "Owner" &&
              String(r.recipient || "") === "Owner" &&
              /\[(APPROVAL|ESKALASI|BUTUH[- ]APPROVAL)\b/i.test(String(r.body || "")) &&
              !answeredIds.has(mid)
            );
          });
        taskInfo.pending_approval_stage = hasUnansweredPreRender ? "pre_render" : "none";
      }
    }

    // Lengkapi metadata task dari pesan pembuka bila tabel tasks belum memiliki barisnya
    if (!isGeneral && !taskInfo.context_summary) {
      for (const r of [...roomRows].reverse()) {
        const b = typeof r.body === "string" ? r.body : "";
        const kat = detectCategoryFromText(b);
        if (kat && taskInfo.project_type === "affiliate") {
          taskInfo.project_type = kat;
        }
        const monMatch = b.match(/\[MONETISASI:\s*([^\]]+)\]/i);
        if (monMatch && !taskInfo.monetization_model) {
          taskInfo.monetization_model = monMatch[1].trim();
        }
        const sumMatch = b.match(/\[RINGKASAN-KONTEKS:\s*([^\]]+)\]/i);
        if (sumMatch && !taskInfo.context_summary) {
          taskInfo.context_summary = sumMatch[1].trim();
        }
      }
    }

    // Cari judul produk terpilih dari pesan Manager bila ada
    let managerChosenHint = "";
    for (const r of roomRows) {
      if (String(r.sender || "").toLowerCase() !== "manager") continue;
      const b = String(r.body || "");
      const mSel = b.match(/(?:PRODUK TERPILIH|Konsep terpilih)\s*:\s*([^\n|]+)/i);
      if (mSel) {
        managerChosenHint = mSel[1].replace(/[*`]/g, "").trim().toLowerCase();
        break;
      }
    }

    // Ekstrak latest_product_summary (maks 3 item), selected_product (1 item), & available_assets
    const latestProductSummary: Array<Record<string, unknown>> = [];
    let selectedProduct: Record<string, unknown> | null = null;
    let availableAssets: {
      character_set: string[];
      environment_set: string[];
      note: string;
    } = {
      character_set: [],
      environment_set: [],
      note: "Gunakan nama file stok yang tersedia atau prefix NEW: <deskripsi> bila belum ada.",
    };
    let foundProductSource = false;
    let foundAssets = false;

    for (const r of roomRows) {
      const b = typeof r.body === "string" ? r.body : "";
      const meta = extractMetaFromRow(r);

      if (!foundAssets && meta && typeof meta.available_assets === "object" && meta.available_assets) {
        const aa = meta.available_assets as Record<string, unknown>;
        const cs = Array.isArray(aa.character_set) ? aa.character_set.map(String) : [];
        const es = Array.isArray(aa.environment_set) ? aa.environment_set.map(String) : [];
        if (cs.length > 0 || es.length > 0) {
          availableAssets = {
            character_set: cs,
            environment_set: es,
            note: `Tersedia ${cs.length} stok Character-Set dan ${es.length} stok Environment-Set dari Google Drive lokal.`,
          };
          foundAssets = true;
        }
      }

      if (!foundProductSource && meta) {
        const rawProducts = Array.isArray(meta.products)
          ? meta.products
          : Array.isArray(meta.candidates)
            ? meta.candidates
            : null;
        const sourceType = Array.isArray(meta.products)
          ? "enriched"
          : Array.isArray(meta.candidates)
            ? "candidates"
            : "";

        if (rawProducts && rawProducts.length > 0) {
          const compactAll: Array<Record<string, unknown>> = [];
          for (const item of rawProducts.slice(0, 10)) {
            if (!item || typeof item !== "object") continue;
            const p = item as Record<string, unknown>;
            const rawVars = Array.isArray(p.variations) ? p.variations : [];
            const compactVars = rawVars.slice(0, 3).map((v) => {
              if (!v || typeof v !== "object") return String(v);
              const vo = v as Record<string, unknown>;
              const opts = Array.isArray(vo.options)
                ? vo.options.slice(0, 5).map((o) =>
                    typeof o === "object" && o && "label" in o
                      ? String((o as Record<string, unknown>).label)
                      : String(o),
                  )
                : [];
              return `${String(vo.name || vo.group_name || "Varian")}: ${opts.join(", ")}`;
            });
            const entry: Record<string, unknown> = {
              name: String(p.title || p.name || "").trim(),
              price_idr: Number(p.price_idr || 0),
              historical_sold: Number(p.historical_sold || 0),
              rating: Number(p.rating || 0),
              product_url: String(p.product_url || "").trim(),
              source: sourceType,
            };
            if (compactVars.length > 0) entry.variations = compactVars;
            if (p.qa_notes) entry.qa_notes = String(p.qa_notes).trim();
            compactAll.push(entry);
          }

          for (const e of compactAll.slice(0, 3)) {
            latestProductSummary.push(e);
          }

          if (compactAll.length > 0) {
            const matched = managerChosenHint
              ? compactAll.find((c) =>
                  String(c.name || "").toLowerCase().includes(managerChosenHint.slice(0, 20)),
                )
              : null;
            selectedProduct = matched ?? compactAll[0];
          }
          foundProductSource = true;
        }
      }

      if (!foundAssets && /Stok Character-Set tersedia:/i.test(b)) {
        const cm = b.match(/Stok Character-Set tersedia:\s*([^\n]+)/i);
        const em = b.match(/Stok Environment-Set tersedia:\s*([^\n]+)/i);
        const parseStockLine = (line?: string) =>
          (line || "")
            .split(",")
            .map((s) => s.trim())
            .filter((s) => s && !s.startsWith("(kosong"));
        const cs = parseStockLine(cm?.[1]);
        const es = parseStockLine(em?.[1]);
        availableAssets = {
          character_set: cs,
          environment_set: es,
          note: `Tersedia ${cs.length} stok Character-Set dan ${es.length} stok Environment-Set.`,
        };
        foundAssets = true;
      }

      if (foundProductSource && foundAssets) break;
    }

    // Maksimal 5 pesan terakhir (kronologis lama -> baru), bebas blok JSON panjang & reaksi (maks 600 char/pesan)
    const filteredMsgs = roomRows
      .filter((r) => {
        const b = String(r.body || "").trim();
        if (!b) return false;
        if (/^\[REACT:\s*#\d+\]/i.test(b)) return false;
        if (/^\[STATUS:\s*METRICS\]/i.test(b)) return false;
        return true;
      })
      .slice(0, 5)
      .reverse()
      .map((r) => {
        const meta = extractMetaFromRow(r);
        return {
          id: r.id,
          sender: r.sender,
          recipient: r.recipient,
          created_at: r.created_at,
          event_type: extractMessageEventType(r, meta),
          body: cleanRecentMessageBody(String(r.body || ""), 600),
        };
      });

    const effectiveRole = roleParam || (member ? member.name : "service");

    // Injeksi Memori Visual Adaptif TikTok untuk proyek affiliate atau saat produk tersedia
    let adaptiveVisualReferences: Array<Record<string, unknown>> = [];
    if (taskInfo.project_type === "affiliate" || selectedProduct) {
      try {
        const prodNameForCat = String(selectedProduct?.name || taskInfo.context_summary || "");
        const targetCat = detectCategoryFromProductName(prodNameForCat);
        const { data: refRows } = await supabase
          .from("viral_prompt_references")
          .select("id, task_id, keyword, product_category, views_count, views_text, creator_handle, is_gold, visual_dna, prompt_blueprint, anti_animation_cues, created_at")
          .order("is_gold", { ascending: false })
          .order("views_count", { ascending: false })
          .order("created_at", { ascending: false })
          .limit(25);

        if (Array.isArray(refRows) && refRows.length > 0) {
          const kwTokens = prodNameForCat
            .toLowerCase()
            .replace(/[^a-z0-9\s]/g, " ")
            .split(/\s+/)
            .filter((w) => w.length > 2);

          const scored = refRows.map((row: Record<string, unknown>) => {
            let score = 0;
            if (!isGeneral && String(row.task_id || "") === queryTaskId) score += 1000;
            const rowCat = String(row.product_category || "").toLowerCase();
            if (row.is_gold === true && rowCat === targetCat) score += 500;
            else if (row.is_gold === true) score += 250;
            if (rowCat === targetCat) score += 150;
            const rowKw = String(row.keyword || "").toLowerCase();
            for (const tk of kwTokens) {
              if (rowKw.includes(tk)) score += 40;
            }
            score += Math.min(100, Number(row.views_count || 0) / 50000);
            return { row, score };
          });

          scored.sort((a, b) => b.score - a.score);
          adaptiveVisualReferences = scored.slice(0, 3).map(({ row }) => ({
            keyword: String(row.keyword || ""),
            views_text: String(row.views_text || ""),
            creator_handle: String(row.creator_handle || ""),
            is_gold: Boolean(row.is_gold),
            visual_dna: row.visual_dna ?? {},
            prompt_blueprint: row.prompt_blueprint ?? {},
            anti_animation_cues: Array.isArray(row.anti_animation_cues)
              ? row.anti_animation_cues
              : [],
          }));
        }
      } catch {
        // abaikan jika tabel viral_prompt_references belum dibuat
      }
    }

    return json({
      ok: true,
      role: effectiveRole,
      task: taskInfo,
      selected_product: selectedProduct,
      latest_product_summary: latestProductSummary,
      available_assets: availableAssets,
      adaptive_visual_references: adaptiveVisualReferences,
      recent_messages: filteredMsgs,
      role_guidance: buildRoleGuidance(
        effectiveRole,
        taskInfo.project_type,
        adaptiveVisualReferences.length > 0,
      ),
    });
  }

  if (path.endsWith("/members")) {
    const { data } = await supabase
      .from("members")
      .select("name, division")
      .eq("is_active", true)
      .order("name");
    return json({ members: data ?? [] });
  }

  if (path.endsWith("/check")) {
    if (!member) {
      return json({ error: "endpoint /check wajib memakai token member" }, 401);
    }
    const checkPayload = await req.json().catch(() => ({}));
    const since_id = Number(checkPayload.since_id ?? 0);
    const effectiveRole =
      typeof checkPayload.role === "string" && checkPayload.role.trim()
        ? checkPayload.role.trim()
        : member.name;
    const roleLower = effectiveRole.toLowerCase();
    const memberLower = member.name.toLowerCase();

    const { data } = await supabase
      .from("messages")
      .select("id, sender, recipient, body, task_id, created_at")
      .gt("id", since_id)
      .order("id", { ascending: true })
      .limit(100);

    const rawList = data ?? [];
    const emergencyRegex = /\[(STOP_SEMUA_AGENT|RESUME_AGENT)\b/i;

    // Cek saklar hibernasi global untuk agen (bukan Owner)
    if (!isOwnerCaller) {
      const hib = await getHibernationState(supabase);
      if (hib.paused) {
        const emergencyMsgs = rawList.filter((m) => {
          const sLow = String(m.sender || "").trim().toLowerCase();
          if (sLow === memberLower || sLow === roleLower) return false;
          return emergencyRegex.test(String(m.body || ""));
        });
        return json({
          ok: true,
          paused: true,
          reason: hib.reason,
          messages: emergencyMsgs,
        });
      }
    }

    const roleMentionRe = new RegExp(`@${escapeRegExp(effectiveRole)}\\b`, "i");
    const memberMentionRe = new RegExp(`@${escapeRegExp(member.name)}\\b`, "i");

    const messages = rawList.filter((m) => {
      const sLow = String(m.sender || "").trim().toLowerCase();
      const rLow = String(m.recipient || "").trim().toLowerCase();
      const tid = String(m.task_id || "").trim();
      const tidLower = tid.toLowerCase();
      const bodyStr = String(m.body || "");

      // Jangan kembalikan pesan sendiri
      if (sLow === memberLower || sLow === roleLower) return false;

      // Selalu loloskan perintah darurat STOP / RESUME
      if (emergencyRegex.test(bodyStr)) return true;

      // Abaikan pesan rutin METRICS
      if (tid.toUpperCase() === "METRICS" || /^\[STATUS:\s*METRICS\]/i.test(bodyStr.trim())) {
        return false;
      }

      const isDirectRecipient = rLow === roleLower || rLow === memberLower;
      const isBroadcast = rLow === "semua";
      const hasMention =
        roleMentionRe.test(bodyStr) ||
        memberMentionRe.test(bodyStr) ||
        /@semua\b/i.test(bodyStr);

      // Filter #general agar tidak memicu wakeup palsu pada peran yang tidak dituju
      if (!tid || tidLower === "general") {
        return isDirectRecipient || isBroadcast || hasMention;
      }

      return isDirectRecipient || isBroadcast || hasMention;
    });

    return json({ ok: true, paused: false, messages });
  }

  const isPostRoute =
    req.method === "POST" &&
    (path.endsWith("/post") || path.endsWith("/bridge") || path === "");

  if (isPostRoute) {
    const payload = await req.json().catch(() => ({}));

    // Endpoint khusus simpan/ubah/hapus Bank Memori Visual Adaptif (public.viral_prompt_references)
    if (payload.action === "save_viral_reference") {
      const refObj =
        payload.reference && typeof payload.reference === "object"
          ? (payload.reference as Record<string, unknown>)
          : (payload as Record<string, unknown>);
      const videoId = String(refObj.video_id || "").trim();
      const rowData = {
        task_id: sanitizeTaskId(String(refObj.task_id ?? payload.task_id ?? "")) ?? null,
        platform: String(refObj.platform || "tiktok").trim(),
        video_id: videoId || `vid-${Date.now()}`,
        video_url: String(refObj.video_url || "").trim(),
        keyword: String(refObj.keyword || "").trim(),
        product_category: String(refObj.product_category || "general").trim().toLowerCase(),
        creator_handle: String(refObj.creator_handle || refObj.author || "").trim(),
        views_count: Number(refObj.views_count || 0),
        views_text: String(refObj.views_text || "").trim(),
        likes_count: Number(refObj.likes_count || 0),
        duration_sec: Number(refObj.duration_sec ?? refObj.duration ?? 0),
        caption: String(refObj.caption || "").slice(0, 1000),
        thumb_url: String(refObj.thumb_url || "").trim(),
        contact_sheet_url: String(refObj.contact_sheet_url || "").trim(),
        visual_dna: refObj.visual_dna && typeof refObj.visual_dna === "object" ? refObj.visual_dna : {},
        prompt_blueprint:
          refObj.prompt_blueprint && typeof refObj.prompt_blueprint === "object"
            ? refObj.prompt_blueprint
            : {},
        anti_animation_cues: Array.isArray(refObj.anti_animation_cues)
          ? refObj.anti_animation_cues
          : [],
        updated_at: new Date().toISOString(),
      };

      const { data: savedRow, error: saveErr } = await supabase
        .from("viral_prompt_references")
        .upsert(rowData, { onConflict: "video_id" })
        .select("*")
        .maybeSingle();

      if (saveErr) {
        // Fallback insert biasa bila unique constraint video_id belum ada
        const fb = await supabase
          .from("viral_prompt_references")
          .insert(rowData)
          .select("*")
          .maybeSingle();
        if (fb.error) {
          return json({ ok: false, error: fb.error.message }, 500);
        }
        return json({ ok: true, reference: fb.data });
      }
      return json({ ok: true, reference: savedRow });
    }

    if (payload.action === "toggle_gold_reference") {
      if (!isOwnerCaller) {
        return json({ ok: false, error: "Hanya Owner yang dapat mengubah Gold Reference." }, 403);
      }
      const refId = payload.id;
      if (!refId) return json({ ok: false, error: "id referensi wajib diisi" }, 400);
      const patch: Record<string, unknown> = { updated_at: new Date().toISOString() };
      if (typeof payload.is_gold === "boolean") patch.is_gold = payload.is_gold;
      if (typeof payload.owner_notes === "string") patch.owner_notes = payload.owner_notes.trim();
      const { data: updated, error: updErr } = await supabase
        .from("viral_prompt_references")
        .update(patch)
        .eq("id", refId)
        .select("*")
        .maybeSingle();
      if (updErr) return json({ ok: false, error: updErr.message }, 500);
      return json({ ok: true, reference: updated });
    }

    if (payload.action === "delete_viral_reference") {
      if (!isOwnerCaller) {
        return json({ ok: false, error: "Hanya Owner yang dapat menghapus referensi." }, 403);
      }
      const refId = payload.id;
      if (!refId) return json({ ok: false, error: "id referensi wajib diisi" }, 400);
      const { error: delErr } = await supabase
        .from("viral_prompt_references")
        .delete()
        .eq("id", refId);
      if (delErr) return json({ ok: false, error: delErr.message }, 500);
      return json({ ok: true, deleted_id: refId });
    }

    // Buka kunci manual TikTok Freeze Gate oleh Owner (Owner only)
    if (payload.action === "unfreeze_tiktok_gate") {
      if (!isOwnerCaller) {
        return json({ ok: false, error: "Hanya Owner yang dapat membuka kunci manual TikTok Freeze Gate." }, 403);
      }
      const ufTid = sanitizeTaskId(payload.task_id);
      if (!ufTid) return json({ ok: false, error: "task_id tidak valid" }, 400);
      const nowIso = new Date().toISOString();
      const { error: ufErr } = await supabase
        .from("tasks")
        .upsert(
          {
            task_id: ufTid,
            status: "tiktok_dna_ready",
            last_event: "OWNER_UNFREEZE_TIKTOK_GATE",
            updated_at: nowIso,
          },
          { onConflict: "task_id" },
        );
      if (ufErr) return json({ ok: false, error: ufErr.message }, 500);
      return json({
        ok: true,
        task_id: ufTid,
        status: "tiktok_dna_ready",
        last_event: "OWNER_UNFREEZE_TIKTOK_GATE",
      });
    }

    // Arsipkan / pulihkan proyek (Owner only): status "archived" + last_event OWNER_ARCHIVED, atau kembali "active"
    if (payload.action === "archive_task" || payload.action === "unarchive_task") {
      if (!isOwnerCaller) {
        return json({ ok: false, error: "Hanya Owner yang dapat mengarsipkan proyek." }, 403);
      }
      const archTid = sanitizeTaskId(payload.task_id);
      if (!archTid) return json({ ok: false, error: "task_id tidak valid" }, 400);
      const isArchive = payload.action === "archive_task";
      const nowIso = new Date().toISOString();
      const targetStatus = isArchive ? "archived" : "active";
      const targetEvent = isArchive ? "OWNER_ARCHIVED" : "OWNER_UNARCHIVED";

      let finalStatus = targetStatus;
      let { error: archErr } = await supabase
        .from("tasks")
        .upsert(
          { task_id: archTid, status: targetStatus, last_event: targetEvent, updated_at: nowIso },
          { onConflict: "task_id" },
        );
      if (archErr && isArchive) {
        // Fallback bila kolom status memakai CHECK constraint tanpa nilai 'archived'
        finalStatus = "cancelled";
        const retry = await supabase
          .from("tasks")
          .upsert(
            { task_id: archTid, status: "cancelled", last_event: targetEvent, updated_at: nowIso },
            { onConflict: "task_id" },
          );
        archErr = retry.error;
      }
      if (archErr) return json({ ok: false, error: archErr.message }, 500);
      return json({ ok: true, task_id: archTid, status: finalStatus, last_event: targetEvent });
    }

    // Tandai proyek sudah tayang / publish oleh Owner (Owner only): last_event OWNER_PUBLISHED
    if (payload.action === "mark_published" || payload.action === "unmark_published") {
      if (!isOwnerCaller) {
        return json({ ok: false, error: "Hanya Owner yang dapat mengubah status publish." }, 403);
      }
      const pubTid = sanitizeTaskId(payload.task_id);
      if (!pubTid) return json({ ok: false, error: "task_id tidak valid" }, 400);
      const isPub = payload.action === "mark_published";
      const nowIso = new Date().toISOString();
      const targetEvent = isPub ? "OWNER_PUBLISHED" : "FLOW_RENDER_READY";
      let finalStatus = isPub ? "published" : "completed";

      let { error: pubErr } = await supabase
        .from("tasks")
        .upsert(
          { task_id: pubTid, status: finalStatus, last_event: targetEvent, updated_at: nowIso },
          { onConflict: "task_id" },
        );
      if (pubErr && isPub) {
        finalStatus = "completed";
        const retry = await supabase
          .from("tasks")
          .upsert(
            { task_id: pubTid, status: "completed", last_event: targetEvent, updated_at: nowIso },
            { onConflict: "task_id" },
          );
        pubErr = retry.error;
      }
      if (pubErr) return json({ ok: false, error: pubErr.message }, 500);
      return json({ ok: true, task_id: pubTid, status: finalStatus, last_event: targetEvent });
    }

    // Endpoint khusus simpan/ubah metadata folder project_type di public.tasks
    if (payload.action === "upsert_task") {
      const tid = sanitizeTaskId(payload.task_id);
      if (!tid) return json({ error: "task_id tidak valid" }, 400);
      const projectType =
        typeof payload.project_type === "string" &&
        ["affiliate", "short", "animation"].includes(payload.project_type.trim().toLowerCase())
          ? payload.project_type.trim().toLowerCase()
          : "affiliate";
      const monetizationModel =
        typeof payload.monetization_model === "string" ? payload.monetization_model.trim() : "";
      const contextSummary =
        typeof payload.context_summary === "string" ? payload.context_summary.trim() : "";
      const statusVal =
        typeof payload.status === "string" && payload.status.trim()
          ? payload.status.trim()
          : "active";

      const metaObj = {
        ...(payload.metadata && typeof payload.metadata === "object" ? payload.metadata : {}),
        project_type: projectType,
        monetization_model: monetizationModel,
        context_summary: contextSummary,
      };

      let saved = false;
      const fullTry = await supabase.from("tasks").upsert(
        {
          task_id: tid,
          status: statusVal,
          last_event: "TASK_META_UPDATED",
          project_type: projectType,
          monetization_model: monetizationModel,
          context_summary: contextSummary,
          metadata: metaObj,
          updated_at: new Date().toISOString(),
        },
        { onConflict: "task_id" },
      );

      if (!fullTry.error) {
        saved = true;
      } else {
        const fallbackTry = await supabase.from("tasks").upsert(
          {
            task_id: tid,
            status: statusVal,
            last_event: "TASK_META_UPDATED",
            metadata: metaObj,
            updated_at: new Date().toISOString(),
          },
          { onConflict: "task_id" },
        );
        if (!fallbackTry.error) saved = true;
      }

      return json({ ok: true, task_id: tid, project_type: projectType, task_saved: saved });
    }

    const recipient =
      typeof payload.recipient === "string" ? payload.recipient.trim() : "";
    const rawTextOriginal =
      typeof payload.body === "string"
        ? payload.body
        : typeof payload.content === "string"
          ? payload.content
          : "";
    const { text: rawText, scoutTrigger } = normalizeTriggerMessage(rawTextOriginal);
    let eventType =
      typeof payload.event_type === "string" ? payload.event_type.trim() : "";
    let metadata: Record<string, unknown> | null =
      payload.metadata && typeof payload.metadata === "object"
        ? { ...payload.metadata }
        : null;
    if (payload.public_urls && typeof payload.public_urls === "object") {
      metadata = { ...(metadata ?? {}), public_urls: payload.public_urls };
    }
    if (scoutTrigger) {
      metadata = { ...(metadata ?? {}), scout_trigger: scoutTrigger };
    }
    // Cegah false-positive event_type=QA_APPROVED_PRODUCTS dari pesan instruksi/obrolan biasa (mis. Manager #915)
    const metaEvType =
      metadata && typeof metadata.event_type === "string"
        ? metadata.event_type.trim()
        : "";
    if (
      eventType.toUpperCase() === "QA_APPROVED_PRODUCTS" ||
      metaEvType.toUpperCase() === "QA_APPROVED_PRODUCTS"
    ) {
      if (!hasValidQaApprovedProductsPayload(rawText, metadata)) {
        eventType = "";
        if (metadata && typeof metadata.event_type === "string") {
          delete metadata.event_type;
        }
      }
    } else if (!eventType && /\[QA_APPROVED_PRODUCTS\]/i.test(rawText)) {
      if (hasValidQaApprovedProductsPayload(rawText, metadata)) {
        eventType = "QA_APPROVED_PRODUCTS";
      }
    }
    const taskId = sanitizeTaskId(payload.task_id);

    if (!recipient || (!rawText.trim() && !eventType)) {
      return json({ error: "recipient dan body/content wajib diisi" }, 400);
    }

    const sender = member
      ? member.name
      : typeof payload.sender === "string" && payload.sender.trim()
        ? payload.sender.trim()
        : "Scout";

    // Tolak pesan produksi akhir Eksekusi apabila task_id kosong atau dikirim di #general
    if (
      isProductionDraftPayload(sender, eventType, rawText) &&
      (!taskId || !/^PROJECT-/i.test(taskId))
    ) {
      return json(
        {
          ok: false,
          error:
            "Pesan draf produksi akhir wajib menyertakan task_id ruang proyek (#PROJECT-...) yang valid.",
          resolution:
            "Kirim ulang draf produksi ke task_id ruang proyek aktif (mis. PROJECT-YYYYMMDD-HHMMSS), bukan tanpa task_id atau di #general.",
        },
        400,
      );
    }

    // Validasi skema ringan KHUSUS draf produksi akhir Eksekusi di dalam ruang #PROJECT-...
    const isProdDraft = isFinalEksekusiProductionDraft(sender, taskId, eventType, rawText);
    if (isProdDraft) {
      let resolvedProjectType = detectCategoryFromText(rawText) ?? "";
      if (!resolvedProjectType && taskId) {
        const { data: tRow } = await supabase
          .from("tasks")
          .select("project_type, metadata")
          .eq("task_id", taskId)
          .maybeSingle();
        if (tRow) {
          const tMeta =
            tRow.metadata && typeof tRow.metadata === "object"
              ? (tRow.metadata as Record<string, unknown>)
              : {};
          resolvedProjectType = String(
            tRow.project_type || tMeta.project_type || "",
          )
            .trim()
            .toLowerCase();
        }
      }
      if (!resolvedProjectType && taskId) {
        const { data: openMsgs } = await supabase
          .from("messages")
          .select("body")
          .eq("task_id", taskId)
          .order("id", { ascending: true })
          .limit(5);
        for (const om of openMsgs ?? []) {
          const foundKat = detectCategoryFromText(String(om.body || ""));
          if (foundKat) {
            resolvedProjectType = foundKat;
            break;
          }
        }
      }
      if (!["affiliate", "short", "animation"].includes(resolvedProjectType)) {
        resolvedProjectType = "affiliate";
      }

      // 1) Cek konflik ENVIRONMENT stok ruangan vs "clean white background" (khusus non-TEXT_CONCRETE)
      const envLineMatch = rawText.match(
        /(?:^|\n)\s*[-*]?\s*(?:\*\*)?ENVIRONMENT(?:\*\*)?\s*:\s*([^\n]+)/i,
      );
      const envSpec = envLineMatch ? envLineMatch[1].trim().replace(/^\*+|\*+$/g, "").trim() : "";
      const isTextConcreteEnv = /^TEXT_CONCRETE\b/i.test(envSpec);
      const usesRoomAsset =
        Boolean(envSpec) &&
        !isTextConcreteEnv &&
        /(?:fitting\s*room|fittingroom|kamar|ruang|dapur|teras|rumah|kantor|cafe|toko|living|bedroom|kitchen|\.(?:png|jpg|jpeg|webp))/i.test(
          envSpec,
        ) &&
        !/white\s*background|polos\s*putih/i.test(envSpec);

      const textWithoutNegatedWhiteBg = rawText.replace(
        /\b(?:no|not|without|zero|tanpa|bukan|hindari)\s+clean\s+white\s+background\b/gi,
        "",
      );

      if (usesRoomAsset && /clean\s+white\s+background/i.test(textWithoutNegatedWhiteBg)) {
        return json(
          {
            ok: false,
            error: `Konflik latar ENVIRONMENT ('${envSpec}'): prompt gambar/video masih mengandung frasa 'clean white background'.`,
            resolution:
              "Hapus frasa 'clean white background' pada prompt Storyboard/Flow dan gunakan latar ruangan sesuai ENVIRONMENT: yang dipilih.",
          },
          400,
        );
      }

      // 2) Cek project_type === "animation" bebas dari #affiliate & iPhone 18 Pro / raw smartphone vlog
      if (resolvedProjectType === "animation") {
        if (
          /#affiliate\b/i.test(rawText) ||
          /iphone\s*18\s*pro|raw\s+smartphone\s+vlog/i.test(rawText)
        ) {
          return json(
            {
              ok: false,
              error:
                "Draf proyek kategori ANIMATION dilarang memuat '#affiliate' atau gaya kamera live-action ('iPhone 18 Pro' / 'raw smartphone vlog').",
              resolution:
                "Hapus '#affiliate' serta frasa 'iPhone 18 Pro' / 'raw smartphone vlog', lalu ganti ke gaya 3D stylized CGI animation (Pixar/Illumination inspired, 60fps).",
            },
            400,
          );
        }
      }

      // 3) Cek aturan V2 Real-TikTok Adaptive Engine khusus project_type === "affiliate"
      if (resolvedProjectType === "affiliate") {
        // 3a) Wajib menyertakan #affiliate
        if (!/#affiliate\b/i.test(rawText)) {
          return json(
            {
              ok: false,
              error:
                "Draf produksi akhir kategori AFFILIATE wajib menyertakan hashtag disclosure '#affiliate'.",
              resolution:
                "Tambahkan hashtag '#affiliate' pada bagian caption atau daftar hashtag sebelum mengirim ulang draf.",
            },
            400,
          );
        }

        // Guard V2 #1: Wajib ada baris FORMAT_AUDIO: (AMBIENT_PLUS_AUTO_VO | SILENT_ACTION_BROLL | HANDS_ONLY_POV | CASUAL_NATIVE_TALK)
        const fmtAudioMatch = rawText.match(
          /(?:^|\n)\s*[-*]?\s*(?:\*\*)?FORMAT_AUDIO(?:\*\*)?\s*:\s*`?\*?([A-Z_]+)\*?`?/i,
        );
        const formatAudioVal = fmtAudioMatch ? fmtAudioMatch[1].trim().toUpperCase() : "";
        if (
          ![
            "AMBIENT_PLUS_AUTO_VO",
            "SILENT_ACTION_BROLL",
            "HANDS_ONLY_POV",
            "CASUAL_NATIVE_TALK",
          ].includes(formatAudioVal)
        ) {
          return json(
            {
              ok: false,
              error:
                "Guard V2 #1: Draf AFFILIATE wajib mencantumkan baris 'FORMAT_AUDIO: AMBIENT_PLUS_AUTO_VO', 'SILENT_ACTION_BROLL', 'HANDS_ONLY_POV', atau 'CASUAL_NATIVE_TALK'.",
              resolution:
                "Tambahkan baris 'FORMAT_AUDIO: AMBIENT_PLUS_AUTO_VO' (atau SILENT_ACTION_BROLL / HANDS_ONLY_POV / CASUAL_NATIVE_TALK sesuai kebutuhan produk) di bagian metadata aset draf Eksekusi.",
            },
            400,
          );
        }

        // Guard V2 #2: Wajib ada BAGIAN 2B / [SCENE 1 FIRST FRAME] DAN BAGIAN 3 / [SCENE 1 FLOW] dengan blok Audio: eksplisit
        const hasBagian2B =
          /(?:^|\n)\s*(?:#+\s*)?(?:[-*]\s*)?(?:\*\*)?(?:BAGIAN\s*2\s*B\b|PROMPT\s+(?:GEMINI\s+)?FIRST\s+FRAME\b|\[?SCENE\s*1\s*[-—: ]*FIRST\s*FRAME\b)/i.test(
            rawText,
          );
        const bagian3Match = rawText.match(
          /(?:^|\n)\s*(?:#+\s*)?(?:[-*]\s*)?(?:\*\*)?(?:BAGIAN\s*3\b[^\n]*|PROMPT\s+GOOGLE\s+FLOW[^\n]*|\[?SCENE\s*1\s*[-—: ]*FLOW[^\n]*)\n([\s\S]+?)(?=(?:\n\s*(?:#+\s*)?(?:[-*]\s*)?(?:\*\*)?(?:BAGIAN\s*4\b|CAPTION\s*(?:&|DAN)?\s*HASHTAG|Mohon\s+audit|Catatan\s+untuk\s+QA))|$)/i,
        );
        if (!hasBagian2B || !bagian3Match) {
          return json(
            {
              ok: false,
              error:
                "Guard V2 #2: Draf AFFILIATE wajib memiliki 'BAGIAN 2B' (atau '[SCENE 1 FIRST FRAME]') dan 'BAGIAN 3' (atau '[SCENE 1 FLOW]').",
              resolution:
                "Pisahkan prompt menjadi BAGIAN 2 (Storyboard 3 frame vertikal 9:16), BAGIAN 2B / [SCENE 1..N FIRST FRAME] (Prompt First Frame tunggal bersih), dan BAGIAN 3 / [SCENE 1..N FLOW] (Prompt Google Flow).",
            },
            400,
          );
        }

        const bagian3Text = bagian3Match[1].trim();
        const hasAudioBlock = /(?:^|\n)\s*[-*]?\s*(?:\*\*)?Audio(?:\s+Lock)?(?:\*\*)?\s*:/i.test(
          bagian3Text,
        );
        if (!hasAudioBlock) {
          return json(
            {
              ok: false,
              error:
                "Guard V2 #2: BAGIAN 3 (Prompt Google Flow) belum memiliki blok 'Audio:' eksplisit untuk mengunci suara Veo.",
              resolution:
                formatAudioVal === "CASUAL_NATIVE_TALK"
                  ? 'Tambahkan blok "Audio: Raw smartphone microphone audio... speak ONLY the exact quoted Indonesian words, do NOT add extra filler words, NO background music, NO giggling." beserta kalimat dialog pendek dalam tanda kutip.'
                  : 'Tambahkan blok "Audio: Quiet authentic everyday ambient room tone and subtle real physical sounds. Strictly NO spoken dialogue, NO voiceover, NO lip-sync talking, NO background music, NO giggling or laughter." di akhir BAGIAN 3.',
            },
            400,
          );
        }

        if (
          formatAudioVal === "AMBIENT_PLUS_AUTO_VO" ||
          formatAudioVal === "SILENT_ACTION_BROLL" ||
          formatAudioVal === "HANDS_ONLY_POV"
        ) {
          if (
            !/no\s+(?:spoken\s+)?dialogue|no\s+voiceover|no\s+talking|no\s+lip-?sync|tanpa\s+dialog|tanpa\s+suara\s+bicara/i.test(
              bagian3Text,
            )
          ) {
            return json(
              {
                ok: false,
                error: `Guard V2 #2: FORMAT_AUDIO adalah ${formatAudioVal}, tetapi blok Audio: di BAGIAN 3 belum melarang dialog/voiceover secara tegas.`,
                resolution:
                  'Cantumkan tegas di blok Audio: BAGIAN 3: "Strictly NO spoken dialogue, NO voiceover, NO lip-sync talking, NO background music, NO giggling or laughter."',
              },
              400,
            );
          }
        } else if (formatAudioVal === "CASUAL_NATIVE_TALK") {
          const hasQuotedTalk = /["“][^"”\n]{4,220}["”]/.test(bagian3Text);
          const hasNoExtraWordsGuard =
            /only\s+the\s+exact\s+quoted|do\s+not\s+add|no\s+extra\s+filler|jangan\s+tambah|tanpa\s+kata\s+tambahan|no\s+background\s+music/i.test(
              bagian3Text,
            );
          if (!hasQuotedTalk || !hasNoExtraWordsGuard) {
            return json(
              {
                ok: false,
                error:
                  "Guard V2 #2: FORMAT_AUDIO adalah CASUAL_NATIVE_TALK, tetapi BAGIAN 3 belum memuat kalimat dialog pendek dalam tanda kutip + kunci larangan kata tambahan/musik.",
                resolution:
                  'Tulis kalimat dialog pendek Indonesia di dalam tanda kutip ("...") pada BAGIAN 3 dan tambahkan di Audio: "speak ONLY the exact quoted Indonesian words, do NOT add extra filler words, NO background music, NO giggling." (atau ubah FORMAT_AUDIO ke SILENT_ACTION_BROLL jika tanpa bicara).',
              },
              400,
            );
          }
        }

        // Guard V2 #3: Tolak kata pemicu tampilan AI/DSLR di prompt AFFILIATE (izinkan negasi seperti "NO DSLR bokeh")
        const promptZonesMatch = rawText.match(
          /(?:^|\n)\s*(?:#+\s*)?(?:\*\*)?(?:BAGIAN\s*2\b|PROMPT\s+GEMINI)[\s\S]*/i,
        );
        const promptCheckText = (promptZonesMatch ? promptZonesMatch[0] : rawText)
          .replace(
            /\b(?:no|not|without|zero|never|strictly\s+no|tanpa|bukan|hindari|jangan(?:\s+pakai)?)\s+(?:dslr\s+|creamy\s+|soft\s+)?(?:bokeh|shallow\s+depth\s+of\s+field|clean\s+white\s+background|hyper-?realistic|photorealistic|8k|filmic\s+warmth)\b/gi,
            " ",
          );

        const forbiddenV2Match = promptCheckText.match(
          /\b(?:hyper-?realistic|photorealistic|8k|iphone\s*18\s*pro|prores|rec\.?\s*709|shallow\s+depth\s+of\s+field|bokeh|filmic\s+warmth|clean\s+white\s+background)\b|points\s+down\s+toward\s+(?:the\s+)?bottom|tilts\s+5\s+degrees/i,
        );
        if (forbiddenV2Match) {
          return json(
            {
              ok: false,
              error: `Guard V2 #3: Prompt AFFILIATE masih memuat istilah AI/DSLR terlarang ('${forbiddenV2Match[0]}') yang memicu tampilan sintetis/iklan.`,
              resolution:
                "Hapus istilah tersebut dan ganti dengan optik HP nyata V2: 'raw unedited vertical 9:16 smartphone video frame, ~26mm phone camera deep focus (background remains legible, NO DSLR bokeh), ungraded phone auto-exposure, ordinary Indonesian real-life lighting, mild digital phone sensor noise'.",
            },
            400,
          );
        }

        // Guard V2 #4: Wajib ada interaksi fisik nyata dengan produk di BAGIAN 3 (tolak tangan mengambang / presenter diam)
        const floatingHandsMatch = bagian3Text.match(
          /hands?\s+floating\s+in\s+(?:the\s+)?air|gesturing\s+in\s+mid-?air\s+without\s+touching|tangan\s+mengambang(?:\s+di\s+udara)?|presenter\s+pose\s+without\s+touching/i,
        );
        const hasPhysicalProductAction =
          /\b(?:pinch(?:es|ing)?|stretch(?:es|ing)?|shak(?:e|es|ing)|drap(?:e|es|ing)|rub(?:s|bing)?|smooth(?:s|es|ing)?|adjust(?:s|ing)?|turn(?:s|ing)?|rotat(?:e|es|ing)|flip(?:s|ping)?|walk(?:s|ing)?|step(?:s|ping)?|strid(?:e|es|ing)|apply|applies|applying|spread(?:s|ing)?|dab(?:s|bing)?|pour(?:s|ing)?|press(?:es|ing)?|click(?:s|ing)?|open(?:s|ing)?|clos(?:e|es|ing)|zip(?:s|ping)?|unbutton(?:s|ing)?|button(?:s|ing)?|unwrap(?:s|ping)?|unbox(?:es|ing)?|squeez(?:e|es|ing)|spray(?:s|ing)?|lift(?:s|ing)?|plac(?:e|es|ing)|pick(?:s|ing)?\s+up|glid(?:e|es|ing)|flex(?:es|ing)?|bend(?:s|ing)?|fold(?:s|ing)?|unfold(?:s|ing)?|touch(?:es|ing)?|grip(?:s|ping)?|sway(?:s|ing)?|twirl(?:s|ing)?|swipe(?:s|ing)?|plug(?:s|ging)?|wear(?:s|ing)?|put(?:s|ting)?\s+on|cubit|kibas|oles|usap|melangkah|berjalan|putar|tekan|tuang|buka|tutup|lipat|tarik|geser|semprot|raba|angkat|pakai|genggam|sentuh)\b/i.test(
            bagian3Text,
          );
        if (floatingHandsMatch || !hasPhysicalProductAction) {
          return json(
            {
              ok: false,
              error: floatingHandsMatch
                ? `Guard V2 #4: BAGIAN 3 masih memakai pose presenter tangan mengambang ('${floatingHandsMatch[0]}') tanpa interaksi fisik nyata dengan produk.`
                : "Guard V2 #4: BAGIAN 3 belum mendeskripsikan aksi fisik konkret tangan/tubuh terhadap produk.",
              resolution:
                "Deskripsikan aksi taktil nyata pada produk di BAGIAN 3 (mis. jari mencubit & mengibas jatuhnya kain, melangkah berjalan agar siluet/sepatu terlihat, mengoles tekstur di punggung tangan, menekan tombol, atau memutar/menuang produk).",
            },
            400,
          );
        }

        // 3c) Anti-Mirror-Selfie Paksa pada ENVIRONMENT non-cermin
        const isNonMirrorEnv =
          Boolean(envSpec) &&
          /\b(?:cafe|kafe|terrace|teras|outdoor|window|jendela|walkway|desk|meja|table|kitchen|dapur|garden|taman|street|jalan|balcony|balkon|living\s*room|ruang\s*tamu)\b/i.test(
            envSpec,
          ) &&
          !/mirror|cermin|fitting/i.test(envSpec);
        if (isNonMirrorEnv && /mirror\s+selfie/i.test(rawText)) {
          return json(
            {
              ok: false,
              error: `Konflik sudut kamera pada ENVIRONMENT non-cermin ('${envSpec}'): prompt masih memaksa 'mirror selfie'.`,
              resolution:
                "Hapus 'mirror selfie' dan sesuaikan sudut kamera dengan setting ENVIRONMENT: (mis. candid walking shot, sitting near window, handheld medium shot, atau close-up tekstur alami).",
            },
            400,
          );
        }
      }
    }

    // Human-in-the-Loop Guard: tolak bila QA mengirim [RUN_FLOW_RENDER:...] sebelum proyek disetujui Owner
    if (
      sender.trim().toLowerCase() === "qa" &&
      /\[RUN_FLOW_RENDER:/i.test(rawText)
    ) {
      const mRunGuard = rawText.match(
        /\[RUN_FLOW_RENDER:\s*(PROJECT-[A-Za-z0-9._-]+)\]/i,
      );
      const guardTid = mRunGuard ? mRunGuard[1].trim() : taskId;
      let ownerApproved = false;
      if (guardTid && /^PROJECT-/i.test(guardTid)) {
        const { data: gTask } = await supabase
          .from("tasks")
          .select("status, last_event")
          .eq("task_id", guardTid)
          .maybeSingle();
        if (gTask) {
          const st = String(gTask.status || "").trim().toLowerCase();
          const le = String(gTask.last_event || "").trim().toUpperCase();
          if (
            ["rendering", "approved_ready_render", "flow_video_qa_review", "completed"].includes(
              st,
            ) ||
            le === "OWNER_APPROVED"
          ) {
            ownerApproved = true;
          }
        }
      }
      if (!ownerApproved) {
        return json(
          {
            ok: false,
            error:
              "Human-in-the-Loop Guard: QA tidak diizinkan memicu [RUN_FLOW_RENDER] sebelum proyek disetujui Owner.",
            resolution:
              "Kirim hasil audit QA ke Manager/Owner tanpa tag [RUN_FLOW_RENDER:...], lalu tunggu [KEPUTUSAN: PROJECT-...] SETUJU dari Owner sebelum render berbayar berjalan.",
          },
          400,
        );
      }
    }

    const finalBody = buildMessageBody(rawText, eventType || undefined, metadata);

    // Idempotensi / Anti-Duplikasi:
    // (a) 30 detik terakhir untuk sender + task_id + body identik
    const dedupCutoff = new Date(Date.now() - 30_000).toISOString();
    let dedupQuery = supabase
      .from("messages")
      .select("id")
      .eq("sender", sender)
      .eq("body", finalBody)
      .gte("created_at", dedupCutoff)
      .order("id", { ascending: false })
      .limit(1);
    dedupQuery = taskId === null ? dedupQuery.is("task_id", null) : dedupQuery.eq("task_id", taskId);
    const { data: existingDup } = await dedupQuery;
    if (existingDup && existingDup.length > 0) {
      return json({
        ok: true,
        deduplicated: true,
        id: existingDup[0].id,
      });
    }

    // (b) Soft-Deduplication Berbasis Intent (jendela 45 detik khusus agen non-Owner)
    const senderLower = sender.trim().toLowerCase();
    const recipientLower = recipient.trim().toLowerCase();
    let intentKey = "";
    if (senderLower !== "owner" && !eventType) {
      if (/\[APPROVAL\b/i.test(finalBody)) {
        intentKey = "APPROVAL";
      } else if (/\[RUN_SHOPEE_SCOUT\]/i.test(finalBody)) {
        intentKey = "RUN_SHOPEE_SCOUT";
      } else if (
        senderLower === "manager" &&
        recipientLower === "eksekusi" &&
        taskId &&
        /^PROJECT-/i.test(taskId) &&
        !/^\[(?:STATUS|REACT)\b/i.test(finalBody.trim())
      ) {
        intentKey = "MANAGER_CURATION";
      }
    }

    if (intentKey) {
      const intentCutoff = new Date(Date.now() - 45_000).toISOString();
      let intentQuery = supabase
        .from("messages")
        .select("id, body")
        .eq("sender", sender)
        .eq("recipient", recipient)
        .gte("created_at", intentCutoff)
        .order("id", { ascending: false })
        .limit(10);
      intentQuery =
        taskId === null ? intentQuery.is("task_id", null) : intentQuery.eq("task_id", taskId);
      const { data: recentIntentRows } = await intentQuery;
      const matchedIntentRow = (recentIntentRows ?? []).find((row: Record<string, unknown>) => {
        const rb = String(row.body || "");
        if (intentKey === "APPROVAL") return /\[APPROVAL\b/i.test(rb);
        if (intentKey === "RUN_SHOPEE_SCOUT") return /\[RUN_SHOPEE_SCOUT\]/i.test(rb);
        if (intentKey === "MANAGER_CURATION") return !/^\[(?:STATUS|REACT)\b/i.test(rb.trim());
        return false;
      });
      if (matchedIntentRow) {
        return json({
          ok: true,
          deduplicated: true,
          skipped_intent: intentKey,
          id: matchedIntentRow.id,
        });
      }
    }

    const baseRow = {
      sender,
      recipient,
      body: finalBody,
      task_id: taskId,
    };

    let insertedId: number | null = null;
    let metadataSaved = false;

    if (metadata !== null) {
      const firstTry = await supabase
        .from("messages")
        .insert({ ...baseRow, metadata })
        .select("id")
        .single();

      if (!firstTry.error && firstTry.data) {
        insertedId = firstTry.data.id;
        metadataSaved = true;
      } else if (
        firstTry.error &&
        /column .*metadata.* does not exist/i.test(firstTry.error.message)
      ) {
        const fallbackTry = await supabase
          .from("messages")
          .insert(baseRow)
          .select("id")
          .single();
        if (fallbackTry.error) {
          return json({ error: fallbackTry.error.message }, 500);
        }
        insertedId = fallbackTry.data.id;
      } else if (firstTry.error) {
        return json({ error: firstTry.error.message }, 500);
      }
    } else {
      const normalTry = await supabase
        .from("messages")
        .insert(baseRow)
        .select("id")
        .single();
      if (normalTry.error) {
        return json({ error: normalTry.error.message }, 500);
      }
      insertedId = normalTry.data.id;
    }

    // Hard-Block Freeze Gate: tolak draf naskah/prompting Eksekusi selama proyek berstatus awaiting_tiktok_dna
    if (
      taskId &&
      /^PROJECT-/i.test(taskId) &&
      sender.toLowerCase() === "eksekusi" &&
      (isProdDraft || /\bBAGIAN\s*[123]\b/i.test(finalBody))
    ) {
      const { data: freezeRow } = await supabase
        .from("tasks")
        .select("status")
        .eq("task_id", taskId)
        .maybeSingle();
      if (String(freezeRow?.status || "").toLowerCase() === "awaiting_tiktok_dna") {
        return json(
          {
            ok: false,
            error: "PIPELINE_FROZEN_TIKTOK_SCOUT",
            resolution:
              "Alur dibekukan sementara karena TikTok Scout sedang mengambil & menyimpan Visual DNA ke database. Tunggu hingga TIKTOK_TREND_READY masuk.",
          },
          409,
        );
      }
    }

    // State Machine public.tasks: drafting -> enriched -> awaiting_tiktok_dna -> tiktok_dna_ready -> qa_review -> awaiting_owner_approval -> rendering -> awaiting_video_audit -> video_revision_needed / ready_to_publish -> completed / published
    let taskUpdated = false;
    let nextTaskStatus = "";
    let nextTaskEvent = eventType || "";
    let targetStateTid: string | null =
      taskId && taskId.toLowerCase() !== "general" && /^PROJECT-/i.test(taskId)
        ? taskId
        : null;

    if (
      targetStateTid &&
      (eventType === "TIKTOK_SCOUT_STARTED" || /\[SCOUT-TIKTOK:\s*[^\]]+\]/i.test(finalBody))
    ) {
      nextTaskStatus = "awaiting_tiktok_dna";
      nextTaskEvent = "TIKTOK_SCOUT_LOCKED";
    } else if (targetStateTid && eventType === "TIKTOK_TREND_READY") {
      const dbSavedOk =
        metadata &&
        metadata.db_saved === true &&
        Number(metadata.saved_count || 0) > 0;
      if (dbSavedOk) {
        nextTaskStatus = "tiktok_dna_ready";
        nextTaskEvent = "TIKTOK_TREND_READY";
      }
    } else if (targetStateTid && eventType === "TIKTOK_SCOUT_ERROR") {
      nextTaskStatus = "tiktok_scout_failed";
      nextTaskEvent = "TIKTOK_SCOUT_ERROR";
    } else if (targetStateTid && eventType && EVENT_STATUS_MAP[eventType]) {
      if (eventType === "FLOW_RENDER_READY") {
        nextTaskStatus =
          metadata && metadata.video_saved === true
            ? "awaiting_video_audit"
            : "incomplete";
      } else if (eventType === "FLOW_VIDEO_QA_CHECK") {
        const auditSt = String(metadata?.audit_status || "").toUpperCase();
        nextTaskStatus = /FAIL|REVISI|GLITCH/.test(auditSt)
          ? "video_revision_needed"
          : "awaiting_video_audit";
      } else {
        nextTaskStatus = EVENT_STATUS_MAP[eventType];
      }
    } else if (targetStateTid && eventType === "FLOW_RENDER_INCOMPLETE") {
      nextTaskStatus = "incomplete";
      nextTaskEvent = "FLOW_RENDER_INCOMPLETE";
    } else if (targetStateTid && sender === "QA") {
      // Cek apakah proyek sudah memiliki FLOW_RENDER_READY -> ini adalah audit video final QA
      const { data: renderRowsQa } = await supabase
        .from("messages")
        .select("id, metadata")
        .eq("task_id", targetStateTid)
        .ilike("body", "%FLOW_RENDER_READY%")
        .limit(5);
      const hasRenderedVideoQa =
        Array.isArray(renderRowsQa) &&
        renderRowsQa.some(
          (r) =>
            !r?.metadata ||
            typeof r.metadata !== "object" ||
            (r.metadata as Record<string, unknown>).video_saved !== false,
        );
      if (hasRenderedVideoQa) {
        if (/\b(REVISI|TIDAK\s+LOLOS|PERLU\s+PERBAIKAN|VISUAL_FAIL|VISUAL_GLITCH)\b/i.test(finalBody)) {
          nextTaskStatus = "video_revision_needed";
          nextTaskEvent = "QA_VIDEO_REVISION_NEEDED";
        } else if (/\b(LOLOS|VISUAL_PASS|SIAP\s+PUBLISH)\b/i.test(finalBody)) {
          nextTaskStatus = "ready_to_publish";
          nextTaskEvent = "QA_VIDEO_AUDIT_PASSED";
        }
      }
    } else if (targetStateTid && isProdDraft && recipient.toLowerCase() === "qa") {
      nextTaskStatus = "qa_review";
      nextTaskEvent = "EKSEKUSI_DRAFT_TO_QA";
    } else if (
      targetStateTid &&
      sender !== "Owner" &&
      recipient === "Owner" &&
      /\[(APPROVAL|ESKALASI|BUTUH[- ]APPROVAL)\b/i.test(finalBody)
    ) {
      // Cegah regresi status ready_to_publish/completed/published -> awaiting_owner_approval pada Approval 2 pasca-render
      const { data: existingTask } = await supabase
        .from("tasks")
        .select("status, last_event")
        .eq("task_id", targetStateTid)
        .maybeSingle();
      const curSt = String(existingTask?.status || "").toLowerCase();
      const curEv = String(existingTask?.last_event || "").toUpperCase();
      let alreadyRendered =
        ["completed", "ready_to_publish", "published", "awaiting_video_audit"].includes(curSt) ||
        ["FLOW_RENDER_READY", "OWNER_PUBLISH_APPROVED", "QA_VIDEO_AUDIT_PASSED"].includes(curEv);
      if (!alreadyRendered) {
        const { data: renderRows } = await supabase
          .from("messages")
          .select("id, metadata")
          .eq("task_id", targetStateTid)
          .ilike("body", "%FLOW_RENDER_READY%")
          .limit(5);
        if (
          Array.isArray(renderRows) &&
          renderRows.some(
            (r) =>
              r?.metadata &&
              typeof r.metadata === "object" &&
              (r.metadata as Record<string, unknown>).video_saved === true,
          )
        ) {
          alreadyRendered = true;
        }
      }
      if (alreadyRendered) {
        nextTaskStatus =
          curSt === "published"
            ? "published"
            : curSt === "completed"
              ? "completed"
              : "ready_to_publish";
        nextTaskEvent = "AWAITING_FINAL_PUBLISH_APPROVAL";
      } else {
        nextTaskStatus = "awaiting_owner_approval";
        nextTaskEvent = "AWAITING_OWNER_APPROVAL";
      }
    } else if (/\[RUN_FLOW_RENDER:\s*(PROJECT-[A-Za-z0-9._-]+)\]/i.test(finalBody)) {
      const mRun = finalBody.match(/\[RUN_FLOW_RENDER:\s*(PROJECT-[A-Za-z0-9._-]+)\]/i);
      if (mRun) targetStateTid = mRun[1].trim();
      nextTaskStatus = "rendering";
      nextTaskEvent = "RUN_FLOW_RENDER";
    } else if (
      targetStateTid &&
      sender === "Manager" &&
      /(lolos\s+qa|selesai\s+sampai\s+tahap\s+qa|project\s+selesai)/i.test(finalBody)
    ) {
      nextTaskStatus = "completed";
      nextTaskEvent = "MANAGER_COMPLETED";
    } else if (targetStateTid && /\[STOP_SEMUA_AGENT\]/i.test(finalBody)) {
      nextTaskStatus = "cancelled";
      nextTaskEvent = "EMERGENCY_STOP";
    }

    // Sinkronisasi keputusan Owner: [KEPUTUSAN: PROJECT-...] -> rendering (SETUJU) / cancelled (TIDAK SETUJU)
    if (sender === "Owner" && /\[KEPUTUSAN:/i.test(finalBody)) {
      let decisionTid: string | null = null;
      const directTidMatch = finalBody.match(
        /\[KEPUTUSAN:\s*(PROJECT-[A-Za-z0-9._-]+)\]/i,
      );
      if (directTidMatch) {
        decisionTid = directTidMatch[1].trim();
      } else if (targetStateTid) {
        decisionTid = targetStateTid;
      } else {
        const refMsgMatch = finalBody.match(/\[KEPUTUSAN:\s*#(\d+)\]/i);
        if (refMsgMatch) {
          const { data: refRow } = await supabase
            .from("messages")
            .select("task_id")
            .eq("id", Number(refMsgMatch[1]))
            .maybeSingle();
          if (refRow?.task_id && /^PROJECT-/i.test(String(refRow.task_id))) {
            decisionTid = String(refRow.task_id).trim();
          }
        }
      }

      if (decisionTid) {
        if (/TIDAK\s+SETUJU/i.test(finalBody)) {
          targetStateTid = decisionTid;
          nextTaskStatus = "cancelled";
          nextTaskEvent = "OWNER_REJECTED";
        } else if (
          /\bSETUJU\b/i.test(finalBody) &&
          !/PERLU\s+PENYESUAIAN/i.test(finalBody)
        ) {
          targetStateTid = decisionTid;
          // Cek status & last_event saat ini agar approval publish final TIDAK menurunkan status completed kembali ke rendering
          let alreadyRendered = false;
          const { data: curTaskRow } = await supabase
            .from("tasks")
            .select("status, last_event")
            .eq("task_id", decisionTid)
            .maybeSingle();
          if (curTaskRow) {
            const curSt = String(curTaskRow.status || "").trim().toLowerCase();
            const curLe = String(curTaskRow.last_event || "").trim().toUpperCase();
            if (
              ["completed", "flow_video_qa_review", "ready_to_publish"].includes(curSt) ||
              ["FLOW_RENDER_READY", "FLOW_VIDEO_QA_CHECK", "OWNER_PUBLISH_APPROVED"].includes(
                curLe,
              )
            ) {
              alreadyRendered = true;
            }
          }
          if (!alreadyRendered) {
            const { data: renderRows } = await supabase
              .from("messages")
              .select("id, body, metadata")
              .eq("task_id", decisionTid)
              .or("body.ilike.%FLOW_RENDER_READY%,body.ilike.%FLOW_VIDEO_QA_CHECK%")
              .limit(3);
            if (
              Array.isArray(renderRows) &&
              renderRows.some((rr: Record<string, unknown>) => {
                const rm = extractMetaFromRow(rr);
                return /FLOW_VIDEO_QA_CHECK/i.test(String(rr.body || "")) || !rm || rm.video_saved !== false;
              })
            ) {
              alreadyRendered = true;
            }
          }

          if (alreadyRendered) {
            nextTaskStatus = "completed";
            nextTaskEvent = "OWNER_PUBLISH_APPROVED";
          } else {
            nextTaskStatus = "rendering";
            nextTaskEvent = "OWNER_APPROVED";
          }
        }
      }
    }

    if (targetStateTid && nextTaskStatus) {
      const taskUpsertPayload: Record<string, unknown> = {
        task_id: targetStateTid,
        status: nextTaskStatus,
        last_event: nextTaskEvent || nextTaskStatus.toUpperCase(),
        updated_at: new Date().toISOString(),
      };
      if (metadata !== null) {
        taskUpsertPayload.metadata = metadata;
      }
      const { error: taskErr } = await supabase
        .from("tasks")
        .upsert(taskUpsertPayload, { onConflict: "task_id" });
      if (!taskErr) {
        taskUpdated = true;
      }
    }

    return json({
      ok: true,
      id: insertedId,
      event_type: eventType || null,
      task_status: nextTaskStatus || null,
      metadata_saved: metadataSaved,
      task_updated: taskUpdated,
    });
  }

  return json({ error: "route tidak dikenal" }, 404);
});
