import argparse
import asyncio
import base64
import json
import os
import re
import shutil
import socket
import subprocess
import threading
import time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from scrapling.fetchers import AsyncRemoteSession


# ==============================================================================
# KONFIGURASI FLOW STUDIO WORKER (GOOGLE DRIVE + 11-PANEL + GEMINI WEB + FLOW)
# ==============================================================================
DRIVE_ROOT = Path(os.getenv("MUSE_DRIVE_ROOT", r"G:\My Drive\Muse-Creative-Lab"))

CONFIG = {
    "supabase_url": os.getenv("SUPABASE_URL", "https://ixirwysinvevhhrgcida.supabase.co").rstrip("/"),
    "supabase_key": os.getenv("SUPABASE_SERVICE_ROLE_KEY") or os.getenv("SUPABASE_ANON_KEY", ""),
    "bridge_function": os.getenv("SUPABASE_BRIDGE_PATH", "/functions/v1/bridge"),
    "chrome_exe": os.getenv("CHROME_EXE_PATH", r"C:\Program Files\Google\Chrome\Application\chrome.exe"),
    "chrome_profile_dir": os.getenv("FLOW_PROFILE_DIR", r"C:\FlowStudio"),
    "cdp_port": int(os.getenv("FLOW_CDP_PORT", "9223")),
    "local_host": "127.0.0.1",
    "local_port": 8766,
    "drive_root": DRIVE_ROOT,
    "output_root": Path(os.getenv("FLOW_OUTPUT_ROOT", str(DRIVE_ROOT / "Projects"))),
    "char_assets_dir": DRIVE_ROOT / "Assets" / "Character-Set",
    "env_assets_dir": DRIVE_ROOT / "Assets" / "Environment-Set",
    "browser_downloads": Path.home() / "Downloads",
    "gemini_url": "https://gemini.google.com/app",
    "asset_notebook_url": "https://gemini.google.com/notebook/dade7c7a-e7a1-4a91-b0ea-712804259f93",
    "flow_url": "https://labs.google/fx/tools/flow",
}

RECENT_RENDER_JOBS: dict[str, float] = {}
STOP_REQUESTED = False
QUEUE: list[Any] = []
ACTIVE_FUTURES: set[Any] = set()


def trigger_emergency_stop(reason: str = "manual") -> None:
    global STOP_REQUESTED
    STOP_REQUESTED = True
    QUEUE.clear()
    RECENT_RENDER_JOBS.clear()
    cancelled = 0
    for fut in list(ACTIVE_FUTURES):
        if not fut.done():
            fut.cancel()
            cancelled += 1
    ACTIVE_FUTURES.clear()
    print(f"[!] [EMERGENCY STOP] Flow Studio dihentikan ({reason}). Antrean dibersihkan, {cancelled} proses aktif dibatalkan. Standby untuk task baru.")


# ==============================================================================
# TEMPLATE PROMPT 11-PANEL REFERENCE SHEET (CHARACTER, ENVIRONMENT, PRODUCT)
# ==============================================================================
def build_11panel_character_prompt(description: str) -> str:
    return (
        "Create a professional, hyper-realistic 11-panel Character Design Reference Sheet on a clean neutral studio grid "
        "for authentic Indonesian UGC affiliate videos, shot on raw iPhone 18 Pro natural daylight, 8k photorealistic, "
        "real human skin texture with subtle pores, natural hair strands, zero CGI/plastic look.\n"
        f"Character brief: {description.strip()}\n"
        "Include exactly 11 clearly labeled sections: "
        "(1) Hero Portrait, (2) Front Full-Body, (3) Left Side Full-Body, (4) Right Side Full-Body, (5) Back Full-Body, "
        "(6) Facial Detail Sheet, (7) Hairstyle Reference, (8) Body Proportion Guide, (9) Natural Expression Sheet, "
        "(10) Affiliate Marketing Poses & Gestures, (11) Model Identity Profile. "
        "Maintain 100% identical face, hair, skin tone, proportions, and outfit across all 11 panels."
    )


def build_11panel_environment_prompt(description: str) -> str:
    return (
        "Create a professional, hyper-realistic 11-panel Environment Design Reference Sheet on a clean grid "
        "for authentic Indonesian UGC affiliate videos, shot on raw iPhone 18 Pro natural daylight, 8k photorealistic, "
        "lived-in realistic interior/location, zero 3D CGI look.\n"
        f"Environment brief: {description.strip()}\n"
        "Include exactly 11 clearly labeled sections: "
        "(1) Hero Wide Shot, (2) Content Creator Tripod POV, (3) Front Wall Elevation, (4) Left Wall Elevation, "
        "(5) Right Wall Elevation, (6) Lighting Detail, (7) Material Texture, (8) Scale Guide, "
        "(9) Prop & Decor Detail, (10) Doorway Context, (11) Environment Identity Profile. "
        "Maintain 100% identical architecture, furniture, lighting, and color tone across all 11 panels."
    )


def build_11panel_product_prompt(product_hint: str) -> str:
    return (
        "Using the attached raw product photo as the STRICT visual ground truth, create a hyper-realistic 11-panel "
        "Product Design Reference Sheet on a clean white studio grid, raw commercial photography, 8k photorealistic, "
        "100% accurate shape, color, proportions, logo/label, and surface texture.\n"
        f"Product context: {product_hint.strip() or 'Keep 100% identical to the attached product photo.'}\n"
        "Include exactly 11 clearly separated panels: "
        "(1) Front hero view, (2) Back view, (3) Left side view, (4) Right side view, (5) Top-down view, "
        "(6) Bottom base view, (7) 45-degree 3/4 angle, (8) Macro material & texture close-up, "
        "(9) Key functional part/lid/mechanism close-up, (10) Scale reference next to human hand in natural daylight, "
        "(11) Exact color & finish swatch bar. "
        "Do NOT invent logos, do NOT alter product shape or color."
    )


def build_split_storyboard_prompt(base_prompt: str) -> str:
    enforcer = (
        "STRICT REFERENCE LOCK: Use the 3 attached 11-panel reference sheets strictly "
        "(Character-Set for the exact same person, Environment-Set for the exact same room/lighting, "
        "Product-Set for the exact same product shape/color/details).\n"
        "MANDATORY 9:16 SPLIT-LAYOUT PER PANEL: Every single panel in the vertical 9:16 storyboard grid MUST use "
        "a clean 75% / 25% split layout: TOP 75% is the authentic raw iPhone 18 Pro natural daylight UGC video frame "
        "(zero CGI/plastic look), and BOTTOM 25% is a clean white narration textbox containing the exact Indonesian "
        "voice-over script in bold legible dark text with timestamp badge.\n\n"
    )
    return enforcer + (base_prompt or "").strip()


# ==============================================================================
# MANAJEMEN CHROME CDP (PROFIL C:\FlowStudio DI PORT 9223)
# ==============================================================================
def is_port_open(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(1.0)
        return sock.connect_ex((host, port)) == 0


def ensure_flow_chrome_running() -> str:
    port = CONFIG["cdp_port"]
    cdp_url = f"http://127.0.0.1:{port}"
    if is_port_open("127.0.0.1", port):
        print(f"[*] Port {port} sudah aktif (terhubung ke Chrome FlowStudio yang terbuka).")
        return cdp_url

    chrome_exe = CONFIG["chrome_exe"]
    if not Path(chrome_exe).exists():
        alt_exe = r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe"
        if Path(alt_exe).exists():
            chrome_exe = alt_exe

    profile_dir = Path(CONFIG["chrome_profile_dir"])
    profile_dir.mkdir(parents=True, exist_ok=True)
    for lock_name in ("SingletonLock", "SingletonCookie", "SingletonSocket"):
        lock_file = profile_dir / lock_name
        if lock_file.exists():
            try:
                lock_file.unlink()
            except OSError:
                pass

    print(f"[*] Membuka Chrome profil '{profile_dir}' pada CDP port {port}...")
    subprocess.Popen(
        [
            chrome_exe,
            f"--remote-debugging-port={port}",
            f"--user-data-dir={profile_dir}",
            "--no-first-run",
            "--no-default-browser-check",
            CONFIG["gemini_url"],
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    for _ in range(25):
        if is_port_open("127.0.0.1", port):
            time.sleep(1.5)
            return cdp_url
        time.sleep(0.5)

    raise RuntimeError(f"Gagal membuka Chrome FlowStudio CDP di port {port}.")


# ==============================================================================
# KONEKTOR SUPABASE BRIDGE
# ==============================================================================
def post_to_muse_bridge(
    sender: str,
    recipient: str,
    task_id: str | None,
    event_type: str,
    content: str,
    metadata: dict[str, Any],
) -> None:
    if not CONFIG["supabase_key"]:
        print("[!] SUPABASE_SERVICE_ROLE_KEY belum di-set. Laporan ke Bridge dilewati.")
        return

    url = f"{CONFIG['supabase_url']}{CONFIG['bridge_function']}"
    key = CONFIG["supabase_key"]
    payload = {
        "action": "agent_message",
        "event_type": event_type,
        "task_id": task_id,
        "sender": sender,
        "recipient": recipient,
        "content": content,
        "metadata": metadata,
        "timestamp": datetime.now().isoformat(),
    }
    headers = {
        "Content-Type": "application/json",
        "apikey": key,
        "Authorization": f"Bearer {key}",
    }
    req = Request(url, data=json.dumps(payload, ensure_ascii=False).encode("utf-8"), headers=headers, method="POST")
    try:
        with urlopen(req, timeout=30) as resp:
            raw = resp.read().decode("utf-8")
            print(f"[+] Terkirim ke Muse Bridge ({sender} -> {recipient} | {event_type}): {raw[:140]}")
    except HTTPError as err:
        print(f"[!] Bridge HTTP {err.code}: {err.read().decode('utf-8', errors='replace')}")
    except Exception as exc:
        print(f"[!] Bridge request error: {exc}")


# ==============================================================================
# PARSER DRAF EKSEKUSI & RESOLVER STOK ASET GOOGLE DRIVE
# ==============================================================================
def sanitize_name(name: str, fallback: str = "ASSET") -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9._-]+", "-", (name or "").strip()).strip("-")
    return cleaned or fallback


def list_asset_stocks() -> dict[str, list[str]]:
    exts = {".png", ".jpg", ".jpeg", ".webp"}
    out: dict[str, list[str]] = {"character_set": [], "environment_set": []}
    for key, folder in (("character_set", CONFIG["char_assets_dir"]), ("environment_set", CONFIG["env_assets_dir"])):
        try:
            folder.mkdir(parents=True, exist_ok=True)
            out[key] = sorted(p.name for p in folder.iterdir() if p.is_file() and p.suffix.lower() in exts)
        except Exception as exc:
            print(f"[!] Gagal membaca folder aset {folder}: {exc}")
    return out


def extract_prompts_from_draft(raw_draft: str) -> dict[str, str]:
    text = raw_draft or ""
    code_blocks = re.findall(r"```(?:text|prompt)?\s*([\s\S]*?)```", text, flags=re.IGNORECASE)

    storyboard_prompt = ""
    flow_prompt = ""

    for blk in code_blocks:
        clean = blk.strip()
        if not flow_prompt and ("FLOW MODE:" in clean or "TIMELINE:" in clean or "CHARACTER LOCK:" in clean):
            flow_prompt = clean
        elif not storyboard_prompt and ("storyboard" in clean.lower() or "panel" in clean.lower()):
            storyboard_prompt = clean

    if not storyboard_prompt and len(code_blocks) >= 1:
        storyboard_prompt = code_blocks[0].strip()
    if not flow_prompt and len(code_blocks) >= 2:
        flow_prompt = code_blocks[1].strip()

    char_match = re.search(r"(?:^|\n)\s*[-*]?\s*CHARACTER\s*:\s*([^\n]+)", text, flags=re.IGNORECASE)
    env_match = re.search(r"(?:^|\n)\s*[-*]?\s*ENVIRONMENT\s*:\s*([^\n]+)", text, flags=re.IGNORECASE)
    prod_match = re.search(r"(?:^|\n)\s*[-*]?\s*Produk\s*:\s*([^\n]+)", text, flags=re.IGNORECASE)

    first_frame_prompt = ""
    if storyboard_prompt:
        scene1_match = re.search(r"1\.\s*\[00:00[^\n]+", storyboard_prompt)
        scene1_line = scene1_match.group(0) if scene1_match else "Opening hook shot, natural raw iPhone 18 Pro UGC still."
        first_frame_prompt = (
            "Using the 3 attached 11-panel reference sheets strictly (exact same person, exact same room/lighting, "
            "exact same product), generate a SINGLE clean vertical 9:16 hyper-realistic raw iPhone 18 Pro UGC photograph "
            "(NOT a grid, NOT a storyboard, NO text overlay, NO borders, NO collage). "
            f"Scene 1: {scene1_line}\n"
            f"Context: {storyboard_prompt[:850]}"
        )

    return {
        "storyboard_prompt": storyboard_prompt,
        "first_frame_prompt": first_frame_prompt,
        "flow_prompt": flow_prompt,
        "character_spec": char_match.group(1).strip() if char_match else "",
        "environment_spec": env_match.group(1).strip() if env_match else "",
        "product_hint": prod_match.group(1).strip() if prod_match else "",
    }


def resolve_existing_asset(folder: Path, spec: str) -> Path | None:
    if not folder.exists():
        return None
    exts = {".png", ".jpg", ".jpeg", ".webp"}
    files = sorted(p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in exts)
    if not files:
        return None
    clean_spec = (spec or "").strip().strip('"\'`')
    if clean_spec:
        for f in files:
            if f.name.lower() == clean_spec.lower() or f.stem.lower() == clean_spec.lower():
                return f
        for f in files:
            if clean_spec.lower() in f.name.lower():
                return f
    return files[0]


# ==============================================================================
# HELPER BROWSER: LOGIN MANUAL, UPLOAD FILE, SIMPAN GAMBAR / VIDEO
# ==============================================================================
async def wait_if_google_login(page, label: str, timeout_sec: int = 180) -> None:
    await page.wait_for_timeout(1500)
    url_low = (page.url or "").lower()
    if "accounts.google.com" in url_low or "signin" in url_low or "challenge" in url_low:
        print(f"\n[!] {label} membutuhkan login/verifikasi Google di Chrome FlowStudio.")
        print("[!] Selesaikan login secara manual di jendela Chrome, worker otomatis lanjut setelah masuk...")
        elapsed = 0
        while elapsed < timeout_sec:
            await page.wait_for_timeout(2000)
            elapsed += 2
            cur = (page.url or "").lower()
            if "accounts.google.com" not in cur and "signin" not in cur and "challenge" not in cur:
                print(f"[+] Login {label} selesai! Melanjutkan pipeline...")
                await page.wait_for_timeout(2000)
                return
        raise TimeoutError(f"Timeout menunggu login manual untuk {label}.")


async def upload_files_to_gemini(page, file_paths: list[Path]) -> int:
    valid = [str(p) for p in file_paths if p and p.exists()]
    if not valid:
        return 0
    try:
        file_inputs = page.locator('input[type="file"]')
        if await file_inputs.count() == 0:
            plus_btn = page.locator(
                'button[aria-label*="Upload"], button[aria-label*="Unggah"], button[aria-label*="Add file"], button[aria-label*="Tambah"]'
            ).first
            if await plus_btn.count() > 0:
                await plus_btn.click()
                await page.wait_for_timeout(800)
        file_inputs = page.locator('input[type="file"]')
        if await file_inputs.count() > 0:
            await file_inputs.first.set_input_files(valid)
            print(f"[Gemini Web] Lampiran diunggah ({len(valid)} file): {[Path(v).name for v in valid]}")
            await page.wait_for_timeout(2500)
            return len(valid)
    except Exception as exc:
        print(f"[!] Gagal unggah lampiran ke Gemini Web ({exc}).")
    return 0


def upgrade_google_img_url(src: str) -> str:
    if not src or ("googleusercontent.com" not in src and "ggpht.com" not in src):
        return src
    if re.search(r"=[a-zA-Z0-9_-]+$", src):
        return re.sub(r"=[a-zA-Z0-9_-]+$", "=s0", src)
    return src


async def save_image_by_src(page, src: str, out_path: Path) -> bool:
    if not src:
        return False
    out_path.parent.mkdir(parents=True, exist_ok=True)
    if src.startswith("data:image/"):
        b64 = src.split(",", 1)[1]
        out_path.write_bytes(base64.b64decode(b64))
        return True

    candidate_urls = []
    full_url = upgrade_google_img_url(src)
    if full_url != src:
        candidate_urls.append(full_url)
    candidate_urls.append(src)

    for target_url in candidate_urls:
        b64_data = await page.evaluate(
            """async (url) => {
                try {
                    const res = await fetch(url, { credentials: 'include' });
                    if (!res.ok) return null;
                    const blob = await res.blob();
                    return await new Promise((resolve) => {
                        const reader = new FileReader();
                        reader.onloadend = () => resolve(String(reader.result || ''));
                        reader.readAsDataURL(blob);
                    });
                } catch {
                    return null;
                }
            }""",
            target_url,
        )
        if b64_data and "," in b64_data:
            raw_bytes = base64.b64decode(b64_data.split(",", 1)[1])
            if len(raw_bytes) > 8000:
                out_path.write_bytes(raw_bytes)
                return True

    # Fallback terakhir: gambar elemen <img> via Shadow DOM ke offscreen canvas
    canvas_b64 = await page.evaluate(
        """(targetSrc) => {
            function queryAllDeep(root, sel, out = []) {
                if (!root) return out;
                for (const el of root.querySelectorAll(sel)) out.push(el);
                for (const el of root.querySelectorAll('*')) {
                    if (el.shadowRoot) queryAllDeep(el.shadowRoot, sel, out);
                }
                return out;
            }
            const imgs = queryAllDeep(document, 'img');
            const match = imgs.reverse().find((img) => (img.currentSrc || img.getAttribute('src') || '') === targetSrc);
            if (!match || !match.naturalWidth) return null;
            try {
                const c = document.createElement('canvas');
                c.width = match.naturalWidth;
                c.height = match.naturalHeight;
                const ctx = c.getContext('2d');
                ctx.drawImage(match, 0, 0);
                return c.toDataURL('image/png');
            } catch {
                return null;
            }
        }""",
        src,
    )
    if canvas_b64 and "," in canvas_b64:
        raw_bytes = base64.b64decode(canvas_b64.split(",", 1)[1])
        if len(raw_bytes) > 8000:
            out_path.write_bytes(raw_bytes)
            return True
    return False


async def get_large_images_deep(page) -> list[dict[str, Any]]:
    """Cari <img> besar menembus seluruh shadowRoot (querySelectorAllDeep)."""
    return await page.evaluate(
        """() => {
            function queryAllDeep(root, sel, out = []) {
                if (!root) return out;
                for (const el of root.querySelectorAll(sel)) out.push(el);
                for (const el of root.querySelectorAll('*')) {
                    if (el.shadowRoot) queryAllDeep(el.shadowRoot, sel, out);
                }
                return out;
            }
            const imgs = queryAllDeep(document, 'img');
            const found = [];
            for (const img of imgs) {
                const src = img.currentSrc || img.getAttribute('src') || '';
                if (!src || /avatar|profile|favicon|logo/i.test(src)) continue;
                const isGoogleImg = /googleusercontent\\.com|ggpht\\.com|^data:image\\//i.test(src);
                const w = img.naturalWidth || 0;
                const cw = img.clientWidth || 0;
                if (!isGoogleImg || (w < 400 && cw < 300)) continue;
                const rect = img.getBoundingClientRect();
                found.push({
                    src,
                    width: w || cw,
                    height: img.naturalHeight || img.clientHeight || 0,
                    cx: Math.round(rect.left + rect.width / 2),
                    cy: Math.round(rect.top + rect.height / 2),
                });
            }
            return found;
        }"""
    )


async def is_stop_active_deep(page) -> bool:
    return bool(
        await page.evaluate(
            """() => {
                function queryAllDeep(root, sel, out = []) {
                    if (!root) return out;
                    for (const el of root.querySelectorAll(sel)) out.push(el);
                    for (const el of root.querySelectorAll('*')) {
                        if (el.shadowRoot) queryAllDeep(el.shadowRoot, sel, out);
                    }
                    return out;
                }
                const sel = 'button[aria-label*="Stop"], button[aria-label*="Hentikan"], button[aria-label*="Berhenti"], [role="progressbar"], mat-progress-bar';
                const nodes = queryAllDeep(document, sel);
                return nodes.some((el) => {
                    const r = el.getBoundingClientRect();
                    return r.width > 0 && r.height > 0;
                });
            }"""
        )
    )


async def try_download_via_button_deep(page, img_info: dict[str, Any], out_path: Path) -> bool:
    """Hover ke gambar lalu cari tombol Download menembus shadowRoot dan tangkap via expect_download()."""
    try:
        cx, cy = int(img_info.get("cx", 0)), int(img_info.get("cy", 0))
        if cx > 0 and cy > 0:
            await page.mouse.move(cx, cy)
            await page.wait_for_timeout(700)

        btn_pos = await page.evaluate(
            """() => {
                function queryAllDeep(root, sel, out = []) {
                    if (!root) return out;
                    for (const el of root.querySelectorAll(sel)) out.push(el);
                    for (const el of root.querySelectorAll('*')) {
                        if (el.shadowRoot) queryAllDeep(el.shadowRoot, sel, out);
                    }
                    return out;
                }
                const sel = 'button[aria-label*="Download"], button[aria-label*="Unduh"], button[data-test-id*="download"]';
                const btns = queryAllDeep(document, sel).filter((b) => {
                    const r = b.getBoundingClientRect();
                    return r.width > 0 && r.height > 0;
                });
                if (!btns.length) return null;
                const target = btns[btns.length - 1];
                const r = target.getBoundingClientRect();
                return { x: Math.round(r.left + r.width / 2), y: Math.round(r.top + r.height / 2) };
            }"""
        )
        if not btn_pos:
            return False

        out_path.parent.mkdir(parents=True, exist_ok=True)
        async with page.expect_download(timeout=20000) as dl_info:
            await page.mouse.click(btn_pos["x"], btn_pos["y"])
        download = await dl_info.value
        await download.save_as(str(out_path))
        return out_path.exists() and out_path.stat().st_size > 8000
    except Exception as exc:
        print(f"[*] Tombol download tidak tertangkap ({exc}), beralih ke fallback URL =s0/canvas...")
        return False


async def select_gemini_model_hydrogen(page) -> bool:
    """Memilih model 'Hydrogen' dari dropdown pemilih model di area input chat Gemini Web."""
    try:
        await page.wait_for_timeout(1500)
        # Cek apakah model saat ini sudah Hydrogen
        already = await page.evaluate(
            """() => {
                function queryAllDeep(root, sel, out = []) {
                    if (!root) return out;
                    for (const el of root.querySelectorAll(sel)) out.push(el);
                    for (const el of root.querySelectorAll('*')) {
                        if (el.shadowRoot) queryAllDeep(el.shadowRoot, sel, out);
                    }
                    return out;
                }
                const switcher = queryAllDeep(document, 'bard-mode-switcher, [data-test-id*="bard-mode"], button.input-area-switch');
                return switcher.some((el) => /hydrogen/i.test((el.innerText || '').trim()));
            }"""
        )
        if already:
            print("[Gemini Web] Model aktif sudah 'Hydrogen'.")
            return True

        # Klik tombol dropdown pemilih model di area input chat
        trigger_pos = await page.evaluate(
            """() => {
                function queryAllDeep(root, sel, out = []) {
                    if (!root) return out;
                    for (const el of root.querySelectorAll(sel)) out.push(el);
                    for (const el of root.querySelectorAll('*')) {
                        if (el.shadowRoot) queryAllDeep(el.shadowRoot, sel, out);
                    }
                    return out;
                }
                const selectors = [
                    'bard-mode-switcher button',
                    'button[data-test-id*="bard-mode"]',
                    'button.input-area-switch',
                    'button[aria-label*="mode" i]',
                    'button[aria-label*="model" i]',
                    'input-area-v2 button[aria-haspopup="menu"]',
                ];
                for (const sel of selectors) {
                    const btns = queryAllDeep(document, sel).filter((b) => {
                        const r = b.getBoundingClientRect();
                        return r.width > 0 && r.height > 0;
                    });
                    if (btns.length) {
                        const r = btns[btns.length - 1].getBoundingClientRect();
                        return { x: Math.round(r.left + r.width / 2), y: Math.round(r.top + r.height / 2) };
                    }
                }
                return null;
            }"""
        )
        if not trigger_pos:
            print("[*] Tombol dropdown model Gemini Web tidak ditemukan, lanjut dengan model aktif.")
            return False

        await page.mouse.click(trigger_pos["x"], trigger_pos["y"])

        # Tunggu daftar menu muncul, cari .sublabel yang mengandung "Hydrogen" (case-insensitive)
        for _ in range(10):
            await page.wait_for_timeout(400)
            clicked = await page.evaluate(
                """() => {
                    function queryAllDeep(root, sel, out = []) {
                        if (!root) return out;
                        for (const el of root.querySelectorAll(sel)) out.push(el);
                        for (const el of root.querySelectorAll('*')) {
                            if (el.shadowRoot) queryAllDeep(el.shadowRoot, sel, out);
                        }
                        return out;
                    }
                    const labels = queryAllDeep(document, '.sublabel');
                    const target = labels.find((el) => /hydrogen/i.test((el.textContent || '').trim()));
                    if (!target) return false;
                    const clickable =
                        target.closest('button, [role="menuitem"], [role="option"], mat-option, a, li') || target;
                    clickable.click();
                    return true;
                }"""
            )
            if clicked:
                await page.wait_for_timeout(600)
                print("[+] [Gemini Web] Model 'Hydrogen' berhasil dipilih.")
                return True

        print("[*] Opsi .sublabel 'Hydrogen' tidak ditemukan di menu dropdown, menutup menu dan lanjut.")
        await page.keyboard.press("Escape")
    except Exception as exc:
        print(f"[*] Gagal memilih model 'Hydrogen' ({exc}), lanjut dengan model aktif.")
    return False


async def count_generated_images_deep(page) -> int:
    return int(
        await page.evaluate(
            """() => {
                function queryAllDeep(root, sel, out = []) {
                    if (!root) return out;
                    for (const el of root.querySelectorAll(sel)) out.push(el);
                    for (const el of root.querySelectorAll('*')) {
                        if (el.shadowRoot) queryAllDeep(el.shadowRoot, sel, out);
                    }
                    return out;
                }
                return queryAllDeep(document, 'generated-image').length;
            }"""
        )
    )


async def inspect_latest_generated_image_deep(page) -> dict[str, Any] | None:
    """Ambil <img> yang sudah selesai dimuat (complete & naturalWidth >= 300) di dalam <generated-image> terbaru."""
    return await page.evaluate(
        """() => {
            function queryAllDeep(root, sel, out = []) {
                if (!root) return out;
                for (const el of root.querySelectorAll(sel)) out.push(el);
                for (const el of root.querySelectorAll('*')) {
                    if (el.shadowRoot) queryAllDeep(el.shadowRoot, sel, out);
                }
                return out;
            }
            const nodes = queryAllDeep(document, 'generated-image');
            if (!nodes.length) return null;
            const latest = nodes[nodes.length - 1];
            latest.scrollIntoView({ behavior: 'instant', block: 'center' });

            const imgs = queryAllDeep(latest, 'img');
            let best = null;
            for (const img of imgs) {
                const s = img.currentSrc || img.getAttribute('src') || '';
                if (!s || /avatar|profile|favicon|logo/i.test(s)) continue;
                const isValidSrc = /googleusercontent\\.com|ggpht\\.com|^blob:|^data:image/i.test(s);
                if (!isValidSrc) continue;
                const ready = Boolean(img.complete) && (img.naturalWidth || 0) >= 300;
                const r = img.getBoundingClientRect();
                if (ready && (!best || (img.naturalWidth || 0) > best.width)) {
                    best = {
                        src: s,
                        width: img.naturalWidth || 0,
                        height: img.naturalHeight || 0,
                        clip: r.width > 10 && r.height > 10
                            ? { x: Math.max(0, r.left), y: Math.max(0, r.top), width: r.width, height: r.height }
                            : null,
                    };
                }
            }
            return best;
        }"""
    )


async def download_image_direct(page, img_info: dict[str, Any], out_path: Path) -> bool:
    """Unduh gambar langsung dari src (=s0) via page.context.request.get, fallback canvas / screenshot <img>."""
    src = str(img_info.get("src") or "")
    if not src:
        return False
    out_path.parent.mkdir(parents=True, exist_ok=True)

    # 1. Direct download via page.context.request.get (membawa cookie sesi Chrome FlowStudio)
    if src.startswith("http://") or src.startswith("https://"):
        candidate_urls = []
        full_url = upgrade_google_img_url(src)
        if full_url != src:
            candidate_urls.append(full_url)
        candidate_urls.append(src)

        for target_url in candidate_urls:
            try:
                resp = await page.context.request.get(target_url, timeout=45000)
                if resp.ok:
                    data = await resp.body()
                    if data and len(data) > 10_240:
                        out_path.write_bytes(data)
                        print(f"[+] Unduh langsung berhasil ({len(data)} bytes): {out_path.name}")
                        return True
            except Exception as exc:
                print(f"[*] page.context.request.get gagal ({exc}), lanjut fallback...")

    # 2. Fallback untuk blob:/data:image atau jika request.get gagal -> fetch/canvas base64
    ok_src = await save_image_by_src(page, src, out_path)
    if ok_src and out_path.exists() and out_path.stat().st_size > 10_240:
        print(f"[+] Unduh fallback canvas/fetch berhasil ({out_path.stat().st_size} bytes): {out_path.name}")
        return True

    # 3. Fallback terakhir -> screenshot elemen <img> langsung berdasarkan bounding box
    clip = img_info.get("clip")
    if clip:
        try:
            await page.screenshot(path=str(out_path), clip=clip)
            if out_path.exists() and out_path.stat().st_size > 10_240:
                print(f"[+] Simpan fallback screenshot <img> berhasil ({out_path.stat().st_size} bytes): {out_path.name}")
                return True
        except Exception as exc:
            print(f"[*] Fallback screenshot <img> gagal: {exc}")

    return False


async def generate_image_on_gemini(
    page,
    prompt_text: str,
    out_path: Path,
    label: str,
    attach_files: list[Path] | None = None,
) -> bool:
    print(f"[Gemini Web] Menyiapkan prompt {label}...")
    if attach_files:
        await upload_files_to_gemini(page, attach_files)

    final_prompt = prompt_text.strip()
    if not final_prompt.lower().startswith("generate an image:"):
        final_prompt = f"Generate an image: {final_prompt}"

    input_selectors = [
        'rich-textarea .ql-editor[contenteditable="true"]',
        'div[contenteditable="true"][role="textbox"]',
        'div[contenteditable="true"]',
        "textarea",
    ]
    editor = None
    for sel in input_selectors:
        loc = page.locator(sel).last
        if await loc.count() > 0:
            editor = loc
            break

    if editor is None:
        print(f"[!] Kotak input Gemini tidak ditemukan untuk {label}.")
        return False

    # Catat jumlah <generated-image> sebelum prompt dikirim
    before_gen_count = await count_generated_images_deep(page)

    await editor.click()
    await page.wait_for_timeout(300)
    await page.keyboard.press("Control+A")
    await page.keyboard.press("Backspace")
    await editor.fill(final_prompt)
    await page.wait_for_timeout(400)

    send_btn = page.locator('button[aria-label*="Send"], button[aria-label*="Kirim"], button.send-button').first
    if await send_btn.count() > 0:
        await send_btn.click()
    else:
        await page.keyboard.press("Enter")

    # Pantau tiap 1 detik sampai jumlah <generated-image> bertambah
    print(f"[Gemini Web] Menunggu tag <generated-image> baru untuk {label} (cek tiap 1 detik)...")
    elapsed_gen = 0
    while True:
        if STOP_REQUESTED:
            print(f"[!] Generasi {label} dihentikan oleh STOP_SEMUA_AGENT.")
            return False
        await page.wait_for_timeout(1000)
        elapsed_gen += 1
        cur_count = await count_generated_images_deep(page)
        if cur_count > before_gen_count:
            print(f"[+] <generated-image> baru terdeteksi setelah {elapsed_gen} detik.")
            break
        if elapsed_gen % 15 == 0:
            print(f"[*] Masih menunggu <generated-image> ({elapsed_gen} detik)...")

    # Tunggu <img> valid (complete === true & naturalWidth >= 300) di dalam <generated-image> terbaru
    print(f"[Gemini Web] Menunggu <img src> resolusi penuh di dalam <generated-image> terbaru...")
    img_info = None
    elapsed_img = 0
    while True:
        if STOP_REQUESTED:
            print(f"[!] Unduh {label} dihentikan oleh STOP_SEMUA_AGENT.")
            return False
        img_info = await inspect_latest_generated_image_deep(page)
        if img_info and img_info.get("src"):
            print(
                f"[+] <img> siap ({img_info.get('width')}x{img_info.get('height')}) setelah {elapsed_img} detik."
            )
            break
        await page.wait_for_timeout(1000)
        elapsed_img += 1
        if elapsed_img % 15 == 0:
            print(f"[*] Masih menunggu <img> termuat penuh ({elapsed_img} detik)...")

    # Unduh langsung dari URL src (=s0) via session cookies / fallback canvas / screenshot <img>
    ok = await download_image_direct(page, img_info, out_path)
    if ok and out_path.exists() and out_path.stat().st_size > 10_240:
        print(f"[+] {label} tersimpan ke: {out_path}")
        return True

    debug_shot = Path(__file__).resolve().parent / "debug_gemini_asset.png"
    try:
        await page.screenshot(path=str(debug_shot), full_page=False)
        print(f"[!] Gagal menyimpan gambar {label}. Screenshot disimpan ke: {debug_shot}")
    except Exception as exc:
        print(f"[!] Gagal menyimpan gambar {label} (gagal simpan screenshot: {exc}).")
    return False


async def generate_video_on_flow(
    page,
    flow_prompt: str,
    first_frame_path: Path | None,
    out_video_path: Path,
) -> bool:
    print("[Google Flow] Membuka studio dan menyiapkan prompt video...")
    await wait_if_google_login(page, "Google Flow")

    new_proj = page.locator(
        'button:has-text("New project"), button:has-text("Proyek baru"), a:has-text("New project")'
    ).first
    if await new_proj.count() > 0:
        try:
            await new_proj.click()
            await page.wait_for_timeout(2500)
        except Exception:
            pass

    if first_frame_path and first_frame_path.exists():
        file_inputs = page.locator('input[type="file"]')
        if await file_inputs.count() > 0:
            try:
                await file_inputs.first.set_input_files(str(first_frame_path))
                print(f"[Google Flow] First Frame diunggah: {first_frame_path.name}")
                await page.wait_for_timeout(2500)
            except Exception as exc:
                print(f"[!] Gagal auto-upload First Frame: {exc}")

    prompt_box = None
    for sel in ("textarea", 'div[contenteditable="true"][role="textbox"]', 'div[contenteditable="true"]'):
        loc = page.locator(sel).last
        if await loc.count() > 0:
            prompt_box = loc
            break

    if prompt_box is None:
        print("[!] Kotak prompt Google Flow tidak ditemukan. Cek jendela Chrome FlowStudio.")
        return False

    await prompt_box.click()
    await page.wait_for_timeout(300)
    await prompt_box.fill(flow_prompt)
    await page.wait_for_timeout(500)

    before_videos = await page.locator("video[src], video source[src]").count()
    existing_mp4s = {p.name for p in CONFIG["browser_downloads"].glob("*.mp4")}

    gen_btn = page.locator(
        'button:has-text("Generate"), button:has-text("Create"), button[aria-label*="Generate"], button[aria-label*="Create"], button[type="submit"]'
    ).last
    if await gen_btn.count() > 0:
        try:
            await gen_btn.click()
            print("[Google Flow] Tombol Generate diklik. Menunggu render video (maks 4 menit)...")
        except Exception as exc:
            print(f"[!] Klik Generate otomatis tertahan ({exc}). Silakan klik Generate manual di Chrome.")
    else:
        await page.keyboard.press("Enter")
        print("[Google Flow] Enter dikirim. Menunggu render video (maks 4 menit)...")

    out_video_path.parent.mkdir(parents=True, exist_ok=True)
    for _ in range(120):
        await page.wait_for_timeout(2000)

        for mp4 in CONFIG["browser_downloads"].glob("*.mp4"):
            if mp4.name not in existing_mp4s and mp4.stat().st_size > 50_000:
                await page.wait_for_timeout(1500)
                shutil.move(str(mp4), str(out_video_path))
                print(f"[+] Video dipindahkan ke: {out_video_path}")
                return True

        vids = page.locator("video")
        vcount = await vids.count()
        if vcount > before_videos:
            vsrc = await vids.nth(vcount - 1).get_attribute("src")
            if not vsrc:
                src_el = vids.nth(vcount - 1).locator("source").first
                if await src_el.count() > 0:
                    vsrc = await src_el.get_attribute("src")
            if vsrc and vsrc.startswith("http"):
                b64_vid = await page.evaluate(
                    """async (url) => {
                        try {
                            const res = await fetch(url, { credentials: 'include' });
                            if (!res.ok) return null;
                            const blob = await res.blob();
                            return await new Promise((resolve) => {
                                const r = new FileReader();
                                r.onloadend = () => resolve(String(r.result || ''));
                                r.readAsDataURL(blob);
                            });
                        } catch {
                            return null;
                        }
                    }""",
                    vsrc,
                )
                if b64_vid and "," in b64_vid:
                    out_video_path.write_bytes(base64.b64decode(b64_vid.split(",", 1)[1]))
                    if out_video_path.stat().st_size > 50_000:
                        print(f"[+] Video tersimpan dari Flow ke: {out_video_path}")
                        return True

    print("[!] Timeout menunggu video selesai di Google Flow. Cek tab Chrome FlowStudio.")
    return False


# ==============================================================================
# ENDPOINT 1: GENERATE STOK ASET 11-PANEL (CHARACTER / ENVIRONMENT)
# ==============================================================================
async def run_generate_asset(asset_type: str, description: str, filename: str = "") -> dict[str, Any]:
    kind = (asset_type or "").strip().lower()
    if kind not in ("character", "environment"):
        raise ValueError("type wajib 'character' atau 'environment'.")

    target_dir = CONFIG["char_assets_dir"] if kind == "character" else CONFIG["env_assets_dir"]
    target_dir.mkdir(parents=True, exist_ok=True)

    stem = sanitize_name(
        filename.removesuffix(".png").removesuffix(".jpg") if filename else f"{kind}-{datetime.now().strftime('%Y%m%d-%H%M%S')}",
        fallback=f"{kind}-asset",
    )
    out_path = target_dir / f"{stem}.png"
    prompt = build_11panel_character_prompt(description) if kind == "character" else build_11panel_environment_prompt(description)

    cdp_url = ensure_flow_chrome_running()
    saved = False

    async with AsyncRemoteSession(cdp_url=cdp_url, new_context=False) as session:
        async def asset_action(page):
            nonlocal saved
            await wait_if_google_login(page, "Gemini Web")
            await select_gemini_model_hydrogen(page)
            saved = await generate_image_on_gemini(
                page,
                prompt_text=prompt,
                out_path=out_path,
                label=f"11-Panel {kind.title()} ({out_path.name})",
            )

        await session.fetch(CONFIG["asset_notebook_url"], page_action=asset_action, network_idle=False, timeout=900000)

    return {
        "ok": saved,
        "type": kind,
        "filename": out_path.name,
        "path": str(out_path),
    }


# ==============================================================================
# ENDPOINT 2: PIPELINE LENGKAP 11-PANEL -> STORYBOARD -> FIRST FRAME -> FLOW
# ==============================================================================
async def run_render_pipeline(
    task_id: str | None,
    raw_draft: str = "",
    storyboard_prompt: str = "",
    first_frame_prompt: str = "",
    flow_prompt: str = "",
) -> dict[str, Any]:
    clean_tid = sanitize_name(task_id or f"UGC-{datetime.now().strftime('%Y%m%d-%H%M%S')}")
    now_ts = time.time()
    if clean_tid in RECENT_RENDER_JOBS and (now_ts - RECENT_RENDER_JOBS[clean_tid]) < 45:
        return {"skipped": True, "reason": "duplicate_within_45s", "task_id": clean_tid}
    RECENT_RENDER_JOBS[clean_tid] = now_ts

    parsed = extract_prompts_from_draft(raw_draft)
    sb_prompt = storyboard_prompt.strip() or parsed["storyboard_prompt"]
    ff_prompt = first_frame_prompt.strip() or parsed["first_frame_prompt"]
    fl_prompt = flow_prompt.strip() or parsed["flow_prompt"]
    char_spec = parsed["character_spec"]
    env_spec = parsed["environment_spec"]
    product_hint = parsed["product_hint"]

    out_dir = CONFIG["output_root"] / clean_tid
    out_dir.mkdir(parents=True, exist_ok=True)
    CONFIG["char_assets_dir"].mkdir(parents=True, exist_ok=True)
    CONFIG["env_assets_dir"].mkdir(parents=True, exist_ok=True)

    script_file = out_dir / "01_naskah_dan_prompt.md"
    script_file.write_text(
        raw_draft or f"# Storyboard Prompt\n\n{sb_prompt}\n\n# Flow Prompt\n\n{fl_prompt}\n",
        encoding="utf-8",
    )
    print(f"[+] Naskah & prompt disimpan ke: {script_file}")

    raw_prod_path = out_dir / "00_product_raw.jpg"
    prod_set_path = out_dir / "01_product_set.png"
    sb_path = out_dir / "02_storyboard.png"
    ff_path = out_dir / "03_first_frame.png"
    vid_path = out_dir / "04_video.mp4"

    char_path: Path | None = None
    env_path: Path | None = None

    results: dict[str, Any] = {
        "task_id": clean_tid,
        "output_dir": str(out_dir),
        "script_saved": True,
        "product_set_saved": False,
        "character_asset": "",
        "environment_asset": "",
        "storyboard_saved": False,
        "first_frame_saved": False,
        "video_saved": False,
    }

    cdp_url = ensure_flow_chrome_running()

    async with AsyncRemoteSession(cdp_url=cdp_url, new_context=False) as session:
        # (b-pre) Jika CHARACTER / ENVIRONMENT diawali NEW:, generate lewat URL Notebook khusus aset
        need_new_char = char_spec.upper().startswith("NEW:")
        need_new_env = env_spec.upper().startswith("NEW:")
        if need_new_char or need_new_env:
            async def notebook_asset_action(page):
                nonlocal char_path, env_path
                await wait_if_google_login(page, "Gemini Notebook")
                await select_gemini_model_hydrogen(page)

                if need_new_char:
                    desc = char_spec.split(":", 1)[1].strip()
                    new_char = CONFIG["char_assets_dir"] / f"{sanitize_name(clean_tid)}-character.png"
                    ok_c = await generate_image_on_gemini(
                        page,
                        prompt_text=build_11panel_character_prompt(desc),
                        out_path=new_char,
                        label=f"NEW 11-Panel Character ({new_char.name})",
                    )
                    if ok_c:
                        char_path = new_char

                if need_new_env:
                    desc = env_spec.split(":", 1)[1].strip()
                    new_env = CONFIG["env_assets_dir"] / f"{sanitize_name(clean_tid)}-environment.png"
                    ok_e = await generate_image_on_gemini(
                        page,
                        prompt_text=build_11panel_environment_prompt(desc),
                        out_path=new_env,
                        label=f"NEW 11-Panel Environment ({new_env.name})",
                    )
                    if ok_e:
                        env_path = new_env

            await session.fetch(CONFIG["asset_notebook_url"], page_action=notebook_asset_action, network_idle=False, timeout=1800000)

        if not need_new_char:
            char_path = resolve_existing_asset(CONFIG["char_assets_dir"], char_spec)
        if not need_new_env:
            env_path = resolve_existing_asset(CONFIG["env_assets_dir"], env_spec)

        results["character_asset"] = str(char_path) if char_path else ""
        results["environment_asset"] = str(env_path) if env_path else ""

        # (a) & (c): GEMINI WEB (0 Flow Credits)
        async def gemini_pipeline_action(page):
            await wait_if_google_login(page, "Gemini Web")
            await select_gemini_model_hydrogen(page)

            # (a) Generate 11-panel Product Set dari 00_product_raw.jpg
            if raw_prod_path.exists():
                results["product_set_saved"] = await generate_image_on_gemini(
                    page,
                    prompt_text=build_11panel_product_prompt(product_hint),
                    out_path=prod_set_path,
                    label="11-Panel Product Set",
                    attach_files=[raw_prod_path],
                )
            else:
                print(f"[*] {raw_prod_path} belum ada, melewati generasi 01_product_set.png.")

            # (c) Lampirkan ketiga 11-panel ke Gemini Web -> 02_storyboard.png & 03_first_frame.png
            ref_sheets = [p for p in (char_path, env_path, prod_set_path if prod_set_path.exists() else raw_prod_path) if p and p.exists()]
            if sb_prompt:
                results["storyboard_saved"] = await generate_image_on_gemini(
                    page,
                    prompt_text=build_split_storyboard_prompt(sb_prompt),
                    out_path=sb_path,
                    label="Storyboard 9:16 (75/25 Split)",
                    attach_files=ref_sheets,
                )
            if ff_prompt:
                results["first_frame_saved"] = await generate_image_on_gemini(
                    page,
                    prompt_text=ff_prompt,
                    out_path=ff_path,
                    label="First Frame 9:16",
                    attach_files=ref_sheets,
                )

        await session.fetch(CONFIG["gemini_url"], page_action=gemini_pipeline_action, network_idle=False, timeout=1800000)

        # (d) GOOGLE FLOW (Pakai Flow Credits khusus Video)
        if fl_prompt:
            async def flow_action(page):
                results["video_saved"] = await generate_video_on_flow(
                    page,
                    flow_prompt=fl_prompt,
                    first_frame_path=ff_path if ff_path.exists() else None,
                    out_video_path=vid_path,
                )

            await session.fetch(CONFIG["flow_url"], page_action=flow_action, network_idle=False, timeout=300000)

    saved_list = [f.name for f in sorted(out_dir.iterdir()) if f.is_file()]
    summary = (
        f"[STATUS: {clean_tid}] Pipeline Aset Drive & Flow Studio selesai.\n"
        f"Folder Project: {out_dir}\n"
        f"Aset Dipakai: Character={Path(results['character_asset']).name if results['character_asset'] else '-'}, "
        f"Environment={Path(results['environment_asset']).name if results['environment_asset'] else '-'}\n"
        f"File tersimpan: {', '.join(saved_list) if saved_list else 'belum ada'}\n"
        f"Status: ProductSet={'OK' if results['product_set_saved'] else 'Skip/Cek'}, "
        f"Storyboard={'OK' if results['storyboard_saved'] else 'Cek manual'}, "
        f"FirstFrame={'OK' if results['first_frame_saved'] else 'Cek manual'}, "
        f"Video={'OK' if results['video_saved'] else 'Cek manual'}."
    )
    post_to_muse_bridge(
        sender="Eksekusi",
        recipient="Manager",
        task_id=task_id or clean_tid,
        event_type="FLOW_RENDER_READY",
        content=summary,
        metadata={**results, "files": saved_list},
    )
    return results


# ==============================================================================
# LOCAL HTTP SERVER (:8766)
# ==============================================================================
async def run_daemon() -> None:
    main_loop = asyncio.get_running_loop()

    class FlowStudioHandler(BaseHTTPRequestHandler):
        def _send_json(self, code: int, data: dict[str, Any]) -> None:
            raw = json.dumps(data, ensure_ascii=False).encode("utf-8")
            try:
                self.send_response(code)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Access-Control-Allow-Origin", "*")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
            except (ConnectionAbortedError, BrokenPipeError):
                pass

        def do_OPTIONS(self):
            self.send_response(204)
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Methods", "POST, GET, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")
            self.end_headers()

        def do_GET(self):
            if self.path == "/health":
                self._send_json(
                    200,
                    {
                        "status": "ok",
                        "cdp_port": CONFIG["cdp_port"],
                        "output_root": str(CONFIG["output_root"]),
                        "assets": list_asset_stocks(),
                    },
                )
            elif self.path == "/assets":
                self._send_json(200, {"ok": True, "assets": list_asset_stocks()})
            else:
                self._send_json(404, {"error": "Not found"})

        def do_POST(self):
            length = int(self.headers.get("Content-Length", 0))
            raw_body = self.rfile.read(length).decode("utf-8") if length else "{}"
            try:
                body = json.loads(raw_body)
            except json.JSONDecodeError:
                self._send_json(400, {"error": "Invalid JSON"})
                return

            if self.path == "/stop-all":
                trigger_emergency_stop("HTTP POST /stop-all")
                self._send_json(200, {"ok": True, "stopped": True, "worker": "flow_studio"})
            elif self.path == "/generate-asset":
                global STOP_REQUESTED
                STOP_REQUESTED = False
                asset_type = str(body.get("type") or "").strip().lower()
                description = str(body.get("description") or "").strip()
                filename = str(body.get("filename") or "").strip()
                if asset_type not in ("character", "environment") or not description:
                    self._send_json(400, {"error": "type ('character'|'environment') dan description wajib diisi"})
                    return
                fut = asyncio.run_coroutine_threadsafe(
                    run_generate_asset(asset_type=asset_type, description=description, filename=filename),
                    main_loop,
                )
                ACTIVE_FUTURES.add(fut)
                fut.add_done_callback(lambda f: ACTIVE_FUTURES.discard(f))
                target_dir = CONFIG["char_assets_dir"] if asset_type == "character" else CONFIG["env_assets_dir"]
                self._send_json(
                    202,
                    {
                        "ok": True,
                        "queued": True,
                        "type": asset_type,
                        "filename": filename or f"{asset_type}-auto.png",
                        "target_dir": str(target_dir),
                    },
                )
            elif self.path == "/render-pipeline":
                STOP_REQUESTED = False
                fut = asyncio.run_coroutine_threadsafe(
                    run_render_pipeline(
                        task_id=body.get("task_id"),
                        raw_draft=body.get("raw_draft", ""),
                        storyboard_prompt=body.get("storyboard_prompt", ""),
                        first_frame_prompt=body.get("first_frame_prompt", ""),
                        flow_prompt=body.get("flow_prompt", ""),
                    ),
                    main_loop,
                )
                ACTIVE_FUTURES.add(fut)
                fut.add_done_callback(lambda f: ACTIVE_FUTURES.discard(f))
                self._send_json(
                    202,
                    {
                        "ok": True,
                        "queued": True,
                        "task_id": body.get("task_id"),
                        "output_root": str(CONFIG["output_root"]),
                    },
                )
            else:
                self._send_json(404, {"error": f"Unknown route: {self.path}"})

    server = HTTPServer((CONFIG["local_host"], CONFIG["local_port"]), FlowStudioHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    print(f"[*] Muse Flow Studio Worker aktif di http://{CONFIG['local_host']}:{CONFIG['local_port']}")
    print(f"[*] Folder proyek Drive: {CONFIG['output_root']}")
    print(f"[*] Folder stok aset: {CONFIG['char_assets_dir']} & {CONFIG['env_assets_dir']}")

    try:
        ensure_flow_chrome_running()
        print(f"[+] Chrome profil FlowStudio siap di port {CONFIG['cdp_port']}.")
    except Exception as exc:
        print(f"[!] Gagal membuka Chrome FlowStudio saat startup: {exc}")

    # Poller ringan untuk sinyal darurat [STOP_SEMUA_AGENT] di Supabase
    if CONFIG["supabase_key"]:
        seen_ids: set[Any] = set()
        initialized = False
        key = CONFIG["supabase_key"]
        headers = {"Content-Type": "application/json", "apikey": key}
        if not key.startswith("sb_secret_"):
            headers["Authorization"] = f"Bearer {key}"
        poll_url = f"{CONFIG['supabase_url']}/rest/v1/messages?select=id,body,created_at&order=id.desc&limit=10"
        while True:
            try:
                req = Request(poll_url, headers=headers, method="GET")
                with urlopen(req, timeout=15) as resp:
                    rows = json.loads(resp.read().decode("utf-8"))
                if isinstance(rows, list):
                    if not initialized:
                        for r in rows:
                            seen_ids.add(r.get("id"))
                        initialized = True
                    else:
                        for r in rows:
                            mid = r.get("id")
                            if mid in seen_ids:
                                continue
                            seen_ids.add(mid)
                            if "[STOP_SEMUA_AGENT]" in str(r.get("body") or ""):
                                trigger_emergency_stop("Supabase [STOP_SEMUA_AGENT]")
            except Exception:
                pass
            await asyncio.sleep(6)
    else:
        await asyncio.Event().wait()


def main() -> None:
    parser = argparse.ArgumentParser(description="Muse Creative Lab - Flow Studio Worker (Google Drive + 11-Panel)")
    parser.add_argument("--mode", choices=["daemon"], default="daemon")
    parser.parse_args()
    asyncio.run(run_daemon())


if __name__ == "__main__":
    main()
