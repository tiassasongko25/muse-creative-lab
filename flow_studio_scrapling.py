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
    "flow_url": "https://labs.google/fx/tools/flow",
}

RECENT_RENDER_JOBS: dict[str, float] = {}


# ==============================================================================
# TEMPLATE PROMPT 11-PANEL REFERENCE SHEET (CHARACTER, ENVIRONMENT, PRODUCT)
# ==============================================================================
def build_11panel_character_prompt(description: str) -> str:
    return (
        "Create a professional, hyper-realistic 11-panel Character Design Reference Sheet on a clean neutral studio grid "
        "for authentic Indonesian UGC affiliate videos, shot on raw iPhone 18 Pro natural daylight, 8k photorealistic, "
        "real human skin texture with subtle pores, natural hair strands, zero CGI/plastic look.\n"
        f"Character brief: {description.strip()}\n"
        "Include exactly 11 clearly separated panels: "
        "(1) Front full-body standing neutral pose, (2) Side profile full-body, (3) Back view full-body, "
        "(4) Close-up neutral face portrait, (5) Warm friendly UGC smile close-up, (6) Natural talking/explaining expression, "
        "(7) Surprised/curious hook expression, (8) Half-body holding an everyday object at chest height, "
        "(9) Close-up of both hands in natural lighting, (10) Everyday outfit detail texture close-up, "
        "(11) Color palette & lighting consistency swatch bar. "
        "Maintain 100% identical face, hair, skin tone, and outfit across all 11 panels."
    )


def build_11panel_environment_prompt(description: str) -> str:
    return (
        "Create a professional, hyper-realistic 11-panel Environment Design Reference Sheet on a clean grid "
        "for authentic Indonesian UGC affiliate videos, shot on raw iPhone 18 Pro natural daylight, 8k photorealistic, "
        "lived-in realistic interior/location, zero 3D CGI look.\n"
        f"Environment brief: {description.strip()}\n"
        "Include exactly 11 clearly separated panels: "
        "(1) Wide establishing shot of full room/location, (2) Reverse angle view, (3) Corner perspective left, "
        "(4) Corner perspective right, (5) Main filming spot eye-level 9:16 framing, (6) Tabletop/surface close-up for product demo, "
        "(7) Window/natural light direction & shadow behavior, (8) Background bokeh depth reference, "
        "(9) Wall/floor material texture close-up, (10) Key props & decor detail, "
        "(11) Ambient lighting & color temperature palette bar. "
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


async def save_image_from_page(page, img_locator, out_path: Path) -> bool:
    src = await img_locator.get_attribute("src")
    if not src:
        return False
    out_path.parent.mkdir(parents=True, exist_ok=True)
    if src.startswith("data:image/"):
        b64 = src.split(",", 1)[1]
        out_path.write_bytes(base64.b64decode(b64))
        return True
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
        src,
    )
    if b64_data and "," in b64_data:
        out_path.write_bytes(base64.b64decode(b64_data.split(",", 1)[1]))
        return True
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

    before_imgs = await page.locator('img[src*="googleusercontent"], img[src*="ggpht"], img[alt*="Generated"]').count()

    await editor.click()
    await page.wait_for_timeout(300)
    await page.keyboard.press("Control+A")
    await page.keyboard.press("Backspace")
    await editor.fill(prompt_text)
    await page.wait_for_timeout(400)

    send_btn = page.locator('button[aria-label*="Send"], button[aria-label*="Kirim"], button.send-button').first
    if await send_btn.count() > 0:
        await send_btn.click()
    else:
        await page.keyboard.press("Enter")

    print(f"[Gemini Web] Menunggu hasil gambar {label} (maks 120 detik)...")
    for _ in range(60):
        await page.wait_for_timeout(2000)
        imgs = page.locator('img[src*="googleusercontent"], img[src*="ggpht"], img[alt*="Generated"]')
        count = await imgs.count()
        if count > before_imgs:
            await page.wait_for_timeout(2500)
            target_img = imgs.nth(count - 1)
            ok = await save_image_from_page(page, target_img, out_path)
            if ok and out_path.exists() and out_path.stat().st_size > 8000:
                print(f"[+] {label} tersimpan ke: {out_path}")
                return True

    print(f"[!] Timeout menunggu gambar {label} di Gemini Web.")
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
            saved = await generate_image_on_gemini(
                page,
                prompt_text=prompt,
                out_path=out_path,
                label=f"11-Panel {kind.title()} ({out_path.name})",
            )

        await session.fetch(CONFIG["gemini_url"], page_action=asset_action, network_idle=False, timeout=180000)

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
        # (a) & (b) & (c): GEMINI WEB (0 Flow Credits)
        async def gemini_pipeline_action(page):
            nonlocal char_path, env_path
            await wait_if_google_login(page, "Gemini Web")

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

            # (b) Cek CHARACTER: stok atau NEW:
            if char_spec.upper().startswith("NEW:"):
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
            else:
                char_path = resolve_existing_asset(CONFIG["char_assets_dir"], char_spec)

            # (b) Cek ENVIRONMENT: stok atau NEW:
            if env_spec.upper().startswith("NEW:"):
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
            else:
                env_path = resolve_existing_asset(CONFIG["env_assets_dir"], env_spec)

            results["character_asset"] = str(char_path) if char_path else ""
            results["environment_asset"] = str(env_path) if env_path else ""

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

        await session.fetch(CONFIG["gemini_url"], page_action=gemini_pipeline_action, network_idle=False, timeout=420000)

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

            if self.path == "/generate-asset":
                asset_type = str(body.get("type") or "").strip().lower()
                description = str(body.get("description") or "").strip()
                filename = str(body.get("filename") or "").strip()
                if asset_type not in ("character", "environment") or not description:
                    self._send_json(400, {"error": "type ('character'|'environment') dan description wajib diisi"})
                    return
                asyncio.run_coroutine_threadsafe(
                    run_generate_asset(asset_type=asset_type, description=description, filename=filename),
                    main_loop,
                )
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
                asyncio.run_coroutine_threadsafe(
                    run_render_pipeline(
                        task_id=body.get("task_id"),
                        raw_draft=body.get("raw_draft", ""),
                        storyboard_prompt=body.get("storyboard_prompt", ""),
                        first_frame_prompt=body.get("first_frame_prompt", ""),
                        flow_prompt=body.get("flow_prompt", ""),
                    ),
                    main_loop,
                )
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

    await asyncio.Event().wait()


def main() -> None:
    parser = argparse.ArgumentParser(description="Muse Creative Lab - Flow Studio Worker (Google Drive + 11-Panel)")
    parser.add_argument("--mode", choices=["daemon"], default="daemon")
    parser.parse_args()
    asyncio.run(run_daemon())


if __name__ == "__main__":
    main()
