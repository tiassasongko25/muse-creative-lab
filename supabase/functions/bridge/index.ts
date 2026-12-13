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

  const path = new URL(req.url).pathname.replace(/\/+$/, "");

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
    if (taskId && eventType && EVENT_STATUS_MAP[eventType]) {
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
