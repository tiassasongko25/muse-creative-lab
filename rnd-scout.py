"""
rnd-scout.py — Penghubung Supabase Bridge <-> Scrapling Adaptive Parser untuk Agen RnD.

Prinsip keamanan:
- Memakai Scrapling Selector (adaptive HTML/DOM parser) untuk ekstraksi data bersih.
- TIDAK pernah melewati atau menyelesaikan CAPTCHA / anti-bot secara otomatis.
  Jika Shopee menampilkan login/CAPTCHA, skrip berhenti dan meminta Owner menyelesaikannya
  secara manual di jendela Chrome yang terlihat, lalu tekan Enter di terminal untuk lanjut.
- TIDAK pernah klik beli, keranjang, atau checkout.
"""

import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

try:
    from scrapling.parser import Selector
except ImportError:
    print("[ERROR] Library 'scrapling' belum terpasang di environment Python ini.")
    print('Pasang dulu: pip install "scrapling>=0.5.3" playwright')
    sys.exit(1)

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    print("[ERROR] Library 'playwright' belum terpasang di environment Python ini.")
    print("Pasang dulu: pip install playwright")
    sys.exit(1)

BASE_DIR = Path(__file__).resolve().parent
ENV_FILE = BASE_DIR / ".env"
LAST_ID_FILE = BASE_DIR / ".rnd-scout-last-id"
DEBUG_SCREENSHOT = BASE_DIR / "debug-shopee.png"
POLL_INTERVAL_SEC = 5
CDP_URL = os.environ.get("CHROME_CDP_URL", "http://127.0.0.1:9222")
MAX_PRODUCTS = 5
CHROME_PROFILE_DIR = (
    Path(os.environ.get("LOCALAPPDATA", str(BASE_DIR)))
    / "MuseCreativeLab"
    / "ChromeProfiles"
    / "ShopeeScout"
)


def load_dotenv(path: Path) -> dict[str, str]:
    data: dict[str, str] = {}
    if not path.exists():
        return data
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k = k.strip()
        v = v.strip().strip('"').strip("'")
        data[k] = v
    return data


file_env = load_dotenv(ENV_FILE)
SUPABASE_URL = (os.environ.get("VITE_SUPABASE_URL") or file_env.get("VITE_SUPABASE_URL") or "").rstrip("/")
SUPABASE_ANON_KEY = os.environ.get("VITE_SUPABASE_ANON_KEY") or file_env.get("VITE_SUPABASE_ANON_KEY") or ""
BRIDGE_TOKEN = (os.environ.get("BRIDGE_TOKEN") or file_env.get("BRIDGE_TOKEN") or "").strip()

if not SUPABASE_URL or not SUPABASE_ANON_KEY:
    print("[ERROR] VITE_SUPABASE_URL atau VITE_SUPABASE_ANON_KEY tidak ditemukan di .env.")
    sys.exit(1)

if not BRIDGE_TOKEN:
    print("[ERROR] BRIDGE_TOKEN belum diset di .env atau environment variable.")
    sys.exit(1)

BRIDGE_POST_URL = f"{SUPABASE_URL}/functions/v1/bridge/post"


def is_valid_task_id(tid: str | None) -> bool:
    if not tid or not isinstance(tid, str):
        return False
    clean = tid.strip()
    if not re.match(r"^[A-Za-z0-9][A-Za-z0-9_-]{1,39}$", clean):
        return False
    if re.match(r"^(GENERAL|METRICS|METRIKS|STATUS|LOG|NULL|NONE|UNDEFINED|TASK|TASK-ID|TASK_ID)$", clean, re.I):
        return False
    if re.match(r"^(ATURAN|METRIC|METRIK|SETUP|UPDATE)-", clean, re.I):
        return False
    return True


def http_json(url: str, method: str = "GET", headers: dict | None = None, body: dict | None = None):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, headers=headers or {}, method=method)
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8"))


def fetch_latest_id() -> int:
    url = f"{SUPABASE_URL}/rest/v1/messages?select=id&order=id.desc&limit=1"
    rows = http_json(
        url,
        headers={"apikey": SUPABASE_ANON_KEY, "Authorization": f"Bearer {SUPABASE_ANON_KEY}"},
    )
    return int(rows[0]["id"]) if rows else 0


def fetch_new_messages(since_id: int) -> list[dict]:
    url = (
        f"{SUPABASE_URL}/rest/v1/messages"
        f"?select=id,sender,recipient,body,task_id,created_at&id=gt.{since_id}&order=id.asc&limit=50"
    )
    return http_json(
        url,
        headers={"apikey": SUPABASE_ANON_KEY, "Authorization": f"Bearer {SUPABASE_ANON_KEY}"},
    )


def post_to_bridge(recipient: str, body: str, task_id: str | None) -> dict:
    payload: dict[str, str] = {"recipient": recipient, "body": body}
    if is_valid_task_id(task_id):
        payload["task_id"] = task_id.strip()
    return http_json(
        BRIDGE_POST_URL,
        method="POST",
        headers={
            "Authorization": f"Bearer {BRIDGE_TOKEN}",
            "Content-Type": "application/json",
        },
        body=payload,
    )


def read_last_id() -> int | None:
    if not LAST_ID_FILE.exists():
        return None
    raw = LAST_ID_FILE.read_text(encoding="utf-8").strip()
    return int(raw) if raw.isdigit() else None


def write_last_id(msg_id: int) -> None:
    LAST_ID_FILE.write_text(str(msg_id), encoding="utf-8")


def is_cdp_ready() -> bool:
    try:
        with urllib.request.urlopen(f"{CDP_URL}/json/version", timeout=1.5) as resp:
            return resp.status == 200
    except Exception:
        return False


def find_browser_exe() -> str | None:
    candidates = [
        Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / r"Google\Chrome\Application\chrome.exe",
        Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / r"Google\Chrome\Application\chrome.exe",
        Path(os.environ.get("LOCALAPPDATA", "")) / r"Google\Chrome\Application\chrome.exe",
        Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / r"Microsoft\Edge\Application\msedge.exe",
        Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / r"Microsoft\Edge\Application\msedge.exe",
    ]
    for c in candidates:
        if c.exists():
            return str(c)
    return None


def ensure_chrome_cdp() -> None:
    if is_cdp_ready():
        return
    exe = find_browser_exe()
    if not exe:
        raise RuntimeError("Chrome atau Edge tidak ditemukan di PC ini.")
    CHROME_PROFILE_DIR.mkdir(parents=True, exist_ok=True)
    print(f"[CHROME] Membuka profil ShopeeScout di {CDP_URL}...")
    subprocess.Popen(
        [
            exe,
            "--remote-debugging-port=9222",
            f"--user-data-dir={CHROME_PROFILE_DIR}",
            "--no-first-run",
            "--no-default-browser-check",
            "https://shopee.co.id/",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    for _ in range(20):
        time.sleep(0.75)
        if is_cdp_ready():
            print("[CHROME] Profil ShopeeScout siap.")
            return
    raise RuntimeError(f"Chrome dibuka, tetapi port CDP {CDP_URL} belum merespons.")


def parse_shopee_with_scrapling(html: str, page_url: str, limit: int = MAX_PRODUCTS) -> list[dict]:
    """Ekstrak produk memakai Scrapling adaptive Selector tanpa mengandalkan class CSS rapuh."""
    doc = Selector(html, url=page_url)
    seen: set[str] = set()
    items: list[dict] = []

    anchors = doc.css('a[href*="-i."]')
    for a in anchors:
        if len(items) >= limit:
            break
        href = (a.attrib.get("href") or "").strip()
        if not href or "/cart" in href or "/checkout" in href:
            continue

        full = urllib.parse.urljoin("https://shopee.co.id", href)
        parsed = urllib.parse.urlparse(full)
        if not re.search(r"-i\.\d+\.\d+", parsed.path):
            continue
        clean_url = f"{parsed.scheme}://{parsed.netloc}{parsed.path}"
        if clean_url in seen:
            continue

        card_text = " ".join(a.get_all_text(separator="\n").split())
        if len(card_text) < 15 and a.parent is not None:
            card_text = " ".join(a.parent.get_all_text(separator="\n").split())
        if not card_text:
            continue

        img_alts = [img.attrib.get("alt", "").strip() for img in a.css("img[alt]")]
        name = next((alt for alt in img_alts if len(alt) >= 10), "")
        if not name:
            raw_lines = [ln.strip() for ln in a.get_all_text(separator="\n").splitlines() if ln.strip()]
            name = next(
                (
                    ln
                    for ln in raw_lines
                    if len(ln) >= 10
                    and not re.match(r"^Rp", ln, re.I)
                    and not re.search(r"terjual|sold|off|%|cod|mall|star|lokasi", ln, re.I)
                ),
                raw_lines[0] if raw_lines else "",
            )

        price_match = re.search(r"Rp\s?[\d.,]+(?:\s?-\s?Rp\s?[\d.,]+)?", card_text, re.I)
        price = re.sub(r"\s+", "", price_match.group(0)) if price_match else "Harga tidak terbaca"

        sold_match = re.search(r"[\d.,]+\s*(?:rb|k)?\+?\s*(?:terjual|sold)", card_text, re.I)
        sold = sold_match.group(0).strip() if sold_match else "Tidak tercantum"

        if not name:
            continue
        seen.add(clean_url)
        items.append({"name": name, "price": price, "sold": sold, "url": clean_url})

    return items


def safe_page_call(page, fn):
    """Jalankan aksi Playwright dengan retry aman bila halaman sedang redirect."""
    for attempt in range(4):
        try:
            return fn()
        except Exception as err:
            msg = str(err)
            if ("Execution context was destroyed" in msg or "navigating" in msg.lower()) and attempt < 3:
                try:
                    page.wait_for_load_state("domcontentloaded", timeout=10000)
                except Exception:
                    pass
                page.wait_for_timeout(1500)
                continue
            raise


def check_shopee_human_in_the_loop(keyword: str) -> dict:
    ensure_chrome_cdp()
    with sync_playwright() as p:
        browser = p.chromium.connect_over_cdp(CDP_URL)
        context = browser.contexts[0] if browser.contexts else browser.new_context()
        page = context.new_page()
        try:
            search_url = f"https://shopee.co.id/search?keyword={urllib.parse.quote(keyword)}&sortBy=sales"
            print(f"[SCOUT] Membuka pencarian Shopee: {search_url}")
            page.bring_to_front()
            page.goto(search_url, wait_until="domcontentloaded", timeout=30000)
            page.wait_for_timeout(3500)

            current_url = page.url
            sample_text = safe_page_call(
                page, lambda: page.evaluate("() => (document.body ? document.body.innerText : '').slice(0, 1500)")
            )
            current_url = page.url
            needs_human = bool(
                re.search(r"/buyer/login|/verify|captcha", current_url, re.I)
                or re.search(
                    r"verifikasi|verify to continue|slider captcha|log in to continue|masuk untuk melanjutkan",
                    sample_text,
                    re.I,
                )
            )

            if needs_human:
                print("\n============================================================")
                print("[BUTUH AKSI MANUAL] Shopee menampilkan Login / CAPTCHA di Chrome.")
                print("Silakan selesaikan secara manual di jendela Chrome yang terbuka.")
                ans = input("Setelah halaman produk muncul, tekan ENTER untuk lanjut (atau ketik 'skip' + Enter): ").strip().lower()
                print("============================================================\n")
                if ans == "skip":
                    return {"ok": False, "reason": "Dibatalkan manual oleh Owner saat verifikasi Shopee."}
                try:
                    page.wait_for_load_state("domcontentloaded", timeout=10000)
                except Exception:
                    pass
                page.wait_for_timeout(2000)

            safe_page_call(page, lambda: page.evaluate("window.scrollBy(0, 800)"))
            page.wait_for_timeout(2000)

            html = safe_page_call(page, lambda: page.content())
            products = parse_shopee_with_scrapling(html, page.url, MAX_PRODUCTS)
            if not products:
                safe_page_call(page, lambda: page.evaluate("window.scrollTo(0, 0)"))
                page.screenshot(path=str(DEBUG_SCREENSHOT), full_page=False)
                print(f"[DEBUG] 0 produk terbaca ({page.url}). Screenshot disimpan ke {DEBUG_SCREENSHOT}")
            return {"ok": True, "products": products}
        finally:
            try:
                page.close()
            except Exception:
                pass
            try:
                browser.close()
            except Exception:
                pass


def fetch_public_url_with_scrapling(target_url: str) -> dict:
    """Ambil ringkasan teks dari URL publik terbuka (tanpa melewati anti-bot/CAPTCHA)."""
    parsed = urllib.parse.urlparse(target_url)
    if parsed.scheme not in ("http", "https"):
        return {"ok": False, "reason": "URL harus diawali http:// atau https://"}
    if parsed.hostname in ("localhost", "127.0.0.1", "::1") or (parsed.hostname or "").startswith("192.168."):
        return {"ok": False, "reason": "URL lokal/internal diblokir demi keamanan."}

    req = urllib.request.Request(
        target_url,
        headers={"User-Agent": "Mozilla/5.0 (compatible; MuseCreativeLab-RnD/1.0)"},
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            html = resp.read().decode("utf-8", errors="ignore")
    except Exception as err:
        return {"ok": False, "reason": f"Gagal mengambil halaman publik ({err})."}

    doc = Selector(html, url=target_url)
    title = (doc.css("title::text").get() or "").strip()
    headings = [h.strip() for h in doc.css("h1::text, h2::text").getall() if h and h.strip()][:6]
    paragraphs = [p.strip() for p in doc.css("p::text").getall() if p and len(p.strip()) > 30][:5]

    combined = " ".join(paragraphs)
    if re.search(r"captcha|verify you are human|access denied|cloudflare", f"{title} {combined}", re.I):
        return {"ok": False, "reason": "Halaman dilindungi CAPTCHA / anti-bot dan tidak dilewati."}

    return {"ok": True, "title": title, "headings": headings, "summary": combined[:900], "url": target_url}


def format_shopee_reply(keyword: str, result: dict, source_id: int) -> str:
    if not result.get("ok"):
        return f"[HASIL-SHOPEE: {keyword}] [RE: #{source_id}] Gagal mengambil data Shopee. Alasan: {result.get('reason')}"
    products = result.get("products") or []
    if not products:
        return (
            f'[HASIL-SHOPEE: {keyword}] [RE: #{source_id}] 0 produk terbaca untuk "{keyword}". '
            "Lihat debug-shopee.png di folder proyek."
        )
    lines = [
        f"[HASIL-SHOPEE: {keyword}] [RE: #{source_id}] {len(products)} produk terlaris nyata dari Shopee (Scrapling parser):",
        "",
    ]
    for idx, item in enumerate(products, 1):
        lines.append(f"{idx}. {item['name']}")
        lines.append(f"   Harga: {item['price']} | Terjual: {item['sold']}")
        lines.append(f"   URL: {item['url']}")
    lines.append("")
    lines.append("Catatan: Data nyata dari browser lokal Owner (tanpa klik beli/checkout).")
    return "\n".join(lines)


def format_url_reply(target_url: str, result: dict, source_id: int) -> str:
    if not result.get("ok"):
        return f"[HASIL-URL] [RE: #{source_id}] Gagal membaca {target_url}. Alasan: {result.get('reason')}"
    lines = [
        f"[HASIL-URL] [RE: #{source_id}] Ringkasan referensi publik (Scrapling parser):",
        f"Judul: {result.get('title') or '-'}",
        f"URL: {target_url}",
    ]
    if result.get("headings"):
        lines.append("Poin utama: " + " | ".join(result["headings"]))
    if result.get("summary"):
        lines.append("Cuplikan isi: " + result["summary"])
    return "\n".join(lines)


def main():
    print("==============================================")
    print("  RnD Scout (Scrapling Adaptive Parser) Aktif ")
    print(f"  Supabase : {SUPABASE_URL}")
    print(f"  CDP URL  : {CDP_URL}")
    print(f"  Interval : {POLL_INTERVAL_SEC} detik")
    print("==============================================")

    try:
        ensure_chrome_cdp()
    except Exception as err:
        print(f"[CHROME INIT] {err}")

    while True:
        try:
            last_id = read_last_id()
            if last_id is None:
                last_id = fetch_latest_id()
                write_last_id(last_id)
                print(f"[INIT] Cursor awal di pesan #{last_id}. Menunggu [CEK-SHOPEE: ...] atau [CEK-URL: ...]...")
                time.sleep(POLL_INTERVAL_SEC)
                continue

            msgs = fetch_new_messages(last_id)
            for msg in msgs:
                write_last_id(int(msg["id"]))
                body = (msg.get("body") or "").strip()
                if re.match(r"^\[HASIL-(SHOPEE|URL)", body, re.I):
                    continue

                m_shopee = re.search(r"\[CEK-SHOPEE:\s*([^\]]+)\]", body, re.I)
                if m_shopee:
                    kw = m_shopee.group(1).strip()
                    if kw:
                        print(f"[MATCH] #{msg['id']} dari {msg.get('sender')} -> [CEK-SHOPEE: {kw}]")
                        res = check_shopee_human_in_the_loop(kw)
                        reply = format_shopee_reply(kw, res, int(msg["id"]))
                        posted = post_to_bridge("RnD", reply, msg.get("task_id"))
                        print(f"[SENT] Hasil Shopee terkirim ke RnD (pesan #{posted.get('id')}).")
                    continue

                m_url = re.search(r"\[CEK-URL:\s*(https?://[^\]]+)\]", body, re.I)
                if m_url:
                    target = m_url.group(1).strip()
                    print(f"[MATCH] #{msg['id']} dari {msg.get('sender')} -> [CEK-URL: {target}]")
                    res = fetch_public_url_with_scrapling(target)
                    reply = format_url_reply(target, res, int(msg["id"]))
                    posted = post_to_bridge("RnD", reply, msg.get("task_id"))
                    print(f"[SENT] Hasil URL terkirim ke RnD (pesan #{posted.get('id')}).")
        except KeyboardInterrupt:
            print("\n[STOP] RnD Scout dihentikan.")
            break
        except Exception as err:
            print(f"[POLL ERROR] {err}")
        time.sleep(POLL_INTERVAL_SEC)


if __name__ == "__main__":
    main()
