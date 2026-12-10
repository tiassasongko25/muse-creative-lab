import fs from "node:fs";
import path from "node:path";
import readline from "node:readline";
import { spawn } from "node:child_process";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright-core";

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);

const ENV_FILE = path.join(__dirname, ".env");
const LAST_ID_FILE = path.join(__dirname, ".shopee-scout-last-id");
const DEBUG_SCREENSHOT_FILE = path.join(__dirname, "debug-shopee.png");
const POLL_INTERVAL_MS = 5000;
const CDP_URL = process.env.CHROME_CDP_URL || "http://127.0.0.1:9222";
const MAX_PRODUCTS = 5;

function loadDotEnv(filePath) {
  const result = {};
  if (!fs.existsSync(filePath)) return result;
  const lines = fs.readFileSync(filePath, "utf8").split(/\r?\n/);
  for (const rawLine of lines) {
    const line = rawLine.trim();
    if (!line || line.startsWith("#")) continue;
    const eqIdx = line.indexOf("=");
    if (eqIdx === -1) continue;
    const key = line.slice(0, eqIdx).trim();
    let val = line.slice(eqIdx + 1).trim();
    if (
      (val.startsWith('"') && val.endsWith('"')) ||
      (val.startsWith("'") && val.endsWith("'"))
    ) {
      val = val.slice(1, -1);
    }
    result[key] = val;
  }
  return result;
}

const fileEnv = loadDotEnv(ENV_FILE);
const SUPABASE_URL = (process.env.VITE_SUPABASE_URL || fileEnv.VITE_SUPABASE_URL || "").replace(
  /\/+$/,
  ""
);
const SUPABASE_ANON_KEY =
  process.env.VITE_SUPABASE_ANON_KEY || fileEnv.VITE_SUPABASE_ANON_KEY || "";
const BRIDGE_TOKEN = (process.env.BRIDGE_TOKEN || fileEnv.BRIDGE_TOKEN || "").trim();

if (!SUPABASE_URL || !SUPABASE_ANON_KEY) {
  console.error(
    "[ERROR] VITE_SUPABASE_URL atau VITE_SUPABASE_ANON_KEY tidak ditemukan di file .env."
  );
  process.exit(1);
}

if (!BRIDGE_TOKEN) {
  console.error("[ERROR] Variabel environment BRIDGE_TOKEN belum diisi.");
  console.error(
    'Jalankan dulu di PowerShell: $env:BRIDGE_TOKEN="<TOKEN_BRIDGE_KAMU>"; node shopee-scout.mjs'
  );
  process.exit(1);
}

const BRIDGE_POST_URL = `${SUPABASE_URL}/functions/v1/bridge/post`;
const CHROME_PROFILE_DIR = path.join(
  process.env.LOCALAPPDATA || __dirname,
  "MuseCreativeLab",
  "ChromeProfiles",
  "ShopeeScout"
);

function findBrowserExecutable() {
  const candidates = [
    path.join(process.env.ProgramFiles || "C:\\Program Files", "Google\\Chrome\\Application\\chrome.exe"),
    path.join(process.env["ProgramFiles(x86)"] || "C:\\Program Files (x86)", "Google\\Chrome\\Application\\chrome.exe"),
    path.join(process.env.LOCALAPPDATA || "", "Google\\Chrome\\Application\\chrome.exe"),
    path.join(process.env["ProgramFiles(x86)"] || "C:\\Program Files (x86)", "Microsoft\\Edge\\Application\\msedge.exe"),
    path.join(process.env.ProgramFiles || "C:\\Program Files", "Microsoft\\Edge\\Application\\msedge.exe"),
  ];
  return candidates.find((p) => p && fs.existsSync(p)) || null;
}

async function isCdpReady() {
  try {
    const res = await fetch(`${CDP_URL}/json/version`, { signal: AbortSignal.timeout(1500) });
    return res.ok;
  } catch {
    return false;
  }
}

async function ensureChromeCdp() {
  if (await isCdpReady()) return true;

  const exe = findBrowserExecutable();
  if (!exe) {
    throw new Error("Chrome atau Edge tidak ditemukan di PC ini.");
  }

  fs.mkdirSync(CHROME_PROFILE_DIR, { recursive: true });
  console.log(`[CHROME] Membuka profil ShopeeScout otomatis di ${CDP_URL}...`);
  const child = spawn(
    exe,
    [
      "--remote-debugging-port=9222",
      `--user-data-dir=${CHROME_PROFILE_DIR}`,
      "--no-first-run",
      "--no-default-browser-check",
      "https://shopee.co.id/",
    ],
    { detached: true, stdio: "ignore" }
  );
  child.unref();

  for (let i = 0; i < 20; i += 1) {
    await new Promise((r) => setTimeout(r, 750));
    if (await isCdpReady()) {
      console.log("[CHROME] Profil ShopeeScout siap.");
      return true;
    }
  }
  throw new Error(`Chrome dibuka, tetapi port CDP ${CDP_URL} belum merespons.`);
}

function readLastId() {
  if (!fs.existsSync(LAST_ID_FILE)) return null;
  const raw = fs.readFileSync(LAST_ID_FILE, "utf8").trim();
  const parsed = Number(raw);
  return Number.isFinite(parsed) && parsed >= 0 ? parsed : null;
}

function writeLastId(id) {
  fs.writeFileSync(LAST_ID_FILE, String(id), "utf8");
}

function isValidProjectTaskId(tid) {
  if (!tid || typeof tid !== "string") return false;
  const clean = tid.trim();
  if (!/^[A-Za-z0-9][A-Za-z0-9_-]{1,39}$/.test(clean)) return false;
  if (/^(GENERAL|METRICS|METRIKS|STATUS|LOG|NULL|NONE|UNDEFINED|TASK|TASK-ID|TASK_ID)$/i.test(clean)) {
    return false;
  }
  if (/^(ATURAN|METRIC|METRIK|SETUP|UPDATE)-/i.test(clean)) return false;
  return true;
}

async function fetchLatestMessageId() {
  const url = `${SUPABASE_URL}/rest/v1/messages?select=id&order=id.desc&limit=1`;
  const res = await fetch(url, {
    headers: {
      apikey: SUPABASE_ANON_KEY,
      Authorization: `Bearer ${SUPABASE_ANON_KEY}`,
    },
  });
  if (!res.ok) throw new Error(`Gagal cek latest id (HTTP ${res.status})`);
  const rows = await res.json();
  return rows.length > 0 ? Number(rows[0].id) : 0;
}

async function fetchNewMessages(sinceId) {
  const url = `${SUPABASE_URL}/rest/v1/messages?select=id,sender,recipient,body,task_id,created_at&id=gt.${sinceId}&order=id.asc&limit=50`;
  const res = await fetch(url, {
    headers: {
      apikey: SUPABASE_ANON_KEY,
      Authorization: `Bearer ${SUPABASE_ANON_KEY}`,
    },
  });
  if (!res.ok) throw new Error(`Gagal polling messages (HTTP ${res.status})`);
  return res.json();
}

async function postToBridge(recipient, body, taskId) {
  const payload = { recipient, body };
  if (isValidProjectTaskId(taskId)) {
    payload.task_id = taskId.trim();
  }
  const res = await fetch(BRIDGE_POST_URL, {
    method: "POST",
    headers: {
      Authorization: `Bearer ${BRIDGE_TOKEN}`,
      "Content-Type": "application/json",
    },
    body: JSON.stringify(payload),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new Error(`Bridge /post gagal (HTTP ${res.status}): ${data.error || "unknown"}`);
  }
  return data;
}

function extractShopeeKeyword(body) {
  if (!body || typeof body !== "string") return null;
  if (/^\[HASIL-SHOPEE:/i.test(body.trim())) return null;
  const match = body.match(/\[CEK-SHOPEE:\s*([^\]]+)\]/i);
  if (!match) return null;
  const keyword = match[1].trim();
  return keyword || null;
}

function waitForManualConfirmation(promptText) {
  return new Promise((resolve) => {
    const rl = readline.createInterface({ input: process.stdin, output: process.stdout });
    rl.question(promptText, (answer) => {
      rl.close();
      resolve((answer || "").trim().toLowerCase());
    });
  });
}

async function scrapeShopeeTop5(keyword) {
  let browser = null;
  let page = null;

  try {
    await ensureChromeCdp();
    browser = await chromium.connectOverCDP(CDP_URL);
    const contexts = browser.contexts();
    const context = contexts.length > 0 ? contexts[0] : await browser.newContext();
    page = await context.newPage();

    const searchUrl = `https://shopee.co.id/search?keyword=${encodeURIComponent(keyword)}&sortBy=sales`;
    console.log(`[SCOUT] Membuka pencarian Shopee: ${searchUrl}`);

    await page.bringToFront().catch(() => {});
    await page.goto(searchUrl, { waitUntil: "domcontentloaded", timeout: 30000 });

    // Tunggu kartu produk benar-benar muncul di DOM (maks 12 detik), baru tunggu 2 detik + scroll ringan
    await page
      .waitForSelector('a[href*="-i."], [data-sqe="item"]', { timeout: 12000 })
      .catch(() => {});
    await page.waitForTimeout(2500);
    await page.evaluate(() => window.scrollBy(0, 500));
    await page.waitForTimeout(1500);

    const currentUrl = page.url();
    const pageTitle = await page.title().catch(() => "");
    const pageTextSample = await page.evaluate(() => (document.body?.innerText || "").slice(0, 1500));

    // Deteksi login / CAPTCHA / verifikasi anti-bot — JANGAN coba bypass!
    const isBlocked =
      /\/buyer\/login|\/verify|captcha/i.test(currentUrl) ||
      /verifikasi|verify to continue|slider captcha|log in to continue|masuk untuk melanjutkan/i.test(
        pageTextSample
      );

    if (isBlocked) {
      console.log("\n============================================================");
      console.log(`[BUTUH AKSI MANUAL] Shopee menampilkan Login / CAPTCHA di Chrome (${currentUrl}).`);
      console.log("Silakan selesaikan secara manual di jendela Chrome yang terbuka.");
      const ans = await waitForManualConfirmation(
        "Setelah halaman daftar produk muncul, tekan ENTER untuk lanjut (atau ketik 'skip' + Enter): "
      );
      console.log("============================================================\n");
      if (ans === "skip") {
        return {
          ok: false,
          blocked: true,
          reason: "Dibatalkan manual oleh Owner saat halaman verifikasi Shopee.",
        };
      }
      await page.waitForTimeout(2000);
      await page.evaluate(() => window.scrollBy(0, 600));
      await page.waitForTimeout(1500);
    }

    // 2. Ekstrak maksimal 5 produk teratas lewat pola URL "-i." atau [data-sqe="item"] tanpa class CSS rapuh
    const extraction = await page.evaluate((limit) => {
      const seen = new Set();
      const items = [];

      const anchors = Array.from(
        document.querySelectorAll('a[href*="-i."], [data-sqe="item"] a[href]')
      );

      for (const a of anchors) {
        if (items.length >= limit) break;
        const href = a.getAttribute("href") || "";
        if (!href || href.includes("/cart") || href.includes("/checkout")) continue;

        let fullUrl = "";
        try {
          const u = new URL(href, "https://shopee.co.id");
          if (!/-i\.\d+\.\d+/.test(u.pathname) && !/\/product\/\d+\/\d+/.test(u.pathname)) {
            continue;
          }
          fullUrl = `${u.origin}${u.pathname}`;
        } catch {
          continue;
        }
        if (seen.has(fullUrl)) continue;

        const container = a.closest("li") || a.closest('[data-sqe="item"]') || a.parentElement || a;
        const cardText = ((a.innerText || "").trim().length >= 15
          ? a.innerText
          : container.innerText || ""
        ).trim();
        if (!cardText) continue;

        const lines = cardText
          .split(/\n+/)
          .map((l) => l.trim())
          .filter(Boolean);

        const imgAlt = (
          a.querySelector("img[alt]")?.getAttribute("alt") ||
          container.querySelector("img[alt]")?.getAttribute("alt") ||
          ""
        ).trim();

        const name =
          imgAlt.length >= 10
            ? imgAlt
            : lines.find(
                (l) =>
                  l.length >= 10 &&
                  !/^Rp/i.test(l) &&
                  !/terjual|sold|off|%|cod|mall|star|lokasi/i.test(l)
              ) || lines[0] || "";

        const priceMatches = cardText.match(/Rp\s?[\d.,]+(?:\s?-\s?Rp\s?[\d.,]+)?/gi);
        const price = priceMatches ? priceMatches[0].replace(/\s+/g, "") : "Harga tidak terbaca";

        const soldMatch = cardText.match(/[\d.,]+\s*(?:rb|k)?\+?\s*(?:terjual|sold)/i);
        const sold = soldMatch ? soldMatch[0].trim() : "Tidak tercantum";

        if (!name) continue;
        seen.add(fullUrl);
        items.push({ name, price, sold, url: fullUrl });
      }

      return { items, totalAnchors: anchors.length };
    }, MAX_PRODUCTS);

    const products = extraction.items;

    // 3. Jika 0 produk terbaca, scroll balik ke atas dulu baru simpan debug-shopee.png + log info URL/title
    if (products.length === 0) {
      await page.evaluate(() => window.scrollTo(0, 0)).catch(() => {});
      await page.waitForTimeout(300);
      await page.screenshot({ path: DEBUG_SCREENSHOT_FILE, fullPage: false }).catch(() => {});
      console.log(
        `[DEBUG] 0 produk terbaca | URL: ${currentUrl} | Title: "${pageTitle}" | Anchors: ${extraction.totalAnchors}`
      );
      console.log(`[DEBUG] Cuplikan teks halaman: ${pageTextSample.replace(/\s+/g, " ").slice(0, 220)}`);
      console.log(`[DEBUG] Screenshot disimpan ke: ${DEBUG_SCREENSHOT_FILE}`);
    }

    return { ok: true, products, currentUrl };
  } finally {
    if (page) {
      await page.close().catch(() => {});
    }
    if (browser) {
      // Pada connectOverCDP, close() hanya memutus koneksi CDP (tidak menutup Chrome user)
      await browser.close().catch(() => {});
    }
  }
}

function formatBridgeReply(keyword, result, sourceMsgId) {
  if (!result.ok) {
    return `[HASIL-SHOPEE: ${keyword}] [RE: #${sourceMsgId}] Gagal mengambil data Shopee. Alasan: ${result.reason}`;
  }
  if (!result.products || result.products.length === 0) {
    return `[HASIL-SHOPEE: ${keyword}] [RE: #${sourceMsgId}] Tidak ditemukan kartu produk yang terbaca di halaman pencarian Shopee untuk kata kunci "${keyword}". Screenshot halaman disimpan ke debug-shopee.png untuk dicek (kemungkinan CAPTCHA atau redirect login).`;
  }

  const lines = [
    `[HASIL-SHOPEE: ${keyword}] [RE: #${sourceMsgId}] Berikut ${result.products.length} produk terlaris nyata dari Shopee Indonesia (sortBy=sales):`,
    "",
  ];
  result.products.forEach((p, idx) => {
    lines.push(`${idx + 1}. ${p.name}`);
    lines.push(`   Harga: ${p.price} | Terjual: ${p.sold}`);
    lines.push(`   URL: ${p.url}`);
  });
  lines.push("");
  lines.push("Catatan: Data diambil dari tampilan pencarian Shopee lokal. Tidak ada klik beli atau checkout.");
  return lines.join("\n");
}

let isPolling = false;

async function pollOnce() {
  if (isPolling) return;
  isPolling = true;
  try {
    let lastId = readLastId();
    if (lastId === null) {
      lastId = await fetchLatestMessageId();
      writeLastId(lastId);
      console.log(`[INIT] Cursor awal diset ke pesan #${lastId}. Menunggu [CEK-SHOPEE: ...] baru...`);
      return;
    }

    const newMsgs = await fetchNewMessages(lastId);
    if (!Array.isArray(newMsgs) || newMsgs.length === 0) return;

    for (const msg of newMsgs) {
      // Majukan cursor segera agar pesan yang sama tidak diproses ulang
      writeLastId(msg.id);

      const keyword = extractShopeeKeyword(msg.body);
      if (!keyword) continue;

      console.log(`[MATCH] Pesan #${msg.id} dari ${msg.sender} meminta [CEK-SHOPEE: ${keyword}]`);
      let scrapeResult;
      try {
        scrapeResult = await scrapeShopeeTop5(keyword);
      } catch (err) {
        console.error(`[ERROR] Gagal akses Chrome CDP (${CDP_URL}):`, err.message);
        scrapeResult = {
          ok: false,
          reason: `Tidak dapat terhubung ke Chrome di ${CDP_URL} (${err.message}). Pastikan Chrome dibuka dengan --remote-debugging-port=9222.`,
        };
      }

      const replyBody = formatBridgeReply(keyword, scrapeResult, msg.id);
      const posted = await postToBridge("RnD", replyBody, msg.task_id);
      console.log(`[SENT] Hasil [CEK-SHOPEE: ${keyword}] terkirim ke RnD (pesan #${posted.id}).`);
    }
  } catch (err) {
    console.error("[POLL ERROR]", err.message);
  } finally {
    isPolling = false;
  }
}

console.log("========================================");
console.log("  Shopee Scout -> Supabase Bridge Aktif ");
console.log(`  Supabase : ${SUPABASE_URL}`);
console.log(`  CDP URL  : ${CDP_URL}`);
console.log(`  Interval : ${POLL_INTERVAL_MS / 1000} detik`);
console.log("========================================");

ensureChromeCdp()
  .catch((err) => console.error("[CHROME INIT ERROR]", err.message))
  .finally(() => {
    pollOnce();
    setInterval(pollOnce, POLL_INTERVAL_MS);
  });
