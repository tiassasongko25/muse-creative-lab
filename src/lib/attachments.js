import { SUPABASE_URL, SUPABASE_PUBLISHABLE_KEY } from "./bridge";

export const ATTACH_BUCKET = "lampiran";
export const MAX_UPLOAD_BYTES = 5 * 1024 * 1024;
export const MAX_INLINE_TEXT_CHARS = 6000;
export const MAX_ATTACHMENTS = 3;
export const ACCEPT_ATTR = ".txt,.md,.csv,.json,.png,.jpg,.jpeg,.webp,.pdf";

const TEXT_EXT = /\.(txt|md|csv|json)$/i;
const UPLOAD_EXT = /\.(png|jpe?g|webp|pdf)$/i;
const IMAGE_EXT = /\.(png|jpe?g|webp)$/i;
const STORAGE_PREFIX = `${SUPABASE_URL}/storage/v1/object/public/${ATTACH_BUCKET}/`;

export const BUCKET_SQL = `insert into storage.buckets (id, name, public, file_size_limit, allowed_mime_types)
values ('lampiran', 'lampiran', true, 5242880, array['image/png','image/jpeg','image/webp','application/pdf'])
on conflict (id) do nothing;

drop policy if exists "lampiran_upload_anon" on storage.objects;
create policy "lampiran_upload_anon" on storage.objects
  for insert to anon with check (bucket_id = 'lampiran');`;

// Text files go inline into the message (agents can read them). Images/PDF go to Supabase Storage as a link.
export async function prepareAttachment(file) {
  const name = file.name || "lampiran";

  if (TEXT_EXT.test(name)) {
    const text = (await file.text()).replace(/\r\n/g, "\n").trim();
    if (!text) return { ok: false, error: `${name}: file kosong.` };
    if (text.length > MAX_INLINE_TEXT_CHARS) {
      return {
        ok: false,
        error: `${name}: terlalu panjang (${text.length} karakter). Maksimal ${MAX_INLINE_TEXT_CHARS} karakter untuk file teks.`,
      };
    }
    return { ok: true, item: { kind: "text", name, text, size: file.size } };
  }

  if (UPLOAD_EXT.test(name)) {
    if (file.size > MAX_UPLOAD_BYTES) {
      return { ok: false, error: `${name}: lebih dari 5 MB.` };
    }
    const safe = name.replace(/[^a-zA-Z0-9._-]/g, "_");
    const path = `${Date.now()}-${crypto.randomUUID()}-${safe}`;
    try {
      const res = await fetch(`${SUPABASE_URL}/storage/v1/object/${ATTACH_BUCKET}/${path}`, {
        method: "POST",
        headers: {
          apikey: SUPABASE_PUBLISHABLE_KEY,
          Authorization: `Bearer ${SUPABASE_PUBLISHABLE_KEY}`,
          "Content-Type": file.type || "application/octet-stream",
          "x-upsert": "false",
        },
        body: file,
      });
      if (!res.ok) {
        if (res.status === 400 || res.status === 404) {
          return {
            ok: false,
            error: `Bucket "${ATTACH_BUCKET}" belum siap di Supabase. Jalankan SQL penyiapan bucket dulu.`,
            needBucket: true,
          };
        }
        return { ok: false, error: `${name}: unggah gagal (HTTP ${res.status}).` };
      }
      return {
        ok: true,
        item: {
          kind: "file",
          name,
          url: `${STORAGE_PREFIX}${path}`,
          isImage: IMAGE_EXT.test(name),
          size: file.size,
        },
      };
    } catch {
      return { ok: false, error: `${name}: tidak bisa menghubungi Supabase Storage.` };
    }
  }

  return { ok: false, error: `${name}: tipe file belum didukung (boleh txt, md, csv, json, png, jpg, webp, pdf).` };
}

export function buildAttachmentBlock(item) {
  if (item.kind === "text") {
    return `[LAMPIRAN-TEKS: ${item.name}]\n${item.text}\n[/LAMPIRAN-TEKS]`;
  }
  return `[LAMPIRAN: ${item.name} | ${item.url}]`;
}

// Splits a message body into plain text + attachment cards. Only links inside our own bucket are trusted.
export function parseAttachments(body) {
  const attachments = [];
  let text = body || "";

  text = text.replace(
    /\[LAMPIRAN-TEKS:\s*([^\]]+)\]\n([\s\S]*?)\n\[\/LAMPIRAN-TEKS\]/g,
    (_, name, content) => {
      attachments.push({ kind: "text", name: name.trim(), text: content });
      return "";
    }
  );

  text = text.replace(/\[LAMPIRAN:\s*([^|\]]+)\|\s*(https:\/\/[^\]\s]+)\s*\]/g, (full, name, url) => {
    if (!url.startsWith(STORAGE_PREFIX)) return full;
    attachments.push({
      kind: "file",
      name: name.trim(),
      url,
      isImage: IMAGE_EXT.test(name.trim()),
    });
    return "";
  });

  return { text: text.trim(), attachments };
}
