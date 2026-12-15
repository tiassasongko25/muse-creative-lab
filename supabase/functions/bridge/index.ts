import { createClient } from "https://esm.sh/@supabase/supabase-js@2";

const corsHeaders = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Headers": "authorization, content-type, apikey",
  "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
};

const EVENT_STATUS_MAP: Record<string, string> = {
  SHOPEE_CANDIDATES_READY: "candidates_ready",
  SHOPEE_ENRICHED_FOR_EKSEKUSI: "enriched_for_eksekusi",
  FLOW_RENDER_READY: "flow_render_ready",
  FLOW_VIDEO_QA_CHECK: "flow_video_qa_review",
};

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

function cleanRecentMessageBody(rawBody: string, maxLen = 700): string {
  const withoutJson = (rawBody || "")
    .replace(/```json\s*[\s\S]*?```/gi, "")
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
    /PROMPT\s+GEMINI|PROMPT\s+GOOGLE\s+FLOW|FLOW\s+MODE\s*:|BAGIAN\s*[123]\b|STORYBOARD\s*9:16/i.test(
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

  if (req.method === "GET" && path.endsWith("/context")) {
    const rawTid = urlObj.searchParams.get("task_id") ?? "general";
    const queryTaskId = sanitizeTaskId(rawTid) ?? "general";
    const isGeneral = queryTaskId.toLowerCase() === "general";
    const roleParam = (urlObj.searchParams.get("role") ?? member?.name ?? "").trim();

    let taskInfo = {
      task_id: isGeneral ? "general" : queryTaskId,
      project_type: isGeneral ? "general" : "affiliate",
      monetization_model: "",
      status: isGeneral ? "discussion" : "active",
      context_summary: isGeneral
        ? "Ruang diskusi bebas #general (belum dijadikan ruang proyek)."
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
        taskInfo = {
          task_id: queryTaskId,
          project_type: String(
            taskRow.project_type || tMeta.project_type || "affiliate",
          ).toLowerCase(),
          monetization_model: String(
            taskRow.monetization_model || tMeta.monetization_model || "",
          ),
          status: String(taskRow.status || "active"),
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

    // Ekstrak latest_product_summary (maks 3 item ringkas) & available_assets
    const latestProductSummary: Array<Record<string, unknown>> = [];
    let availableAssets: { character_set: string[]; environment_set: string[] } = {
      character_set: [],
      environment_set: [],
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
          availableAssets = { character_set: cs, environment_set: es };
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
          for (const item of rawProducts.slice(0, 3)) {
            if (!item || typeof item !== "object") continue;
            const p = item as Record<string, unknown>;
            const entry: Record<string, unknown> = {
              name: String(p.title || p.name || "").trim(),
              price_idr: Number(p.price_idr || 0),
              historical_sold: Number(p.historical_sold || 0),
              rating: Number(p.rating || 0),
              product_url: String(p.product_url || "").trim(),
              source: sourceType,
            };
            if (p.qa_notes) entry.qa_notes = String(p.qa_notes).trim();
            latestProductSummary.push(entry);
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
        availableAssets = {
          character_set: parseStockLine(cm?.[1]),
          environment_set: parseStockLine(em?.[1]),
        };
        foundAssets = true;
      }

      if (foundProductSource && foundAssets) break;
    }

    // Maksimal 6 pesan terakhir (kronologis lama -> baru), bebas blok JSON panjang & reaksi
    const filteredMsgs = roomRows
      .filter((r) => {
        const b = String(r.body || "").trim();
        if (!b) return false;
        if (/^\[REACT:\s*#\d+\]/i.test(b)) return false;
        if (/^\[STATUS:\s*METRICS\]/i.test(b)) return false;
        return true;
      })
      .slice(0, 6)
      .reverse()
      .map((r) => ({
        id: r.id,
        sender: r.sender,
        recipient: r.recipient,
        created_at: r.created_at,
        body: cleanRecentMessageBody(String(r.body || "")),
      }));

    return json({
      ok: true,
      role: roleParam || (member ? member.name : "service"),
      task: taskInfo,
      latest_product_summary: latestProductSummary,
      available_assets: availableAssets,
      recent_messages: filteredMsgs,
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
    const { since_id = 0 } = await req.json().catch(() => ({}));
    const { data } = await supabase
      .from("messages")
      .select("id, sender, recipient, body, task_id, created_at")
      .gt("id", Number(since_id))
      .order("id", { ascending: true })
      .limit(100);
    const messages = (data ?? [])
      .filter((m) => m.recipient === member!.name || m.recipient === "semua")
      .filter((m) => m.sender !== member!.name);
    return json({ messages });
  }

  const isPostRoute =
    req.method === "POST" &&
    (path.endsWith("/post") || path.endsWith("/bridge") || path === "");

  if (isPostRoute) {
    const payload = await req.json().catch(() => ({}));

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
    const rawText =
      typeof payload.body === "string"
        ? payload.body
        : typeof payload.content === "string"
          ? payload.content
          : "";
    const eventType =
      typeof payload.event_type === "string" ? payload.event_type.trim() : "";
    let metadata: Record<string, unknown> | null =
      payload.metadata && typeof payload.metadata === "object"
        ? { ...payload.metadata }
        : null;
    if (payload.public_urls && typeof payload.public_urls === "object") {
      metadata = { ...(metadata ?? {}), public_urls: payload.public_urls };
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

    // Validasi skema ringan KHUSUS draf produksi akhir Eksekusi di dalam ruang #PROJECT-...
    if (isFinalEksekusiProductionDraft(sender, taskId, eventType, rawText)) {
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

      // 1) Cek konflik ENVIRONMENT stok ruangan vs "clean white background"
      const envLineMatch = rawText.match(
        /(?:^|\n)\s*[-*]?\s*ENVIRONMENT\s*:\s*([^\n]+)/i,
      );
      const envSpec = envLineMatch ? envLineMatch[1].trim() : "";
      const usesRoomAsset =
        Boolean(envSpec) &&
        /(?:fitting\s*room|fittingroom|kamar|ruang|dapur|teras|rumah|kantor|cafe|toko|living|bedroom|kitchen|\.(?:png|jpg|jpeg|webp))/i.test(
          envSpec,
        ) &&
        !/white\s*background|polos\s*putih/i.test(envSpec);

      if (usesRoomAsset && /clean\s+white\s+background/i.test(rawText)) {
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

      // 3) Cek project_type === "affiliate" wajib menyertakan #affiliate
      if (resolvedProjectType === "affiliate" && !/#affiliate\b/i.test(rawText)) {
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
    }

    const finalBody = buildMessageBody(rawText, eventType || undefined, metadata);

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

    let taskUpdated = false;
    if (
      taskId &&
      taskId.toLowerCase() !== "general" &&
      eventType &&
      EVENT_STATUS_MAP[eventType]
    ) {
      const { error: taskErr } = await supabase.from("tasks").upsert(
        {
          task_id: taskId,
          status: EVENT_STATUS_MAP[eventType],
          last_event: eventType,
          metadata,
          updated_at: new Date().toISOString(),
        },
        { onConflict: "task_id" },
      );
      if (!taskErr) {
        taskUpdated = true;
      }
    }

    // Sinkronisasi keputusan Owner: [KEPUTUSAN: PROJECT-...] + SETUJU (bukan TIDAK SETUJU) -> approved_ready_render
    if (
      sender === "Owner" &&
      /\[KEPUTUSAN:/i.test(finalBody) &&
      /\bSETUJU\b/i.test(finalBody) &&
      !/TIDAK\s+SETUJU/i.test(finalBody) &&
      !/PERLU\s+PENYESUAIAN/i.test(finalBody)
    ) {
      let approvedTid: string | null = null;
      const directTidMatch = finalBody.match(
        /\[KEPUTUSAN:\s*(PROJECT-[A-Za-z0-9._-]+)\]/i,
      );
      if (directTidMatch) {
        approvedTid = directTidMatch[1].trim();
      } else if (taskId && /^PROJECT-/i.test(taskId)) {
        approvedTid = taskId;
      } else {
        const refMsgMatch = finalBody.match(/\[KEPUTUSAN:\s*#(\d+)\]/i);
        if (refMsgMatch) {
          const { data: refRow } = await supabase
            .from("messages")
            .select("task_id")
            .eq("id", Number(refMsgMatch[1]))
            .maybeSingle();
          if (refRow?.task_id && /^PROJECT-/i.test(String(refRow.task_id))) {
            approvedTid = String(refRow.task_id).trim();
          }
        }
      }

      if (approvedTid) {
        const { error: appErr } = await supabase.from("tasks").upsert(
          {
            task_id: approvedTid,
            status: "approved_ready_render",
            last_event: "OWNER_APPROVED",
            updated_at: new Date().toISOString(),
          },
          { onConflict: "task_id" },
        );
        if (!appErr) {
          taskUpdated = true;
        }
      }
    }

    return json({
      ok: true,
      id: insertedId,
      event_type: eventType || null,
      metadata_saved: metadataSaved,
      task_updated: taskUpdated,
    });
  }

  return json({ error: "route tidak dikenal" }, 404);
});
