import argparse
import asyncio
import base64
import json
import mimetypes
import os
import queue
import random
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import traceback
from collections import deque
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlparse
from urllib.request import Request, urlopen

from scrapling.fetchers import AsyncRemoteSession

try:
    from patchright.async_api import async_playwright as _stealth_async_playwright
    CDP_ENGINE = "patchright"
except ImportError:
    from playwright.async_api import async_playwright as _stealth_async_playwright
    CDP_ENGINE = "playwright_fallback"
    print("[!] [CDP Stealth] patchright belum terpasang, fallback ke playwright.async_api.")


# ==============================================================================
# KONFIGURASI FLOW STUDIO WORKER (GOOGLE DRIVE + 11-PANEL + GEMINI WEB + FLOW)
# ==============================================================================
DRIVE_ROOT = Path(os.getenv("MUSE_DRIVE_ROOT", r"G:\My Drive\Muse-Creative-Lab"))


def _load_dotenv_fallback() -> dict[str, str]:
    env_map: dict[str, str] = {}
    root = Path(__file__).resolve().parent
    for fname in (".env", ".env.local"):
        env_file = root / fname
        if env_file.exists():
            try:
                for line in env_file.read_text(encoding="utf-8").splitlines():
                    s = line.strip()
                    if not s or s.startswith("#") or "=" not in s:
                        continue
                    k, v = s.split("=", 1)
                    env_map[k.strip()] = v.strip().strip('"').strip("'")
            except Exception:
                pass
    for ps_name in ("start-flow-studio.ps1", "start-scout.ps1"):
        ps_path = root / ps_name
        if ps_path.exists():
            try:
                for line in ps_path.read_text(encoding="utf-8").splitlines():
                    m = re.match(r"""^\s*\$env:([A-Za-z0-9_]+)\s*=\s*["']([^"']+)["']""", line)
                    if m:
                        env_map[m.group(1).strip()] = m.group(2).strip()
            except Exception:
                pass
    return env_map


_DOTENV = _load_dotenv_fallback()

# Konstanta terpusat Gemini Web Notebook & Model (hasil inspeksi DOM nyata)
GEMINI_NOTEBOOK_URL = os.getenv(
    "GEMINI_NOTEBOOK_URL",
    "https://gemini.google.com/u/0/notebook/dade7c7a-e7a1-4a91-b0ea-712804259f93",
)
GEMINI_TARGET_MODEL = os.getenv("GEMINI_TARGET_MODEL", "Neon")
GEMINI_THINKING_LEVEL = os.getenv("GEMINI_THINKING_LEVEL", "High")
GEMINI_IMAGE_DRIVER = os.getenv("GEMINI_IMAGE_DRIVER", "hybrid").strip().lower()
GEMINI_HTTP_MODEL = os.getenv("GEMINI_HTTP_MODEL", "neon").strip()

try:
    import gemini_http_engine as ghttp  # type: ignore
except Exception as _exc_ghttp:
    ghttp = None  # type: ignore
    print(f"[*] Modul gemini_http_engine tidak dimuat ({_exc_ghttp}); memakai mode browser_only.")

CONFIG = {
    "supabase_url": (
        os.getenv("SUPABASE_URL")
        or _DOTENV.get("SUPABASE_URL")
        or _DOTENV.get("VITE_SUPABASE_URL")
        or "https://ixirwysinvevhhrgcida.supabase.co"
    ).rstrip("/"),
    "supabase_key": (
        os.getenv("SUPABASE_SERVICE_ROLE_KEY")
        or os.getenv("SUPABASE_ANON_KEY")
        or _DOTENV.get("SUPABASE_SERVICE_ROLE_KEY")
        or _DOTENV.get("SUPABASE_ANON_KEY")
        or _DOTENV.get("VITE_SUPABASE_ANON_KEY")
        or ""
    ),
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
    "gemini_url": GEMINI_NOTEBOOK_URL,
    "asset_notebook_url": GEMINI_NOTEBOOK_URL,
    "flow_url": "https://flow.google.com/",
}

RECENT_RENDER_JOBS: dict[str, float] = {}
STOP_REQUESTED = False
STOP_CUTOFF_TS = ""
QUEUE: list[Any] = []
ACTIVE_FUTURES: set[Any] = set()
DEPS_STATUS: dict[str, bool] = {"cv2_ready": False, "ffmpeg_ready": False}


def check_media_dependencies() -> dict[str, bool]:
    """Cek ketersediaan cv2 (opencv-python-headless) dan ffmpeg di environment/PATH saat startup."""
    cv2_ok = False
    try:
        import cv2  # type: ignore  # noqa: F401

        cv2_ok = True
    except Exception:
        cv2_ok = False
    ffmpeg_ok = bool(shutil.which("ffmpeg"))
    DEPS_STATUS["cv2_ready"] = cv2_ok
    DEPS_STATUS["ffmpeg_ready"] = ffmpeg_ok
    return dict(DEPS_STATUS)


JOB_GENERATION = 0
STATE_FILE = Path(__file__).resolve().parent / "logs" / "flow_studio_state.json"
PERSISTED_FLOW_SEEN_IDS: set[str] = set()


def _load_flow_stop_state() -> tuple[str, set[str]]:
    try:
        if STATE_FILE.exists():
            data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
            return str(data.get("last_stop_ts") or ""), {str(x) for x in (data.get("processed_message_ids") or [])}
    except Exception:
        pass
    return "", set()


def _save_flow_stop_state(last_stop_ts: str = "", extra_ids: set[Any] | None = None) -> None:
    global STOP_CUTOFF_TS
    if last_stop_ts and last_stop_ts > STOP_CUTOFF_TS:
        STOP_CUTOFF_TS = last_stop_ts
    if extra_ids:
        for x in extra_ids:
            PERSISTED_FLOW_SEEN_IDS.add(str(x))
    try:
        STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "last_stop_ts": STOP_CUTOFF_TS,
            "processed_message_ids": list(PERSISTED_FLOW_SEEN_IDS)[-400:],
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }
        STATE_FILE.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass


def trigger_emergency_stop(reason: str = "manual") -> None:
    global STOP_REQUESTED, JOB_GENERATION
    STOP_REQUESTED = True
    JOB_GENERATION += 1
    QUEUE.clear()
    RECENT_RENDER_JOBS.clear()
    cancelled = 0
    for fut in list(ACTIVE_FUTURES):
        if not fut.done():
            fut.cancel()
            cancelled += 1
    ACTIVE_FUTURES.clear()
    _save_flow_stop_state(datetime.now(timezone.utc).isoformat())
    if is_port_open("127.0.0.1", CONFIG["cdp_port"]):
        close_flow_chrome(f"stop-all ({reason})")
    print(f"[!] [EMERGENCY STOP] Flow Studio dihentikan ({reason}, gen={JOB_GENERATION}). Antrean dibersihkan, {cancelled} proses aktif dibatalkan. Standby untuk task baru.")


# ==============================================================================
# MULTI-PROJECT MODE HELPERS (AFFILIATE | SHORT | ANIMATION)
# ==============================================================================
ANIMATION_STYLE_PROMPT = (
    "3D stylized CGI animation, Pixar/Illumination inspired 3D character render, "
    "expressive animation, cinematic global illumination, 60fps"
)

AFFILIATE_V2_OPTICS_PROMPT = (
    "raw unedited vertical 9:16 smartphone video, ~26mm phone camera deep focus (background mostly legible, NO DSLR bokeh), "
    "flat ungraded phone auto-exposure, subtle digital phone sensor grain and mild social media compression, "
    "authentic natural everyday skin pores and real fabric texture, "
    "strictly NO studio polish, NO plastic skin, NO artificial showroom CGI look"
)

AFFILIATE_ORGANIC_STYLE_PROMPT = AFFILIATE_V2_OPTICS_PROMPT
AFFILIATE_ORGANIC_STILL_PROMPT = AFFILIATE_V2_OPTICS_PROMPT

AFFILIATE_FF_V2_PREFIX = (
    "Generate a SINGLE clean vertical 9:16 candid raw smartphone photo "
    "(NOT a grid, NOT a storyboard, NO text, NO borders, NO captions)."
)

SILENT_AUDIO_LOCK_BLOCK = (
    "\nAudio: Quiet authentic everyday ambient room tone and subtle real physical sounds "
    "(fabric rustle, footsteps, or gentle product handling). Strictly NO spoken dialogue, "
    "NO voiceover, NO lip-sync talking, NO background music, NO giggling or laughter."
)

CASUAL_TALK_AUDIO_LOCK_BLOCK = (
    "\nAudio Lock: Raw smartphone microphone audio with slight natural room echo, casual Indonesian speaking pace, "
    "speak ONLY the exact quoted Indonesian words, do NOT add 'Halo semuanya' or extra filler words, "
    "NO background music, NO giggling."
)


def sanitize_affiliate_organic_prompt(prompt_text: str) -> str:
    """Hapus seluruh kata pemicu tampilan AI/iklan/DSLR dari prompt affiliate tanpa memotong kalimat."""
    txt = (prompt_text or "").strip()
    if not txt:
        return ""
    # Lindungi frasa negatif yang sah seperti "NO DSLR bokeh" atau "no bokeh"
    txt = re.sub(r"(?i)\bno\s+dslr\s+bokeh\b", "__KEEP_NO_DSLR_BOKEH__", txt)
    txt = re.sub(r"(?i)\bno\s+bokeh\b", "__KEEP_NO_BOKEH__", txt)
    cleaned = re.sub(
        r"(?i)\b(?:"
        r"8k\s+commercial\s+ugc\s+photography|commercial\s+ugc\s+photography|commercial\s+ugc|8k\s+commercial|"
        r"hyper-?realistic|photorealistic|ultra-?realistic|8k\s+resolution|8k|"
        r"iphone\s*18\s*pro|prores\s*rec\.?\s*709|prores|rec\.?\s*709|"
        r"soft\s+shallow\s+depth\s+of\s+field|shallow\s+depth\s+of\s+field|"
        r"dslr\s+bokeh|creamy\s+bokeh|soft\s+bokeh|bokeh|"
        r"filmic\s+warmth|subtle\s+natural\s+filmic\s+grain|filmic\s+grain|"
        r"cinematic\s+lighting|studio\s+glow|clean\s+white\s+background|60\s*fps"
        r")\b,?\s*",
        "",
        txt,
    )
    cleaned = cleaned.replace("__KEEP_NO_DSLR_BOKEH__", "NO DSLR bokeh").replace("__KEEP_NO_BOKEH__", "NO bokeh")
    cleaned = re.sub(r"\s*,\s*,+", ", ", cleaned)
    cleaned = re.sub(r"[ \t]{2,}", " ", cleaned)
    return cleaned.strip(" ,")


def normalize_format_audio(raw_val: str | None, char_spec: str = "") -> str:
    val = re.sub(r"[^A-Z_]", "", (raw_val or "").strip().upper())
    if val in ("SILENT_ACTION_BROLL", "HANDS_ONLY_POV", "CASUAL_NATIVE_TALK", "AMBIENT_PLUS_AUTO_VO"):
        return val
    if "HANDS_ONLY" in (char_spec or "").upper():
        return "HANDS_ONLY_POV"
    return "SILENT_ACTION_BROLL"


def _has_valid_quoted_dialogue(flow_prompt: str) -> bool:
    """Cek apakah prompt Google Flow memuat kalimat dialog berkutip nyata (>= 2 kata) untuk CASUAL_NATIVE_TALK."""
    if not flow_prompt:
        return False
    quotes = re.findall(r'["“]([^"”\n]{4,220})["”]', flow_prompt)
    for q in quotes:
        clean_q = q.strip()
        low_q = clean_q.lower()
        if low_q in ("halo semuanya", "start", "approve", "9:16"):
            continue
        if len(clean_q.split()) >= 2:
            return True
    return False


def enforce_flow_audio_lock(
    flow_prompt: str,
    format_audio: str = "SILENT_ACTION_BROLL",
    project_type: str = "affiliate",
) -> str:
    """Hard Audio-Lock Guard sebelum mengirim prompt ke Google Flow (khusus affiliate V2)."""
    txt = (flow_prompt or "").strip()
    if not txt or project_type != "affiliate":
        return txt
    fmt = normalize_format_audio(format_audio)
    low = txt.lower()
    has_dialogue = _has_valid_quoted_dialogue(txt)

    if fmt in ("SILENT_ACTION_BROLL", "HANDS_ONLY_POV", "AMBIENT_PLUS_AUTO_VO") or not has_dialogue:
        if "strictly no spoken dialogue" not in low or "no giggling" not in low:
            txt = f"{txt.rstrip()}{SILENT_AUDIO_LOCK_BLOCK}"
        return txt

    # CASUAL_NATIVE_TALK dengan dialog berkutip yang sah
    if "speak only the exact quoted" not in low or "no giggling" not in low:
        txt = f"{txt.rstrip()}{CASUAL_TALK_AUDIO_LOCK_BLOCK}"
    return txt


def normalize_project_type(raw_type: str | None = "", text_hint: str = "") -> str:
    val = (raw_type or "").strip().lower()
    if val in ("affiliate", "short", "animation"):
        return val
    hint = (text_hint or "").lower()
    if re.search(r"\[kategori:\s*animation\]", hint) or any(
        k in hint for k in ("3d stylized", "pixar", "illumination", "video animation", "animasi 3d")
    ):
        return "animation"
    if re.search(r"\[kategori:\s*short\]", hint) or any(
        k in hint for k in ("video short", "drama komedi", "ayah, ibu", "fb pro")
    ):
        return "short"
    return "affiliate"


def adapt_prompt_for_project_type(prompt_text: str, project_type: str) -> str:
    txt = (prompt_text or "").strip()
    if not txt:
        return txt
    if project_type == "animation":
        cleaned = re.sub(
            r"(?i)\b(shot on raw iphone 18 pro|raw iphone 18 pro|raw smartphone vlog|smartphone vlog|zero cgi/plastic look|zero 3d cgi look|zero cgi|no cgi)\b",
            "3D stylized CGI render",
            txt,
        )
        if "pixar" not in cleaned.lower() and "3d stylized cgi" not in cleaned.lower():
            cleaned = f"STYLE MODE: {ANIMATION_STYLE_PROMPT}.\n{cleaned}"
        return cleaned
    if project_type == "affiliate":
        cleaned = sanitize_affiliate_organic_prompt(txt)
        low_c = cleaned.lower()
        has_custom_dna = (
            "[ref-visual-dna]" in low_c
            or "visual_dna" in low_c
            or "26mm phone" in low_c
            or "deep focus" in low_c
            or "raw unedited vertical 9:16" in low_c
        )
        if not has_custom_dna:
            cleaned = f"OPTICS LOCK: {AFFILIATE_V2_OPTICS_PROMPT}.\n{cleaned}"
        return cleaned
    return txt


# ==============================================================================
# TEMPLATE PROMPT 11-PANEL REFERENCE SHEET (CHARACTER, ENVIRONMENT, PRODUCT)
# ==============================================================================
def build_11panel_character_prompt(description: str, project_type: str = "affiliate") -> str:
    mode = normalize_project_type(project_type, description)
    if mode == "animation":
        return (
            "Create a professional 11-panel 3D Character Design Reference Sheet on a clean neutral studio grid "
            f"in {ANIMATION_STYLE_PROMPT}, subsurface scattering skin shader, rich stylized textures, appealing silhouette.\n"
            f"Character brief: {description.strip()}\n"
            "Include exactly 11 clearly labeled sections: "
            "(1) Hero Portrait, (2) Front Full-Body, (3) Left Side Full-Body, (4) Right Side Full-Body, (5) Back Full-Body, "
            "(6) Facial Detail Sheet, (7) Hairstyle/Head Detail Reference, (8) Body Proportion Guide, (9) Expressive Emotion Sheet, "
            "(10) Acting & Storytelling Poses, (11) 3D Character Identity Profile. "
            "Maintain 100% identical 3D character sculpt, colors, proportions, and outfit across all 11 panels."
        )
    return (
        "Create a clean 11-panel documentary Character Design Reference Sheet on a neutral white studio grid "
        "for candid Indonesian TikTok review videos, raw unedited handheld 26mm smartphone camera look, "
        "natural ambient daylight with soft uneven shadows, realistic skin pores, natural hair strands, "
        "natural fabric creases, subtle phone sensor grain, strictly no 3D render, no airbrushed skin.\n"
        f"Character brief: {description.strip()}\n"
        "Include exactly 11 clearly labeled sections: "
        "(1) Hero Portrait, (2) Front Full-Body, (3) Left Side Full-Body, (4) Right Side Full-Body, (5) Back Full-Body, "
        "(6) Facial Detail Sheet, (7) Hairstyle Reference, (8) Body Proportion Guide, (9) Natural Expression Sheet, "
        "(10) Affiliate Marketing Poses & Gestures, (11) Model Identity Profile. "
        "Maintain 100% identical face, hair, skin tone, proportions, and outfit across all 11 panels."
    )


def build_11panel_environment_prompt(description: str, project_type: str = "affiliate") -> str:
    mode = normalize_project_type(project_type, description)
    if mode == "animation":
        return (
            "Create a professional 11-panel 3D Environment & World Design Reference Sheet on a clean grid "
            f"in {ANIMATION_STYLE_PROMPT}, rich stylized materials, volumetric lighting, cohesive color script.\n"
            f"Environment brief: {description.strip()}\n"
            "Include exactly 11 clearly labeled sections: "
            "(1) Hero Wide Shot, (2) Main Camera Staging POV, (3) Front Elevation, (4) Left Elevation, "
            "(5) Right Elevation, (6) Cinematic Lighting Detail, (7) Stylized Material & Surface Shader, (8) Scale Guide, "
            "(9) Hero Props & Set Dressing Detail, (10) Entryway/Transition Context, (11) World Identity Profile. "
            "Maintain 100% identical 3D architecture, props, lighting, and color palette across all 11 panels."
        )
    return (
        "Create a clean 11-panel documentary Environment Design Reference Sheet on a neutral grid "
        "for candid Indonesian TikTok review videos, raw unedited handheld 26mm smartphone camera look, "
        "natural ambient daylight with soft uneven shadows, authentic lived-in everyday Indonesian setting, "
        "subtle phone sensor grain, strictly no 3D render, no studio CGI sheen.\n"
        f"Environment brief: {description.strip()}\n"
        "Include exactly 11 clearly labeled sections: "
        "(1) Hero Wide Shot, (2) Content Creator Tripod POV, (3) Front Wall Elevation, (4) Left Wall Elevation, "
        "(5) Right Wall Elevation, (6) Lighting Detail, (7) Material Texture, (8) Scale Guide, "
        "(9) Prop & Decor Detail, (10) Doorway Context, (11) Environment Identity Profile. "
        "Maintain 100% identical architecture, furniture, lighting, and color tone across all 11 panels."
    )


def build_11panel_product_prompt(product_hint: str) -> str:
    return (
        "Create a clean 11-panel studio product catalog reference sheet on a white grid, "
        "showing accurate product shape, material texture, stitching, colors, and details based on the attached photo, "
        "isolated studio lighting, no text watermark.\n"
        f"Product details: {product_hint.strip() or 'Match the attached product photo closely.'}\n"
        "Include 11 clearly separated catalog views: "
        "(1) Front view, (2) Back view, (3) Left side view, (4) Right side view, (5) Top-down view, "
        "(6) Bottom base view, (7) 45-degree 3/4 angle, (8) Material and texture close-up, "
        "(9) Key functional part or closure close-up, (10) Scale reference held in natural daylight, "
        "(11) Color and finish swatch bar."
    )


def build_split_storyboard_prompt(
    base_prompt: str,
    project_type: str = "affiliate",
    has_product: bool = True,
    has_char_ref: bool = True,
    has_env_ref: bool = True,
) -> str:
    mode = normalize_project_type(project_type, base_prompt)
    prod_clause = ", Product-Set for the exact same product shape/color/details" if has_product else ""
    if mode == "animation":
        enforcer = (
            "STRICT REFERENCE LOCK: Use the attached 11-panel reference sheets strictly "
            f"(Character-Set(s) for the exact same 3D character(s), Environment-Set for the exact same 3D world/lighting{prod_clause}).\n"
            "MANDATORY 9:16 SPLIT-LAYOUT PER PANEL: Every single panel in the vertical 9:16 storyboard grid MUST use "
            f"a clean 75% / 25% split layout: TOP 75% is the {ANIMATION_STYLE_PROMPT} scene frame, "
            "and BOTTOM 25% is a clean white narration textbox containing the exact Indonesian "
            "dialogue/voice-over script in bold legible dark text with timestamp badge.\n\n"
        )
        return enforcer + adapt_prompt_for_project_type(base_prompt, "animation")

    if mode == "short":
        enforcer = (
            "STRICT REFERENCE LOCK: Use the attached 11-panel reference sheets strictly "
            f"(Character-Set(s) for the exact same person/cast, Environment-Set for the exact same room/lighting{prod_clause}).\n"
            "MANDATORY 9:16 SPLIT-LAYOUT PER PANEL: Every single panel in the vertical 9:16 storyboard grid MUST use "
            "a clean 75% / 25% split layout: TOP 75% is the authentic raw iPhone 18 Pro natural daylight video frame "
            "(zero CGI/plastic look), and BOTTOM 25% is a clean white narration textbox containing the exact Indonesian "
            "voice-over/dialogue script in bold legible dark text with timestamp badge.\n\n"
        )
        return enforcer + (base_prompt or "").strip()

    ref_parts: list[str] = []
    if has_product:
        ref_parts.append("attached product photo for 100% exact product shape, motif, color, and material details")
    if has_char_ref:
        ref_parts.append("attached character reference for exact same person")
    if has_env_ref:
        ref_parts.append("attached environment reference for exact same room/location")
    ref_line = (
        f"STRICT REFERENCE LOCK: Match {', '.join(ref_parts)}.\n"
        if ref_parts
        else "VISUAL CONSISTENCY LOCK: Keep the exact same everyday Indonesian person, location, and product across all 3 frames.\n"
    )
    enforcer = (
        f"{ref_line}"
        "MANDATORY V2 STORYBOARD LAYOUT: Render 3 tall vertical 9:16 portrait video frames placed side-by-side in a single row "
        "(NOT wide horizontal/landscape boxes). Below each tall 9:16 frame, include a compact caption strip with timestamp and action/audio note. "
        f"Visual style inside every 9:16 frame: {AFFILIATE_V2_OPTICS_PROMPT}.\n\n"
    )
    return enforcer + sanitize_affiliate_organic_prompt(base_prompt)


# ==============================================================================
# MANAJEMEN CHROME CDP (PROFIL C:\FlowStudio DI PORT 9223 — ON-DEMAND HEADLESS)
# ==============================================================================
HEADLESS_MODE = os.getenv("HEADLESS_MODE", "false").strip().lower() in ("1", "true", "yes")
IDLE_CLOSE_SEC = int(os.getenv("FLOW_IDLE_CLOSE_SEC", "300"))
STUDIO_LOG_FILE = os.getenv("STUDIO_LOG_FILE", "").strip()

LOG_BUFFER: deque[dict[str, Any]] = deque(maxlen=200)
LOG_LOCK = threading.Lock()
SSE_SUBSCRIBERS: set[queue.Queue[dict[str, Any]]] = set()

BROWSER_STATE = "stopped"  # stopped | headless_running | visible_manual
ACTIVE_JOB: dict[str, Any] | None = None
NEEDS_MANUAL_ACTION = False
MANUAL_REASON = ""
LAST_ACTIVITY_TS = 0.0
CHROME_PROC: subprocess.Popen[Any] | None = None


def emit_worker_log(message: str, level: str = "info") -> None:
    txt = str(message).strip()
    if not txt:
        return
    lvl = level
    if txt.startswith("[!]"):
        lvl = "warn"
    entry = {
        "ts": datetime.now(timezone.utc).isoformat(),
        "worker": "flow_studio",
        "role": "FlowStudio",
        "level": lvl,
        "message": txt,
    }
    with LOG_LOCK:
        LOG_BUFFER.append(entry)
        dead: list[queue.Queue[dict[str, Any]]] = []
        for q in SSE_SUBSCRIBERS:
            try:
                q.put_nowait(entry)
            except Exception:
                dead.append(q)
        for q in dead:
            SSE_SUBSCRIBERS.discard(q)
    if STUDIO_LOG_FILE:
        try:
            lp = Path(STUDIO_LOG_FILE)
            lp.parent.mkdir(parents=True, exist_ok=True)
            with lp.open("a", encoding="utf-8") as fh:
                fh.write(f"[{datetime.now().strftime('%H:%M:%S')}] {txt}\n")
        except Exception:
            pass


class _StdoutLogTee:
    def __init__(self, orig: Any) -> None:
        self._orig = orig
        self._buf = ""

    def write(self, data: str) -> int:
        if self._orig is not None:
            try:
                self._orig.write(data)
            except Exception:
                pass
        self._buf += data
        while "\n" in self._buf:
            line, self._buf = self._buf.split("\n", 1)
            if line.strip():
                emit_worker_log(line)
        return len(data)

    def flush(self) -> None:
        if self._orig is not None:
            try:
                self._orig.flush()
            except Exception:
                pass


def is_port_open(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(1.0)
        return sock.connect_ex((host, port)) == 0


def close_flow_chrome(reason: str = "idle") -> None:
    global BROWSER_STATE, CHROME_PROC
    port = CONFIG["cdp_port"]
    if CHROME_PROC is not None:
        try:
            if CHROME_PROC.poll() is None:
                CHROME_PROC.terminate()
                try:
                    CHROME_PROC.wait(timeout=4)
                except Exception:
                    CHROME_PROC.kill()
        except Exception:
            pass
        CHROME_PROC = None
    try:
        ps_cmd = (
            f"Get-CimInstance Win32_Process -Filter \"Name='chrome.exe' OR Name='msedge.exe'\" | "
            f"Where-Object {{ $_.CommandLine -like '*--remote-debugging-port={port}*' -or $_.CommandLine -like '*FlowStudio*' }} | "
            f"ForEach-Object {{ Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }}"
        )
        subprocess.run(
            ["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps_cmd],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=8,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except Exception:
        pass
    BROWSER_STATE = "stopped"
    print(f"[*] Chrome FlowStudio CDP :{port} ditutup ({reason}).")


def _find_flow_chrome_pids() -> set[int]:
    port = CONFIG["cdp_port"]
    pids: set[int] = set()
    if CHROME_PROC is not None and CHROME_PROC.poll() is None:
        pids.add(int(CHROME_PROC.pid))
    try:
        ps_cmd = (
            f"Get-CimInstance Win32_Process -Filter \"Name='chrome.exe' OR Name='msedge.exe'\" | "
            f"Where-Object {{ $_.CommandLine -like '*--remote-debugging-port={port}*' -or $_.CommandLine -like '*FlowStudio*' }} | "
            f"Select-Object -ExpandProperty ProcessId"
        )
        out = subprocess.check_output(
            ["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps_cmd],
            stderr=subprocess.DEVNULL,
            timeout=6,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        ).decode("utf-8", errors="ignore")
        for tok in out.split():
            if tok.isdigit():
                pids.add(int(tok))
    except Exception:
        pass
    return pids


def _get_win32_style_funcs():
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    is_64 = ctypes.sizeof(ctypes.c_void_p) == 8
    get_fn = user32.GetWindowLongPtrW if (is_64 and hasattr(user32, "GetWindowLongPtrW")) else user32.GetWindowLongW
    set_fn = user32.SetWindowLongPtrW if (is_64 and hasattr(user32, "SetWindowLongPtrW")) else user32.SetWindowLongW
    get_fn.argtypes = [wintypes.HWND, ctypes.c_int]
    get_fn.restype = ctypes.c_ssize_t
    set_fn.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
    set_fn.restype = ctypes.c_ssize_t
    return user32, get_fn, set_fn


def _find_flow_chrome_hwnds(wait_sec: float = 0.0) -> list[int]:
    """Cari HWND jendela utama Chrome_WidgetWin_1 khusus milik PID profil C:\\FlowStudio (:9223)."""
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    deadline = time.time() + max(0.0, float(wait_sec))

    while True:
        pids = _find_flow_chrome_pids()
        matched_hwnds: list[int] = []
        if pids:
            cls_buf = ctypes.create_unicode_buffer(128)

            @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
            def _enum_cb(hwnd: int, _lparam: int) -> bool:
                pid = wintypes.DWORD()
                user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                if int(pid.value) in pids:
                    user32.GetClassNameW(hwnd, cls_buf, 128)
                    if cls_buf.value == "Chrome_WidgetWin_1":
                        length = user32.GetWindowTextLengthW(hwnd)
                        if length > 0 or user32.IsWindowVisible(hwnd):
                            matched_hwnds.append(hwnd)
                return True

            user32.EnumWindows(_enum_cb, 0)

        if matched_hwnds or time.time() >= deadline:
            return matched_hwnds
        time.sleep(0.35)


def hide_flow_window_completely(hwnd: int, keep_rendered: bool = True) -> None:
    """Hilangkan jendela Chrome FlowStudio dari desktop, Alt+Tab, dan Windows Taskbar secara bersih."""
    user32, get_long, set_long = _get_win32_style_funcs()
    GWL_EXSTYLE = -20
    WS_EX_TOOLWINDOW = 0x00000080
    WS_EX_APPWINDOW = 0x00040000
    SW_HIDE = 0
    SW_SHOWNOACTIVATE = 4
    SWP_FLAGS = 0x0020 | 0x0010 | 0x0004  # SWP_FRAMECHANGED | SWP_NOACTIVATE | SWP_NOZORDER

    user32.ShowWindow(hwnd, SW_HIDE)
    ex_style = int(get_long(hwnd, GWL_EXSTYLE))
    new_style = (ex_style | WS_EX_TOOLWINDOW) & ~WS_EX_APPWINDOW
    set_long(hwnd, GWL_EXSTYLE, new_style)
    user32.SetWindowPos(hwnd, 0, -32000, -32000, 1366, 900, SWP_FLAGS)
    if keep_rendered:
        user32.ShowWindow(hwnd, SW_SHOWNOACTIVATE)


def show_flow_window_normally(hwnd: int) -> None:
    """Kembalikan jendela Chrome FlowStudio ke style normal + tampilkan di layar (120,80) tanpa kill proses."""
    user32, get_long, set_long = _get_win32_style_funcs()
    GWL_EXSTYLE = -20
    WS_EX_TOOLWINDOW = 0x00000080
    WS_EX_APPWINDOW = 0x00040000
    SW_HIDE = 0
    SW_RESTORE = 9
    SWP_FLAGS = 0x0020 | 0x0004  # SWP_FRAMECHANGED | SWP_NOZORDER

    user32.ShowWindow(hwnd, SW_HIDE)
    ex_style = int(get_long(hwnd, GWL_EXSTYLE))
    new_style = (ex_style | WS_EX_APPWINDOW) & ~WS_EX_TOOLWINDOW
    set_long(hwnd, GWL_EXSTYLE, new_style)
    user32.SetWindowPos(hwnd, 0, 120, 80, 1280, 820, SWP_FLAGS)
    user32.ShowWindow(hwnd, SW_RESTORE)
    try:
        user32.SetForegroundWindow(hwnd)
    except Exception:
        pass


def set_flow_chrome_window_visibility(show: bool, wait_sec: float = 0.0) -> bool:
    """Tampilkan atau sembunyikan total (desktop + Alt+Tab + taskbar) jendela Chrome FlowStudio tanpa kill proses."""
    global BROWSER_STATE
    try:
        matched_hwnds = _find_flow_chrome_hwnds(wait_sec=wait_sec)
        if not matched_hwnds:
            return False

        keep_rendered = ACTIVE_JOB is not None
        for hwnd in matched_hwnds:
            if show:
                show_flow_window_normally(hwnd)
            else:
                hide_flow_window_completely(hwnd, keep_rendered=keep_rendered)

        BROWSER_STATE = "visible_manual" if show else "headless_running"
        print(
            f"[*] Jendela Chrome FlowStudio {'ditampilkan normal (120,80)' if show else 'disembunyikan total dari taskbar & Alt+Tab'} "
            f"({len(matched_hwnds)} hwnd, tanpa menutup proses)."
        )
        return True
    except Exception as exc:
        print(f"[!] Gagal ubah visibilitas jendela Chrome FlowStudio: {exc}")
        return False


def ensure_flow_chrome_running(force_visible: bool | None = None) -> str:
    """
    Memastikan Chrome dengan profil C:\\FlowStudio berjalan di port 9223.
    Menggunakan Hidden Native Chrome (non-headless + Win32 WS_EX_TOOLWINDOW off-screen) agar lolos WebGL/sesi Gemini & Flow.
    """
    global BROWSER_STATE, LAST_ACTIVITY_TS, CHROME_PROC
    port = CONFIG["cdp_port"]
    cdp_url = f"http://127.0.0.1:{port}"
    use_offscreen = (not force_visible) if force_visible is not None else HEADLESS_MODE
    desired_state = "headless_running" if use_offscreen else "visible_manual"
    LAST_ACTIVITY_TS = time.time()

    if is_port_open("127.0.0.1", port):
        if force_visible is True:
            set_flow_chrome_window_visibility(True)
        elif force_visible is False:
            set_flow_chrome_window_visibility(False)
        elif BROWSER_STATE == "stopped":
            BROWSER_STATE = desired_state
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

    args = [
        chrome_exe,
        f"--remote-debugging-port={port}",
        f"--user-data-dir={profile_dir}",
        "--no-first-run",
        "--no-default-browser-check",
    ]
    startupinfo = None
    if use_offscreen:
        args.extend(["--window-position=-32000,-32000", "--window-size=1366,900"])
        try:
            startupinfo = subprocess.STARTUPINFO()
            startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            startupinfo.wShowWindow = 7  # SW_SHOWMINNOACTIVE
        except Exception:
            startupinfo = None
    else:
        args.extend(["--new-window", "--window-position=120,80", "--window-size=1280,820"])
    args.append(CONFIG["gemini_url"])

    print(
        f"[*] Membuka Chrome Native profil '{profile_dir}' "
        f"({'off-screen tersembunyi' if use_offscreen else 'terlihat'}) pada CDP port {port}..."
    )
    CHROME_PROC = subprocess.Popen(
        args,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        startupinfo=startupinfo,
    )

    for _ in range(25):
        if is_port_open("127.0.0.1", port):
            time.sleep(1.5)
            BROWSER_STATE = desired_state
            if use_offscreen:
                set_flow_chrome_window_visibility(False, wait_sec=8.0)
            return cdp_url
        time.sleep(0.5)

    raise RuntimeError(f"Gagal membuka Chrome FlowStudio CDP di port {port}.")


async def connect_flowstudio_cdp_stealth(
    cdp_url: str,
    silent: bool = False,
    prefer_url_substr: str = "",
):
    """Hubungkan klien CDP ke Chrome FlowStudio :9223 memakai Patchright (anti-detect Runtime.enable)."""
    pw = await _stealth_async_playwright().start()
    try:
        browser = await pw.chromium.connect_over_cdp(cdp_url)
        context = browser.contexts[0] if browser.contexts else await browser.new_context()
        pages = list(context.pages)
        page = None
        if prefer_url_substr:
            for p in reversed(pages):
                if prefer_url_substr in (p.url or ""):
                    page = p
                    break
            if page is None and "gemini.google.com" in prefer_url_substr:
                for p in reversed(pages):
                    if "gemini.google.com" in (p.url or ""):
                        page = p
                        break
        if page is None:
            page = pages[-1] if pages else await context.new_page()
        if not silent:
            engine_label = "Patchright (anti-detect)" if CDP_ENGINE == "patchright" else "Playwright (fallback)"
            print(f"[*] [CDP Stealth] Terhubung ke Chrome FlowStudio :{CONFIG['cdp_port']} menggunakan {engine_label}.")
        return pw, browser, page
    except Exception:
        try:
            await pw.stop()
        except Exception:
            pass
        raise


async def detach_flowstudio_cdp_stealth(pw, browser) -> None:
    """Lepaskan klien CDP secara bersih tanpa menutup proses Chrome FlowStudio :9223."""
    if browser is not None:
        try:
            await browser.close()
        except Exception:
            pass
    if pw is not None:
        try:
            await pw.stop()
        except Exception:
            pass


async def run_gemini_with_stealth_cdp(
    cdp_url: str,
    start_url: str,
    page_action,
    timeout_ms: int = 60000,
) -> None:
    """Jalankan aksi halaman Gemini Web memakai Patchright CDP stealth dan detach bersih saat selesai."""
    pw, browser, page = await connect_flowstudio_cdp_stealth(
        cdp_url,
        silent=False,
        prefer_url_substr="gemini.google.com",
    )
    cdp_ctx: dict[str, Any] = {"pw": pw, "browser": browser, "page": page, "cdp_url": cdp_url}
    setattr(page, "_stealth_cdp_ctx", cdp_ctx)
    try:
        await page.goto(start_url, wait_until="domcontentloaded", timeout=timeout_ms)
        await page_action(page)
    finally:
        await detach_flowstudio_cdp_stealth(cdp_ctx.get("pw"), cdp_ctx.get("browser"))
        cdp_ctx["pw"] = None
        cdp_ctx["browser"] = None
        cdp_ctx["page"] = None


async def run_flow_with_stealth_cdp(
    cdp_url: str,
    start_url: str,
    page_action,
    timeout_ms: int = 60000,
) -> None:
    """Jalankan aksi halaman Google Flow memakai Patchright CDP stealth dan detach bersih saat selesai."""
    pw, browser, page = await connect_flowstudio_cdp_stealth(
        cdp_url,
        silent=False,
        prefer_url_substr="flow.google.com",
    )
    cdp_ctx: dict[str, Any] = {"pw": pw, "browser": browser, "page": page, "cdp_url": cdp_url}
    setattr(page, "_stealth_cdp_ctx", cdp_ctx)
    try:
        await page.goto(start_url, wait_until="domcontentloaded", timeout=timeout_ms)
        await page_action(page)
    finally:
        await detach_flowstudio_cdp_stealth(cdp_ctx.get("pw"), cdp_ctx.get("browser"))
        cdp_ctx["pw"] = None
        cdp_ctx["browser"] = None
        cdp_ctx["page"] = None


# ==============================================================================
# SELF-HEALING AUTO-INSPECT & AUTO-RESOLVE DOM ENGINE
# ==============================================================================
HEALED_SELECTORS_FILE = Path(__file__).resolve().parent / "logs" / "flow_healed_selectors.json"
_HEALED_SELECTORS_CACHE: dict[str, str] | None = None
_SESSION_HEALED_USED: list[str] = []


def _load_healed_selectors() -> dict[str, str]:
    global _HEALED_SELECTORS_CACHE
    if _HEALED_SELECTORS_CACHE is not None:
        return _HEALED_SELECTORS_CACHE
    try:
        if HEALED_SELECTORS_FILE.exists():
            data = json.loads(HEALED_SELECTORS_FILE.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                _HEALED_SELECTORS_CACHE = {str(k): str(v) for k, v in data.items() if k and v}
                return _HEALED_SELECTORS_CACHE
    except Exception:
        pass
    _HEALED_SELECTORS_CACHE = {}
    return _HEALED_SELECTORS_CACHE


def get_self_heal_stats() -> dict[str, Any]:
    cache = _load_healed_selectors()
    last_healed_at = ""
    try:
        if HEALED_SELECTORS_FILE.exists():
            last_healed_at = datetime.fromtimestamp(HEALED_SELECTORS_FILE.stat().st_mtime).isoformat()
    except Exception:
        pass
    return {
        "cached_selectors_count": len(cache),
        "last_healed_at": last_healed_at,
    }


def _save_healed_selector(action_key: str, selector: str) -> None:
    if not action_key or not selector:
        return
    if action_key not in _SESSION_HEALED_USED:
        _SESSION_HEALED_USED.append(action_key)
    cache = _load_healed_selectors()
    if cache.get(action_key) == selector:
        return
    cache[action_key] = selector
    try:
        HEALED_SELECTORS_FILE.parent.mkdir(parents=True, exist_ok=True)
        HEALED_SELECTORS_FILE.write_text(
            json.dumps(cache, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    except Exception as exc:
        print(f"[*] [Self-Heal] Gagal simpan {HEALED_SELECTORS_FILE.name}: {exc}")


async def ensure_live_stealth_page(
    page,
    fallback_url: str,
    prefer_url_substr: str = "gemini.google.com",
):
    """Pastikan handle `page` masih hidup (tidak TargetClosedError setelah Smart Pause / detach CDP)."""
    cdp_ctx = getattr(page, "_stealth_cdp_ctx", None) if page is not None else None
    if isinstance(cdp_ctx, dict):
        ctx_page = cdp_ctx.get("page")
        if ctx_page is not None:
            try:
                if not ctx_page.is_closed():
                    return ctx_page
            except Exception:
                pass
    if page is not None:
        try:
            if not page.is_closed():
                if isinstance(cdp_ctx, dict):
                    cdp_ctx["page"] = page
                return page
        except Exception:
            pass

    cdp_url_local = (cdp_ctx or {}).get("cdp_url") if isinstance(cdp_ctx, dict) else f"http://127.0.0.1:{CONFIG['cdp_port']}"
    print(f"[*] [Self-Heal] Handle halaman tertutup/terlepas — menyambung ulang CDP ke {prefer_url_substr}...")
    if isinstance(cdp_ctx, dict):
        await detach_flowstudio_cdp_stealth(cdp_ctx.get("pw"), cdp_ctx.get("browser"))
    new_pw, new_browser, new_page = await connect_flowstudio_cdp_stealth(
        cdp_url_local,
        silent=True,
        prefer_url_substr=prefer_url_substr,
    )
    if isinstance(cdp_ctx, dict):
        cdp_ctx["pw"] = new_pw
        cdp_ctx["browser"] = new_browser
        cdp_ctx["page"] = new_page
        setattr(new_page, "_stealth_cdp_ctx", cdp_ctx)
    if fallback_url and (not new_page.url or new_page.url.startswith("about:")):
        try:
            await new_page.goto(fallback_url, wait_until="domcontentloaded", timeout=30000)
        except Exception:
            pass
    print(f"[+] [Self-Heal] Koneksi tab CDP dipulihkan otomatis -> {new_page.url}")
    return new_page


async def clear_blocking_overlay_if_needed(page, target_inside_overlay: bool = False) -> bool:
    """Bersihkan overlay backdrop Angular yang tidak sengaja memblokir klik target utama."""
    if target_inside_overlay:
        return False
    try:
        backdrop = page.locator(".cdk-overlay-backdrop.cdk-overlay-backdrop-showing").first
        if await backdrop.count() > 0 and await backdrop.is_visible():
            await page.keyboard.press("Escape")
            await page.wait_for_timeout(450)
            print("[*] [Self-Heal] Overlay backdrop penghalang dibersihkan otomatis (Escape).")
            return True
    except Exception:
        pass
    return False


async def auto_heal_find_and_click(
    page,
    action_key: str,
    default_selectors: list[str],
    semantic_hints: dict[str, Any],
    *,
    use_human_click: bool = True,
    allow_backdrop_clear: bool = True,
    pick_last: bool = False,
    min_score: int = 4,
    timeout_ms: int = 4000,
) -> bool:
    """Self-Healing Auto-Inspect & Auto-Click:
    1) Cek selector sembuh tersimpan (flow_healed_selectors.json)
    2) Cek default_selectors
    3) Bersihkan overlay backdrop penghalang bila perlu
    4) Panen DOM langsung (menembus shadowRoot, tanpa hash _ngcontent), skor semantik, klik, & simpan selector baru.
    """
    async def _try_selector(sel: str) -> bool:
        try:
            loc = page.locator(sel).last if pick_last else page.locator(sel).first
            if await loc.count() > 0 and await loc.is_visible():
                if use_human_click:
                    if await human_move_and_click(page, loc):
                        return True
                await loc.click(timeout=timeout_ms)
                return True
        except Exception:
            return False
        return False

    # 1. Coba selector sembuh yang sudah tersimpan sebelumnya
    healed_cache = _load_healed_selectors()
    cached_sel = healed_cache.get(action_key)
    if cached_sel and await _try_selector(cached_sel):
        if action_key not in _SESSION_HEALED_USED:
            _SESSION_HEALED_USED.append(action_key)
        return True

    # 2. Coba selector standar bawaan
    for sel in default_selectors:
        if sel and await _try_selector(sel):
            return True

    # 3. Bersihkan overlay penghalang lalu coba sekali lagi selector standar
    in_overlay = bool(semantic_hints.get("in_overlay", False))
    if allow_backdrop_clear and await clear_blocking_overlay_if_needed(page, target_inside_overlay=in_overlay):
        for sel in default_selectors:
            if sel and await _try_selector(sel):
                return True

    # 4. Live Deep-DOM Semantic Harvest (menembus shadowRoot) untuk menyembuhkan selector otomatis
    try:
        best = await page.evaluate(
            """(cfg) => {
                function queryAllDeep(root, sel, out = []) {
                    if (!root || !root.querySelectorAll) return out;
                    for (const el of root.querySelectorAll(sel)) out.push(el);
                    for (const el of root.querySelectorAll('*')) {
                        if (el.shadowRoot) queryAllDeep(el.shadowRoot, sel, out);
                    }
                    return out;
                }
                const targetSel = 'button, a, [role="button"], [role="menuitem"], [role="tab"], [role="radio"], [role="option"], gem-menu-item';
                const nodes = queryAllDeep(document, targetSel);
                const textKws = (cfg.text_keywords || []).map(s => s.toLowerCase());
                const ariaKws = (cfg.aria_keywords || []).map(s => s.toLowerCase());
                const testKws = (cfg.test_id_keywords || []).map(s => s.toLowerCase());
                const prefRoles = (cfg.roles || []).map(s => s.toLowerCase());
                const prefTags = (cfg.tags || []).map(s => s.toLowerCase());
                const exclKws = (cfg.exclude_keywords || []).map(s => s.toLowerCase());
                const wantOverlay = Boolean(cfg.in_overlay);
                const pickLast = Boolean(cfg.pick_last);
                const minScore = Number(cfg.min_score || 4);

                const scored = [];
                for (let idx = 0; idx < nodes.length; idx++) {
                    const el = nodes[idx];
                    const rect = el.getBoundingClientRect ? el.getBoundingClientRect() : null;
                    if (!rect || rect.width < 6 || rect.height < 6) continue;
                    const style = window.getComputedStyle ? window.getComputedStyle(el) : null;
                    if (style && (style.visibility === 'hidden' || style.display === 'none' || Number(style.opacity) === 0)) continue;
                    if (el.disabled || (el.getAttribute && el.getAttribute('aria-disabled') === 'true')) continue;

                    const tag = (el.tagName || '').toLowerCase();
                    const role = ((el.getAttribute && el.getAttribute('role')) || '').toLowerCase();
                    const aria = ((el.getAttribute && el.getAttribute('aria-label')) || '').trim();
                    const ariaLow = aria.toLowerCase();
                    const testId = ((el.getAttribute && el.getAttribute('data-test-id')) || '').trim();
                    const testLow = testId.toLowerCase();
                    const txt = (el.innerText || el.textContent || '').replace(/\\s+/g, ' ').trim();
                    const txtLow = txt.toLowerCase();
                    const combined = (txtLow + ' ' + ariaLow + ' ' + testLow).trim();

                    let disqualified = false;
                    for (const ex of exclKws) {
                        if (ex && combined.includes(ex)) { disqualified = true; break; }
                    }
                    if (disqualified) continue;

                    let score = 0;
                    for (const kw of testKws) {
                        if (testLow && testLow.includes(kw)) score += 7;
                    }
                    for (const kw of ariaKws) {
                        if (ariaLow === kw) score += 6;
                        else if (ariaLow && ariaLow.includes(kw)) score += 4;
                    }
                    for (const kw of textKws) {
                        if (txtLow === kw) score += 5;
                        else if (txtLow && txtLow.includes(kw) && txtLow.length <= 80) score += 3;
                    }
                    if (prefRoles.length && prefRoles.includes(role)) score += 2;
                    if (prefTags.length && prefTags.includes(tag)) score += 1;
                    if (wantOverlay && el.closest && el.closest('.cdk-overlay-container, [role="menu"], [role="dialog"]')) {
                        score += 3;
                    }
                    if (score < minScore) continue;

                    // Bangun selector semantik bersih (bebas hash _ngcontent)
                    let cleanSel = '';
                    const esc = (v) => String(v).replace(/\\\\/g, '\\\\\\\\').replace(/"/g, '\\\\"');
                    if (testId) {
                        cleanSel = `[data-test-id="${esc(testId)}"]`;
                    } else if (aria) {
                        cleanSel = `${tag}[aria-label="${esc(aria)}"]`;
                    } else if (txt && txt.length <= 40) {
                        cleanSel = `${tag}:has-text("${esc(txt)}")`;
                    }
                    scored.push({
                        idx,
                        score,
                        cleanSel,
                        cx: rect.left + rect.width / 2,
                        cy: rect.top + rect.height / 2,
                        tag,
                        aria: aria.slice(0, 60),
                        txt: txt.slice(0, 60),
                    });
                }
                if (!scored.length) return null;
                scored.sort((a, b) => {
                    if (b.score !== a.score) return b.score - a.score;
                    return pickLast ? (b.idx - a.idx) : (a.idx - b.idx);
                });
                return scored[0];
            }""",
            {
                "text_keywords": semantic_hints.get("text_keywords", []),
                "aria_keywords": semantic_hints.get("aria_keywords", []),
                "test_id_keywords": semantic_hints.get("test_id_keywords", []),
                "roles": semantic_hints.get("roles", []),
                "tags": semantic_hints.get("tags", []),
                "exclude_keywords": semantic_hints.get("exclude_keywords", []),
                "in_overlay": in_overlay,
                "pick_last": pick_last,
                "min_score": min_score,
            },
        )
        if isinstance(best, dict):
            healed_sel = str(best.get("cleanSel") or "").strip()
            clicked = False
            if healed_sel:
                clicked = await _try_selector(healed_sel)
            if not clicked and best.get("cx") and best.get("cy"):
                try:
                    await page.mouse.move(float(best["cx"]), float(best["cy"]), steps=random.randint(6, 12))
                    await asyncio.sleep(random.uniform(0.08, 0.18))
                    await page.mouse.click(float(best["cx"]), float(best["cy"]))
                    clicked = True
                except Exception:
                    clicked = False
            if clicked:
                if healed_sel:
                    _save_healed_selector(action_key, healed_sel)
                print(
                    f"[+] [Self-Heal] Selector '{action_key}' sembuh otomatis -> "
                    f"{healed_sel or '(koordinat DOM)'} (skor={best.get('score')}, text='{best.get('txt') or best.get('aria')}')."
                )
                return True
    except Exception as exc_heal:
        print(f"[*] [Self-Heal] Auto-inspect '{action_key}' gagal: {exc_heal}")
    return False


async def capture_flow_screenshot() -> bytes | None:
    port = CONFIG["cdp_port"]
    if not is_port_open("127.0.0.1", port):
        return None
    cdp_url = f"http://127.0.0.1:{port}"
    shot: bytes | None = None
    pw = None
    browser = None
    try:
        pw, browser, page = await connect_flowstudio_cdp_stealth(cdp_url, silent=True)
        shot = await page.screenshot(type="png", full_page=False)
    except Exception as exc:
        print(f"[!] Gagal ambil screenshot FlowStudio: {exc}")
    finally:
        await detach_flowstudio_cdp_stealth(pw, browser)
    return shot


async def idle_flow_chrome_reaper() -> None:
    """Tutup Chrome headless FlowStudio jika idle > 5 menit dan tidak butuh aksi manual."""
    while True:
        await asyncio.sleep(30)
        if (
            BROWSER_STATE == "headless_running"
            and ACTIVE_JOB is None
            and not NEEDS_MANUAL_ACTION
            and LAST_ACTIVITY_TS > 0
            and (time.time() - LAST_ACTIVITY_TS) > IDLE_CLOSE_SEC
        ):
            close_flow_chrome(f"idle > {IDLE_CLOSE_SEC // 60} menit")


# ==============================================================================
# KONEKTOR SUPABASE BRIDGE
# ==============================================================================
def upload_file_to_supabase_storage(local_path: Path, storage_rel_path: str) -> str:
    """Unggah file lokal ke Supabase Storage bucket 'project-assets' dan kembalikan public URL."""
    key = CONFIG["supabase_key"]
    if not key:
        print(f"[!] [Storage] GAGAL upload {storage_rel_path}: SUPABASE_SERVICE_ROLE_KEY / key belum di-set.")
        return ""
    if not local_path or not local_path.exists() or local_path.stat().st_size < 1000:
        print(f"[*] [Storage] Lewati upload {storage_rel_path}: file lokal tidak ada atau < 1 KB.")
        return ""

    clean_rel = storage_rel_path.lstrip("/")
    upload_url = f"{CONFIG['supabase_url']}/storage/v1/object/project-assets/{clean_rel}"
    public_url = f"{CONFIG['supabase_url']}/storage/v1/object/public/project-assets/{clean_rel}"
    content_type = mimetypes.guess_type(str(local_path))[0] or (
        "video/mp4" if local_path.suffix.lower() == ".mp4" else "image/png"
    )
    file_bytes = local_path.read_bytes()
    print(f"[*] [Storage] Mengunggah {local_path.name} ({len(file_bytes)} bytes) ke project-assets/{clean_rel}...")

    headers = {
        "apikey": key,
        "Content-Type": content_type,
        "x-upsert": "true",
    }
    if not key.startswith("sb_secret_"):
        headers["Authorization"] = f"Bearer {key}"

    try:
        req = Request(upload_url, data=file_bytes, headers=headers, method="POST")
        with urlopen(req, timeout=120) as resp:
            if 200 <= resp.status < 300:
                print(f"[+] [Storage] SUKSES upload {local_path.name} -> {public_url}")
                return public_url
            print(f"[!] [Storage] GAGAL upload {clean_rel}: HTTP {resp.status}")
    except HTTPError as err:
        err_txt = err.read().decode("utf-8", errors="replace")
        print(f"[!] [Storage] GAGAL HTTP {err.code} upload {clean_rel}: {err_txt[:180]}")
    except Exception as exc:
        print(f"[!] [Storage] GAGAL Error upload {clean_rel}: {exc}")
    return ""


def sync_project_assets_to_storage(
    clean_tid: str,
    char_path: Path | None = None,
    env_path: Path | None = None,
    prod_set_path: Path | None = None,
    sb_path: Path | None = None,
    ff_path: Path | None = None,
    vid_path: Path | None = None,
    audit_grid_path: Path | None = None,
    extra_char_paths: list[Path] | None = None,
    extra_first_frame_paths: list[Path] | None = None,
    existing_urls: dict[str, str] | None = None,
) -> dict[str, str]:
    """Unggah aset proyek yang belum ada di cache existing_urls ke bucket 'project-assets/<TASK_ID>/'."""
    mapping: list[tuple[str, Path | None, str]] = [
        ("character", char_path, char_path.name if char_path else "character_set.png"),
        ("environment", env_path, env_path.name if env_path else "environment_set.png"),
        ("product_set", prod_set_path, "01_product_set.png"),
        ("storyboard", sb_path, "02_storyboard.png"),
        ("first_frame", ff_path, "03_first_frame.png"),
        ("video", vid_path, "04_video.mp4"),
        ("audit_frames", audit_grid_path, "05_video_audit_frames.png"),
    ]
    if extra_char_paths:
        for idx, extra_cp in enumerate(extra_char_paths, start=2):
            if extra_cp and extra_cp != char_path:
                mapping.append((f"character_{idx}", extra_cp, extra_cp.name))
    if extra_first_frame_paths:
        for idx, extra_ff in enumerate(extra_first_frame_paths, start=1):
            if extra_ff and extra_ff.exists():
                mapping.append((f"first_frame_s{idx}", extra_ff, extra_ff.name))
    urls: dict[str, str] = dict(existing_urls or {})
    for key_name, path_obj, fname in mapping:
        if urls.get(key_name):
            continue
        if path_obj and path_obj.exists() and path_obj.stat().st_size > 1000:
            pub = upload_file_to_supabase_storage(path_obj, f"{clean_tid}/{fname}")
            if pub:
                urls[key_name] = pub
    return urls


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


def _clean_text_for_still_first_frame(raw_text: str) -> str:
    """Bersihkan instruksi storyboard, narasi teks, dan pergerakan kamera agar murni untuk 1 foto diam Scene 1."""
    txt = (raw_text or "").strip()
    if not txt:
        return ""
    # Hapus kalimat pembuka pembuat storyboard sheet / grid
    txt = re.sub(
        r"(?i)create\s+a[^.\n]*?storyboard(?:\s+sheet|\s+grid)?[^.\n]*\.?",
        "",
        txt,
    )
    # Ganti frasa multi-frame menjadi single still
    txt = re.sub(r"(?i)\bmain\s+subject\s+in\s+every\s+frame\s*:", "Main subject:", txt)
    txt = re.sub(r"(?i)\bproduct\s+in\s+every\s+frame\s*:", "Product:", txt)
    txt = re.sub(r"(?i)\benvironment\s+in\s+every\s+frame\s*:", "Environment:", txt)
    txt = re.sub(r"(?i)\bin\s+every\s+frame\b", "in this single frame", txt)
    # Hapus frasa "11-panel" / "reference sheet" agar Gemini tidak terpicu membuat lembar referensi 16:9 landscape
    txt = re.sub(
        r"(?i)\b(?:the\s+three\s+|three\s+|3\s+)?11[- ]?panel\s+(?:design\s+)?reference\s+sheets?\b",
        "the attached visual reference photos",
        txt,
    )
    txt = re.sub(r"(?i)\b11[- ]?panel\b", "", txt)
    txt = re.sub(r"(?i)\b(?:character|environment|product)[- ]set\b", "attached photo", txt)
    txt = re.sub(r"(?i)\breference\s+sheets?\b", "attached reference photos", txt)
    txt = re.sub(r"(?i)\b(?:design|turnaround)\s+sheets?\b", "reference photo", txt)
    # Hapus baris/klausa NARASI, VO, teks layar, dan split-layout textbox
    txt = re.sub(r'(?im)(?:^|\s|\|)\s*(?:NARASI|VO|VOICE[- ]?OVER|TEKS\s+LAYAR|ON[- ]SCREEN\s+TEXT)\s*:\s*"[^"]*"', "", txt)
    txt = re.sub(r"(?im)^\s*(?:NARASI|VO|VOICE[- ]?OVER|TEKS\s+LAYAR|ON[- ]SCREEN\s+TEXT)\s*:[^\n]*$", "", txt)
    txt = re.sub(r"(?i)\b(?:75%\s*/\s*25%|split[- ]?layout|narration\s+textbox|timestamp\s+badge|clean\s+white\s+narration\s+box)\b[^.\n]*\.?", "", txt)
    # Hapus instruksi gerak kamera (Camera: slow push-in, pan, tilt, zoom, dolly, tracking)
    txt = re.sub(
        r"(?i)\bcamera\s*:\s*[^.\n;]*(?:push[- ]?in|pull[- ]?back|pan(?:s|ning)?|tilt(?:s|ing)?|zoom(?:s|ing)?|track(?:s|ing)?|dolly|orbit|crane|handheld\s+move)[^.\n;]*[.;]?",
        "",
        txt,
    )
    txt = re.sub(
        r"(?i)\b(?:slow|smooth|subtle|gentle|dynamic)\s+(?:push[- ]?in|pull[- ]?back|zoom[- ]?in|zoom[- ]?out|pan|tilt|tracking\s+shot|camera\s+movement)\b",
        "static framed shot",
        txt,
    )
    txt = re.sub(r"[ \t]{2,}", " ", txt)
    txt = re.sub(r"\n{3,}", "\n\n", txt)
    return txt.strip()


def build_clean_first_frame_prompt(storyboard_prompt: str, mode: str) -> str:
    """Susun prompt bersih tanpa terpotong khusus 1 foto diam vertikal 9:16 untuk Scene 1."""
    sb = (storyboard_prompt or "").strip()
    if not sb:
        return ""

    # Ambil deskripsi header sebelum daftar adegan bernomor (1. [00:00...]) tanpa slicing tengah kalimat
    first_scene_pos = re.search(r"(?:^|\n)\s*(?:1\.(?=\s)|(?:panel|frame|scene)\s*1\b)", sb, flags=re.IGNORECASE)
    header_raw = sb[: first_scene_pos.start()].strip() if first_scene_pos else ""
    header_clean = _clean_text_for_still_first_frame(header_raw)

    # Ambil blok Scene 1 utuh (sampai sebelum Scene 2 / Panel 2 / Frame 2)
    scene1_block = ""
    if first_scene_pos:
        rest = sb[first_scene_pos.start() :].strip()
        next_scene = re.search(r"\n\s*(?:2\.(?=\s)|(?:panel|frame|scene)\s*2\b)", rest, flags=re.IGNORECASE)
        scene1_raw = rest[: next_scene.start()].strip() if next_scene else rest.splitlines()[0].strip()
        scene1_block = _clean_text_for_still_first_frame(scene1_raw)
    if not scene1_block:
        scene1_block = (
            f"Opening hook still frame, {ANIMATION_STYLE_PROMPT}."
            if mode == "animation"
            else "Opening hook still frame, natural vertical 9:16 candid shot."
        )

    details_part = f"\nVisual Subject & Setting Details:\n{header_clean}" if header_clean else ""

    if mode == "animation":
        return (
            "Using the attached images strictly as visual identity references (exact same 3D character(s) and exact same 3D world/lighting), "
            f"generate ONE SINGLE VERTICAL 9:16 PORTRAIT still frame (height strictly greater than width, taller than wide) in {ANIMATION_STYLE_PROMPT}. "
            "Strict output constraints: SINGLE full-bleed vertical 9:16 portrait image only, NOT landscape 16:9, NOT a multi-panel layout, NOT a grid, NOT a storyboard, NOT a collage, "
            "NO text overlay, NO captions, NO narration box, NO borders, NO split screen.\n"
            f"Scene 1 Still Composition: {adapt_prompt_for_project_type(scene1_block, 'animation')}"
            f"{adapt_prompt_for_project_type(details_part, 'animation')}"
        )
    if mode == "short":
        return (
            "Using the attached images strictly as visual identity references (exact same cast members and exact same home room/lighting), "
            "generate ONE SINGLE VERTICAL 9:16 PORTRAIT raw iPhone 18 Pro still photograph (height strictly greater than width, taller than wide). "
            "Strict output constraints: SINGLE full-bleed vertical 9:16 portrait photograph only, NOT landscape 16:9, NOT a multi-panel layout, NOT a grid, NOT a storyboard, NOT a collage, "
            "NO text overlay, NO captions, NO narration box, NO borders, NO split screen.\n"
            f"Scene 1 Still Composition: {scene1_block}"
            f"{details_part}"
        )
    affiliate_scene1 = sanitize_affiliate_organic_prompt(scene1_block)
    affiliate_details = f"\nScene & Subject Details:\n{sanitize_affiliate_organic_prompt(header_clean)}" if header_clean else ""
    return (
        f"{AFFILIATE_FF_V2_PREFIX} "
        "Match the attached product photo with 100% accuracy in shape, motif, color, and material texture. "
        "Follow the exact opening pose, framing, and camera angle described below (do NOT default to mirror selfie unless explicitly requested).\n"
        f"Optics & Lighting: {AFFILIATE_V2_OPTICS_PROMPT}.\n"
        f"Opening Frame Composition: {affiliate_scene1}"
        f"{affiliate_details}"
    )


def build_v2_direct_first_frame_prompt(
    bagian_2b_raw: str,
    mode: str = "affiliate",
    char_inline_desc: str = "",
    env_inline_desc: str = "",
) -> str:
    """Bangun prompt 03_first_frame.png langsung & utuh dari BAGIAN 2B tanpa mencampur storyboard atau memotong kalimat."""
    core = re.sub(r"^```(?:text|prompt|markdown)?\s*", "", (bagian_2b_raw or "").strip(), flags=re.IGNORECASE)
    core = re.sub(r"\s*```$", "", core).strip()
    if not core:
        return ""
    if mode != "affiliate":
        return adapt_prompt_for_project_type(core, mode)

    clean_core = sanitize_affiliate_organic_prompt(core)
    extra_context: list[str] = []
    if char_inline_desc and char_inline_desc.lower() not in clean_core.lower():
        extra_context.append(f"Subject context: {sanitize_affiliate_organic_prompt(char_inline_desc)}")
    if env_inline_desc and env_inline_desc.lower() not in clean_core.lower():
        extra_context.append(f"Indonesian room/location context: {sanitize_affiliate_organic_prompt(env_inline_desc)}")
    context_str = ("\n" + "\n".join(extra_context)) if extra_context else ""

    low_core = clean_core.lower()
    prefix = "" if "generate a single clean vertical 9:16" in low_core else f"{AFFILIATE_FF_V2_PREFIX}\n"
    optics = (
        ""
        if ("26mm phone camera deep focus" in low_core or "no dslr bokeh" in low_core)
        else f"\nOptics & Texture Lock: {AFFILIATE_V2_OPTICS_PROMPT}."
    )
    prod_lock = (
        ""
        if "attached product" in low_core
        else "\nProduct Accuracy: Keep 100% exact product shape, color, pattern, and material from the attached raw product photo."
    )
    return f"{prefix}{clean_core}{context_str}{prod_lock}{optics}".strip()


def _strip_single_code_fence(section_text: str) -> str:
    """Ambil isi bersih dari sebuah bagian teks; jika dibungkus 1 blok ```...```, buka pagarnya tanpa memotong isi."""
    s = (section_text or "").strip()
    if not s:
        return ""
    s = re.sub(r"(?:\n\s*---+\s*)+\Z", "", s).strip()
    fenced = re.findall(r"```(?:text|prompt|markdown)?\s*([\s\S]*?)```", s, flags=re.IGNORECASE)
    if len(fenced) == 1:
        return fenced[0].strip()
    s = re.sub(r"^```(?:text|prompt|markdown)?\s*", "", s, flags=re.IGNORECASE)
    s = re.sub(r"\s*```$", "", s)
    return s.strip()


def classify_affiliate_character_spec(char_spec: str) -> tuple[str, str]:
    """Kembalikan (mode_karakter, deskripsi_teks).
    mode_karakter: 'hands_only' | 'candid_auto' | 'new_sheet' | 'stock_file' | 'none'
    """
    raw = (char_spec or "").strip()
    if not raw:
        return ("candid_auto", "")
    up = raw.upper()
    if up.startswith("HANDS_ONLY"):
        desc = raw.split(":", 1)[1].strip() if ":" in raw else "Natural Indonesian hands POV interacting directly with the product"
        return ("hands_only", desc)
    if up.startswith("CANDID_AUTO"):
        desc = raw.split(":", 1)[1].strip() if ":" in raw else ""
        return ("candid_auto", desc)
    if up.startswith("NEW:"):
        return ("new_sheet", raw.split(":", 1)[1].strip())
    return ("stock_file", raw)


def classify_affiliate_environment_spec(env_spec: str) -> tuple[str, str]:
    """Kembalikan (mode_environment, deskripsi_teks).
    mode_environment: 'text_concrete' | 'new_sheet' | 'stock_file'
    """
    raw = (env_spec or "").strip()
    if not raw:
        return ("text_concrete", "")
    up = raw.upper()
    if up.startswith("TEXT_CONCRETE"):
        desc = raw.split(":", 1)[1].strip() if ":" in raw else ""
        return ("text_concrete", desc)
    if up.startswith("NEW:"):
        return ("new_sheet", raw.split(":", 1)[1].strip())
    return ("stock_file", raw)


def extract_prompts_from_draft(raw_draft: str, project_type: str = "affiliate") -> dict[str, str]:
    text = raw_draft or ""
    mode = normalize_project_type(project_type, text)

    # 1) Prioritaskan ekstraksi berbasis header eksplisit BAGIAN 2A / 2, BAGIAN 2B, dan BAGIAN 3 agar tidak tertukar
    storyboard_prompt = ""
    bagian_2b_prompt = ""
    flow_prompt = ""

    m_sb = re.search(
        r"(?:^|\n)\s*(?:#+\s*)?(?:[-*]\s*)?(?:\*{1,3})?(?:BAGIAN\s*2\s*A\b[^\n]*|BAGIAN\s*2\b(?!\s*B\b)[^\n]*|PROMPT\s+(?:GEMINI\s+)?STORYBOARD\b[^\n]*)\n([\s\S]+?)(?=(?:\n\s*(?:#+\s*)?(?:[-*]\s*)?(?:\*{1,3})?(?:BAGIAN\s*2\s*B\b|PROMPT\s+(?:GEMINI\s+)?FIRST\s+FRAME\b|BAGIAN\s*3\b|PROMPT\s+GOOGLE\s+FLOW\b|Mohon\s+audit|Catatan\s+untuk\s+QA))|\Z)",
        text,
        flags=re.IGNORECASE,
    )
    if m_sb:
        storyboard_prompt = _strip_single_code_fence(m_sb.group(1))

    m_2b = re.search(
        r"(?:^|\n)\s*(?:#+\s*)?(?:[-*]\s*)?(?:\*{1,3})?(?:BAGIAN\s*2\s*B\b[^\n]*|PROMPT\s+(?:GEMINI\s+)?FIRST\s+FRAME\b[^\n]*)\n([\s\S]+?)(?=(?:\n\s*(?:#+\s*)?(?:[-*]\s*)?(?:\*{1,3})?(?:BAGIAN\s*3\b|PROMPT\s+GOOGLE\s+FLOW\b|BAGIAN\s*4\b|CAPTION\s*(?:&|DAN)?\s*HASHTAG|Mohon\s+audit|Catatan\s+untuk\s+QA))|\Z)",
        text,
        flags=re.IGNORECASE,
    )
    if m_2b:
        bagian_2b_prompt = _strip_single_code_fence(m_2b.group(1))

    m_fl = re.search(
        r"(?:^|\n)\s*(?:#+\s*)?(?:[-*]\s*)?(?:\*{1,3})?(?:BAGIAN\s*3\b[^\n]*|PROMPT\s+GOOGLE\s+FLOW\b[^\n]*)\n([\s\S]+?)(?=(?:\n\s*(?:#+\s*)?(?:[-*]\s*)?(?:\*{1,3})?(?:BAGIAN\s*4\b|CAPTION\s*(?:&|DAN)?\s*HASHTAG|Mohon\s+audit|Catatan\s+untuk\s+QA))|\Z)",
        text,
        flags=re.IGNORECASE,
    )
    if m_fl:
        flow_prompt = _strip_single_code_fence(m_fl.group(1))

    # 2) Fallback code blocks untuk format draf lama yang belum memakai header BAGIAN 2 / 2B / 3
    code_blocks = re.findall(r"```(?:text|prompt|markdown)?\s*([\s\S]*?)```", text, flags=re.IGNORECASE)
    for blk in code_blocks:
        clean = blk.strip()
        up_blk = clean.upper()
        if not flow_prompt and (
            "FLOW MODE:" in up_blk
            or "TIMELINE:" in up_blk
            or "CHARACTER LOCK:" in up_blk
            or "ONE-MOMENT" in up_blk
            or "CLIP PART 1" in up_blk
            or re.search(r"(?:^|\n)\s*AUDIO(?:\s+LOCK)?\s*:", clean, flags=re.IGNORECASE)
        ):
            flow_prompt = clean
        elif not bagian_2b_prompt and (
            "SINGLE CLEAN VERTICAL 9:16" in up_blk
            or "NOT A STORYBOARD" in up_blk
            or "FIRST FRAME" in up_blk and "PANEL 2" not in up_blk and "00:05" not in up_blk
        ):
            bagian_2b_prompt = clean
        elif not storyboard_prompt and ("storyboard" in clean.lower() or "panel" in clean.lower() or "00:00" in clean):
            storyboard_prompt = clean

    if not storyboard_prompt and len(code_blocks) >= 1 and code_blocks[0].strip() != bagian_2b_prompt:
        storyboard_prompt = code_blocks[0].strip()
    if not flow_prompt:
        if len(code_blocks) >= 3:
            flow_prompt = code_blocks[2].strip()
        elif len(code_blocks) == 2 and not bagian_2b_prompt:
            flow_prompt = code_blocks[1].strip()

    char_matches = re.findall(
        r"(?:^|\n)\s*[-*]?\s*(?:\*\*)?(?:CHARACTER|CAST)(?:\*\*)?\s*:\s*([^\n]+)",
        text,
        flags=re.IGNORECASE,
    )
    char_spec_joined = ", ".join(m.strip().strip("*") for m in char_matches if m.strip())
    env_match = re.search(
        r"(?:^|\n)\s*[-*]?\s*(?:\*\*)?ENVIRONMENT(?:\*\*)?\s*:\s*([^\n]+)",
        text,
        flags=re.IGNORECASE,
    )
    env_spec_val = env_match.group(1).strip().strip("*") if env_match else ""
    prod_match = re.search(
        r"(?:^|\n)\s*[-*]?\s*(?:\*\*)?(?:PRODUCT|Produk|Endorse)(?:\*\*)?\s*:\s*([^\n]+)",
        text,
        flags=re.IGNORECASE,
    )
    fmt_audio_match = re.search(
        r"(?:^|\n)\s*[-*]?\s*(?:\*\*)?FORMAT_AUDIO(?:\*\*)?\s*:\s*([^\n]+)",
        text,
        flags=re.IGNORECASE,
    )
    format_audio = normalize_format_audio(
        fmt_audio_match.group(1).strip().strip("*`") if fmt_audio_match else "",
        char_spec=char_spec_joined,
    )

    char_mode, char_inline_desc = classify_affiliate_character_spec(char_spec_joined)
    env_mode, env_inline_desc = classify_affiliate_environment_spec(env_spec_val)

    if bagian_2b_prompt:
        first_frame_prompt = build_v2_direct_first_frame_prompt(
            bagian_2b_prompt,
            mode=mode,
            char_inline_desc=char_inline_desc if char_mode in ("hands_only", "candid_auto") else "",
            env_inline_desc=env_inline_desc if env_mode == "text_concrete" else "",
        )
    elif storyboard_prompt:
        first_frame_prompt = build_clean_first_frame_prompt(storyboard_prompt, mode)
    else:
        first_frame_prompt = ""

    # 3) Multi-Shot Parser (1-4 Scene First Frames, 1-4 Scene Flow Prompts, DURASI_MODE, VOICE_GENDER, VO Segments)
    scene_ff_raw_matches = re.findall(
        r"(?:^|\n)\s*(?:#+\s*)?(?:[-*]\s*)?(?:\*{1,3})?\[?SCENE\s*([1-4])\s*[-—: ]*FIRST\s*FRAME[^\n\]]*\]?(?:\*{1,3})?\s*:?\s*\n([\s\S]+?)(?=(?:\n\s*(?:#+\s*)?(?:[-*]\s*)?(?:\*{1,3})?(?:\[?SCENE\s*[1-4]\b|BAGIAN\s*3\b|PROMPT\s+GOOGLE\s+FLOW\b|BAGIAN\s*4\b|CAPTION\s*(?:&|DAN)?\s*HASHTAG|Mohon\s+audit|Catatan\s+untuk\s+QA))|\Z)",
        text,
        flags=re.IGNORECASE,
    )
    scene_first_frames: list[str] = []
    if scene_ff_raw_matches:
        seen_sff: dict[int, str] = {}
        for s_idx_str, s_body in scene_ff_raw_matches:
            s_idx = int(s_idx_str)
            cleaned_s = _strip_single_code_fence(s_body)
            if cleaned_s and s_idx not in seen_sff:
                seen_sff[s_idx] = build_v2_direct_first_frame_prompt(
                    cleaned_s,
                    mode=mode,
                    char_inline_desc=char_inline_desc if char_mode in ("hands_only", "candid_auto") else "",
                    env_inline_desc=env_inline_desc if env_mode == "text_concrete" else "",
                )
        for s_k in sorted(seen_sff.keys())[:4]:
            scene_first_frames.append(seen_sff[s_k])
    if not scene_first_frames and first_frame_prompt:
        scene_first_frames = [first_frame_prompt]
    if not first_frame_prompt and scene_first_frames:
        first_frame_prompt = scene_first_frames[0]

    scene_fl_raw_matches = re.findall(
        r"(?:^|\n)\s*(?:#+\s*)?(?:[-*]\s*)?(?:\*{1,3})?\[?SCENE\s*([1-4])\s*[-—: ]*FLOW[^\n\]]*\]?(?:\*{1,3})?\s*:?\s*\n([\s\S]+?)(?=(?:\n\s*(?:#+\s*)?(?:[-*]\s*)?(?:\*{1,3})?(?:\[?SCENE\s*[1-4]\b|BAGIAN\s*4\b|CAPTION\s*(?:&|DAN)?\s*HASHTAG|Mohon\s+audit|Catatan\s+untuk\s+QA))|\Z)",
        text,
        flags=re.IGNORECASE,
    )
    scene_flow_prompts: list[str] = []
    if scene_fl_raw_matches:
        seen_sfl: dict[int, str] = {}
        for s_idx_str, s_body in scene_fl_raw_matches:
            s_idx = int(s_idx_str)
            cleaned_fl = _strip_single_code_fence(s_body)
            if cleaned_fl and s_idx not in seen_sfl:
                seen_sfl[s_idx] = cleaned_fl
        for s_k in sorted(seen_sfl.keys())[:4]:
            scene_flow_prompts.append(seen_sfl[s_k])
    if not scene_flow_prompts and flow_prompt:
        scene_flow_prompts = [flow_prompt]
    if not flow_prompt and scene_flow_prompts:
        flow_prompt = scene_flow_prompts[0]

    dur_match = re.search(
        r"(?:^|\n)\s*[-*]?\s*(?:\*\*)?DURASI_MODE(?:\*\*)?\s*:\s*`?\*?([A-Z0-9_]+)\*?`?",
        text,
        flags=re.IGNORECASE,
    )
    raw_dur_mode = dur_match.group(1).strip().upper() if dur_match else ""
    clip_n_detected = max(1, min(4, len(scene_flow_prompts) or 1))
    auto_dur_map = {1: "8S_1CLIP", 2: "16S_2CLIPS", 3: "24S_3CLIPS", 4: "32S_4CLIPS"}
    durasi_mode = (
        raw_dur_mode
        if raw_dur_mode in ("8S_1CLIP", "16S_2CLIPS", "24S_3CLIPS", "32S_4CLIPS")
        else auto_dur_map[clip_n_detected]
    )

    vg_match = re.search(
        r"(?:^|\n)\s*[-*]?\s*(?:\*\*)?VOICE_GENDER(?:\*\*)?\s*:\s*`?\*?([A-Za-z]+)\*?`?",
        text,
        flags=re.IGNORECASE,
    )
    raw_vg = vg_match.group(1).strip().lower() if vg_match else ""
    if raw_vg in ("pria", "male", "laki", "cowok"):
        voice_gender = "pria"
    elif raw_vg in ("wanita", "female", "perempuan", "cewek"):
        voice_gender = "wanita"
    else:
        hint_all = f"{prod_match.group(1) if prod_match else ''} {text[:600]}".lower()
        male_kw = ("otomotif", "motor", "mobil", "helm", "oli", "gadget", "elektronik", "powerbank", "tws", "earbuds", "laptop", "bor listrik", "obeng", "jaket pria", "sepatu pria")
        voice_gender = "pria" if any(k in hint_all for k in male_kw) else "wanita"

    # Ekstrak segmen VO bersih (VO SCENE 1..4 atau Naskah VO di BAGIAN 1)
    def _clean_vo_line(s: str) -> str:
        c = (s or "").strip()
        c = re.sub(r"\[[^\]]*(?:00:\d\d|\d+\s*(?:detik|dtk|s))[^\]]*\]", "", c, flags=re.IGNORECASE)
        c = re.sub(r"\([^)]*(?:00:\d\d|\d+\s*(?:detik|dtk|s))[^)]*\)", "", c, flags=re.IGNORECASE)
        c = re.sub(r"[*`]+", "", c).strip()
        c = c.strip(' "\'“”‘’')
        c = re.sub(r"\s+", " ", c).strip()
        return c

    vo_segments: list[str] = []
    vo_scene_matches = re.findall(
        r"(?:^|\n)\s*(?:[-*|]\s*)?(?:\*\*)?VO\s+SCENE\s*([1-4])(?:\s*(?:\([^)]*\)|\[[^\]]*\]))?[^\n:]*:\s*(.+)",
        text,
        flags=re.IGNORECASE,
    )
    if vo_scene_matches:
        seen_vo: dict[int, str] = {}
        for s_idx_str, s_line in vo_scene_matches:
            s_idx = int(s_idx_str)
            cl = _clean_vo_line(s_line)
            if cl and s_idx not in seen_vo:
                seen_vo[s_idx] = cl
        for k in sorted(seen_vo.keys())[:4]:
            vo_segments.append(seen_vo[k])
    else:
        m_b1 = re.search(
            r"(?:^|\n)\s*(?:#+\s*)?(?:\*{1,3})?BAGIAN\s*1\b[^\n]*\n([\s\S]+?)(?=(?:\n\s*(?:#+\s*)?(?:\*{1,3})?BAGIAN\s*2\b)|\Z)",
            text,
            flags=re.IGNORECASE,
        )
        if m_b1:
            b1_txt = m_b1.group(1)
            vo_lines = re.findall(
                r"(?:^|\n)\s*(?:[-*|]\s*)?(?:\*\*)?(?:Naskah\s+VO|VO\s*(?:Hook|Body|CTA|\d+)?)(?:\*\*)?[^\n:]*:\s*(.+)",
                b1_txt,
                flags=re.IGNORECASE,
            )
            for vl in vo_lines[:4]:
                cl = _clean_vo_line(vl)
                if cl and len(cl) >= 8:
                    vo_segments.append(cl)

    missing_keys = [
        k
        for k, v in (
            ("sb_prompt", storyboard_prompt),
            ("ff_prompt", first_frame_prompt),
            ("fl_prompt", flow_prompt),
        )
        if not v
    ]
    if text.strip() and missing_keys:
        found_headers = [
            ln.strip()[:110]
            for ln in text.splitlines()
            if re.match(r"^\s*(?:#+\s*)?(?:[-*]\s*)?(?:\*{1,3})?(?:BAGIAN|PROMPT|\[?SCENE)\b", ln, flags=re.IGNORECASE)
        ][:12]
        print(
            f"[!] [Parser Diagnostik] Field kosong={missing_keys} | "
            f"Heading BAGIAN/PROMPT terdeteksi={found_headers or '(tidak ada)'}"
        )

    return {
        "storyboard_prompt": storyboard_prompt,
        "bagian_2b_raw": bagian_2b_prompt,
        "first_frame_prompt": first_frame_prompt,
        "flow_prompt": flow_prompt,
        "durasi_mode": durasi_mode,
        "voice_gender": voice_gender,
        "scene_first_frames": scene_first_frames,
        "scene_flow_prompts": scene_flow_prompts,
        "vo_segments": vo_segments,
        "format_audio": format_audio,
        "character_spec": char_spec_joined,
        "character_mode": char_mode,
        "character_inline_desc": char_inline_desc,
        "environment_spec": env_spec_val,
        "environment_mode": env_mode,
        "environment_inline_desc": env_inline_desc,
        "product_hint": prod_match.group(1).strip().strip("*") if prod_match else "",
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


def resolve_multiple_assets(folder: Path, spec: str) -> list[Path]:
    """Resolusi beberapa file stok sekaligus (misal: 'ayah.png, ibu.png, bayi.png' untuk mode short/animation)."""
    if not folder.exists():
        return []
    exts = {".png", ".jpg", ".jpeg", ".webp"}
    files = sorted(p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in exts)
    if not files:
        return []
    tokens = [t.strip().strip('"\'`') for t in re.split(r"[,;+]+", spec or "") if t.strip()]
    matched: list[Path] = []
    for tok in tokens:
        low = tok.lower()
        found = None
        for f in files:
            if f.name.lower() == low or f.stem.lower() == low:
                found = f
                break
        if not found:
            for f in files:
                if low in f.name.lower() or f.stem.lower() in low:
                    found = f
                    break
        if found and found not in matched:
            matched.append(found)
    if not matched:
        first = resolve_existing_asset(folder, spec)
        return [first] if first else []
    return matched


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


_UI_TREE_HARVEST_JS = """() => {
    const INTERACTIVE = 'button, a, [role="menuitem"], [role="menuitemradio"], [role="option"], [role="radio"], [role="combobox"], [role="listbox"], [role="switch"], [contenteditable="true"], textarea, input, gem-menu-item';
    function isVisible(el) {
        if (!el || !el.getBoundingClientRect) return false;
        const st = window.getComputedStyle(el);
        if (!st || st.display === 'none' || st.visibility === 'hidden' || st.opacity === '0') return false;
        const r = el.getBoundingClientRect();
        return r.width > 1 && r.height > 1;
    }
    function collectDeep(node, out = []) {
        if (!node) return out;
        if (node.querySelectorAll) {
            for (const el of node.querySelectorAll(INTERACTIVE)) out.push(el);
            for (const el of node.querySelectorAll('*')) {
                if (el.shadowRoot) collectDeep(el.shadowRoot, out);
            }
        }
        return out;
    }
    const seen = new Set();
    const items = [];
    for (const el of collectDeep(document.body)) {
        if (seen.has(el)) continue;
        seen.add(el);
        if (!isVisible(el)) continue;
        const tag = (el.tagName || '').toLowerCase();
        if (tag === 'style' || tag === 'script') continue;
        const text = (el.innerText || el.textContent || '').replace(/\\s+/g, ' ').trim().slice(0, 140);
        const ariaLabel = (el.getAttribute('aria-label') || '').trim();
        const role = (el.getAttribute('role') || '').trim();
        const dataTestId = (el.getAttribute('data-test-id') || el.getAttribute('data-testid') || '').trim();
        const href = (el.getAttribute('href') || '').trim();
        if (!text && !ariaLabel && !dataTestId && !href && tag !== 'input' && tag !== 'textarea' && !el.isContentEditable) continue;
        const r = el.getBoundingClientRect();
        items.push({
            tag, text, aria_label: ariaLabel, role, data_test_id: dataTestId, href,
            x: Math.round(r.x), y: Math.round(r.y), w: Math.round(r.width), h: Math.round(r.height),
        });
    }
    return items.slice(0, 180);
}"""


async def save_ui_tree_snapshot(
    page,
    step_name: str,
    diagnostics: dict[str, Any] | None = None,
) -> None:
    """Auto-dump struktur DOM interaktif bersih (debug_ui_tree.json) + screenshot saat terjadi kegagalan/timeout."""
    safe_step = sanitize_name(step_name, fallback="unknown")
    base_dir = Path(__file__).resolve().parent
    tree_path = base_dir / "debug_ui_tree.json"
    shot_path = base_dir / f"debug_ui_{safe_step}.png"
    try:
        elems = await page.evaluate(_UI_TREE_HARVEST_JS)
        payload = {
            "captured_at": datetime.now().isoformat(),
            "step_name": step_name,
            "url": page.url,
            "title": await page.title(),
            "diagnostics": diagnostics or {},
            "interactive_elements": elems,
        }
        tree_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        await page.screenshot(path=str(shot_path), full_page=False)
        print(f"[!] [Auto-Dump UI] Snapshot gagal '{step_name}' tersimpan ke {tree_path.name} & {shot_path.name}")
    except Exception as exc:
        print(f"[*] Gagal menyimpan auto-dump UI tree ({step_name}): {exc}")


def clean_new_asset_description(raw_desc: str, max_chars: int = 350) -> str:
    """Bersihkan catatan kurung internal agen (stok/file) dan ringkas deskripsi visual NEW: maks ~350 char utuh."""
    txt = (raw_desc or "").strip()
    if not txt:
        return ""
    # Hapus catatan kurung internal seperti "(Stok environment yang tersedia ...)" / "(daftar nama file ...)"
    txt = re.sub(
        r"\([^)]*(?:stok|daftar\s+nama\s+file|belum\s+ada|tersedia|drive|assets?|pilih|sesuai\s+brief)[^)]*\)",
        "",
        txt,
        flags=re.IGNORECASE,
    )
    txt = re.sub(r"[*`]+", "", txt)
    txt = re.sub(r"\s+", " ", txt).strip(" ,;:-")
    if len(txt) <= max_chars:
        return txt
    cut = txt[:max_chars]
    last_space = cut.rfind(" ")
    return (cut[:last_space] if last_space > int(max_chars * 0.6) else cut).strip(" ,;:-")


def _extract_core_visual_desc(prompt_text: str, max_chars: int = 120) -> str:
    """Ambil deskripsi visual inti dari prompt 11-panel/storyboard tanpa boilerplate."""
    txt = re.sub(r"(?i)^generate\s+an\s+image\s*:\s*", "", (prompt_text or "").strip())
    for pat in (
        r"(?i)(?:environment\s+details|location\s+details|character\s+details|subject\s+details|product\s+details|product\s+hint|scene\s*1\s+still\s+composition)\s*:\s*([^\n]+)",
        r"(?i)(?:setting|location|environment|character|product)\s*:\s*([^\n]+)",
    ):
        m = re.search(pat, txt)
        if m and m.group(1).strip():
            return clean_new_asset_description(m.group(1).strip(), max_chars=max_chars)
    # Fallback: ambil kalimat bersih pertama yang bukan instruksi template 11-panel
    cleaned = re.sub(
        r"(?i)create\s+a[^.\n]*(?:11[- ]?panel|reference\s+sheet|storyboard)[^.\n]*\.?",
        "",
        txt,
    )
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return clean_new_asset_description(cleaned, max_chars=max_chars)


def condense_prompt_for_transient_retry(
    prompt_text: str,
    label: str = "",
    require_portrait: bool = False,
    ultra_short: bool = False,
    max_story_chars: int = 420,
) -> str:
    """Sederhanakan total prompt saat TRANSIENT_ERROR/STALL: <=300 char (2x2) untuk aset, <=max_story_chars untuk Storyboard/FF."""
    lbl = (label or "").lower()
    if "environment" in lbl:
        if ultra_short:
            core = _extract_core_visual_desc(prompt_text, max_chars=95) or "modern Indonesian indoor room"
            out = f"2x2 photographic location sheet (4 consistent angles) of: {core}. Natural daylight, realistic photo, empty location, no people, no text."
            return out[:248].strip()
        core = _extract_core_visual_desc(prompt_text, max_chars=100) or "modern Indonesian indoor room"
        out = (
            "Create a clean 2x2 photographic location reference sheet showing 4 consistent angles "
            f"(wide shot, side angle, floor/pavement texture, lighting overview) of: {core}. "
            "Natural authentic daylight, realistic photography, empty location with no people, no text labels."
        )
        return out[:318].strip()

    if "character" in lbl:
        if ultra_short:
            core = _extract_core_visual_desc(prompt_text, max_chars=95) or "young Indonesian adult in casual outfit"
            out = f"2x2 realistic character reference sheet (front, side, 3/4, close-up face) of: {core}. Natural daylight, authentic skin, no text."
            return out[:248].strip()
        core = _extract_core_visual_desc(prompt_text, max_chars=105) or "young Indonesian adult in casual outfit"
        out = (
            "Create a clean 2x2 photographic character reference sheet (front full-body, side profile, 3/4 view, face close-up) "
            f"of: {core}. Natural authentic daylight, realistic skin texture, neutral background, no text labels."
        )
        return out[:318].strip()

    if "product" in lbl:
        if ultra_short:
            core = _extract_core_visual_desc(prompt_text, max_chars=95) or "featured product"
            out = f"2x2 studio product reference sheet (front, side, back, close-up) of attached item: {core}. Neutral studio background, no hands, no text."
            return out[:248].strip()
        core = _extract_core_visual_desc(prompt_text, max_chars=100) or "featured product"
        out = (
            "Create a clean 2x2 studio product reference sheet (front, side, back, material close-up) "
            f"of the attached product: {core}. Crisp natural studio lighting, isolated neutral background, no human body parts, no text labels."
        )
        return out[:318].strip()

    # Storyboard atau First Frame: pangkas instruksi berulang ke inti adegan + gaya visual
    txt = re.sub(r"(?i)^generate\s+an\s+image\s*:\s*", "", (prompt_text or "").strip())
    txt = re.sub(r"\([^)]{60,}\)", "", txt)
    txt = re.sub(r"\s+", " ", txt).strip()
    limit = 225 if ultra_short else max_story_chars
    if len(txt) > limit:
        cut = txt[:limit]
        sp = cut.rfind(" ")
        txt = (cut[:sp] if sp > int(limit * 0.65) else cut).strip(" ,;:-")
    orient = "Vertical 9:16 portrait. " if require_portrait else ""
    return f"{orient}{txt}".strip()


async def ensure_gemini_aspect_ratio(page, target_ratio: str = "9:16") -> str:
    """Atur toolbar baru Gemini Web button[aria-label='Aspect ratio'] ke 9:16 (Portrait) secara aman tanpa error."""
    try:
        ar_btn = page.locator('button[aria-label="Aspect ratio"]:visible, button[aria-label*="Aspect ratio" i]:visible').first
        if await ar_btn.count() == 0 or not await ar_btn.is_visible():
            return "not_available"

        try:
            cur_txt = ((await ar_btn.inner_text()) or "").strip()
            if target_ratio in cur_txt:
                return f"already:{target_ratio}"
        except Exception:
            pass

        clicked = await human_move_and_click(page, ar_btn)
        if not clicked:
            await ar_btn.click(timeout=3000)
        await asyncio.sleep(0.5)

        chosen = await page.evaluate(
            """(ratio) => {
                function queryAllDeep(root, sel, out = []) {
                    if (!root || !root.querySelectorAll) return out;
                    for (const el of root.querySelectorAll(sel)) out.push(el);
                    for (const el of root.querySelectorAll('*')) {
                        if (el.shadowRoot) queryAllDeep(el.shadowRoot, sel, out);
                    }
                    return out;
                }
                const rLow = (ratio || '9:16').toLowerCase();
                const items = queryAllDeep(document, '[role="menuitem"], [role="option"], [role="menuitemradio"], gem-menu-item, button');
                for (const el of items) {
                    const r = el.getBoundingClientRect ? el.getBoundingClientRect() : null;
                    if (!r || r.width < 10 || r.height < 10) continue;
                    const txt = (el.innerText || el.textContent || '').replace(/\\s+/g, ' ').trim();
                    const aria = (el.getAttribute && el.getAttribute('aria-label')) || '';
                    const hay = (txt + ' ' + aria).toLowerCase();
                    if (hay.includes(rLow) || (rLow === '9:16' && /\\bportrait\\b/.test(hay))) {
                        el.click();
                        return txt || aria || ratio;
                    }
                }
                return '';
            }""",
            target_ratio,
        )
        await asyncio.sleep(0.35)
        if chosen:
            try:
                if await page.locator('.cdk-overlay-backdrop-showing').count() > 0:
                    await page.keyboard.press("Escape")
                    await asyncio.sleep(0.2)
            except Exception:
                pass
            print(f"[+] [Gemini Web] Toolbar Aspect ratio dikunci ke {target_ratio} ('{chosen}').")
            return f"selected:{target_ratio}"

        try:
            await page.keyboard.press("Escape")
        except Exception:
            pass
        print(f"[*] [Gemini Web] Opsi Aspect ratio '{target_ratio}' tidak ditemukan di menu, lanjut aman.")
        return "option_not_found"
    except Exception as exc:
        print(f"[*] [Gemini Web] Cek toolbar Aspect ratio dilewati ({exc}).")
        return "skipped_error"


async def ensure_gemini_images_tool_active(page) -> str:
    """Cek & aktifkan chip/tool 'Images' / 'Create images' di kotak input Gemini Web (bukan link sidebar)."""
    try:
        # 1) Cek apakah chip Images/Create images sudah aktif (aria-pressed="true" atau tombol aktif di area input)
        already = await page.evaluate(
            """() => {
                const btns = Array.from(document.querySelectorAll('button, [role="button"]'));
                for (const b of btns) {
                    const r = b.getBoundingClientRect();
                    if (r.width < 2 || r.height < 2 || r.x < 280) continue;
                    const txt = (b.innerText || b.textContent || '').replace(/\\s+/g, ' ').trim();
                    const aria = (b.getAttribute('aria-label') || '').trim();
                    const hay = (txt + ' ' + aria).toLowerCase();
                    if (!/\\b(images?|create\\s+images?|buat\\s+gambar)\\b/.test(hay)) continue;
                    const pressed = b.getAttribute('aria-pressed') === 'true' || b.getAttribute('aria-selected') === 'true';
                    const cls = (b.className || '').toString().toLowerCase();
                    if (pressed || cls.includes('selected') || cls.includes('active')) {
                        return 'already_active';
                    }
                }
                return '';
            }"""
        )
        if already == "already_active":
            return "already_active"

        # 2) Coba klik chip langsung di area kotak input (x >= 280 agar tidak klik sidebar)
        clicked_direct = await page.evaluate(
            """() => {
                const btns = Array.from(document.querySelectorAll('button, [role="button"]'));
                for (const b of btns) {
                    const r = b.getBoundingClientRect();
                    if (r.width < 2 || r.height < 2 || r.x < 280) continue;
                    const txt = (b.innerText || b.textContent || '').replace(/\\s+/g, ' ').trim();
                    const aria = (b.getAttribute('aria-label') || '').trim();
                    if (/^(images?|create\\s+images?|buat\\s+gambar)$/i.test(txt) || /create\\s+images?/i.test(aria)) {
                        b.click();
                        return true;
                    }
                }
                return false;
            }"""
        )
        if clicked_direct:
            await page.wait_for_timeout(600)
            return "activated_chip"

        # 3) Coba lewat menu Tools / Upload & tools (+)
        tools_btn = page.locator(
            'button[aria-label*="Tools" i]:visible, button[aria-label*="Upload & tools" i]:visible, button:has-text("Tools"):visible'
        ).first
        if await tools_btn.count() > 0:
            await tools_btn.click(timeout=4000)
            await page.wait_for_timeout(700)
            img_item = page.locator(
                '[role="menuitem"]:visible, [role="menuitemradio"]:visible, [role="option"]:visible, gem-menu-item:visible, button:visible'
            ).filter(has_text=re.compile(r"create\s+images?|^images?$|buat\s+gambar", re.IGNORECASE)).first
            if await img_item.count() > 0:
                await img_item.click(timeout=4000)
                await page.wait_for_timeout(600)
                return "activated_menu"
            await page.keyboard.press("Escape")
    except Exception as exc:
        print(f"[*] Cek chip Images Gemini dilewati ({exc}).")
    return "not_found"


async def select_gemini_model_helium_high(page, set_thinking_high: bool = False) -> bool:
    """Memilih model GEMINI_TARGET_MODEL ('Neon'). Untuk generasi gambar, jangan paksa Thinking: High agar stabil."""
    target_model = GEMINI_TARGET_MODEL.strip()
    target_thinking = GEMINI_THINKING_LEVEL.strip()
    picker_selector = (
        'button[data-test-id="bard-mode-menu-button"], '
        'button[aria-label*="Open mode picker" i], '
        'button[aria-label*="mode picker" i], '
        'bard-mode-switcher button, '
        'button.input-area-switch'
    )
    try:
        try:
            await page.wait_for_selector(picker_selector, timeout=15000)
        except Exception:
            await save_ui_tree_snapshot(page, "gemini_mode_picker_missing")
            print("[*] Tombol mode picker Gemini tidak muncul dalam 15 detik, lanjut dengan model aktif.")
            return False

        await page.wait_for_timeout(600)
        picker_btn = page.locator(picker_selector).first

        # 1) Pastikan model aktif adalah GEMINI_TARGET_MODEL ("Neon")
        cur_aria = (await picker_btn.get_attribute("aria-label") or "").strip()
        cur_txt = (await picker_btn.inner_text() or "").replace("\n", " ").strip()
        model_ok = bool(re.search(rf"\b{re.escape(target_model)}\b", f"{cur_aria} {cur_txt}", flags=re.IGNORECASE))

        if not model_ok:
            await picker_btn.click()
            await page.wait_for_timeout(900)
            model_opt = page.locator(
                'gem-menu-item[role="menuitemradio"], [role="menuitemradio"], [role="menuitem"], [role="option"], [role="radio"], button'
            ).filter(has_text=re.compile(rf"\b{re.escape(target_model)}\b", re.IGNORECASE)).first

            if await model_opt.count() > 0:
                await model_opt.hover()
                await page.wait_for_timeout(300)
                await model_opt.click()
                await page.wait_for_timeout(900)
                model_ok = True
                print(f"[+] [Gemini Web] Model '{target_model}' berhasil dipilih.")
            else:
                js_ok = await page.evaluate(
                    """(wanted) => {
                        const nodes = Array.from(document.querySelectorAll('gem-menu-item, [role="menuitemradio"], [role="menuitem"], [role="option"], .sublabel, button'));
                        const found = nodes.find(el => new RegExp('\\\\b' + wanted + '\\\\b', 'i').test((el.textContent || '').trim()));
                        if (!found) return false;
                        (found.closest('gem-menu-item, [role="menuitemradio"], [role="menuitem"], [role="option"], button') || found).click();
                        return true;
                    }""",
                    target_model,
                )
                if js_ok:
                    await page.wait_for_timeout(900)
                    model_ok = True
                    print(f"[+] [Gemini Web] Model '{target_model}' berhasil dipilih (fallback).")
                else:
                    await save_ui_tree_snapshot(page, f"gemini_model_{target_model}_not_found")
                    await page.keyboard.press("Escape")
                    print(f"[*] Opsi model '{target_model}' tidak ditemukan di menu picker.")
                    return False
        else:
            print(f"[Gemini Web] Model aktif sudah '{target_model}'.")

        # 2) Thinking level High hanya diaktifkan bila diminta eksplisit (skip untuk generate gambar agar bebas error internal)
        thinking_ok = False
        if not set_thinking_high:
            return model_ok
        try:
            think_menu = page.locator('gem-menu-item[role="menuitem"], [role="menuitem"], button').filter(
                has_text=re.compile(r"thinking\s+level", re.IGNORECASE)
            ).first
            if await think_menu.count() == 0:
                await picker_btn.click()
                await page.wait_for_timeout(900)

            if await think_menu.count() > 0:
                await think_menu.hover()
                await page.wait_for_timeout(500)
                await think_menu.click()
                await page.wait_for_timeout(700)

                level_re = re.compile(rf"\b{re.escape(target_thinking)}\b", re.IGNORECASE)
                level_opt = page.locator(
                    'gem-menu-item[role="menuitemradio"], [role="menuitemradio"], [role="menuitem"], [role="option"], [role="radio"], button'
                ).filter(has_text=level_re).first
                if await level_opt.count() > 0:
                    await level_opt.click()
                    await page.wait_for_timeout(600)
                    thinking_ok = True
                    print(f"[+] [Gemini Web] Thinking level '{target_thinking}' berhasil dipilih untuk '{target_model}'.")
                else:
                    await save_ui_tree_snapshot(page, f"gemini_thinking_{target_thinking}_not_found")
                    await page.keyboard.press("Escape")
                    print(f"[!] [WARN] Opsi Thinking level '{target_thinking}' tidak tersedia untuk '{target_model}', lanjut dengan mode default.")
            else:
                await page.keyboard.press("Escape")
                print(f"[!] [WARN] Submenu 'Thinking level' tidak tersedia untuk '{target_model}', lanjut dengan mode default.")
        except Exception as exc_think:
            await save_ui_tree_snapshot(page, "gemini_thinking_level_error")
            await page.keyboard.press("Escape")
            print(f"[!] [WARN] Pengaturan Thinking level '{target_thinking}' dilewati ({exc_think}), lanjut dengan default.")

        return model_ok or thinking_ok
    except Exception as exc:
        await save_ui_tree_snapshot(page, "gemini_model_selection_error")
        print(f"[*] Gagal memilih model '{target_model}' ({exc}), lanjut dengan model aktif.")
        return False


# Alias kompatibilitas mundur
select_gemini_model_neon_high = select_gemini_model_helium_high
select_gemini_model_hydrogen = select_gemini_model_helium_high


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


LAST_FLOW_ERROR: dict[str, str] = {"reason": ""}
LAST_GEMINI_ERROR: dict[str, str] = {"category": "", "reason": "", "snippet": ""}


async def is_gemini_actively_generating(page) -> dict[str, Any]:
    """Deep-DOM & geometri check pada balasan terakhir Gemini Web (menembus semua shadowRoot)."""
    try:
        res = await page.evaluate(
            """() => {
                function queryAllDeep(root, selector) {
                    const out = [];
                    const stack = [root];
                    while (stack.length) {
                        const cur = stack.pop();
                        if (!cur || !cur.querySelectorAll) continue;
                        out.push(...cur.querySelectorAll(selector));
                        for (const el of cur.querySelectorAll('*')) {
                            if (el.shadowRoot) stack.push(el.shadowRoot);
                        }
                    }
                    return out;
                }

                let respNodes = queryAllDeep(document, 'model-response');
                if (!respNodes.length) {
                    respNodes = queryAllDeep(document, '.response-container, [data-response-id], message-content');
                }
                const latest = respNodes.length ? respNodes[respNodes.length - 1] : null;
                if (!latest) {
                    return { active: false, reason: 'no_response_node', height: 0, deep_text: '' };
                }

                const rect = latest.getBoundingClientRect ? latest.getBoundingClientRect() : { height: 0 };
                const height = Math.round(rect.height || 0);

                const textParts = [];
                let elementMatch = '';

                const stack = [latest];
                while (stack.length) {
                    const node = stack.pop();
                    if (!node) continue;
                    if (node.nodeType === 3) {
                        const t = (node.nodeValue || '').trim();
                        if (t) textParts.push(t);
                        continue;
                    }
                    if (node.nodeType === 1) {
                        const aria = (node.getAttribute && node.getAttribute('aria-label')) || '';
                        const alt = (node.getAttribute && node.getAttribute('alt')) || '';
                        const title = (node.getAttribute && node.getAttribute('title')) || '';
                        if (aria.trim()) textParts.push(aria.trim());
                        if (alt.trim()) textParts.push(alt.trim());
                        if (title.trim()) textParts.push(title.trim());

                        if (!elementMatch) {
                            const tag = (node.tagName || '').toLowerCase();
                            const cls = typeof node.className === 'string' ? node.className : '';
                            if (
                                tag === 'generated-image' ||
                                tag === 'single-image' ||
                                tag.includes('image-generation')
                            ) {
                                elementMatch = 'tag:' + tag;
                            } else if (/(generated-image|single-image|image-generation|loading-card|image-placeholder|shimmer)/i.test(cls)) {
                                const r = node.getBoundingClientRect ? node.getBoundingClientRect() : null;
                                if (r && r.width >= 160 && r.height >= 160) {
                                    elementMatch = 'card:' + Math.round(r.width) + 'x' + Math.round(r.height);
                                }
                            } else if (tag === 'canvas' || tag === 'img') {
                                const r = node.getBoundingClientRect ? node.getBoundingClientRect() : null;
                                if (r && r.width >= 160 && r.height >= 160) {
                                    elementMatch = tag + ':' + Math.round(r.width) + 'x' + Math.round(r.height);
                                }
                            }
                        }

                        if (node.shadowRoot) {
                            stack.push(node.shadowRoot);
                        }
                    }
                    if (node.childNodes && node.childNodes.length) {
                        for (let i = node.childNodes.length - 1; i >= 0; i--) {
                            stack.push(node.childNodes[i]);
                        }
                    }
                }

                const deepText = textParts.join(' ').replace(/\\s+/g, ' ').trim();
                const kwMatch = deepText.match(
                    /(creating\\s+your\\s+image|generating\\s+image|nano\\s*banana|rendering\\s+image)/i
                );
                if (kwMatch) {
                    return { active: true, reason: 'keyword:' + kwMatch[0], height, deep_text: deepText.slice(0, 240) };
                }
                if (elementMatch) {
                    return { active: true, reason: 'element:' + elementMatch, height, deep_text: deepText.slice(0, 240) };
                }
                return { active: false, reason: 'no_image_progress', height, deep_text: deepText.slice(0, 240) };
            }"""
        )
        if isinstance(res, dict):
            return res
    except Exception as exc:
        return {"active": False, "reason": f"eval_error:{exc}", "height": 0, "deep_text": ""}
    return {"active": False, "reason": "unknown", "height": 0, "deep_text": ""}


def classify_gemini_text_error(response_text: str) -> str:
    """Klasifikasikan respons teks non-gambar Gemini Web ke REFUSAL_FILTER, TURN_LIMIT, HIGH_DEMAND_LIMIT, TRANSIENT_ERROR, atau TEXT_ONLY_RESPONSE."""
    txt = (response_text or "").strip()
    if not txt:
        return "TRANSIENT_ERROR"
    if re.search(
        r"image\s+generation\s+tool\s+limit\s+was\s+reached|send\s+the\s+prompt\s+again\s+in\s+a\s+new\s+turn|tool[- ]call\s+limit\s+for\s+this\s+turn|leaving\s+no\s+remaining\s+calls",
        txt,
        flags=re.IGNORECASE,
    ):
        return "TURN_LIMIT"
    if re.search(
        r"high\s+demand|experiencing\s+high\s+demand|too\s+many\s+requests|rate\s+limit|limit\s+reached",
        txt,
        flags=re.IGNORECASE,
    ):
        return "HIGH_DEMAND_LIMIT"
    if re.search(
        r"having\s+a\s+hard\s+time\s+fulfilling|can['’]?t\s+fulfill|unable\s+to\s+generate|can['’]?t\s+generate\s+images|against\s+my\s+guidelines|something\s+else\s+instead",
        txt,
        flags=re.IGNORECASE,
    ):
        return "REFUSAL_FILTER"
    if re.search(
        r"something\s+went\s+wrong|try\s+again|i\s+seem\s+to\s+be\s+encountering\s+an\s+error|i\s+encountered\s+an\s+error",
        txt,
        flags=re.IGNORECASE,
    ):
        return "TRANSIENT_ERROR"
    if len(txt) >= 15:
        return "TEXT_ONLY_RESPONSE"
    return "TRANSIENT_ERROR"


def sanitize_prompt_for_refusal_retry(prompt_text: str) -> str:
    """Netralkan kata pemicu filter menjadi bahasa katalog studio netral (tanpa bagian tubuh manusia)."""
    txt = (prompt_text or "").strip()
    neutral_style = (
        "clean studio catalog reference sheet, focus strictly on the garment/item design, "
        "fabric texture, and stitching only, isolated flat-lay or invisible mannequin, no human body parts"
    )
    cleaned = re.sub(
        r"(?i)\b(?:strict\s+visual\s+ground\s+truth|hyper-?realistic|8k\s+photorealist(?:ic)?|photorealist(?:ic)?|raw\s+commercial\s+photography)\b,?\s*",
        "",
        txt,
    )
    cleaned = re.sub(
        r"(?i)next\s+to\s+human\s+hand[^,.)\n]*",
        "with clean measurement ruler on flat-lay studio surface",
        cleaned,
    )
    cleaned = re.sub(r"[ \t]{2,}", " ", cleaned).strip(" ,")
    return f"Generate an image: {neutral_style}.\n{cleaned}"


def prepare_fallback_product_image(project_dir: Path, failed_files: list[Path] | None) -> Path | None:
    """Retry 2 khusus 01_product_set.png: buat crop bersih tengah produk (buang badge/logo tepi atas & bawah) atau pakai 00_product_2/3_raw.jpg."""
    src = (failed_files[0] if failed_files else (project_dir / "00_product_raw.jpg"))
    crop_path = project_dir / "_tmp_product_crop.jpg"
    if src and src.exists():
        try:
            from PIL import Image  # type: ignore

            with Image.open(src) as im:
                w, h = im.size
                box = (int(w * 0.08), int(h * 0.14), int(w * 0.92), int(h * 0.86))
                im.crop(box).convert("RGB").save(crop_path, "JPEG", quality=92)
            if crop_path.exists() and crop_path.stat().st_size > 2000:
                print(f"[*] [Auto-Recovery REFUSAL Retry 2] Crop bersih tengah produk (PIL) dibuat: {crop_path.name}")
                return crop_path
        except Exception:
            pass

        try:
            import cv2  # type: ignore

            img = cv2.imread(str(src))
            if img is not None:
                h, w = img.shape[:2]
                cropped = img[int(h * 0.14) : int(h * 0.86), int(w * 0.08) : int(w * 0.92)]
                cv2.imwrite(str(crop_path), cropped)
                if crop_path.exists() and crop_path.stat().st_size > 2000:
                    print(f"[*] [Auto-Recovery REFUSAL Retry 2] Crop bersih tengah produk (cv2) dibuat: {crop_path.name}")
                    return crop_path
        except Exception as exc:
            print(f"[*] Gagal membuat crop produk sementara: {exc}")

    failed_names = {p.name.lower() for p in (failed_files or []) if p}
    for cand_name in ("00_product_2_raw.jpg", "00_product_3_raw.jpg", "00_product_2_raw.png", "00_product_3_raw.png"):
        cand = project_dir / cand_name
        if cand.exists() and cand.stat().st_size > 2000 and cand.name.lower() not in failed_names:
            print(f"[*] [Auto-Recovery REFUSAL Retry 2] Memakai foto produk cadangan: {cand.name}")
            return cand
    return None


async def inspect_gemini_response_state_deep(page) -> dict[str, Any]:
    """Baca jumlah respons teks, tombol aksi selesai (Copy/Retry), dan isi teks respons terakhir menembus shadowRoot."""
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
            const resps = queryAllDeep(document, 'model-response, message-content');
            const actionSel = 'button[aria-label*="Copy" i], button[aria-label*="Salin" i], button[aria-label*="Retry" i], button[aria-label*="Regenerate" i], button[aria-label*="Try again" i], button[aria-label*="Coba lagi" i]';
            const visibleActions = queryAllDeep(document, actionSel).filter((b) => {
                const r = b.getBoundingClientRect();
                return r.width > 0 && r.height > 0;
            });
            let lastText = '';
            if (resps.length > 0) {
                lastText = (resps[resps.length - 1].innerText || resps[resps.length - 1].textContent || '').replace(/\\s+/g, ' ').trim();
            }
            return {
                resp_count: resps.length,
                action_count: visibleActions.length,
                last_text: lastText.slice(0, 600),
            };
        }"""
    )


async def open_fresh_gemini_notebook_turn(
    page,
    reason: str,
    target_url: str | None = None,
    allow_app_fallback: bool = False,
) -> None:
    """Buka sesi/chat baru di Notebook Gemini (atau langsung https://gemini.google.com/u/0/app bila allow_app_fallback=True)."""
    if allow_app_fallback:
        dest_url = target_url or "https://gemini.google.com/u/0/app"
    else:
        dest_url = target_url or GEMINI_NOTEBOOK_URL
    print(f"[Gemini Web] Membuka sesi chat baru ({reason}) -> {dest_url}...")
    await page.goto(dest_url, wait_until="domcontentloaded", timeout=60000)
    await wait_if_google_login(page, "Gemini Web")
    await page.wait_for_timeout(2500)
    await select_gemini_model_helium_high(page, set_thinking_high=False)
    print(f"[Gemini Web] Sesi baru siap pada URL aktual: {page.url}")


def _get_image_dimensions(img_path: Path, fallback_w: int = 0, fallback_h: int = 0) -> tuple[int, int]:
    """Baca dimensi asli (width, height) gambar dari file lokal memakai cv2 (fallback ke metadata img_info)."""
    try:
        import cv2  # type: ignore

        mat = cv2.imread(str(img_path))
        if mat is not None and len(mat.shape) >= 2:
            h, w = int(mat.shape[0]), int(mat.shape[1])
            if w > 0 and h > 0:
                return w, h
    except Exception:
        pass
    return int(fallback_w or 0), int(fallback_h or 0)


REDO_BUTTON_SELECTOR = (
    'button[aria-label="Redo"]:visible, '
    'button[aria-label*="Redo" i]:visible, '
    'button[aria-label*="Retry" i]:visible, '
    'button[aria-label*="Regenerate" i]:visible, '
    'button[aria-label*="Try again" i]:visible, '
    'button[aria-label*="Ulangi" i]:visible, '
    'button[aria-label*="Coba lagi" i]:visible'
)

REDO_TRY_AGAIN_SELECTORS = (
    '[data-test-id="regenerate-option"]',
    'gem-menu-item:has-text("Try again")',
    '[role="menuitem"]:has-text("Try again")',
    '[role="menuitem"]:has-text("Coba lagi")',
)


async def human_move_and_click(page, locator) -> bool:
    """Gerakkan kursor mouse secara manusiawi (8-12 langkah + jitter) ke bounding_box target lalu mouse down/up."""
    try:
        try:
            await locator.scroll_into_view_if_needed(timeout=4000)
        except Exception:
            pass
        box = await locator.bounding_box(timeout=5000)
        if not box or box.get("width", 0) < 2 or box.get("height", 0) < 2:
            return False

        tx = float(box["x"]) + float(box["width"]) * random.uniform(0.36, 0.64)
        ty = float(box["y"]) + float(box["height"]) * random.uniform(0.36, 0.64)

        sx = max(10.0, tx + random.uniform(-160.0, 160.0))
        sy = max(10.0, ty + random.uniform(-110.0, 110.0))
        steps = random.randint(8, 12)
        for i in range(1, steps + 1):
            frac = i / float(steps)
            jitter_x = random.uniform(-3.0, 3.0) if i < steps else 0.0
            jitter_y = random.uniform(-3.0, 3.0) if i < steps else 0.0
            cx = sx + (tx - sx) * frac + jitter_x
            cy = sy + (ty - sy) * frac + jitter_y
            await page.mouse.move(cx, cy)
            await asyncio.sleep(random.uniform(0.015, 0.038))

        await page.mouse.down()
        await asyncio.sleep(random.uniform(0.08, 0.14))
        await page.mouse.up()
        return True
    except Exception as exc:
        print(f"[*] human_move_and_click fallback gagal ({exc}).")
        return False


async def wait_gemini_attachments_ready(page, expected_count: int, timeout: int = 25) -> bool:
    """Pre-Send Gate: pastikan seluruh thumbnail lampiran selesai diproses (tanpa spinner) & tombol Send siap."""
    if expected_count <= 0:
        return True
    deadline = time.monotonic() + max(5, int(timeout))
    while time.monotonic() < deadline:
        if STOP_REQUESTED:
            return False
        try:
            st = await page.evaluate(
                """(expCount) => {
                    const composer = document.querySelector('input-area-v2, .input-area-container, rich-textarea')?.closest('form, .input-area-container, input-area-v2') || document.body;
                    const busySpinners = composer.querySelectorAll(
                        'mat-progress-spinner, [role="progressbar"], .uploading, [aria-busy="true"], .spinner'
                    );
                    let visibleSpinner = false;
                    for (const sp of busySpinners) {
                        const r = sp.getBoundingClientRect();
                        const cs = window.getComputedStyle(sp);
                        if (r.width > 2 && r.height > 2 && cs.display !== 'none' && cs.visibility !== 'hidden') {
                            visibleSpinner = true;
                            break;
                        }
                    }
                    const thumbs = composer.querySelectorAll(
                        'img[src*="blob:"], img[src*="data:"], img[src*="googleusercontent"], uploader-file-preview, [data-test-id*="file-preview"], .file-preview'
                    );
                    let visibleThumbs = 0;
                    for (const t of thumbs) {
                        const r = t.getBoundingClientRect();
                        if (r.width > 8 && r.height > 8) visibleThumbs += 1;
                    }
                    const sendBtn = document.querySelector(
                        'button[aria-label*="Send" i], button[aria-label*="Kirim" i], button.send-button'
                    );
                    const sendReady = Boolean(
                        sendBtn &&
                        !sendBtn.disabled &&
                        sendBtn.getAttribute('aria-disabled') !== 'true' &&
                        sendBtn.getBoundingClientRect().width > 4
                    );
                    return { visibleSpinner, visibleThumbs, sendReady };
                }""",
                expected_count,
            )
            if not st.get("visibleSpinner") and (
                int(st.get("visibleThumbs", 0)) >= expected_count or st.get("sendReady")
            ):
                print(
                    f"[+] [Pre-Send Gate] Lampiran siap ({st.get('visibleThumbs', 0)}/{expected_count} preview, "
                    f"spinner=False, send_ready={st.get('sendReady')})."
                )
                return True
        except Exception:
            pass
        await page.wait_for_timeout(500)
    print(f"[*] [Pre-Send Gate] Timeout {timeout}d menunggu lampiran ({expected_count} file), melanjutkan dengan hati-hati...")
    return False


async def generate_image_on_gemini(
    page,
    prompt_text: str,
    out_path: Path,
    label: str,
    attach_files: list[Path] | None = None,
    _retry_attempt: int = 0,
    task_id: str | None = None,
    _use_native_retry_click: bool = False,
    require_portrait_9_16: bool = False,
    notify_bridge_on_fail: bool = True,
    _skip_images_chip: bool = False,
    _redo_used: bool = False,
) -> bool:
    global NEEDS_MANUAL_ACTION, MANUAL_REASON
    MAX_AUTO_RETRIES = 2
    page = await ensure_live_stealth_page(page, CONFIG["gemini_url"])
    print(f"[Gemini Web] Menyiapkan prompt {label} (percobaan {_retry_attempt + 1}/{MAX_AUTO_RETRIES + 1})...")

    # Catat state DOM sebelum mengirim prompt / klik Redo
    before_gen_count = await count_generated_images_deep(page)
    before_state = await inspect_gemini_response_state_deep(page)
    before_resp_count = int(before_state.get("resp_count", 0))
    before_action_count = int(before_state.get("action_count", 0))

    clicked_native_retry = False
    before_last_txt = str(before_state.get("last_text") or "").strip()
    if _use_native_retry_click:
        ok_click = await auto_heal_find_and_click(
            page,
            "gemini_redo_button",
            [REDO_BUTTON_SELECTOR],
            {
                "aria_keywords": ["redo", "regenerate", "ulangi", "try again"],
                "text_keywords": ["redo", "regenerate"],
                "tags": ["button"],
                "exclude_keywords": ["stop", "cancel", "copy", "share", "more"],
            },
            use_human_click=True,
            pick_last=True,
        )
        if ok_click:
            print(f"[+] [Auto-Recovery] Klik tombol Redo (↻) di tempat (percobaan {_retry_attempt}) untuk {label}, mengecek menu 'Try again'...")
            await asyncio.sleep(random.uniform(0.5, 1.0))

            menu_clicked = await auto_heal_find_and_click(
                page,
                "gemini_try_again_option",
                list(REDO_TRY_AGAIN_SELECTORS),
                {
                    "test_id_keywords": ["regenerate"],
                    "text_keywords": ["try again", "coba lagi", "regenerate"],
                    "roles": ["menuitem", "button"],
                    "tags": ["gem-menu-item", "button"],
                    "in_overlay": True,
                },
                use_human_click=True,
                allow_backdrop_clear=False,
            )
            if menu_clicked:
                print("[+] [Auto-Recovery] Menu 'Try again' berhasil diklik (termasuk fallback Self-Heal).")

            # Post-Click Handshake 10 detik untuk memastikan Try again benar-benar memulai regenerasi
            started_regen = False
            stop_now = False
            txt_after_redo = before_last_txt
            for _ in range(20):
                await page.wait_for_timeout(500)
                stop_now = await is_stop_active_deep(page)
                cur_imgs = await count_generated_images_deep(page)
                st_after_redo = await inspect_gemini_response_state_deep(page)
                txt_after_redo = str(st_after_redo.get("last_text") or "").strip()
                if stop_now or cur_imgs > before_gen_count or (txt_after_redo != before_last_txt):
                    started_regen = True
                    break

            if started_regen:
                clicked_native_retry = True
                try:
                    await page.mouse.move(120, 120)
                except Exception:
                    pass
                print(
                    f"[+] [Auto-Recovery] Handshake 10d Redo -> Try again terverifikasi aktif "
                    f"(stop={stop_now}, text_changed={txt_after_redo != before_last_txt})."
                )
            else:
                try:
                    await page.keyboard.press("Escape")
                except Exception:
                    pass
                print("[*] [Auto-Recovery] Menu Try again tertutup tanpa memulai regenerasi dalam 10 detik, lanjut kirim ulang di sesi baru...")
        else:
            print(f"[*] Klik tombol Redo (↻) di tempat gagal, lanjut kirim ulang di sesi baru...")

    aspect_ratio_selected = "skipped"
    if not clicked_native_retry:
        # Jeda alami setelah halaman siap agar tidak terdeteksi interaksi instan
        await asyncio.sleep(random.uniform(1.2, 2.0))
        images_chip_status = "skipped_retry2" if _skip_images_chip else await ensure_gemini_images_tool_active(page)
        lbl_low = (label or "").lower()
        if require_portrait_9_16 or ("storyboard" in lbl_low) or ("first frame" in lbl_low):
            aspect_ratio_selected = await ensure_gemini_aspect_ratio(page, "9:16")
        if attach_files:
            uploaded_cnt = await upload_files_to_gemini(page, attach_files)
            await wait_gemini_attachments_ready(page, expected_count=max(1, uploaded_cnt), timeout=25)

        final_prompt = prompt_text.strip()
        if not final_prompt.lower().startswith("generate an image:"):
            final_prompt = f"Generate an image: {final_prompt}"

        print(
            f"[Gemini Web] Mengirim {label} | URL={page.url} | chip_Images={images_chip_status} | "
            f"aspect_ratio={aspect_ratio_selected} | prompt={len(final_prompt)} char | lampiran={len(attach_files or [])}"
        )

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
            msg_err = f"Kotak input Gemini tidak ditemukan untuk {label}."
            LAST_GEMINI_ERROR.update({"category": "UI_MISSING", "reason": msg_err, "snippet": ""})
            print(f"[!] {msg_err}")
            await save_ui_tree_snapshot(page, f"gemini_no_editor_{label}")
            return False

        if not await human_move_and_click(page, editor):
            await editor.click()
        await asyncio.sleep(random.uniform(0.25, 0.45))
        await page.keyboard.press("Control+A")
        await page.keyboard.press("Backspace")
        await editor.fill(final_prompt)
        # Pre-Send Gate: tunggu tombol Send benar-benar enabled + jeda alami 0.6-1.2 detik
        send_sel = 'button[aria-label*="Send" i]:visible, button[aria-label*="Kirim" i]:visible, button.send-button:visible'
        send_btn = page.locator(send_sel).first
        for _ in range(16):
            if await send_btn.count() > 0:
                d_attr = await send_btn.get_attribute("disabled")
                ad_attr = await send_btn.get_attribute("aria-disabled")
                if d_attr is None and ad_attr != "true":
                    break
            await page.wait_for_timeout(250)
        await asyncio.sleep(random.uniform(0.6, 1.2))

        # Perbarui baseline tepat sebelum klik Send
        before_gen_count = await count_generated_images_deep(page)
        before_state = await inspect_gemini_response_state_deep(page)
        before_resp_count = int(before_state.get("resp_count", 0))
        before_action_count = int(before_state.get("action_count", 0))

        # Post-Click Handshake 12 detik (anti "klik angin", maks 2x upaya submit)
        handshake_ok = False
        for submit_try in range(2):
            clicked_send = await auto_heal_find_and_click(
                page,
                "gemini_send_button",
                [send_sel],
                {
                    "aria_keywords": ["send", "kirim", "submit"],
                    "tags": ["button"],
                    "exclude_keywords": ["stop", "cancel", "upload", "microphone", "mic"],
                },
                use_human_click=True,
            )
            if not clicked_send:
                await page.keyboard.press("Enter")
            # Parkir mouse ke area aman agar tidak pernah hovering di atas tombol Stop response
            try:
                await page.mouse.move(120, 120)
            except Exception:
                pass

            for _ in range(24):
                if STOP_REQUESTED:
                    return False
                await page.wait_for_timeout(500)
                try:
                    ed_txt = (await editor.inner_text() or "").strip()
                except Exception:
                    ed_txt = ""
                stop_on = await is_stop_active_deep(page)
                st_hs = await inspect_gemini_response_state_deep(page)
                resp_now = int(st_hs.get("resp_count", 0))
                imgs_now = await count_generated_images_deep(page)
                if (len(ed_txt) == 0) or (resp_now > before_resp_count) or stop_on or (imgs_now > before_gen_count):
                    handshake_ok = True
                    break

            if handshake_ok:
                break
            if submit_try == 0:
                print("[!] [Gemini Web] Klik Send tidak memicu generate (klik angin) — mencoba submit ulang...")
                try:
                    await human_move_and_click(page, editor)
                    await asyncio.sleep(0.3)
                except Exception:
                    pass

        if not handshake_ok:
            msg_err = f"Klik Send gagal memicu generate (klik angin 2x) untuk {label}."
            LAST_GEMINI_ERROR.update({"category": "TRANSIENT_ERROR", "reason": msg_err, "snippet": ""})
            print(f"[!] [Gemini Web] {msg_err}")
            await save_ui_tree_snapshot(page, f"gemini_send_no_reaction_{label}")
            return False

    # Pantau tiap 1 detik dengan 2-Fase (Phase-Aware Timer):
    # Fase 1 (maks 65d): tunggu Nano Banana benar-benar mulai; Fase 2 (budget 160d, hard-cap 230d): tunggu selesai render
    print(f"[Gemini Web] Menunggu tag <generated-image> baru untuk {label} (Fase 1 maks 65d -> Fase 2 budget 160d)...")
    start_ts = time.monotonic()
    elapsed_gen = 0
    last_log_mark = 0
    saw_stop_active = False
    generation_started = False
    gen_start_ts: float | None = None
    gen_start_elapsed: int | None = None
    error_category = ""
    error_snippet = ""
    is_stuck_spinner = False

    while True:
        if STOP_REQUESTED:
            print(f"[!] Generasi {label} dihentikan oleh STOP_SEMUA_AGENT.")
            return False
        await page.wait_for_timeout(1000)
        elapsed_gen = int(time.monotonic() - start_ts)

        cur_count = await count_generated_images_deep(page)
        if cur_count > before_gen_count:
            print(f"[+] <generated-image> baru terdeteksi untuk {label} setelah {elapsed_gen} detik.")
            break

        generating = await is_stop_active_deep(page)
        if generating:
            saw_stop_active = True

        # Fase 1 -> Fase 2: kunci generation_started HANYA jika indikator nyata Nano Banana/placeholder gambar aktif
        if not generation_started:
            gen_probe = await is_gemini_actively_generating(page)
            if gen_probe.get("active"):
                generation_started = True
                gen_start_ts = time.monotonic()
                gen_start_elapsed = elapsed_gen
                print(
                    f"[+] [Gemini Web] Fase 2 aktif (Nano Banana mulai di detik ke-{gen_start_elapsed}, "
                    f"{gen_probe.get('reason')}) — budget tunggu 160 detik."
                )

        # Fase 1 Guard — Detektor STUCK_SPINNER (batas 65 detik sejak Send/Redo)
        if not generation_started and elapsed_gen >= 65:
            stop_btn_loc = page.locator('button[aria-label*="Stop" i]:visible').last
            stop_btn_visible = False
            try:
                stop_btn_visible = await stop_btn_loc.count() > 0 and await stop_btn_loc.is_visible()
            except Exception:
                stop_btn_visible = False

            if generating or stop_btn_visible:
                recheck = await is_gemini_actively_generating(page)
                if recheck.get("active"):
                    generation_started = True
                    gen_start_ts = time.monotonic()
                    gen_start_elapsed = elapsed_gen
                    print(
                        f"[+] [Gemini Web] Fase 2 aktif (Nano Banana mulai di detik ke-{gen_start_elapsed}, "
                        f"{recheck.get('reason')}) — budget tunggu 160 detik."
                    )
                else:
                    diag_height = recheck.get("height", 0)
                    diag_text = str(recheck.get("deep_text") or "").strip()[:180]
                    print(
                        f"[!] [Gemini Web] Deteksi STUCK_SPINNER pada {label} "
                        f"(detik ke-{elapsed_gen}, tombol Stop masih aktif tanpa progres gambar | "
                        f"height={diag_height}px, deep_text='{diag_text or '(kosong)'}'). Menghentikan & retry..."
                    )
                    if stop_btn_visible:
                        if not await human_move_and_click(page, stop_btn_loc):
                            try:
                                await stop_btn_loc.click(timeout=3000)
                            except Exception:
                                pass
                        try:
                            await page.mouse.move(120, 120)
                        except Exception:
                            pass
                    await page.wait_for_timeout(2500)
                    error_category = "STUCK_SPINNER"
                    error_snippet = (
                        f"STUCK_SPINNER (Fase 1 detik ke-{elapsed_gen}, height={diag_height}px) untuk {label}."
                    )
                    is_stuck_spinner = True
                    break

        # Fase 2 Guard — Detektor NANO_BANANA_STALL (budget 160 detik sejak mulai, hard-cap total 230 detik)
        if generation_started and gen_start_ts is not None:
            phase2_elapsed = int(time.monotonic() - gen_start_ts)
            if phase2_elapsed >= 160 or elapsed_gen >= 230:
                print(
                    f"[!] [Gemini Web] Deteksi NANO_BANANA_STALL pada {label} "
                    f"(Fase 2 berjalan {phase2_elapsed}d, total {elapsed_gen}d). Menghentikan & retry bersih..."
                )
                stop_btn_loc = page.locator('button[aria-label*="Stop" i]:visible').last
                try:
                    if await stop_btn_loc.count() > 0 and await stop_btn_loc.is_visible():
                        if not await human_move_and_click(page, stop_btn_loc):
                            await stop_btn_loc.click(timeout=3000)
                        await page.mouse.move(120, 120)
                except Exception:
                    pass
                await page.wait_for_timeout(3000)
                error_category = "NANO_BANANA_STALL"
                error_snippet = (
                    f"NANO_BANANA_STALL (Fase 2 {phase2_elapsed}d / total {elapsed_gen}d) untuk {label}."
                )
                break

        # Deteksi cepat: Stop sudah hilang atau ikon Copy/Retry muncul, tetapi belum ada <generated-image>
        if elapsed_gen >= 4 and not generating:
            st_now = await inspect_gemini_response_state_deep(page)
            resp_grew = int(st_now.get("resp_count", 0)) > before_resp_count
            action_grew = int(st_now.get("action_count", 0)) > before_action_count
            if saw_stop_active or action_grew or (elapsed_gen >= 6 and resp_grew):
                await page.wait_for_timeout(2000)
                if await count_generated_images_deep(page) > before_gen_count:
                    print(f"[+] <generated-image> baru terdeteksi untuk {label} setelah verifikasi 2 detik.")
                    break
                st_confirm = await inspect_gemini_response_state_deep(page)
                last_txt = str(st_confirm.get("last_text") or "").strip()
                error_category = classify_gemini_text_error(last_txt)
                error_snippet = last_txt[:240]
                print(
                    f"[!] [Gemini Web] Deteksi cepat error {error_category} pada {label} "
                    f"(detik ke-{elapsed_gen}): '{error_snippet or '(respons kosong tanpa gambar)'}'"
                )
                break

        if elapsed_gen >= last_log_mark + 15:
            last_log_mark = (elapsed_gen // 15) * 15
            phase_lbl = f"Fase 2 ({int(time.monotonic() - gen_start_ts)}d/160d)" if (generation_started and gen_start_ts is not None) else "Fase 1 (menunggu Nano Banana)"
            print(f"[*] Masih menunggu <generated-image> untuk {label} ({elapsed_gen} detik | {phase_lbl})...")
        if not generation_started and elapsed_gen >= 180:
            error_category = "TIMEOUT_180S"
            error_snippet = f"Timeout 180 detik tanpa <generated-image> untuk {label}."
            print(f"[!] {error_snippet}")
            break

    # Auto-Recovery Bertingkat (TEXT_ONLY_RESPONSE, STUCK_SPINNER/NANO_BANANA_STALL -> /u/0/app + backup foto, Redo -> Try again)
    if error_category:
        if error_category == "TEXT_ONLY_RESPONSE" and _retry_attempt < 2:
            next_attempt = _retry_attempt + 1
            print(
                f"[!] [Gemini Web] Respons hanya berupa teks tanpa gambar (TEXT_ONLY_RESPONSE). "
                f"Membuka sesi baru & memastikan chip Images aktif (percobaan {next_attempt}/2)..."
            )
            await open_fresh_gemini_notebook_turn(page, f"TEXT_ONLY_RESPONSE retry {next_attempt}/2 {label}")
            return await generate_image_on_gemini(
                page,
                prompt_text=prompt_text,
                out_path=out_path,
                label=label,
                attach_files=attach_files,
                _retry_attempt=next_attempt,
                task_id=task_id,
                _use_native_retry_click=False,
                require_portrait_9_16=require_portrait_9_16,
                notify_bridge_on_fail=notify_bridge_on_fail,
                _skip_images_chip=False,
            )
        is_first_refusal_redo = error_category == "REFUSAL_FILTER" and (not _redo_used)
        max_stall_retries = 1 if error_category == "NANO_BANANA_STALL" else 2
        if error_category in ("STUCK_SPINNER", "NANO_BANANA_STALL") and _retry_attempt < max_stall_retries:
            next_attempt = _retry_attempt + 1
            fallback_url = "https://gemini.google.com/u/0/app"
            concise_prompt = condense_prompt_for_transient_retry(
                prompt_text,
                label=label,
                require_portrait=require_portrait_9_16,
                ultra_short=(next_attempt >= 2),
                max_story_chars=700,
            )
            retry_files = list(attach_files) if attach_files else None
            if retry_files:
                alt_prod = prepare_fallback_product_image(out_path.parent, retry_files)
                if alt_prod and alt_prod.exists():
                    swapped = False
                    new_files: list[Path] = []
                    for fp in retry_files:
                        if not swapped and "00_product_raw" in fp.name.lower():
                            new_files.append(alt_prod)
                            swapped = True
                        else:
                            new_files.append(fp)
                    if swapped:
                        retry_files = new_files
                        print(f"[*] [Auto-Recovery {error_category}] Menukar 00_product_raw.jpg -> cadangan bersih {alt_prod.name}.")
            print(
                f"[*] [Auto-Recovery {error_category} {next_attempt}/{max_stall_retries}] Pindah ke sesi bersih {fallback_url} "
                f"(chip Images aktif, prompt={len(concise_prompt)} char) untuk {label}..."
            )
            await open_fresh_gemini_notebook_turn(
                page,
                f"{error_category} fallback {next_attempt}/{max_stall_retries} {label}",
                target_url=fallback_url,
                allow_app_fallback=True,
            )
            return await generate_image_on_gemini(
                page,
                prompt_text=concise_prompt,
                out_path=out_path,
                label=label,
                attach_files=retry_files,
                _retry_attempt=next_attempt,
                task_id=task_id,
                _use_native_retry_click=False,
                require_portrait_9_16=require_portrait_9_16,
                notify_bridge_on_fail=notify_bridge_on_fail,
                _skip_images_chip=False,
                _redo_used=_redo_used,
            )
        if (error_category == "TRANSIENT_ERROR" and _retry_attempt < 2) or is_first_refusal_redo:
            next_attempt = min(_retry_attempt + 1, MAX_AUTO_RETRIES)
            wait_sec = random.uniform(4.0, 5.0) if next_attempt == 1 else 6.0
            await asyncio.sleep(wait_sec)
            has_redo = await page.locator(REDO_BUTTON_SELECTOR).count() > 0
            if has_redo:
                print(f"[*] [Auto-Recovery] Klik 2-langkah Redo (↻) -> Try again di tempat (percobaan {next_attempt}/2) untuk {label}...")
                return await generate_image_on_gemini(
                    page,
                    prompt_text=prompt_text,
                    out_path=out_path,
                    label=label,
                    attach_files=attach_files,
                    _retry_attempt=next_attempt,
                    task_id=task_id,
                    _use_native_retry_click=True,
                    require_portrait_9_16=require_portrait_9_16,
                    notify_bridge_on_fail=notify_bridge_on_fail,
                    _skip_images_chip=_skip_images_chip,
                    _redo_used=True,
                )
            # Fallback bila tombol Redo tidak ditemukan: buka /u/0/app dengan prompt ringkas
            fallback_url = "https://gemini.google.com/u/0/app"
            concise_prompt = condense_prompt_for_transient_retry(
                prompt_text,
                label=label,
                require_portrait=require_portrait_9_16,
                ultra_short=(next_attempt >= 2),
            )
            print(
                f"[*] [Auto-Recovery {next_attempt}/2] Tombol Redo tidak ditemukan -> pindah ke {fallback_url} "
                f"dengan prompt ringkas ({len(concise_prompt)} char) untuk {label}..."
            )
            await open_fresh_gemini_notebook_turn(
                page,
                f"TRANSIENT fallback {next_attempt}/2 {label}",
                target_url=fallback_url,
                allow_app_fallback=True,
            )
            return await generate_image_on_gemini(
                page,
                prompt_text=concise_prompt,
                out_path=out_path,
                label=label,
                attach_files=attach_files,
                _retry_attempt=next_attempt,
                task_id=task_id,
                _use_native_retry_click=False,
                require_portrait_9_16=require_portrait_9_16,
                notify_bridge_on_fail=notify_bridge_on_fail,
                _skip_images_chip=(next_attempt >= 2),
            )
        elif error_category == "REFUSAL_FILTER" and _retry_attempt < MAX_AUTO_RETRIES:
            if out_path.name == "01_product_set.png":
                alt_img = prepare_fallback_product_image(out_path.parent, attach_files)
                retry_files = [alt_img] if alt_img else attach_files
                concise_catalog = condense_prompt_for_transient_retry(
                    prompt_text,
                    label=label,
                    require_portrait=require_portrait_9_16,
                    ultra_short=False,
                )
                print(
                    f"[*] [Auto-Recovery REFUSAL 2/2] Buka chat baru di Notebook dengan foto "
                    f"({alt_img.name if alt_img else 'asli'}) & prompt katalog ringkas ({len(concise_catalog)} char) untuk {label}..."
                )
                await open_fresh_gemini_notebook_turn(page, f"REFUSAL retry 2 crop-catalog {label}")
                return await generate_image_on_gemini(
                    page,
                    prompt_text=concise_catalog,
                    out_path=out_path,
                    label=label,
                    attach_files=retry_files,
                    _retry_attempt=2,
                    task_id=task_id,
                    require_portrait_9_16=require_portrait_9_16,
                    notify_bridge_on_fail=notify_bridge_on_fail,
                )
            else:
                print(f"[*] [Auto-Recovery REFUSAL 2/2] Membuka chat baru & menetralkan prompt untuk {label}...")
                neutral_prompt = sanitize_prompt_for_refusal_retry(prompt_text)
                await open_fresh_gemini_notebook_turn(page, f"REFUSAL retry 2 {label}")
                return await generate_image_on_gemini(
                    page,
                    prompt_text=neutral_prompt,
                    out_path=out_path,
                    label=label,
                    attach_files=attach_files,
                    _retry_attempt=2,
                    task_id=task_id,
                    require_portrait_9_16=require_portrait_9_16,
                    notify_bridge_on_fail=notify_bridge_on_fail,
                )
        elif error_category == "TURN_LIMIT" and _retry_attempt < 2:
            print(f"[*] [Auto-Recovery TURN_LIMIT {_retry_attempt + 1}/2] Jeda 12 detik lalu buka chat baru di Notebook untuk {label}...")
            await page.wait_for_timeout(12000)
            await open_fresh_gemini_notebook_turn(page, f"TURN_LIMIT retry {_retry_attempt + 1}/2 {label}")
            return await generate_image_on_gemini(
                page,
                prompt_text=prompt_text,
                out_path=out_path,
                label=label,
                attach_files=attach_files,
                _retry_attempt=_retry_attempt + 1,
                task_id=task_id,
                require_portrait_9_16=require_portrait_9_16,
                notify_bridge_on_fail=notify_bridge_on_fail,
            )

        # Jaring Pengaman "Smart Pause 120 Detik + Clean CDP Detach" sebelum Hard-Stop
        recovered_manually = False
        if error_category in ("TRANSIENT_ERROR", "REFUSAL_FILTER", "STUCK_SPINNER", "NANO_BANANA_STALL"):
            target_url = page.url or CONFIG["gemini_url"]
            cdp_ctx = getattr(page, "_stealth_cdp_ctx", None)
            cdp_url_local = (cdp_ctx or {}).get("cdp_url") or f"http://127.0.0.1:{CONFIG['cdp_port']}"

            if isinstance(cdp_ctx, dict) and (cdp_ctx.get("pw") is not None or cdp_ctx.get("browser") is not None):
                await detach_flowstudio_cdp_stealth(cdp_ctx.get("pw"), cdp_ctx.get("browser"))
                cdp_ctx["pw"] = None
                cdp_ctx["browser"] = None
                print(
                    f"[*] [SMART PAUSE] CDP dilepas sementara (Chrome :{CONFIG['cdp_port']} tetap hidup bersih tanpa klien CDP)."
                )

            NEEDS_MANUAL_ACTION = True
            MANUAL_REASON = "CDP dilepas sementara — klik Buka Chrome lalu tekan ikon Redo (↻) sekali"
            print(
                f"[!] [SMART PAUSE 120d] {label} masih {error_category} setelah auto-Redo. "
                f"Menunggu 1 klik Redo (↻) manual di Chrome FlowStudio (cek tiap 9 detik, maks 120 detik)..."
            )
            elapsed_pause = 0
            while elapsed_pause < 120 and not STOP_REQUESTED:
                step_wait = min(9, 120 - elapsed_pause)
                for _ in range(step_wait):
                    if STOP_REQUESTED:
                        break
                    await asyncio.sleep(1.0)
                    elapsed_pause += 1
                if STOP_REQUESTED:
                    break

                probe_pw = None
                probe_browser = None
                keep_reconnected = False
                try:
                    probe_pw, probe_browser, probe_tab = await connect_flowstudio_cdp_stealth(
                        cdp_url_local,
                        silent=True,
                        prefer_url_substr=target_url,
                    )
                    if await count_generated_images_deep(probe_tab) > before_gen_count:
                        recovered_manually = True
                        keep_reconnected = True
                        page = probe_tab
                        if isinstance(cdp_ctx, dict):
                            cdp_ctx["pw"] = probe_pw
                            cdp_ctx["browser"] = probe_browser
                            cdp_ctx["page"] = probe_tab
                            setattr(page, "_stealth_cdp_ctx", cdp_ctx)
                        print(
                            f"[+] [SMART PAUSE] Gambar baru terdeteksi pada detik ke-{elapsed_pause} setelah Redo manual! "
                            f"Koneksi CDP disambungkan kembali untuk unduh & lanjut pipeline..."
                        )
                        break
                except Exception as exc_probe:
                    print(f"[*] [SMART PAUSE] Cek sementara detik ke-{elapsed_pause} tertunda: {exc_probe}")
                finally:
                    if not keep_reconnected:
                        await detach_flowstudio_cdp_stealth(probe_pw, probe_browser)

                print(f"[*] [SMART PAUSE] Belum ada gambar baru untuk {label} ({elapsed_pause}/120 detik), CDP tetap dilepas...")

            NEEDS_MANUAL_ACTION = False
            MANUAL_REASON = ""
            if recovered_manually and HEADLESS_MODE and BROWSER_STATE == "visible_manual":
                set_flow_chrome_window_visibility(False)
            elif not recovered_manually and isinstance(cdp_ctx, dict) and cdp_ctx.get("pw") is None:
                try:
                    rec_pw, rec_browser, rec_tab = await connect_flowstudio_cdp_stealth(
                        cdp_url_local,
                        silent=True,
                        prefer_url_substr=target_url,
                    )
                    cdp_ctx["pw"] = rec_pw
                    cdp_ctx["browser"] = rec_browser
                    cdp_ctx["page"] = rec_tab
                    page = rec_tab
                    setattr(page, "_stealth_cdp_ctx", cdp_ctx)
                except Exception:
                    pass

        if not recovered_manually:
            # Fail-Safe: semua retry + Smart Pause habis -> simpan screenshot, log error, dan kirim notifikasi singkat ke bridge
            reason_str = f"{error_category}: {error_snippet or 'Gagal generate gambar di Gemini Web'}"
            LAST_GEMINI_ERROR.update({"category": error_category, "reason": reason_str, "snippet": error_snippet})
            debug_shot = Path(__file__).resolve().parent / "debug_gemini_asset.png"
            diag_payload = {
                "phase": "phase2_rendering" if generation_started else "phase1_waiting_start",
                "elapsed_sec": elapsed_gen,
                "generation_started": generation_started,
                "gen_start_elapsed": gen_start_elapsed,
                "stuck_spinner_triggered": is_stuck_spinner,
                "retry_attempt": _retry_attempt,
                "healed_selectors_used": list(_SESSION_HEALED_USED[-12:]),
                "aspect_ratio_selected": aspect_ratio_selected,
                "last_response_snippet": error_snippet[:240],
            }
            try:
                await page.screenshot(path=str(debug_shot), full_page=False)
                await save_ui_tree_snapshot(
                    page,
                    f"gemini_{error_category.lower()}_{label}",
                    diagnostics=diag_payload,
                )
                print(f"[!] [FAIL-SAFE] {label} gagal setelah auto-recovery & Smart Pause ({reason_str}). Screenshot: {debug_shot}")
            except Exception as exc_ss:
                print(f"[!] [FAIL-SAFE] {label} gagal ({reason_str}); gagal simpan screenshot: {exc_ss}")
            if task_id and notify_bridge_on_fail:
                post_to_muse_bridge(
                    sender="FlowWorker",
                    recipient="Manager",
                    task_id=task_id,
                    event_type="FLOW_GEMINI_ERROR",
                    content=(
                        f"[FLOW_GEMINI_ERROR] Gagal generate {label} pada Gemini Web setelah auto-recovery.\n"
                        f"Kategori: {error_category}\n"
                        f"Respons Gemini: {error_snippet or '(kosong)'}"
                    ),
                    metadata={
                        "stage": "gemini_error",
                        "label": label,
                        "gemini_error_category": error_category,
                        "gemini_error_reason": reason_str,
                    },
                )
            return False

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
        if require_portrait_9_16:
            img_w, img_h = _get_image_dimensions(
                out_path,
                fallback_w=int(img_info.get("width") or 0),
                fallback_h=int(img_info.get("height") or 0),
            )
            if img_w > 0 and img_h > 0 and img_w > img_h:
                print(
                    f"[!] [ASPECT-RATIO] {label} ter-render LANDSCAPE ({img_w}x{img_h}), "
                    f"padahal wajib PORTRAIT 9:16 (tinggi > lebar). Menghapus file salah..."
                )
                try:
                    out_path.unlink(missing_ok=True)
                except Exception:
                    pass
                if _retry_attempt < 1:
                    print(f"[*] [Auto-Recovery ASPECT-RATIO 1/1] Buka chat baru & paksa orientasi VERTICAL 9:16 PORTRAIT untuk {label}...")
                    portrait_override = (
                        "CRITICAL ORIENTATION OVERRIDE: Output MUST be a VERTICAL 9:16 PORTRAIT image "
                        "(height strictly greater than width, e.g. 768x1344 smartphone vertical frame). "
                        "NEVER output a 16:9 landscape image, NEVER output a 11-panel reference sheet or character sheet.\n\n"
                        + prompt_text
                    )
                    await open_fresh_gemini_notebook_turn(page, f"WRONG_ASPECT_RATIO retry {label}")
                    return await generate_image_on_gemini(
                        page,
                        prompt_text=portrait_override,
                        out_path=out_path,
                        label=label,
                        attach_files=attach_files,
                        _retry_attempt=_retry_attempt + 1,
                        task_id=task_id,
                        require_portrait_9_16=True,
                    )
                reason_ar = f"WRONG_ASPECT_RATIO: {label} tetap landscape ({img_w}x{img_h}) setelah retry portrait 9:16"
                LAST_GEMINI_ERROR.update({"category": "WRONG_ASPECT_RATIO", "reason": reason_ar, "snippet": f"{img_w}x{img_h}"})
                print(f"[!] [FAIL-SAFE] {reason_ar}")
                return False
            elif img_w > 0 and img_h > 0:
                print(f"[+] [ASPECT-RATIO] {label} terverifikasi PORTRAIT ({img_w}x{img_h}).")
        print(f"[+] {label} tersimpan ke: {out_path}")
        return True

    debug_shot = Path(__file__).resolve().parent / "debug_gemini_asset.png"
    try:
        await page.screenshot(path=str(debug_shot), full_page=False)
        await save_ui_tree_snapshot(page, f"gemini_img_failed_{label}")
        print(f"[!] Gagal menyimpan gambar {label}. Screenshot disimpan ke: {debug_shot}")
    except Exception as exc:
        print(f"[!] Gagal menyimpan gambar {label} (gagal simpan screenshot: {exc}).")
    return False


def clean_flow_prompt(raw_prompt: str) -> str:
    """Bersihkan catatan instruksi kurung siku seperti [First frame to upload in Flow: ...] dari prompt video."""
    lines: list[str] = []
    for line in (raw_prompt or "").splitlines():
        stripped = line.strip()
        if re.match(r"^\[(?:first\s*frame|upload|catatan|note|ingredients?)[^\]]*\]$", stripped, flags=re.IGNORECASE):
            continue
        cleaned = re.sub(
            r"\[(?:first\s*frame\s*to\s*upload[^\]]*|upload\s+[^\]]*ingredients?[^\]]*)\]",
            "",
            line,
            flags=re.IGNORECASE,
        ).strip()
        if cleaned:
            lines.append(cleaned)
    return "\n".join(lines).strip()


def split_flow_prompt_mode(raw_prompt: str) -> dict[str, str]:
    """Deteksi mode 8 detik (ONE-SHOT / ONE-MOMENT) vs 15 detik 2 tahap (EXTEND: CLIP PART 1 [00:00-00:08] + CLIP PART 2 EXTEND [00:08-00:15])."""
    cleaned = clean_flow_prompt(raw_prompt)
    part2_match = re.search(
        r"(?:^|\n)\s*(?:#+\s*)?(?:\*\*)?(?:CLIP\s*PART\s*2\s*(?:EXTEND)?|PART\s*2\s*EXTEND)(?:\s*\[[^\]]+\])?(?:\*\*)?",
        cleaned,
        flags=re.IGNORECASE,
    )
    if not part2_match:
        return {"mode": "one-shot", "part1": cleaned, "part2": ""}

    idx2 = part2_match.start()
    part1_raw = cleaned[:idx2].strip()
    part2_body = cleaned[idx2:].strip()

    # Sertakan header lock (CHARACTER LOCK / PRODUCT LOCK / ENVIRONMENT LOCK / STYLE) ke part2 bila ada sebelum CLIP PART 1
    part1_match = re.search(
        r"(?:^|\n)\s*(?:#+\s*)?(?:\*\*)?(?:CLIP\s*PART\s*1|PART\s*1)(?:\s*\[[^\]]+\])?(?:\*\*)?",
        part1_raw,
        flags=re.IGNORECASE,
    )
    header_lock = part1_raw[: part1_match.start()].strip() if part1_match else ""
    part2_full = f"{header_lock}\n\n{part2_body}".strip() if header_lock else part2_body

    return {
        "mode": "extend",
        "part1": part1_raw,
        "part2": part2_full,
    }


async def _submit_flow_prompt(page, editor_selector: str, prompt_text: str, stage_label: str) -> bool:
    try:
        # Pengaman anti-backdrop: pastikan tidak ada overlay CDK yang menghalangi klik editor ProseMirror
        backdrop = page.locator(".cdk-overlay-backdrop.cdk-overlay-backdrop-showing").first
        if await backdrop.count() > 0 and await backdrop.is_visible():
            print(f"[*] [Google Flow] Backdrop overlay masih terlihat sebelum {stage_label}, menekan Escape...")
            await page.keyboard.press("Escape")
            await page.wait_for_timeout(500)

        editor = page.locator(editor_selector).first
        await editor.wait_for(state="visible", timeout=25000)
        await editor.click()
        await page.wait_for_timeout(250)
        await page.keyboard.press("Control+A")
        await page.keyboard.press("Backspace")
        await page.keyboard.insert_text(prompt_text)
        await page.wait_for_timeout(600)
    except Exception as exc:
        await save_flow_debug(page, f"{stage_label} gagal saat mengisi editor ProseMirror ({exc}).")
        return False

    submit_sel = 'flow-generate-icon-button button[type="submit"][aria-label="Start generation"], button[type="submit"][aria-label="Start generation"]'
    submit_btn = page.locator(submit_sel).first
    submit_ready = False
    for _ in range(20):
        if await submit_btn.count() > 0:
            disabled_attr = await submit_btn.get_attribute("disabled")
            aria_disabled = await submit_btn.get_attribute("aria-disabled")
            if disabled_attr is None and aria_disabled != "true":
                submit_ready = True
                break
        await page.wait_for_timeout(500)

    if not submit_ready:
        await save_flow_debug(page, f"{stage_label} gagal: Tombol 'Start generation' masih disabled.")
        return False

    # Pre-Submit Gate: pastikan tidak ada backdrop & catat baseline panel kanan sebelum klik Start generation
    backdrop = page.locator(".cdk-overlay-backdrop.cdk-overlay-backdrop-showing").first
    if await backdrop.count() > 0 and await backdrop.is_visible():
        await page.keyboard.press("Escape")
        await page.wait_for_timeout(400)

    try:
        before_panel_len = await page.evaluate("() => String((document.body && document.body.innerText) || '').length")
    except Exception:
        before_panel_len = 0

    for flow_try in range(2):
        try:
            await submit_btn.click(timeout=8000)
            print(f"[+] [Google Flow] {stage_label}: Tombol 'Start generation' diklik (upaya {flow_try + 1}/2).")
        except Exception as exc:
            await save_flow_debug(page, f"{stage_label} gagal saat mengklik 'Start generation' ({exc}).")
            return False

        # Post-Click Handshake 15 detik: pastikan ProseMirror kosong ATAU panel kanan memunculkan turn/indikator baru
        flow_hs_ok = False
        for _ in range(30):
            await page.wait_for_timeout(500)
            try:
                ed_now = (await editor.inner_text() or "").strip()
            except Exception:
                ed_now = ""
            try:
                panel_len_now = await page.evaluate("() => String((document.body && document.body.innerText) || '').length")
            except Exception:
                panel_len_now = before_panel_len
            if len(ed_now) == 0 or abs(panel_len_now - before_panel_len) >= 25:
                flow_hs_ok = True
                break

        if flow_hs_ok:
            return True
        if flow_try == 0:
            print("[!] [Google Flow] Klik 'Start generation' tidak bereaksi — mencoba klik ulang...")

    await save_flow_debug(page, f"{stage_label} gagal: Klik 'Start generation' tidak bereaksi setelah 2x percobaan.")
    return False


async def _probe_flow_video_via_filter_hover(page, before_videos: int) -> dict[str, Any] | None:
    """UI baru Google Flow: klik filter 'Videos' lalu hover tile video terbaru agar <video src> ter-mount di DOM."""
    try:
        vbtn = page.locator('button[aria-label="Videos"]').first
        if await vbtn.count() > 0 and await vbtn.is_visible():
            cls = (await vbtn.get_attribute("class") or "").lower()
            if "is-active" not in cls:
                await vbtn.click(timeout=5000)
                await page.wait_for_timeout(1500)
    except Exception:
        pass

    tile_coords = await page.evaluate(
        """() => {
            const cands = Array.from(document.querySelectorAll(
                'cdk-virtual-scroll-viewport.tiles-container img, ' +
                'cdk-virtual-scroll-viewport.tiles-container video, ' +
                '.tiles-container .tile'
            ));
            for (const el of cands) {
                const r = el.getBoundingClientRect();
                if (r.width >= 60 && r.height >= 60 && r.left < 850 && r.top > 70) {
                    return { cx: Math.round(r.left + r.width / 2), cy: Math.round(r.top + r.height / 2) };
                }
            }
            return null;
        }"""
    )
    if not tile_coords:
        return None

    try:
        await page.mouse.move(tile_coords["cx"], tile_coords["cy"])
        await page.wait_for_timeout(1500)
    except Exception:
        return None

    vid_info = await page.evaluate(
        """(coords) => {
            const videos = Array.from(document.querySelectorAll('cdk-virtual-scroll-viewport.tiles-container video, video'));
            const valid = videos
                .map((v) => {
                    const s = v.currentSrc || v.getAttribute('src') || (v.querySelector('source')?.getAttribute('src') || '');
                    return {
                        src: s,
                        ready: v.readyState || 0,
                        cx: coords.cx,
                        cy: coords.cy,
                    };
                })
                .filter((item) => item.src && item.src !== 'about:blank' && item.src.length > 10);
            return valid.length ? valid[valid.length - 1] : null;
        }""",
        tile_coords,
    )
    return vid_info


async def _wait_for_new_flow_video(page, before_videos: int, stage_label: str) -> dict[str, Any] | None:
    print(f"[Google Flow] {stage_label}: Memantau .virtual-scroll-container & filter Videos (maks 300 detik)...")
    approved_credit_prompt = False
    approve_sel = (
        'div[role="radio"][aria-label="Approve"], '
        '[role="radio"]:has-text("Approve"):not(:has-text("Always"))'
    )
    cancel_phrases = (
        "confirmation timed out",
        "generation was cancelled",
        "was cancelled",
        "not enough credits",
        "insufficient credits",
        "couldn't generate",
        "could not generate",
        "unable to generate",
    )

    try:
        initial_play_tiles = await page.evaluate(
            """() => Array.from(document.querySelectorAll('cdk-virtual-scroll-viewport.tiles-container mat-icon')).filter(
                el => (el.innerText || el.textContent || '').trim().toLowerCase() === 'play_circle'
            ).length"""
        )
    except Exception:
        initial_play_tiles = 0

    for tick in range(150):
        if STOP_REQUESTED:
            print(f"[!] [Google Flow] {stage_label} dihentikan oleh STOP_SEMUA_AGENT.")
            return None

        await page.wait_for_timeout(2000)
        vid_info = await page.evaluate(
            """(prevCount) => {
                const container = document.querySelector('cdk-virtual-scroll-viewport.tiles-container .virtual-scroll-container, .virtual-scroll-container');
                const isEmpty = container ? container.classList.contains('is-empty') : false;
                if (isEmpty) return null;
                const videos = Array.from(document.querySelectorAll('cdk-virtual-scroll-viewport.tiles-container video, video'));
                if (!videos.length) return null;
                const valid = videos
                    .map((v) => {
                        const s = v.currentSrc || v.getAttribute('src') || (v.querySelector('source')?.getAttribute('src') || '');
                        const r = v.getBoundingClientRect();
                        return {
                            src: s,
                            ready: v.readyState || 0,
                            cx: Math.round(r.left + r.width / 2),
                            cy: Math.round(r.top + r.height / 2),
                        };
                    })
                    .filter((item) => item.src && item.src !== 'about:blank' && item.src.length > 10);
                if (!valid.length) return null;
                if (valid.length <= prevCount && prevCount > 0) return null;
                return valid[valid.length - 1];
            }""",
            before_videos,
        )
        if vid_info and vid_info.get("src"):
            print(f"[+] [Google Flow] {stage_label}: Video baru terdeteksi ({vid_info['src'][:75]}...).")
            return vid_info

        # Cek teks panel kanan untuk deteksi cepat pembatalan/kredit atau kondisi sebelum Approve
        try:
            body_tail = await page.evaluate(
                "() => String((document.body && document.body.innerText) || '').slice(-2500).toLowerCase()"
            )
        except Exception:
            body_tail = ""

        cancel_hit = next((p for p in cancel_phrases if p in body_tail), "")
        has_soft_cancel = cancel_hit or ("was cancelled" in body_tail)

        # Auto-klik konfirmasi kredit 'Approve' + Handshake 5 detik (aman kredit — maksimal 1x per klip)
        if not approved_credit_prompt and not has_soft_cancel:
            try:
                approve_btn = page.locator(approve_sel).last
                if await approve_btn.count() > 0 and await approve_btn.is_visible():
                    await page.wait_for_timeout(500)
                    for app_try in range(2):
                        ok_app = await human_move_and_click(page, approve_btn)
                        if not ok_app:
                            await approve_btn.click(timeout=5000)

                        # Verifikasi dalam 5 detik bahwa status berubah (aria-checked=true atau Approve hilang/disabled)
                        app_confirmed = False
                        for _ in range(10):
                            await page.wait_for_timeout(500)
                            try:
                                if await approve_btn.count() == 0 or not await approve_btn.is_visible():
                                    app_confirmed = True
                                    break
                                checked_attr = (await approve_btn.get_attribute("aria-checked") or "").lower()
                                dis_attr = await approve_btn.get_attribute("disabled")
                                adis_attr = (await approve_btn.get_attribute("aria-disabled") or "").lower()
                                if checked_attr == "true" or dis_attr is not None or adis_attr == "true":
                                    app_confirmed = True
                                    break
                            except Exception:
                                app_confirmed = True
                                break
                        if app_confirmed:
                            break
                        if app_try == 0:
                            print("[*] [Google Flow] Tombol 'Approve' belum bereaksi dalam 5 detik — mencoba klik ulang 1x...")

                    approved_credit_prompt = True
                    print(
                        "[+] [Google Flow] Langkah 5: Konfirmasi kredit Flow ('Approve') terdeteksi dan diklik otomatis (maks 1x per klip)."
                    )
                    continue
                elif ("approve" in body_tail) and ("credit" in body_tail or "kredit" in body_tail):
                    healed_app = await auto_heal_find_and_click(
                        page,
                        "flow_approve_radio",
                        [approve_sel],
                        {
                            "aria_keywords": ["approve"],
                            "text_keywords": ["approve"],
                            "roles": ["radio", "button"],
                            "exclude_keywords": ["always", "reject", "cancel"],
                        },
                        use_human_click=True,
                        pick_last=True,
                    )
                    if healed_app:
                        approved_credit_prompt = True
                        print("[+] [Google Flow] Langkah 5: Konfirmasi kredit 'Approve' diklik otomatis via Self-Heal (maks 1x per klip).")
                        continue
            except Exception as exc_app:
                print(f"[*] [Google Flow] Gagal klik tombol Approve ({exc_app}), akan dicoba lagi...")

        # Deteksi cepat pembatalan / kehabisan kredit (jangan tunggu 300 detik sia-sia)
        if cancel_hit:
            LAST_FLOW_ERROR["reason"] = f"{stage_label} dibatalkan/error oleh Google Flow ('{cancel_hit}')."
            print(f"[!] [Google Flow] {LAST_FLOW_ERROR['reason']} Menghentikan tunggu lebih awal.")
            await save_ui_tree_snapshot(page, "flow_step5_cancelled_or_error")
            return None

        # Deteksi UI baru Flow: tile video berikon play_circle & tombol filter 'Videos' -> hover tile untuk mount <video src>
        if (tick + 1) % 4 == 0:
            try:
                grid_sig = await page.evaluate(
                    """() => {
                        const vbtn = document.querySelector('button[aria-label="Videos"]');
                        const playCount = Array.from(document.querySelectorAll('cdk-virtual-scroll-viewport.tiles-container mat-icon')).filter(
                            el => (el.innerText || el.textContent || '').trim().toLowerCase() === 'play_circle'
                        ).length;
                        return { has_videos_btn: Boolean(vbtn), play_count: playCount };
                    }"""
                )
            except Exception:
                grid_sig = {"has_videos_btn": False, "play_count": 0}

            if grid_sig.get("play_count", 0) > initial_play_tiles or (
                grid_sig.get("has_videos_btn") and tick >= 12
            ):
                probed = await _probe_flow_video_via_filter_hover(page, before_videos)
                if probed and probed.get("src"):
                    print(
                        f"[+] [Google Flow] {stage_label}: Video baru terdeteksi via filter Videos + hover tile "
                        f"({probed['src'][:75]}...)."
                    )
                    return probed

        if (tick + 1) % 15 == 0:
            print(f"[*] [Google Flow] {stage_label}: Masih menunggu render video ({(tick + 1) * 2} detik)...")
    return None


def _is_valid_mp4_bytes(data: bytes) -> bool:
    if not data or len(data) <= 50_000:
        return False
    head = data[:64]
    return (b"ftyp" in head) or (b"moov" in head) or (b"mdat" in head)


async def _download_flow_video(
    page,
    vid_info: dict[str, Any],
    out_video_path: Path,
    existing_mp4s: set[str],
) -> bool:
    t0 = time.time()
    vsrc = str(vid_info.get("src") or "").strip()
    out_video_path.parent.mkdir(parents=True, exist_ok=True)
    print(f"[Google Flow] [5a] Cek URL video ({vsrc[:90]}...)")

    # [5b-1] METODE UTAMA: page.context.request.get langsung (cepat, bebas hang tombol hidden 12 menit)
    if vsrc.startswith("http://") or vsrc.startswith("https://"):
        print("[Google Flow] [5b] Mengunduh video langsung via request.get (timeout 60 detik)...")
        try:
            resp = await page.context.request.get(vsrc, timeout=60000)
            ctype = (resp.headers.get("content-type") or "").lower()
            if resp.ok:
                raw_vid = await resp.body()
                is_mp4 = _is_valid_mp4_bytes(raw_vid)
                if raw_vid and len(raw_vid) > 50_000 and ("video/" in ctype or is_mp4):
                    out_video_path.write_bytes(raw_vid)
                    elapsed = round(time.time() - t0, 1)
                    print(
                        f"[+] [Google Flow] [5c] Validasi MP4 OK ({len(raw_vid)} bytes, "
                        f"Content-Type='{ctype or 'binary'}', ftyp={is_mp4}, {elapsed} dtk) -> {out_video_path}"
                    )
                    return True
                print(f"[*] [5b] Respons request.get bukan video valid (len={len(raw_vid)}, ctype='{ctype}').")
            else:
                print(f"[*] [5b] request.get HTTP {resp.status}, lanjut fallback...")
        except Exception as exc:
            print(f"[*] [5b] request.get gagal ({exc}), lanjut fallback fetch blob...")

    # [5b-2] Fallback fetch blob di dalam browser (berguna untuk blob: URL)
    if vsrc:
        try:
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
                raw_bytes = base64.b64decode(b64_vid.split(",", 1)[1])
                if _is_valid_mp4_bytes(raw_bytes) or len(raw_bytes) > 50_000:
                    out_video_path.write_bytes(raw_bytes)
                    elapsed = round(time.time() - t0, 1)
                    print(f"[+] [Google Flow] [5c] Validasi MP4 via fetch blob OK ({len(raw_bytes)} bytes, {elapsed} dtk) -> {out_video_path}")
                    return True
        except Exception as exc:
            print(f"[*] [5b] Fallback fetch blob gagal ({exc}), lanjut fallback tombol Download (:visible, 8 dtk)...")

    # [5b-3] Fallback tombol Download (:visible + timeout pendek 15 detik, termasuk buka detail /edit/ bila perlu)
    try:
        if vid_info.get("cx", 0) > 0 and vid_info.get("cy", 0) > 0:
            await page.mouse.move(vid_info["cx"], vid_info["cy"])
            await page.wait_for_timeout(600)
        dl_sel = (
            'button[aria-label="Download media"]:visible, '
            'button[aria-label*="Download" i]:visible, button[aria-label*="Unduh" i]:visible, '
            '.cdk-overlay-container button:has-text("Download"):visible'
        )
        dl_btn = page.locator(dl_sel).last
        if await dl_btn.count() == 0 and vid_info.get("cx", 0) > 0 and vid_info.get("cy", 0) > 0:
            await page.mouse.click(vid_info["cx"], vid_info["cy"])
            await page.wait_for_timeout(2000)
            dl_btn = page.locator(dl_sel).last
        if await dl_btn.count() > 0 and await dl_btn.is_visible():
            async with page.expect_download(timeout=15000) as dl_info:
                await dl_btn.click(timeout=8000)
            dl = await dl_info.value
            await dl.save_as(str(out_video_path))
            if out_video_path.exists() and out_video_path.stat().st_size > 50_000:
                elapsed = round(time.time() - t0, 1)
                print(f"[+] [Google Flow] [5c] Validasi MP4 via tombol Download OK ({out_video_path.stat().st_size} bytes, {elapsed} dtk).")
                return True
    except Exception as exc:
        print(f"[*] [5b] Fallback tombol Download tidak tertangkap dalam 8 dtk ({exc}).")

    # [5b-4] Fallback cek file .mp4 baru di Downloads
    for mp4 in CONFIG["browser_downloads"].glob("*.mp4"):
        if mp4.name not in existing_mp4s and mp4.stat().st_size > 50_000:
            await page.wait_for_timeout(1500)
            shutil.move(str(mp4), str(out_video_path))
            print(f"[+] [Google Flow] [5c] Video dipindahkan dari Downloads ke: {out_video_path}")
            return True

    return False


async def save_flow_debug(page, step_msg: str) -> None:
    debug_path = Path(__file__).resolve().parent / "debug_google_flow.png"
    try:
        await page.screenshot(path=str(debug_path), full_page=False)
        await save_ui_tree_snapshot(page, f"google_flow_{step_msg[:30]}")
        print(f"[!] [Google Flow] {step_msg} | Screenshot disimpan ke: {debug_path}")
    except Exception as exc:
        print(f"[!] [Google Flow] {step_msg} (gagal simpan debug_google_flow.png: {exc})")


async def configure_flow_step2_settings(page, prefer_frames: bool = True) -> bool:
    """Langkah 2/5 Google Flow: Cek cepat visibilitas Settings trigger; bila hidden di UI baru, skip bersih tanpa debug dump."""
    print("[Google Flow] Langkah 2/5: Mengatur mode Video (Veo/Omni) & rasio 9:16...")
    settings_selector = (
        'button.settings-trigger-button[aria-label="Settings trigger"], '
        'button.settings-trigger-button, '
        'button[aria-label*="Settings trigger" i]'
    )
    overlay = page.locator(".cdk-overlay-container")
    try:
        settings_btn = page.locator(settings_selector).first
        if await settings_btn.count() == 0 or not await settings_btn.is_visible():
            print("[Google Flow] [2a] Settings trigger lama tersembunyi di UI baru, lanjut dengan prompt rasio 9:16 eksplisit.")
            return False

        print("[Google Flow] [2a] Mencari & klik Settings trigger...")
        await settings_btn.click(timeout=10000)

        print("[Google Flow] [2b] Menunggu overlay settings terbuka...")
        await overlay.locator('button[role="radio"]').first.wait_for(state="visible", timeout=8000)
        await page.wait_for_timeout(400)

        print("[Google Flow] [2c] Memilih mode Video & tipe input First Frame (Frames)...")
        video_radio = overlay.locator('button[role="radio"]:has-text("Video"), button:has-text("Video")').first
        if await video_radio.count() > 0:
            await video_radio.click(timeout=8000)
            await page.wait_for_timeout(400)

        if prefer_frames:
            frames_radio = overlay.locator('button[role="radio"]:has-text("Frames"), button:has-text("Frames")').first
            if await frames_radio.count() > 0:
                await frames_radio.click(timeout=8000)
                await page.wait_for_timeout(400)
                print("[+] [Google Flow] Mode input 'Frames' (First Frame) dipilih.")

        print("[Google Flow] [2d] Memilih rasio 9:16 & jumlah output hemat (x1)...")
        ratio_radio = overlay.locator(
            'button[role="radio"]:has-text("9:16"), button:has-text("9:16"), '
            'button[role="radio"]:has-text("crop_9_16"), button:has-text("Portrait")'
        ).first
        if await ratio_radio.count() > 0:
            await ratio_radio.click(timeout=8000)
            await page.wait_for_timeout(400)
            print("[+] [Google Flow] Rasio 9:16 dipilih.")

        x1_radio = overlay.locator('button[role="radio"]:has-text("x1")').first
        if await x1_radio.count() > 0:
            try:
                await x1_radio.click(timeout=5000)
                await page.wait_for_timeout(300)
                print("[+] [Google Flow] Output count x1 dipilih (hemat Flow Credits).")
            except Exception:
                pass

        print("[Google Flow] [2e] Menutup overlay settings...")
        await page.keyboard.press("Escape")
        await page.wait_for_timeout(500)
        if await overlay.locator('button[role="radio"]').count() > 0:
            await page.keyboard.press("Escape")
            await page.wait_for_timeout(400)
        print("[+] [Google Flow] Langkah 2/5 selesai.")
        return True
    except Exception as exc:
        print(f"[!] [Google Flow] Langkah 2/5 gagal/timeout ({exc}). Menyimpan snapshot debug...")
        await save_ui_tree_snapshot(page, "flow_step2_settings")
        await save_flow_debug(page, f"Langkah 2/5 gagal/timeout: {exc}")
        try:
            await page.keyboard.press("Escape")
        except Exception:
            pass
        return False


async def generate_video_on_flow(
    page,
    flow_prompt: str,
    first_frame_path: Path | None,
    out_video_path: Path,
    extra_ingredients: list[Path] | None = None,
    format_audio: str = "SILENT_ACTION_BROLL",
    project_type: str = "affiliate",
) -> bool:
    print("[Google Flow] Langkah 1/5: Membuka beranda Google Flow & menyiapkan project baru...")
    await wait_if_google_login(page, "Google Flow")
    try:
        await page.wait_for_load_state("domcontentloaded", timeout=15000)
    except Exception:
        pass
    await page.wait_for_timeout(3000)

    # Pengaman: jika halaman nyasar ke /404 atau tampil "Error: 404", kembali ke https://flow.google.com/
    cur_url = (page.url or "").lower()
    has_404_text = await page.locator('text="Error: 404"').count() > 0
    if "/404" in cur_url or has_404_text:
        print("[*] Terdeteksi halaman /404 di Google Flow, kembali ke beranda https://flow.google.com/...")
        home_btn = page.locator('a:has-text("Home"), button:has-text("Home")').first
        if await home_btn.count() > 0:
            try:
                await home_btn.click()
            except Exception:
                await page.goto(CONFIG["flow_url"], wait_until="domcontentloaded", timeout=30000)
        else:
            await page.goto(CONFIG["flow_url"], wait_until="domcontentloaded", timeout=30000)
        await page.wait_for_timeout(3000)

    editor_selector = 'flow-rich-text-editor div.ProseMirror[role="textbox"][aria-label="What do you want to create?"], div.ProseMirror[aria-label="What do you want to create?"]'

    # Jika editor belum tampil, buka tab "Projects" di beranda baru Google Flow lalu klik "New project"
    if await page.locator(editor_selector).count() == 0:
        tab_clicked = await auto_heal_find_and_click(
            page,
            "flow_projects_tab",
            ['button[role="tab"]:has-text("Projects")', '[role="tab"]:has-text("Projects")'],
            {
                "text_keywords": ["projects", "proyek"],
                "roles": ["tab", "button"],
                "exclude_keywords": ["new project", "proyek baru"],
            },
            use_human_click=False,
        )
        if tab_clicked:
            print("[+] [Google Flow] Tab 'Projects' diklik, menunggu tombol 'New project'...")
            await page.wait_for_timeout(2000)

        new_proj_clicked = await auto_heal_find_and_click(
            page,
            "flow_new_project_btn",
            [
                'button:has-text("New project"):visible',
                'a:has-text("New project"):visible',
                'button[aria-label*="New project" i]:visible',
                'button:has-text("Proyek baru"):visible',
            ],
            {
                "text_keywords": ["new project", "proyek baru", "create project"],
                "aria_keywords": ["new project", "create project"],
                "tags": ["button", "a"],
            },
            use_human_click=False,
        )
        if new_proj_clicked:
            print("[+] [Google Flow] Tombol 'New project' diklik, menunggu URL /project/ & editor ProseMirror...")
            try:
                await page.wait_for_url(re.compile(r"flow\.google\.com/project/", re.IGNORECASE), timeout=20000)
            except Exception:
                await page.wait_for_timeout(2500)
        else:
            print("[*] Tombol 'New project' tidak ditemukan di tab Projects, mencoba tunggu editor langsung...")

    try:
        editor = page.locator(editor_selector).first
        await editor.wait_for(state="visible", timeout=30000)
        print(f"[+] [Google Flow] Editor ProseMirror siap ({page.url}).")
    except Exception as exc:
        await save_flow_debug(page, f"Langkah 1 gagal: Editor ProseMirror tidak muncul dalam 30 detik ({exc}).")
        return False

    # Langkah 2/5: Atur Mode Video, Frames (First Frame), Rasio 9:16, & x1 (skip cepat jika hidden di UI baru)
    step2_configured = await configure_flow_step2_settings(page, prefer_frames=bool(first_frame_path and first_frame_path.exists()))

    LAST_FLOW_ERROR["reason"] = ""
    # Langkah 3/5: Unggah 03_first_frame.png secara bersih ke slot First Frame ('Start' pada mode Frames atau tombol Add ingredients)
    target_first_frame = first_frame_path if (first_frame_path and first_frame_path.exists()) else None
    if target_first_frame:
        print(f"[Google Flow] Langkah 3/5: Mengunggah exact First Frame (1/1): {target_first_frame.name}...")
        # Prioritas 1: Tombol slot 'Start' pada mode Frames (terverifikasi dari DOM snapshot 2026-12-20)
        start_slot_btn = page.locator('button:visible').filter(
            has_text=re.compile(r"^\s*Start\s*$", re.IGNORECASE)
        ).first
        add_btn = page.locator(
            'flow-add-menu button.add-menu-trigger[aria-label="Add ingredients to the prompt box"], '
            'button.add-menu-trigger[aria-label*="Add" i], '
            'button[aria-label*="Start frame" i], button[aria-label*="Add frame" i]'
        ).first
        top_add_media_btn = page.locator('button[aria-label="Add media menu"]:visible').first

        async def _try_upload_from_open_overlay() -> bool:
            upload_menu_btn = page.locator(
                '.cdk-overlay-container button:has-text("Upload media"), '
                '.cdk-overlay-container button.upload-button[aria-label="Upload media"], '
                '.cdk-overlay-container button[aria-label*="Upload" i], '
                '.cdk-overlay-container button:has-text("Upload"), '
                '.cdk-overlay-container [role="menuitem"]:has-text("Upload"), '
                '.cdk-overlay-container button:has-text("Unggah"), '
                'button.upload-button[aria-label="Upload media"]:visible, '
                'button[aria-label*="Upload image" i]:visible'
            ).first
            if await upload_menu_btn.count() > 0 and await upload_menu_btn.is_visible():
                try:
                    async with page.expect_file_chooser(timeout=12000) as fc_info:
                        await upload_menu_btn.click(timeout=8000)
                    chooser = await fc_info.value
                    await chooser.set_files(str(target_first_frame))
                    return True
                except Exception as exc_fc:
                    print(f"[*] File chooser via tombol Upload media tidak tertangkap ({exc_fc}), cek input[type=file]...")
            file_inputs = page.locator('input[type="file"]')
            if await file_inputs.count() > 0:
                await file_inputs.last.set_input_files(str(target_first_frame))
                return True
            return False

        uploaded = False
        try:
            # Jalur A: Klik tombol slot 'Start' langsung (mode Frames)
            if await start_slot_btn.count() > 0 and await start_slot_btn.is_visible():
                print("[Google Flow] [3a] Slot tombol 'Start' (Frames mode) terdeteksi, mengklik...")
                try:
                    async with page.expect_file_chooser(timeout=3500) as fc_direct:
                        await start_slot_btn.click(timeout=8000)
                    chooser = await fc_direct.value
                    await chooser.set_files(str(target_first_frame))
                    uploaded = True
                    print("[+] [Google Flow] [3a] File chooser langsung terbuka dari tombol 'Start'.")
                except Exception:
                    # Jika tidak langsung file chooser, berarti membuka overlay picker aset/upload
                    await page.wait_for_timeout(1000)
                    uploaded = await _try_upload_from_open_overlay()

            # Jalur B: Tombol add-menu-trigger (mode Ingredients)
            if not uploaded and await add_btn.count() > 0 and await add_btn.is_visible():
                print("[Google Flow] [3b] Mencoba tombol Add ingredients/frame...")
                await add_btn.click(timeout=10000)
                await page.wait_for_timeout(1000)
                uploaded = await _try_upload_from_open_overlay()

            # Jalur C: Upload via top bar 'Add media menu', tunggu masuk ke galeri proyek, lalu pilih dari slot 'Start'
            if not uploaded and await top_add_media_btn.count() > 0 and await top_add_media_btn.is_visible():
                print("[Google Flow] [3c] Mencoba tombol top-bar 'Add media menu'...")
                await page.keyboard.press("Escape")
                await page.wait_for_timeout(400)
                await top_add_media_btn.click(timeout=8000)
                await page.wait_for_timeout(1000)
                if await _try_upload_from_open_overlay():
                    print("[+] [Google Flow] [3c] Media diunggah via Add media menu, menunggu 4 detik lalu tautkan ke slot 'Start'...")
                    await page.wait_for_timeout(4000)
                    await page.keyboard.press("Escape")
                    await page.wait_for_timeout(500)
                    if await start_slot_btn.count() > 0 and await start_slot_btn.is_visible():
                        await start_slot_btn.click(timeout=8000)
                        await page.wait_for_timeout(1200)
                        thumb_opt = page.locator('.cdk-overlay-container img:visible, .cdk-overlay-container [role="option"]:visible').first
                        if await thumb_opt.count() > 0:
                            await thumb_opt.click(timeout=6000)
                            uploaded = True
                            print("[+] [Google Flow] [3c] Thumbnail First Frame berhasil ditautkan ke slot 'Start'.")

            if uploaded:
                print(f"[+] [Google Flow] [3d] Terlampir 1/1 ({target_first_frame.name}), menunggu tombol 'Add to prompt' (maks 10 detik)...")
                add_to_prompt_sel = (
                    '.cdk-overlay-container button:has-text("Add to prompt"), '
                    'button:has-text("Add to prompt"):visible'
                )
                add_to_prompt_btn = page.locator(add_to_prompt_sel).first
                add_to_prompt_ready = False
                clicked_asset_opt = False

                for tick in range(20):
                    try:
                        if await add_to_prompt_btn.count() > 0 and await add_to_prompt_btn.is_visible():
                            add_to_prompt_ready = True
                            break
                    except Exception:
                        pass
                    # Jika setelah 2.5 detik belum muncul, klik item pertama di Asset list agar terpilih
                    if tick == 5 and not clicked_asset_opt:
                        asset_opt = page.locator(
                            'cdk-virtual-scroll-viewport[aria-label="Asset list"] button[role="option"]'
                        ).first
                        try:
                            if await asset_opt.count() > 0 and await asset_opt.is_visible():
                                await asset_opt.click(timeout=4000)
                                clicked_asset_opt = True
                                print("[*] [Google Flow] [3d] Opsi pertama di Asset list diklik untuk memunculkan 'Add to prompt'.")
                        except Exception:
                            pass
                    await page.wait_for_timeout(500)

                if add_to_prompt_ready:
                    ok_atp = await human_move_and_click(page, add_to_prompt_btn)
                    if not ok_atp:
                        await add_to_prompt_btn.click(timeout=5000)
                    print(
                        f"[+] [Google Flow] [3e] Tombol 'Add to prompt' diklik agar {target_first_frame.name} masuk ke kotak prompt."
                    )
                    await page.wait_for_timeout(1500)
                else:
                    healed_atp = await auto_heal_find_and_click(
                        page,
                        "flow_add_to_prompt_btn",
                        [add_to_prompt_sel],
                        {
                            "text_keywords": ["add to prompt", "tambahkan ke prompt", "use image", "insert"],
                            "aria_keywords": ["add to prompt"],
                            "tags": ["button"],
                            "in_overlay": True,
                            "exclude_keywords": ["cancel", "close", "delete", "remove"],
                        },
                        use_human_click=True,
                        allow_backdrop_clear=False,
                    )
                    if healed_atp:
                        print(f"[+] [Google Flow] [3e] Tombol 'Add to prompt' berhasil diklik via Self-Heal.")
                    else:
                        print("[*] [Google Flow] [3e] Tombol 'Add to prompt' tidak muncul dalam 10 detik, menutup overlay aset...")
                    await page.wait_for_timeout(1500)

                # Pastikan .cdk-overlay-backdrop-showing benar-benar hilang sebelum Langkah 4/5
                backdrop = page.locator(".cdk-overlay-backdrop.cdk-overlay-backdrop-showing").first
                if await backdrop.count() > 0 and await backdrop.is_visible():
                    await page.keyboard.press("Escape")
                    await page.wait_for_timeout(800)
                if await backdrop.count() > 0 and await backdrop.is_visible():
                    close_ing_btn = page.locator('button[aria-label="Add ingredients to the prompt box"]').first
                    if await close_ing_btn.count() > 0 and await close_ing_btn.is_visible():
                        try:
                            await close_ing_btn.click(timeout=4000)
                            await page.wait_for_timeout(500)
                        except Exception:
                            pass
                    else:
                        close_overlay_btn = page.locator('.cdk-overlay-container button.close-button[aria-label="Close"]').first
                        if await close_overlay_btn.count() > 0 and await close_overlay_btn.is_visible():
                            try:
                                await close_overlay_btn.click(timeout=4000)
                            except Exception:
                                await page.keyboard.press("Escape")
            else:
                await save_ui_tree_snapshot(page, "flow_step3_upload_failed")
                LAST_FLOW_ERROR["reason"] = f"Langkah 3/5 gagal mengunggah First Frame ({target_first_frame.name}) ke slot Start/Upload Google Flow."
                await save_flow_debug(page, LAST_FLOW_ERROR["reason"])
                print(f"[!] [FAIL-SAFE] {LAST_FLOW_ERROR['reason']} Menghentikan Flow agar tidak membuang kredit untuk text-to-video acak!")
                try:
                    await page.keyboard.press("Escape")
                except Exception:
                    pass
                return False
        except Exception as exc:
            await save_ui_tree_snapshot(page, "flow_step3_upload_error")
            LAST_FLOW_ERROR["reason"] = f"Langkah 3/5 error saat unggah First Frame ({target_first_frame.name}): {exc}"
            await save_flow_debug(page, LAST_FLOW_ERROR["reason"])
            print(f"[!] [FAIL-SAFE] {LAST_FLOW_ERROR['reason']} Menghentikan Flow agar tidak membuang kredit!")
            try:
                await page.keyboard.press("Escape")
            except Exception:
                pass
            return False

    # Langkah 4/5: Deteksi mode ONE-SHOT (8 dtk) vs EXTEND (15 dtk 2 tahap) & kirim prompt tahap 1
    flow_plan = split_flow_prompt_mode(flow_prompt)
    part1_prompt = flow_plan["part1"]
    if not step2_configured and "9:16" not in part1_prompt:
        part1_prompt = f"Vertical 9:16 portrait video. Use the attached image strictly as the exact opening First Frame (00:00), no grid or storyboard overlay.\n{part1_prompt}"
    elif target_first_frame and "exact opening first frame" not in part1_prompt.lower():
        part1_prompt = f"Use the attached image strictly as the exact opening First Frame (00:00). Do not render any storyboard grid or text box.\n{part1_prompt}"
    part1_prompt = enforce_flow_audio_lock(part1_prompt, format_audio=format_audio, project_type=project_type)
    part2_prompt = (
        enforce_flow_audio_lock(flow_plan["part2"], format_audio=format_audio, project_type=project_type)
        if flow_plan["part2"]
        else ""
    )
    is_extend_mode = flow_plan["mode"] == "extend" and bool(part2_prompt)

    if not part1_prompt:
        await save_flow_debug(page, "Langkah 4 gagal: Prompt video Google Flow kosong setelah dibersihkan.")
        return False

    print(
        f"[Google Flow] Langkah 4/5: Mode terdeteksi = "
        f"{'EXTEND 2 Tahap (~15 detik)' if is_extend_mode else 'ONE-SHOT (~8 detik)'}."
    )

    before_videos_1 = await page.locator("video[src], video source[src]").count()
    existing_mp4s = {p.name for p in CONFIG["browser_downloads"].glob("*.mp4")}

    ok_sub1 = await _submit_flow_prompt(
        page,
        editor_selector,
        part1_prompt,
        "Tahap 1 (CLIP PART 1)" if is_extend_mode else "Langkah 4",
    )
    if not ok_sub1:
        return False

    # Langkah 5/5: Tunggu video tahap 1 selesai di .virtual-scroll-container
    vid1_info = await _wait_for_new_flow_video(
        page,
        before_videos_1,
        "Tahap 1 (00:00-00:08)" if is_extend_mode else "Langkah 5",
    )
    if not vid1_info:
        await save_flow_debug(page, "Langkah 5 gagal: Timeout 300 detik menunggu video tahap 1 di .virtual-scroll-container.")
        return False

    final_vid_info = vid1_info

    # Jika mode EXTEND 15 detik: klik Extend / Add to scene pada klip 1, kirim CLIP PART 2 EXTEND, tunggu video final
    if is_extend_mode:
        print("[Google Flow] Mode EXTEND: Mencari tombol 'Extend' / 'Add to scene' pada klip tahap 1...")
        extend_clicked = False
        try:
            if vid1_info.get("cx", 0) > 0 and vid1_info.get("cy", 0) > 0:
                await page.mouse.move(vid1_info["cx"], vid1_info["cy"])
                await page.wait_for_timeout(800)

            extend_sel = (
                'button:has-text("Extend"), button:has-text("Add to scene"), '
                'button[aria-label*="Extend" i], button[aria-label*="Add to scene" i], '
                '.cdk-overlay-container [role="menuitem"]:has-text("Extend"), '
                '.cdk-overlay-container [role="menuitem"]:has-text("Add to scene"), '
                '.cdk-overlay-container button:has-text("Extend")'
            )
            ext_btn = page.locator(extend_sel).last
            if await ext_btn.count() == 0:
                # Coba buka menu opsi (more_vert / 3 titik) pada kartu video tahap 1
                more_btn = page.locator(
                    'button[aria-label*="More" i], button[aria-label*="Options" i], '
                    'button:has(mat-icon:has-text("more_vert")), button:has(mat-icon:has-text("more_horiz"))'
                ).last
                if await more_btn.count() > 0:
                    await more_btn.click()
                    await page.wait_for_timeout(800)
                    ext_btn = page.locator(extend_sel).last

            if await ext_btn.count() > 0:
                await ext_btn.click()
                extend_clicked = True
                print("[+] [Google Flow] Tombol Extend / Add to scene diklik. Menunggu editor siap...")
                await page.wait_for_timeout(2500)
        except Exception as exc:
            print(f"[*] Gagal klik tombol Extend ({exc}).")

        if extend_clicked:
            before_videos_2 = await page.locator("video[src], video source[src]").count()
            ok_sub2 = await _submit_flow_prompt(page, editor_selector, part2_prompt, "Tahap 2 (CLIP PART 2 EXTEND)")
            if ok_sub2:
                vid2_info = await _wait_for_new_flow_video(page, before_videos_2, "Tahap 2 Extend (00:08-00:15)")
                if vid2_info:
                    final_vid_info = vid2_info
                else:
                    await save_flow_debug(page, "Tahap 2 Extend timeout 300 detik; fallback mengunduh klip tahap 1.")
        else:
            await save_flow_debug(page, "Tombol 'Extend' / 'Add to scene' tidak ditemukan; fallback mengunduh klip tahap 1.")

    saved_ok = await _download_flow_video(page, final_vid_info, out_video_path, existing_mp4s)
    if saved_ok:
        return True

    await save_flow_debug(page, "Langkah 5 gagal mengunduh file 04_video.mp4 dari Google Flow.")
    return False


# ==============================================================================
# ==============================================================================
# HYBRID 2-NYAWA DISPATCHER (NYAWA 1: HTTP ENGINE, NYAWA 2: PATCHRIGHT BROWSER)
# ==============================================================================
async def preflight_gemini_http_gate() -> dict[str, Any]:
    """Pre-flight cookie harvest (bila perlu) & daily quota check sebelum tahap gambar."""
    if GEMINI_IMAGE_DRIVER == "browser_only" or ghttp is None:
        return {"ok": True, "skipped": True, "limit_reached": False, "quota": None}

    if not ghttp.has_valid_cookie_set():
        print("[*] [HTTP_ENGINE] Cookie sesi belum ada — memanen otomatis dari Chrome FlowStudio (:9223)...")
        cdp_url = ensure_flow_chrome_running()
        h_res = await ghttp.harvest_cookies_from_flowstudio_cdp(cdp_url)
        if not h_res.get("ok"):
            print(f"[*] [HTTP_ENGINE] Panen cookie awal gagal ({h_res.get('error')}); akan fallback ke browser bila perlu.")

    quota = await ghttp.check_daily_quota(force_refresh=False)
    if quota.get("status") == "auth_expired":
        print("[*] [HTTP_ENGINE] Cookie kedaluwarsa saat pre-flight — memanen ulang 1x dari Chrome :9223...")
        cdp_url = ensure_flow_chrome_running()
        h_res = await ghttp.harvest_cookies_from_flowstudio_cdp(cdp_url)
        if h_res.get("ok"):
            quota = await ghttp.check_daily_quota(force_refresh=True)

    if quota.get("status") == "limit_reached":
        reset_at = quota.get("reset_at") or "-"
        print(f"[!] [EXIT_CODE=4] [LIMIT_REACHED] Kuota gambar harian Gemini habis (reset: {reset_at})")
        return {"ok": False, "limit_reached": True, "quota": quota}

    pct_left = quota.get("pct_left")
    if pct_left is not None and int(pct_left) <= 25:
        print(
            f"[!] [QUOTA-WARN] Sisa kuota gambar harian Gemini tinggal {pct_left}% "
            f"({quota.get('credits_left')}/{quota.get('credits_total')}, reset: {quota.get('reset_at') or '-'})."
        )
    return {"ok": True, "limit_reached": False, "quota": quota}


async def generate_image_asset_hybrid(
    prompt_text: str,
    out_path: Path,
    label: str,
    attach_files: list[Path] | None = None,
    aspect_ratio: str = "9:16",
    require_portrait_9_16: bool = False,
    task_id: str | None = None,
    fallback_url: str | None = None,
    force_regenerate: bool = False,
    notify_bridge_on_fail: bool = False,
) -> tuple[bool, bool]:
    """
    Dispatcher Gambar Hybrid 2-Nyawa:
    - Smart Resume [SKIP] bila file > 10 KB
    - Nyawa 1: HTTP Engine (gemini-webapi) + auto-harvest 1x bila AUTH_EXPIRED + Hard-Stop bila LIMIT_REACHED
    - Nyawa 2: Auto-Fallback Patchright Chrome (:9223) Hardened 2-Phase Timer
    Mengembalikan (saved_ok, limit_reached).
    """
    if (not force_regenerate) and out_path.exists() and out_path.stat().st_size > 10_240:
        print(f"[SKIP] {out_path.name} sudah tersedia (> 10 KB), memakai file lokal.")
        return True, False

    ref_strs = [str(p) for p in (attach_files or []) if p and Path(p).exists()]

    # Nyawa 1: HTTP Engine
    if GEMINI_IMAGE_DRIVER in ("hybrid", "http_only") and ghttp is not None:
        res = await ghttp.generate_image_http(
            prompt=prompt_text,
            ref_paths=ref_strs,
            output_path=str(out_path),
            aspect_ratio=aspect_ratio,
            model=GEMINI_HTTP_MODEL,
            timeout=180,
            require_portrait=require_portrait_9_16,
        )
        if res.get("exit_code") == ghttp.EXIT_AUTH_EXPIRED:
            print(f"[*] [HTTP_ENGINE] AUTH_EXPIRED pada {label} — panen ulang cookie 1x dari Chrome :9223 lalu retry HTTP...")
            cdp_url = ensure_flow_chrome_running()
            h_res = await ghttp.harvest_cookies_from_flowstudio_cdp(cdp_url)
            if h_res.get("ok"):
                res = await ghttp.generate_image_http(
                    prompt=prompt_text,
                    ref_paths=ref_strs,
                    output_path=str(out_path),
                    aspect_ratio=aspect_ratio,
                    model=GEMINI_HTTP_MODEL,
                    timeout=180,
                    require_portrait=require_portrait_9_16,
                )

        code = int(res.get("exit_code", 5))
        reason = str(res.get("reason") or "HTTP_PROTOCOL_BROKEN")
        if res.get("ok") and code == ghttp.EXIT_OK:
            print(f"[+] [HTTP_ENGINE] Sukses generate {label} via {res.get('model_used')} ({res.get('detail')})")
            return True, False

        if code == ghttp.EXIT_LIMIT_REACHED:
            detail_msg = res.get("detail") or "Kuota gambar harian Gemini habis."
            LAST_GEMINI_ERROR.update({"category": "LIMIT_REACHED", "reason": detail_msg, "snippet": detail_msg[:240]})
            print(f"[!] [EXIT_CODE=4] [LIMIT_REACHED] {label}: {detail_msg}")
            return False, True

        if GEMINI_IMAGE_DRIVER == "http_only":
            detail_msg = f"HTTP_ONLY gagal ({reason}): {res.get('detail') or ''}"
            LAST_GEMINI_ERROR.update({"category": reason, "reason": detail_msg, "snippet": str(res.get("response_snippet") or "")[:240]})
            print(f"[!] [HTTP_ENGINE] {detail_msg}")
            return False, False

        snippet_dbg = str(res.get("response_snippet") or "").replace("\n", " ").strip()[:220]
        detail_dbg = str(res.get("detail") or "").replace("\n", " ").strip()[:220]
        print(
            f"[!] [FALLBACK_TO_BROWSER] HTTP Engine gagal (exit_code={code}, reason={reason}, "
            f"detail='{detail_dbg or '-'}', response_snippet='{snippet_dbg or '-'}') "
            f"— otomatis beralih ke Patchright Chrome :9223..."
        )

    # Nyawa 2: Auto-Fallback Browser Patchright (:9223)
    cdp_url = ensure_flow_chrome_running()
    target_browser_url = fallback_url or CONFIG["gemini_url"]
    saved_browser = False

    async def _browser_fallback_action(page):
        nonlocal saved_browser
        await wait_if_google_login(page, "Gemini Web")
        await select_gemini_model_hydrogen(page)
        saved_browser = await generate_image_on_gemini(
            page,
            prompt_text=prompt_text,
            out_path=out_path,
            label=label,
            attach_files=attach_files,
            task_id=task_id,
            require_portrait_9_16=require_portrait_9_16,
            notify_bridge_on_fail=notify_bridge_on_fail,
        )

    await run_gemini_with_stealth_cdp(cdp_url, target_browser_url, _browser_fallback_action)
    return saved_browser, False


# ENDPOINT 1: GENERATE STOK ASET 11-PANEL (CHARACTER / ENVIRONMENT)
# ==============================================================================
async def run_generate_asset(
    asset_type: str,
    description: str,
    filename: str = "",
    project_type: str = "",
) -> dict[str, Any]:
    kind = (asset_type or "").strip().lower()
    if kind not in ("character", "environment"):
        raise ValueError("type wajib 'character' atau 'environment'.")

    mode = normalize_project_type(project_type, description)
    target_dir = CONFIG["char_assets_dir"] if kind == "character" else CONFIG["env_assets_dir"]
    target_dir.mkdir(parents=True, exist_ok=True)

    stem = sanitize_name(
        filename.removesuffix(".png").removesuffix(".jpg") if filename else f"{kind}-{datetime.now().strftime('%Y%m%d-%H%M%S')}",
        fallback=f"{kind}-asset",
    )
    out_path = target_dir / f"{stem}.png"
    prompt = (
        build_11panel_character_prompt(description, project_type=mode)
        if kind == "character"
        else build_11panel_environment_prompt(description, project_type=mode)
    )

    pf = await preflight_gemini_http_gate()
    if pf.get("limit_reached"):
        q = pf.get("quota") or {}
        return {
            "ok": False,
            "error": f"LIMIT_REACHED (reset: {q.get('reset_at') or '-'})",
            "type": kind,
            "filename": out_path.name,
            "path": str(out_path),
            "public_url": "",
        }

    saved, _ = await generate_image_asset_hybrid(
        prompt_text=prompt,
        out_path=out_path,
        label=f"11-Panel {kind.title()} ({out_path.name})",
        aspect_ratio="16:9",
        fallback_url=CONFIG["asset_notebook_url"],
    )

    public_url = ""
    if saved and out_path.exists():
        public_url = upload_file_to_supabase_storage(out_path, f"assets-{kind}/{out_path.name}")

    return {
        "ok": saved,
        "type": kind,
        "filename": out_path.name,
        "path": str(out_path),
        "public_url": public_url,
    }


VIDEO_AUDIT_PROMPT = (
    "Audit this full-duration UGC video frame strip (sampled evenly from opening 00:00 to the final frame) against the product reference sheet. "
    "Check strictly for: (1) sudden object teleportation or items appearing out of nowhere without natural hand pickup motion, "
    "(2) inconsistent product position/shape/character design across all timestamps including the ending frames, (3) distorted hands/fingers, "
    "(4) garbled or mirrored on-screen text. "
    "Return concise bullet audit in Indonesian (plain text, NO interactive JSON viewer needed) starting with status VISUAL_PASS or VISUAL_GLITCH."
)


def supabase_rest_get_ex(path: str) -> tuple[Any, int, float]:
    """GET ke Supabase REST dengan info status HTTP dan header Retry-After untuk exponential backoff."""
    key = CONFIG["supabase_key"]
    if not key:
        return None, 0, 0.0
    url = f"{CONFIG['supabase_url']}{path}"
    headers = {"Content-Type": "application/json", "apikey": key}
    if not key.startswith("sb_secret_"):
        headers["Authorization"] = f"Bearer {key}"
    try:
        req = Request(url, headers=headers, method="GET")
        with urlopen(req, timeout=20) as resp:
            raw = resp.read().decode("utf-8")
            return (json.loads(raw) if raw else None), int(resp.status or 200), 0.0
    except HTTPError as http_err:
        retry_after = 0.0
        try:
            ra_hdr = http_err.headers.get("Retry-After") if http_err.headers else None
            if ra_hdr:
                retry_after = float(ra_hdr)
        except Exception:
            retry_after = 0.0
        return None, int(http_err.code or 500), retry_after
    except Exception:
        return None, 0, 0.0


def supabase_rest_get(path: str) -> Any:
    data, _, _ = supabase_rest_get_ex(path)
    return data


def is_global_hibernation_paused() -> bool:
    """Cek saklar hibernasi global (public.app_settings, key = agent_hibernation)."""
    rows, status, _ = supabase_rest_get_ex(
        "/rest/v1/app_settings?select=value&key=eq.agent_hibernation&limit=1"
    )
    if status != 200 or not isinstance(rows, list) or not rows:
        return False
    val = rows[0].get("value")
    if isinstance(val, bool):
        return val
    if isinstance(val, dict):
        return val.get("paused") is True
    return False


def fetch_latest_eksekusi_draft(task_id: str) -> str:
    """Ambil draf paket Eksekusi terbaru untuk task_id tertentu dari tabel messages Supabase (abaikan pesan QA)."""
    rows = supabase_rest_get("/rest/v1/messages?select=id,sender,body,task_id,created_at&order=id.desc&limit=50")
    if not isinstance(rows, list):
        return ""
    tid_low = (task_id or "").strip().lower()
    for r in rows:
        sender = str(r.get("sender") or "").strip().lower()
        body = str(r.get("body") or "")
        rtid = str(r.get("task_id") or "").strip().lower()
        matches_tid = (rtid == tid_low) or (f"[tugas: {tid_low}]" in body.lower()) or (tid_low in body.lower())
        has_prompts = bool(re.search(r"PROMPT GEMINI|PROMPT GOOGLE FLOW|FLOW MODE:|BAGIAN\s*2|BAGIAN\s*3", body, re.IGNORECASE))
        if sender == "eksekusi" and matches_tid and has_prompts:
            return body
    for r in rows:
        sender = str(r.get("sender") or "").strip().lower()
        if sender == "qa":
            continue
        body = str(r.get("body") or "")
        rtid = str(r.get("task_id") or "").strip().lower()
        if (rtid == tid_low or tid_low in body.lower()) and "FLOW MODE:" in body:
            return body
    return ""


def detect_task_project_type(task_id: str, draft_txt: str = "") -> str:
    """Deteksi project_type ('affiliate' | 'short' | 'animation') dari tabel tasks atau riwayat pesan ruang."""
    tid_clean = (task_id or "").strip()
    if tid_clean:
        task_rows = supabase_rest_get(f"/rest/v1/tasks?select=task_id,project_type,metadata&task_id=eq.{tid_clean}&limit=1")
        if isinstance(task_rows, list) and task_rows:
            tr = task_rows[0] or {}
            pt = str(tr.get("project_type") or (tr.get("metadata") or {}).get("project_type") or "").strip().lower()
            if pt in ("affiliate", "short", "animation"):
                return pt
        msg_rows = supabase_rest_get(f"/rest/v1/messages?select=body,metadata&task_id=eq.{tid_clean}&order=id.asc&limit=15")
        if isinstance(msg_rows, list):
            for mr in msg_rows:
                meta = mr.get("metadata") or {}
                if isinstance(meta, dict):
                    mpt = str(meta.get("project_type") or "").strip().lower()
                    if mpt in ("affiliate", "short", "animation"):
                        return mpt
                btxt = str(mr.get("body") or "")
                m_kat = re.search(r"\[KATEGORI:\s*(AFFILIATE|SHORT|ANIMATION)\]", btxt, flags=re.IGNORECASE)
                if m_kat:
                    return m_kat.group(1).strip().lower()
    return normalize_project_type("", draft_txt)


def format_audit_ts(sec_val: float) -> str:
    total = max(0.0, float(sec_val))
    mins = int(total) // 60
    rem = total - (mins * 60)
    return f"{mins:02d}:{rem:04.1f}"


def get_video_audit_range_label(video_path: Path) -> str:
    """Hitung label rentang durasi aktual video (mis. '00:00-00:10' untuk video 10 detik)."""
    dur = 8.0
    try:
        import cv2  # type: ignore

        cap = cv2.VideoCapture(str(video_path))
        if cap.isOpened():
            fps = cap.get(cv2.CAP_PROP_FPS) or 24.0
            total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
            if fps > 0 and total_frames > 0:
                dur = total_frames / fps
            cap.release()
    except Exception:
        pass
    end_round = max(1, int(round(dur)))
    return f"{end_round // 60:02d}:00-{end_round // 60:02d}:{end_round % 60:02d}"


def _probe_media_info(media_path: Path) -> dict[str, Any]:
    """Baca durasi, dimensi, dan keberadaan stream audio via ffprobe (fallback cv2)."""
    info: dict[str, Any] = {"duration": 0.0, "width": 720, "height": 1280, "has_audio": False}
    ffprobe_bin = shutil.which("ffprobe")
    if ffprobe_bin and media_path.exists():
        try:
            proc = subprocess.run(
                [
                    ffprobe_bin,
                    "-v",
                    "quiet",
                    "-print_format",
                    "json",
                    "-show_format",
                    "-show_streams",
                    str(media_path),
                ],
                capture_output=True,
                text=True,
                timeout=15,
                check=False,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                data = json.loads(proc.stdout)
                fmt = data.get("format") or {}
                if fmt.get("duration"):
                    info["duration"] = float(fmt["duration"])
                for st in data.get("streams") or []:
                    ct = st.get("codec_type")
                    if ct == "video":
                        if st.get("width"):
                            info["width"] = int(st["width"])
                        if st.get("height"):
                            info["height"] = int(st["height"])
                        if not info["duration"] and st.get("duration"):
                            info["duration"] = float(st["duration"])
                    elif ct == "audio":
                        info["has_audio"] = True
                return info
        except Exception:
            pass
    try:
        import cv2  # type: ignore

        cap = cv2.VideoCapture(str(media_path))
        if cap.isOpened():
            fps = cap.get(cv2.CAP_PROP_FPS) or 24.0
            frames = cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0
            w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 720)
            h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 1280)
            cap.release()
            info["width"] = w
            info["height"] = h
            info["duration"] = frames / fps if fps > 0 and frames > 0 else 8.0
    except Exception:
        pass
    return info


async def build_auto_vo_and_stitch_video(
    project_dir: Path,
    clip_paths: list[Path],
    vo_segments: list[str],
    format_audio: str,
    voice_gender: str = "wanita",
) -> dict[str, Any]:
    """
    Tahap A: Generate 04_vo_audio.mp3 via edge-tts (id-ID-GadisNeural / id-ID-ArdiNeural, rate=+6%).
    Tahap B: FFmpeg Multi-Clip Stitcher (normalisasi resolusi/30fps/aac48kHz + trim 0.2s ekor non-akhir)
             + Audio Mixing (ambient 0.38 + VO 1.0 dynaudnorm) -> 04_video.mp4 (+ cadangan 04_video_ambient_only.mp4).
    """
    valid_clips = [p for p in clip_paths if p and p.exists() and p.stat().st_size > 20_000]
    out_video = project_dir / "04_video.mp4"
    if not valid_clips:
        return {"ok": False, "video_path": out_video, "duration_sec": 0.0, "clip_count": 0, "has_auto_vo": False}

    ffmpeg_bin = shutil.which("ffmpeg")
    vo_audio_path = project_dir / "04_vo_audio.mp3"
    has_auto_vo = False

    # Tahap A: Generate Audio VO (edge-tts) bila AMBIENT_PLUS_AUTO_VO + vo_segments tersedia
    clean_segs = [s.strip() for s in (vo_segments or []) if s and s.strip()]
    if format_audio == "AMBIENT_PLUS_AUTO_VO" and clean_segs:
        voice_name = "id-ID-ArdiNeural" if voice_gender == "pria" else "id-ID-GadisNeural"
        print(f"[*] [Auto-VO] Membuat audio VO Indonesia ({voice_name}, rate=+6%, {len(clean_segs)} segmen)...")
        try:
            import edge_tts  # type: ignore

            if len(clean_segs) == 1 or not ffmpeg_bin:
                full_text = ". ".join(clean_segs)
                comm = edge_tts.Communicate(full_text, voice_name, rate="+6%")
                await comm.save(str(vo_audio_path))
            else:
                seg_files: list[Path] = []
                for idx, seg_txt in enumerate(clean_segs, start=1):
                    sf = project_dir / f"_tmp_vo_s{idx}.mp3"
                    comm = edge_tts.Communicate(seg_txt, voice_name, rate="+6%")
                    await comm.save(str(sf))
                    if sf.exists() and sf.stat().st_size > 500:
                        seg_files.append(sf)
                if len(seg_files) == 1:
                    vo_audio_path.write_bytes(seg_files[0].read_bytes())
                elif len(seg_files) >= 2:
                    cmd_vo = [ffmpeg_bin, "-y"]
                    for sf in seg_files:
                        cmd_vo.extend(["-i", str(sf)])
                    cmd_vo.extend(["-f", "lavfi", "-t", "0.35", "-i", "anullsrc=r=48000:cl=stereo"])
                    sil_idx = len(seg_files)
                    parts_in = []
                    for idx in range(len(seg_files)):
                        parts_in.append(f"[{idx}:a]")
                        if idx < len(seg_files) - 1:
                            parts_in.append(f"[{sil_idx}:a]")
                    total_in = len(parts_in)
                    filt_vo = f"{''.join(parts_in)}concat=n={total_in}:v=0:a=1[aout]"
                    cmd_vo.extend(["-filter_complex", filt_vo, "-map", "[aout]", "-c:a", "libmp3lame", "-b:a", "128k", str(vo_audio_path)])
                    subprocess.run(cmd_vo, capture_output=True, text=True, timeout=45, check=False)
                for sf in seg_files:
                    try:
                        sf.unlink(missing_ok=True)
                    except Exception:
                        pass

            if vo_audio_path.exists() and vo_audio_path.stat().st_size > 2000:
                vo_info = _probe_media_info(vo_audio_path)
                has_auto_vo = True
                print(f"[+] [Auto-VO] Audio VO siap: {vo_audio_path.name} ({vo_info['duration']:.1f}s, {vo_audio_path.stat().st_size} bytes)")
        except Exception as exc_vo:
            print(f"[!] [Auto-VO] Gagal generate TTS ({exc_vo}), lanjutkan dengan audio ambient asli.")
            has_auto_vo = False

    # Tahap B: FFmpeg Multi-Clip Stitcher
    base_video = valid_clips[0]
    if len(valid_clips) >= 2 and ffmpeg_bin:
        stitched_raw = project_dir / "04_video_stitched_raw.mp4"
        first_info = _probe_media_info(valid_clips[0])
        target_w = first_info["width"] or 720
        target_h = first_info["height"] or 1280
        # Pastikan dimensi genap untuk libx264
        target_w = target_w - (target_w % 2)
        target_h = target_h - (target_h % 2)

        norm_files: list[Path] = []
        for idx, cp in enumerate(valid_clips, start=1):
            c_info = _probe_media_info(cp)
            c_dur = c_info["duration"] or 8.0
            trim_dur = max(1.0, c_dur - 0.2) if idx < len(valid_clips) else c_dur
            nf = project_dir / f"_tmp_norm_s{idx}.mp4"
            cmd_norm = [ffmpeg_bin, "-y", "-i", str(cp)]
            if not c_info["has_audio"]:
                cmd_norm.extend(["-f", "lavfi", "-t", f"{trim_dur:.3f}", "-i", "anullsrc=r=48000:cl=stereo"])
            vf_norm = (
                f"scale={target_w}:{target_h}:force_original_aspect_ratio=decrease,"
                f"pad={target_w}:{target_h}:(ow-iw)/2:(oh-ih)/2:black,fps=30,format=yuv420p"
            )
            cmd_norm.extend(["-t", f"{trim_dur:.3f}", "-vf", vf_norm])
            if c_info["has_audio"]:
                cmd_norm.extend(["-map", "0:v:0", "-map", "0:a:0"])
            else:
                cmd_norm.extend(["-map", "0:v:0", "-map", "1:a:0"])
            cmd_norm.extend([
                "-c:v", "libx264", "-preset", "fast", "-crf", "20",
                "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "128k",
                "-shortest", str(nf),
            ])
            proc_n = subprocess.run(cmd_norm, capture_output=True, text=True, timeout=90, check=False)
            if proc_n.returncode == 0 and nf.exists() and nf.stat().st_size > 20_000:
                norm_files.append(nf)

        if len(norm_files) >= 2:
            concat_txt = project_dir / "_tmp_concat.txt"
            concat_txt.write_text(
                "\n".join(f"file '{str(nf.resolve()).replace(chr(39), chr(39) + chr(92) + chr(39) + chr(39))}'" for nf in norm_files),
                encoding="utf-8",
            )
            proc_c = subprocess.run(
                [ffmpeg_bin, "-y", "-f", "concat", "-safe", "0", "-i", str(concat_txt), "-c", "copy", str(stitched_raw)],
                capture_output=True,
                text=True,
                timeout=60,
                check=False,
            )
            try:
                concat_txt.unlink(missing_ok=True)
            except Exception:
                pass
            if proc_c.returncode == 0 and stitched_raw.exists() and stitched_raw.stat().st_size > 50_000:
                base_video = stitched_raw
                print(f"[+] [FFmpeg Stitch] {len(norm_files)} klip digabung rapat -> {stitched_raw.name} ({stitched_raw.stat().st_size} bytes)")
        for nf in norm_files:
            try:
                nf.unlink(missing_ok=True)
            except Exception:
                pass

    # Audio Mixing (Ambient 0.38 + VO 1.0 dynaudnorm) -> 04_video.mp4
    if has_auto_vo and ffmpeg_bin and vo_audio_path.exists():
        ambient_backup = project_dir / "04_video_ambient_only.mp4"
        try:
            shutil.copy2(base_video, ambient_backup)
        except Exception:
            pass
        base_info = _probe_media_info(base_video)
        tmp_mixed = project_dir / "_tmp_mixed_04_video.mp4"
        if base_info["has_audio"]:
            filt_mix = "[0:a]volume=0.38[amb];[1:a]dynaudnorm,volume=1.0[vo];[amb][vo]amix=inputs=2:duration=first:dropout_transition=2[aout]"
        else:
            filt_mix = "[1:a]dynaudnorm,volume=1.0[aout]"
        cmd_mix = [
            ffmpeg_bin, "-y",
            "-i", str(base_video),
            "-i", str(vo_audio_path),
            "-filter_complex", filt_mix,
            "-map", "0:v:0",
            "-map", "[aout]",
            "-c:v", "copy",
            "-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "192k",
            "-shortest", str(tmp_mixed),
        ]
        proc_m = subprocess.run(cmd_mix, capture_output=True, text=True, timeout=60, check=False)
        if proc_m.returncode == 0 and tmp_mixed.exists() and tmp_mixed.stat().st_size > 50_000:
            shutil.move(str(tmp_mixed), str(out_video))
            print(f"[+] [FFmpeg Mix] Audio ambient (0.38) + Auto-VO (1.0) -> {out_video.name} (backup: {ambient_backup.name})")
        else:
            print(f"[!] [FFmpeg Mix] Gagal campur audio VO ({(proc_m.stderr or '')[-180:]}), memakai audio ambient asli.")
            has_auto_vo = False
            if base_video.resolve() != out_video.resolve():
                shutil.copy2(base_video, out_video)
            try:
                tmp_mixed.unlink(missing_ok=True)
            except Exception:
                pass
    else:
        if base_video.resolve() != out_video.resolve():
            shutil.copy2(base_video, out_video)

    final_info = _probe_media_info(out_video)
    return {
        "ok": out_video.exists() and out_video.stat().st_size > 20_000,
        "video_path": out_video,
        "duration_sec": round(float(final_info["duration"] or (8.0 * len(valid_clips))), 1),
        "clip_count": len(valid_clips),
        "has_auto_vo": has_auto_vo,
    }


def extract_video_audit_grid(video_path: Path, out_grid_path: Path) -> bool:
    """Ekstrak frame adaptif merata sepanjang durasi video aktual (8 frame 4x2 untuk <=8.5s, 10 frame 5x2 untuk >=9s)."""
    if not video_path.exists() or video_path.stat().st_size < 10_000:
        return False
    out_grid_path.parent.mkdir(parents=True, exist_ok=True)

    # Metode 1: OpenCV (cv2) — sampling adaptif merata dari 0.0s s.d. max(0.1, duration - 0.15)
    try:
        import cv2  # type: ignore
        import numpy as np  # type: ignore

        cap = cv2.VideoCapture(str(video_path))
        if cap.isOpened():
            fps = cap.get(cv2.CAP_PROP_FPS) or 24.0
            total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
            duration = total_frames / fps if fps > 0 and total_frames > 0 else 8.0
            cols = 5 if duration >= 9.0 else 4
            num_frames = cols * 2
            end_sec = max(0.1, duration - 0.15)
            sample_secs = [
                (end_sec * i) / max(1, num_frames - 1)
                for i in range(num_frames)
            ]
            tiles = []
            tile_w, tile_h = 270, 480
            for idx, target_sec in enumerate(sample_secs):
                cap.set(cv2.CAP_PROP_POS_MSEC, target_sec * 1000.0)
                ok, frame = cap.read()
                if not ok or frame is None:
                    frame = np.zeros((tile_h, tile_w, 3), dtype=np.uint8)
                else:
                    frame = cv2.resize(frame, (tile_w, tile_h))
                ts_label = (
                    f"00:{int(round(duration)):02d}"
                    if idx == num_frames - 1
                    else format_audit_ts(target_sec)
                )
                cv2.rectangle(frame, (6, 6), (114, 34), (0, 0, 0), -1)
                cv2.putText(frame, ts_label, (12, 27), cv2.FONT_HERSHEY_SIMPLEX, 0.65, (255, 255, 255), 2, cv2.LINE_AA)
                tiles.append(frame)
            cap.release()
            row1 = np.hstack(tiles[:cols])
            row2 = np.hstack(tiles[cols : cols * 2])
            grid = np.vstack([row1, row2])
            cv2.imwrite(str(out_grid_path), grid)
            if out_grid_path.exists() and out_grid_path.stat().st_size > 10_000:
                print(
                    f"[+] [Video Audit] Grid {num_frames} frame adaptif (0.0s..{duration:.1f}s, cv2) tersimpan ke: {out_grid_path}"
                )
                return True
    except Exception as exc:
        print(f"[*] Ekstraksi frame cv2 tidak tersedia/gagal ({exc}), mencoba ffmpeg...")

    # Metode 2: FFmpeg CLI
    ffmpeg_bin = shutil.which("ffmpeg")
    if ffmpeg_bin:
        try:
            vf = (
                "fps=1,scale=270:480:force_original_aspect_ratio=decrease,"
                "pad=270:480:(ow-iw)/2:(oh-ih)/2:black,"
                "drawtext=text='%{pts\\:gmtime\\:0\\:%M\\\\:%S}':x=10:y=10:fontsize=22:fontcolor=white:box=1:boxcolor=black@0.75,"
                "tile=5x2"
            )
            cmd = [ffmpeg_bin, "-y", "-i", str(video_path), "-t", "10", "-vf", vf, "-frames:v", "1", str(out_grid_path)]
            res = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=45)
            if res.returncode != 0 or not out_grid_path.exists():
                vf_simple = "fps=1,scale=270:480:force_original_aspect_ratio=decrease,pad=270:480:(ow-iw)/2:(oh-ih)/2:black,tile=5x2"
                cmd2 = [ffmpeg_bin, "-y", "-i", str(video_path), "-t", "10", "-vf", vf_simple, "-frames:v", "1", str(out_grid_path)]
                subprocess.run(cmd2, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=45)
            if out_grid_path.exists() and out_grid_path.stat().st_size > 10_000:
                print(f"[+] [Video Audit] Grid frame adaptif (ffmpeg) tersimpan ke: {out_grid_path}")
                return True
        except Exception as exc:
            print(f"[*] Ekstraksi frame ffmpeg gagal ({exc}).")

    return False


async def capture_video_audit_grid_from_browser(page, out_grid_path: Path) -> bool:
    """Fallback jika cv2 & ffmpeg tidak ada: tangkap frame adaptif merata sepanjang durasi video di browser via canvas."""
    try:
        b64_grid = await page.evaluate(
            """async () => {
                const vids = Array.from(document.querySelectorAll('cdk-virtual-scroll-viewport.tiles-container video, video'));
                const v = vids[vids.length - 1];
                if (!v || !v.duration || !Number.isFinite(v.duration)) return null;
                v.pause();
                const dur = v.duration;
                const cols = dur >= 9.0 ? 5 : 4;
                const numFrames = cols * 2;
                const endSec = Math.max(0.1, dur - 0.15);
                const tileW = 270, tileH = 480;
                const canvas = document.createElement('canvas');
                canvas.width = tileW * cols;
                canvas.height = tileH * 2;
                const ctx = canvas.getContext('2d');
                ctx.fillStyle = '#000';
                ctx.fillRect(0, 0, canvas.width, canvas.height);

                for (let i = 0; i < numFrames; i++) {
                    const target = (endSec * i) / Math.max(1, numFrames - 1);
                    await new Promise((resolve) => {
                        const onSeeked = () => { v.removeEventListener('seeked', onSeeked); resolve(); };
                        v.addEventListener('seeked', onSeeked);
                        v.currentTime = target;
                        setTimeout(resolve, 1200);
                    });
                    const col = i % cols;
                    const row = Math.floor(i / cols);
                    const x = col * tileW;
                    const y = row * tileH;
                    try { ctx.drawImage(v, x, y, tileW, tileH); } catch {}
                    const label = (i === numFrames - 1)
                        ? ('00:' + String(Math.round(dur)).padStart(2, '0'))
                        : ('00:' + target.toFixed(1).padStart(4, '0'));
                    ctx.fillStyle = 'rgba(0,0,0,0.75)';
                    ctx.fillRect(x + 6, y + 6, 96, 28);
                    ctx.fillStyle = '#fff';
                    ctx.font = 'bold 17px sans-serif';
                    ctx.fillText(label, x + 12, y + 26);
                }
                return canvas.toDataURL('image/png');
            }"""
        )
        if b64_grid and "," in b64_grid:
            raw = base64.b64decode(b64_grid.split(",", 1)[1])
            if len(raw) > 10_000:
                out_grid_path.parent.mkdir(parents=True, exist_ok=True)
                out_grid_path.write_bytes(raw)
                print(f"[+] [Video Audit] Grid frame adaptif (browser fallback) tersimpan ke: {out_grid_path}")
                return True
    except Exception as exc:
        print(f"[*] Fallback browser video frame grid gagal: {exc}")
    return False


def clean_gemini_audit_dom_text(raw_txt: str) -> str:
    """Bersihkan artefak chrome DOM Gemini Web (JSON / Tree / Code / Copy path / nama file lampiran)."""
    if not raw_txt:
        return ""
    lines = []
    for ln in raw_txt.splitlines():
        s = ln.strip()
        if re.match(r"^(?:JSON|Tree|Code|Copy path|Copy code)$", s, flags=re.IGNORECASE):
            continue
        if re.match(r"^\.?\s*0[15]_(?:video_audit_frames|product_set)\.[a-z0-9]+(?:\s*\+\s*\d+)?$", s, flags=re.IGNORECASE):
            continue
        lines.append(ln)
    joined = "\n".join(lines).strip()
    # Rapikan pola interaktif JSON Tree ("key\n:\n\"val\"") menjadi "key: \"val\""
    joined = re.sub(r"\n([a-zA-Z0-9_\"']+)\s*\n:\s*\n", r"\n\1: ", joined)
    joined = re.sub(r"\n{3,}", "\n\n", joined)
    return joined.strip()


def _is_invalid_video_audit_response(txt: str) -> tuple[bool, str]:
    """Deteksi respons error Gemini Web atau balasan yang tidak memuat VISUAL_PASS / VISUAL_GLITCH."""
    cleaned = (txt or "").strip()
    if not cleaned or len(cleaned) < 15:
        return True, "Respons audit kosong/terlalu singkat"
    low = cleaned.lower()
    err_phrases = (
        "i encountered an error",
        "could you try again",
        "something went wrong",
        "unable to process",
        "having a hard time fulfilling",
        "can't fulfill",
        "cannot fulfill",
    )
    for phrase in err_phrases:
        if phrase in low:
            return True, f"Respons error Gemini ('{phrase}')"
    upper = cleaned.upper()
    if "VISUAL_PASS" not in upper and "VISUAL_GLITCH" not in upper:
        return True, "Respons tidak memuat status VISUAL_PASS maupun VISUAL_GLITCH"
    return False, ""


async def audit_video_frames_on_gemini(
    page,
    grid_path: Path,
    product_set_path: Path | None = None,
    _retry_attempt: int = 0,
) -> str:
    """Unggah 05_video_audit_frames.png (+ 01_product_set.png) ke Gemini Web (Neon High) dan ambil teks audit visual."""
    await wait_if_google_login(page, "Gemini Web (Video Audit)")
    await select_gemini_model_neon_high(page)

    attach_list = [p for p in (grid_path, product_set_path) if p and p.exists()]
    await upload_files_to_gemini(page, attach_list)

    editor = None
    for sel in (
        'rich-textarea .ql-editor[contenteditable="true"]',
        'div[contenteditable="true"][role="textbox"]',
        'div[contenteditable="true"]',
        "textarea",
    ):
        loc = page.locator(sel).last
        if await loc.count() > 0:
            editor = loc
            break

    if editor is None:
        return "AUDIT_FAILED - Kotak input Gemini Web tidak ditemukan untuk audit video."

    before_resp_count = await page.locator("model-response, message-content").count()

    await editor.click()
    await page.wait_for_timeout(300)
    await page.keyboard.press("Control+A")
    await page.keyboard.press("Backspace")
    await editor.fill(VIDEO_AUDIT_PROMPT)
    await page.wait_for_timeout(400)

    send_btn = page.locator('button[aria-label*="Send"], button[aria-label*="Kirim"], button.send-button').first
    if await send_btn.count() > 0:
        await send_btn.click()
    else:
        await page.keyboard.press("Enter")

    print(f"[Gemini Web] Menunggu hasil audit visual video (percobaan {_retry_attempt + 1}/2)...")
    received_txt = ""
    for _ in range(90):
        if STOP_REQUESTED:
            return "AUDIT_FAILED - Audit dihentikan oleh STOP_SEMUA_AGENT."
        await page.wait_for_timeout(2000)
        generating = await is_stop_active_deep(page)
        resps = page.locator("model-response, message-content")
        rcount = await resps.count()
        if rcount > before_resp_count and not generating:
            await page.wait_for_timeout(1500)
            extracted = await page.evaluate(
                """() => {
                    const nodes = Array.from(document.querySelectorAll('model-response, message-content'));
                    const last = nodes[nodes.length - 1];
                    if (!last) return '';
                    const pre = last.querySelector('pre code, .code-container pre, code-block pre');
                    const statusMatch = (last.innerText || '').match(/\\b(VISUAL_PASS|VISUAL_GLITCH)\\b/i);
                    if (pre && (pre.innerText || '').trim().length > 20) {
                        const codeTxt = (pre.innerText || '').trim();
                        if (statusMatch && !codeTxt.toUpperCase().includes(statusMatch[1].toUpperCase())) {
                            return statusMatch[1].toUpperCase() + '\\n' + codeTxt;
                        }
                        return codeTxt;
                    }
                    const clone = last.cloneNode(true);
                    clone.querySelectorAll('button, mat-icon, [aria-label*="Copy" i], .code-block-decoration').forEach(el => el.remove());
                    return (clone.innerText || '').trim();
                }"""
            )
            txt = clean_gemini_audit_dom_text(extracted or (await resps.nth(rcount - 1).inner_text()).strip())
            if txt:
                received_txt = txt
                break

    is_invalid, invalid_reason = _is_invalid_video_audit_response(received_txt)
    if not is_invalid:
        print(f"[+] [Video Audit] Hasil Gemini valid diterima ({len(received_txt)} karakter).")
        return received_txt

    print(f"[!] [Video Audit] Respons tidak valid ({invalid_reason}): '{received_txt[:160]}'")
    if _retry_attempt < 1:
        print("[*] [Video Audit] Jeda 8 detik lalu retry 1x di sesi chat baru Gemini Web...")
        await page.wait_for_timeout(8000)
        await open_fresh_gemini_notebook_turn(page, "Video Audit retry 1/1")
        return await audit_video_frames_on_gemini(
            page,
            grid_path=grid_path,
            product_set_path=product_set_path,
            _retry_attempt=1,
        )

    return f"AUDIT_FAILED - {invalid_reason}: {received_txt[:180] or 'timeout'}"


# ==============================================================================
# ENDPOINT VISION ANALYZER: BEDAH SINEMATOGRAFI TIKTOK (0 KREDIT FLOW)
# ==============================================================================
def _build_cinematography_vision_prompt(
    keyword: str,
    product_category: str,
    caption: str,
    views_text: str,
) -> str:
    return (
        "You are a senior documentary smartphone video analyst reverse-engineering a viral Indonesian TikTok product video (V2 Real-TikTok Engine).\n"
        "Analyze the attached 3x3 contact sheet (00:00 to 00:08) strictly for raw unedited ~26mm smartphone camera behavior, "
        "real Indonesian room/street lighting imperfections, concrete physical product actions, and audio format suitability.\n"
        f"Context: keyword='{keyword}', category='{product_category}', views='{views_text}', caption='{caption[:300]}'.\n\n"
        "Return ONLY valid raw JSON (no markdown commentary outside JSON) with this exact schema:\n"
        "{\n"
        '  "visual_dna": {\n'
        '    "audio_format_recommendation": "SILENT_ACTION_BROLL | HANDS_ONLY_POV | CASUAL_NATIVE_TALK",\n'
        '    "physical_product_action": "concrete hand/body tactile action on the product (e.g. pinching & shaking fabric drape, outdoor walking steps, rubbing texture on back of hand - NOT static presenter holding)",\n'
        '    "required_framing_for_product": "exact framing distance needed so product features are fully legible (e.g. medium_full_thigh_up, full_body, low_angle_feet, hands_closeup_pov, waist_up_tabletop)",\n'
        '    "phone_optics_and_imperfections": "~26mm phone deep focus (background legible, NO DSLR bokeh), real Indonesian ceiling LED bulb or uneven daylight, phone sensor noise & compression, everyday home/street clutter",\n'
        '    "camera_lens_feel": "~26mm smartphone wide lens deep focus behavior and natural perspective",\n'
        '    "framing_and_angle": "exact shot scale, camera height, and subject placement",\n'
        '    "camera_movement": "handheld micro-shake, static leaning phone, or walking POV",\n'
        '    "lighting_direction_and_quality": "ordinary overhead LED bulb or window daylight, uneven shadows, ungraded highlights",\n'
        '    "color_and_exposure": "ungraded phone auto-exposure and auto-white-balance",\n'
        '    "skin_and_fabric_realism": "natural skin pores, real fabric creases and movement",\n'
        '    "environment_imperfections": "lived-in Indonesian room/street textures, cables, tiles, everyday background items",\n'
        '    "viral_hook_0_3s": "what physical visual action hooks viewers in 00:00-00:02",\n'
        '    "pacing_rhythm": "continuous movement rhythm across 00:00-00:08"\n'
        "  },\n"
        '  "prompt_blueprint": {\n'
        '    "audio_format_recommendation": "SILENT_ACTION_BROLL | HANDS_ONLY_POV | CASUAL_NATIVE_TALK",\n'
        '    "physical_product_action": "exact English action phrase describing hands/body manipulating or demonstrating the product",\n'
        '    "required_framing_for_product": "recommended framing scale matching product anatomy",\n'
        '    "phone_optics_and_imperfections": "concise English phone deep-focus & real Indonesian lighting imperfection rules",\n'
        '    "character_realism_rules": "everyday Indonesian person or HANDS_ONLY rules without model/avatar polish",\n'
        '    "environment_realism_rules": "ordinary Indonesian room/outdoor rules (strictly NO IKEA/Pinterest showroom look)",\n'
        '    "product_detail_rules": "how to keep product texture, drape, and scale physically accurate",\n'
        '    "first_frame_formula": "1-sentence English formula for clean single 9:16 candid raw smartphone photo",\n'
        '    "flow_video_motion_formula": "1-2 sentence English motion + audio lock formula for Google Flow"\n'
        "  },\n"
        '  "anti_animation_cues": [\n'
        '    "5 to 6 concise raw smartphone optical imperfection cues (deep focus, LED bulb cast, sensor noise, NO DSLR bokeh)"\n'
        "  ]\n"
        "}\n"
        "STRICTLY FORBIDDEN WORDS in your JSON: NEVER write DSLR, shallow depth of field, creamy bokeh, filmic warmth, "
        "hyper-realistic, photorealistic, 8k, ProRes, Rec.709, iPhone 18 Pro, cinematic lighting, studio glow, or 60fps."
    )


def _extract_json_object_safe(raw_text: str) -> dict[str, Any]:
    txt = (raw_text or "").strip()
    if not txt:
        return {}
    txt = re.sub(r"^```(?:json)?\s*", "", txt, flags=re.IGNORECASE)
    txt = re.sub(r"\s*```$", "", txt)
    start = txt.find("{")
    end = txt.rfind("}")
    if start != -1 and end > start:
        try:
            parsed = json.loads(txt[start : end + 1])
            if isinstance(parsed, dict):
                return parsed
        except Exception:
            pass
    return {}


async def analyze_reference_frames_on_gemini(
    page,
    contact_sheet_path: Path,
    keyword: str,
    product_category: str,
    caption: str,
    views_text: str,
) -> dict[str, Any]:
    """Unggah ref_frames.png ke Gemini Web (Neon chat biasa, TANPA chip Images) dan parse JSON sinematografi."""
    await wait_if_google_login(page, "Gemini Web (Vision Analyzer)")
    await select_gemini_model_neon_high(page, set_thinking_high=False)
    await upload_files_to_gemini(page, [contact_sheet_path])

    editor = None
    for sel in (
        'rich-textarea .ql-editor[contenteditable="true"]',
        'div[contenteditable="true"][role="textbox"]',
        'div[contenteditable="true"]',
        "textarea",
    ):
        loc = page.locator(sel).last
        if await loc.count() > 0:
            editor = loc
            break

    if editor is None:
        return {"ok": False, "error": "Kotak input Gemini Web tidak ditemukan."}

    before_resp_count = await page.locator("model-response, message-content").count()
    prompt = _build_cinematography_vision_prompt(keyword, product_category, caption, views_text)

    if not await human_move_and_click(page, editor):
        await editor.click()
    await page.wait_for_timeout(300)
    await page.keyboard.press("Control+A")
    await page.keyboard.press("Backspace")
    await editor.fill(prompt)
    await asyncio.sleep(random.uniform(0.6, 1.0))

    send_btn = page.locator('button[aria-label*="Send" i]:visible, button[aria-label*="Kirim" i]:visible, button.send-button:visible').first
    if await send_btn.count() > 0:
        if not await human_move_and_click(page, send_btn):
            await page.keyboard.press("Enter")
    else:
        await page.keyboard.press("Enter")

    print(f"[Gemini Vision] Menunggu bedah sinematografi JSON untuk '{keyword}' ({contact_sheet_path.name})...")
    received_txt = ""
    for _ in range(90):
        if STOP_REQUESTED:
            return {"ok": False, "error": "Dihentikan oleh STOP_SEMUA_AGENT."}
        await page.wait_for_timeout(2000)
        generating = await is_stop_active_deep(page)
        resps = page.locator("model-response, message-content")
        rcount = await resps.count()
        if rcount > before_resp_count and not generating:
            await page.wait_for_timeout(1500)
            extracted = await page.evaluate(
                """() => {
                    const nodes = Array.from(document.querySelectorAll('model-response, message-content'));
                    const last = nodes[nodes.length - 1];
                    if (!last) return '';
                    const pre = last.querySelector('pre code, .code-container pre, code-block pre');
                    const statusMatch = (last.innerText || '').match(/\\b(VISUAL_PASS|VISUAL_GLITCH)\\b/i);
                    if (pre && (pre.innerText || '').trim().length > 20) {
                        const codeTxt = (pre.innerText || '').trim();
                        if (statusMatch && !codeTxt.toUpperCase().includes(statusMatch[1].toUpperCase())) {
                            return statusMatch[1].toUpperCase() + '\\n' + codeTxt;
                        }
                        return codeTxt;
                    }
                    const clone = last.cloneNode(true);
                    clone.querySelectorAll('button, mat-icon, [aria-label*="Copy" i], .code-block-decoration').forEach(el => el.remove());
                    return (clone.innerText || '').trim();
                }"""
            )
            txt = clean_gemini_audit_dom_text(extracted or (await resps.nth(rcount - 1).inner_text()).strip())
            if txt:
                received_txt = txt
                break

    parsed = _extract_json_object_safe(received_txt)
    if parsed and ("visual_dna" in parsed or "prompt_blueprint" in parsed):
        def _clean_v2_obj(val: Any) -> Any:
            if isinstance(val, str):
                return sanitize_affiliate_organic_prompt(val)
            if isinstance(val, list):
                return [_clean_v2_obj(x) for x in val]
            if isinstance(val, dict):
                return {k: _clean_v2_obj(v) for k, v in val.items()}
            return val

        vdna = _clean_v2_obj(parsed.get("visual_dna") or {})
        pblue = _clean_v2_obj(parsed.get("prompt_blueprint") or {})
        cues = _clean_v2_obj(parsed.get("anti_animation_cues") or [])
        print(f"[+] [Gemini Vision] Bedah sinematografi JSON V2 berhasil ({len(received_txt)} char).")
        return {
            "ok": True,
            "visual_dna": vdna,
            "prompt_blueprint": pblue,
            "anti_animation_cues": cues,
            "raw_text": received_txt[:1200],
        }
    return {
        "ok": False,
        "error": "Respons Gemini Vision bukan JSON valid.",
        "raw_text": received_txt[:600],
    }


async def run_analyze_reference_frames(
    contact_sheet_path: str,
    keyword: str = "",
    product_category: str = "general",
    caption: str = "",
    views_text: str = "",
) -> dict[str, Any]:
    sheet = Path(contact_sheet_path)
    if not sheet.exists():
        return {"ok": False, "error": f"File contact sheet tidak ditemukan: {sheet}"}

    # Nyawa 1: Vision Teks Langsung via HTTP (bebas artefak DOM)
    if GEMINI_IMAGE_DRIVER in ("hybrid", "http_only") and ghttp is not None:
        prompt = _build_cinematography_vision_prompt(keyword, product_category, caption, views_text)
        vres = await ghttp.analyze_vision_http(prompt=prompt, image_paths=[str(sheet)], model="gemini-flash", timeout=90)
        if vres.get("exit_code") == ghttp.EXIT_AUTH_EXPIRED:
            cdp_url_tmp = ensure_flow_chrome_running()
            if (await ghttp.harvest_cookies_from_flowstudio_cdp(cdp_url_tmp)).get("ok"):
                vres = await ghttp.analyze_vision_http(prompt=prompt, image_paths=[str(sheet)], model="gemini-flash", timeout=90)
        if vres.get("ok") and vres.get("text"):
            parsed = _extract_json_object_safe(vres["text"])
            if parsed and ("visual_dna" in parsed or "prompt_blueprint" in parsed):
                def _clean_v2_http(val: Any) -> Any:
                    if isinstance(val, str):
                        return sanitize_affiliate_organic_prompt(val)
                    if isinstance(val, list):
                        return [_clean_v2_http(x) for x in val]
                    if isinstance(val, dict):
                        return {k: _clean_v2_http(v) for k, v in val.items()}
                    return val

                print(f"[+] [HTTP_ENGINE] Vision Analyzer sukses via {vres.get('model_used')} ({len(vres['text'])} char).")
                return {
                    "ok": True,
                    "visual_dna": _clean_v2_http(parsed.get("visual_dna") or {}),
                    "prompt_blueprint": _clean_v2_http(parsed.get("prompt_blueprint") or {}),
                    "anti_animation_cues": _clean_v2_http(parsed.get("anti_animation_cues") or []),
                    "raw_text": vres["text"][:1200],
                }
        print(f"[!] [FALLBACK_TO_BROWSER] Vision HTTP gagal ({vres.get('reason')}) — beralih ke Patchright Chrome :9223...")

    cdp_url = ensure_flow_chrome_running()
    result: dict[str, Any] = {"ok": False, "error": "unknown"}

    async def _vision_action(page):
        nonlocal result
        result = await analyze_reference_frames_on_gemini(
            page,
            contact_sheet_path=sheet,
            keyword=keyword,
            product_category=product_category,
            caption=caption,
            views_text=views_text,
        )

    await run_gemini_with_stealth_cdp(cdp_url, CONFIG["gemini_url"], _vision_action)
    return result


def _normalize_shopee_img_url(url: str) -> str:
    """Bersihkan akhiran resize mini Shopee (@resize_w24_nl.webp, _tn) agar mengunduh resolusi penuh."""
    if not url:
        return ""
    base, *rest = url.strip().split("?", 1)
    cleaned = re.sub(r"@resize_w\d+_nl(?:\.[a-z0-9]+)?", "", base, flags=re.IGNORECASE)
    cleaned = re.sub(r"_tn(?=@|\.[a-z0-9]+|$)", "", cleaned, flags=re.IGNORECASE)
    return f"{cleaned}?{rest[0]}" if rest else cleaned


def _sync_selected_product_raw_image(out_dir: Path, raw_draft: str, product_hint: str) -> None:
    """Auto-sync 00_product_raw.jpg ke produk yang benar-benar dipilih Eksekusi/Manager (kecuali sudah dikunci Owner)."""
    lock_file = out_dir / ".product_image_locked_by_owner"
    if lock_file.exists():
        print("[*] [ProductSync] Foto produk sudah dikunci Owner (.product_image_locked_by_owner), melewati auto-sync.")
        return
    enriched_json = out_dir / "shopee_enriched_eksekusi.json"
    if not enriched_json.exists():
        return
    try:
        data = json.loads(enriched_json.read_text(encoding="utf-8"))
        products = data.get("products") if isinstance(data, dict) else None
        if not isinstance(products, list) or len(products) <= 1:
            return
    except Exception:
        return

    haystack = f"{product_hint or ''}\n{raw_draft or ''}".lower()
    hint_words = [w for w in re.findall(r"[a-z0-9]{3,}", (product_hint or "").lower()) if w not in ("produk", "shopee", "yang", "untuk", "dengan", "dan")]
    best_idx = -1
    best_score = 0

    for idx, prod in enumerate(products):
        if not isinstance(prod, dict):
            continue
        score = 0
        item_id = str(prod.get("item_id") or "").strip()
        p_url = str(prod.get("product_url") or "").strip().lower()
        title = str(prod.get("title") or prod.get("name") or "").strip()
        title_low = title.lower()
        if item_id and item_id in haystack:
            score += 100
        if p_url and p_url.split("?")[0] in haystack:
            score += 100
        if title_low and title_low[:32] in haystack:
            score += 60
        if hint_words and title_low:
            overlap = sum(1 for w in hint_words if w in title_low)
            score += overlap * 8
        if score > best_score:
            best_score = score
            best_idx = idx

    if best_idx < 0 or best_score < 16:
        return

    src_cand = out_dir / f"00_product_{best_idx + 1}_raw.jpg"
    dst_raw = out_dir / "00_product_raw.jpg"
    if not src_cand.exists() or src_cand.stat().st_size < 2048:
        return

    try:
        src_bytes = src_cand.read_bytes()
        dst_bytes = dst_raw.read_bytes() if dst_raw.exists() else b""
        if src_bytes != dst_bytes:
            dst_raw.write_bytes(src_bytes)
            old_ps = out_dir / "01_product_set.png"
            if old_ps.exists():
                try:
                    old_ps.unlink()
                except Exception:
                    pass
            title_lbl = str(products[best_idx].get("title") or products[best_idx].get("name") or f"Produk #{best_idx + 1}")[:70]
            print(f"[+] [ProductSync] 00_product_raw.jpg diselaraskan ke Produk #{best_idx + 1} ({title_lbl})")
    except Exception as exc_ps:
        print(f"[*] [ProductSync] Gagal menyelaraskan foto produk: {exc_ps}")


# ==============================================================================
# ENDPOINT 2: PIPELINE LENGKAP 11-PANEL -> STORYBOARD -> FIRST FRAME -> FLOW
# ==============================================================================
async def run_render_pipeline(
    task_id: str | None,
    raw_draft: str = "",
    storyboard_prompt: str = "",
    first_frame_prompt: str = "",
    flow_prompt: str = "",
    force_regenerate: bool = False,
    project_type: str = "affiliate",
) -> dict[str, Any]:
    job_gen = JOB_GENERATION
    clean_tid = sanitize_name(task_id or f"UGC-{datetime.now().strftime('%Y%m%d-%H%M%S')}")
    now_ts = time.time()
    if clean_tid in RECENT_RENDER_JOBS and (now_ts - RECENT_RENDER_JOBS[clean_tid]) < 45:
        return {"skipped": True, "reason": "duplicate_within_45s", "task_id": clean_tid}
    RECENT_RENDER_JOBS[clean_tid] = now_ts

    mode = normalize_project_type(project_type, f"{raw_draft}\n{storyboard_prompt}\n{flow_prompt}")
    print(f"[*] [Render Pipeline] Task={clean_tid} | Mode Proyek={mode.upper()}")

    parsed = extract_prompts_from_draft(raw_draft, project_type=mode)
    sb_prompt = storyboard_prompt.strip() or parsed["storyboard_prompt"]
    raw_ff_source = first_frame_prompt.strip() or parsed["first_frame_prompt"]
    if mode == "affiliate":
        ff_prompt = sanitize_affiliate_organic_prompt(raw_ff_source)
        if ff_prompt and "generate a single clean vertical 9:16" not in ff_prompt.lower():
            ff_prompt = f"{AFFILIATE_FF_V2_PREFIX}\n{ff_prompt}"
    else:
        ff_prompt = adapt_prompt_for_project_type(raw_ff_source, mode)
    format_audio = parsed.get("format_audio", "SILENT_ACTION_BROLL")
    durasi_mode = parsed.get("durasi_mode", "8S_1CLIP")
    voice_gender = parsed.get("voice_gender", "wanita")
    vo_segments: list[str] = list(parsed.get("vo_segments") or [])
    fl_prompt_base = adapt_prompt_for_project_type(flow_prompt.strip() or parsed["flow_prompt"], mode)
    fl_prompt = enforce_flow_audio_lock(fl_prompt_base, format_audio=format_audio, project_type=mode)

    # Multi-Shot prompts (1..4 scene, 100% backward-compatible untuk draf 1-klip lama)
    raw_scene_ffs: list[str] = list(parsed.get("scene_first_frames") or [])
    raw_scene_fls: list[str] = list(parsed.get("scene_flow_prompts") or [])
    if flow_prompt.strip():
        raw_scene_fls = [flow_prompt.strip()]
    if first_frame_prompt.strip():
        raw_scene_ffs = [first_frame_prompt.strip()]

    scene_fl_prompts: list[str] = []
    for sfl in raw_scene_fls[:4]:
        if sfl and sfl.strip():
            scene_fl_prompts.append(
                enforce_flow_audio_lock(
                    adapt_prompt_for_project_type(sfl.strip(), mode),
                    format_audio=format_audio,
                    project_type=mode,
                )
            )
    if not scene_fl_prompts and fl_prompt:
        scene_fl_prompts = [fl_prompt]

    scene_ff_prompts: list[str] = []
    for sff in raw_scene_ffs[:4]:
        if sff and sff.strip():
            if mode == "affiliate":
                clean_sff = sanitize_affiliate_organic_prompt(sff.strip())
                if clean_sff and "generate a single clean vertical 9:16" not in clean_sff.lower():
                    clean_sff = f"{AFFILIATE_FF_V2_PREFIX}\n{clean_sff}"
                scene_ff_prompts.append(clean_sff)
            else:
                scene_ff_prompts.append(adapt_prompt_for_project_type(sff.strip(), mode))
    if not scene_ff_prompts and ff_prompt:
        scene_ff_prompts = [ff_prompt]
    # Samakan jumlah First Frame dengan jumlah scene Flow (fallback ke ff_prompt pertama bila kurang)
    num_scenes = max(1, min(4, len(scene_fl_prompts) or 1))
    while len(scene_ff_prompts) < num_scenes and ff_prompt:
        scene_ff_prompts.append(ff_prompt)

    char_spec = parsed["character_spec"]
    char_mode = parsed.get("character_mode", "stock_file")
    env_spec = parsed["environment_spec"]
    env_mode = parsed.get("environment_mode", "stock_file")
    product_hint = parsed["product_hint"]
    has_bagian_2b = bool(parsed.get("bagian_2b_raw"))

    print(
        f"[*] [Engine V2 Config] DURASI_MODE={durasi_mode} (N={num_scenes}) | FORMAT_AUDIO={format_audio} | "
        f"VOICE_GENDER={voice_gender} (VO={len(vo_segments)} seg) | CHAR_MODE={char_mode} ({char_spec[:40] or '-'}) | "
        f"ENV_MODE={env_mode} ({env_spec[:40] or '-'}) | BAGIAN_2B={'DIRECT' if has_bagian_2b else 'FALLBACK_SCENE1'}"
    )

    out_dir = CONFIG["output_root"] / clean_tid
    out_dir.mkdir(parents=True, exist_ok=True)
    CONFIG["char_assets_dir"].mkdir(parents=True, exist_ok=True)
    CONFIG["env_assets_dir"].mkdir(parents=True, exist_ok=True)

    # Cek override prompt sementara dari POST /retry-stage (jika ada)
    override_file = out_dir / "_stage_prompt_overrides.json"
    prod_set_custom_prompt = ""
    if override_file.exists():
        try:
            ov_data = json.loads(override_file.read_text(encoding="utf-8"))
            if isinstance(ov_data, dict):
                if ov_data.get("product_set"):
                    prod_set_custom_prompt = str(ov_data["product_set"]).strip()
                if ov_data.get("storyboard"):
                    sb_prompt = str(ov_data["storyboard"]).strip()
                if ov_data.get("first_frame"):
                    ff_prompt = str(ov_data["first_frame"]).strip()
                if ov_data.get("video"):
                    fl_prompt = enforce_flow_audio_lock(
                        adapt_prompt_for_project_type(str(ov_data["video"]).strip(), mode),
                        format_audio=format_audio,
                        project_type=mode,
                    )
                print(f"[*] [Retry-Stage] Menerapkan override prompt untuk tahap: {list(ov_data.keys())}")
        except Exception as exc_ov:
            print(f"[*] Gagal membaca _stage_prompt_overrides.json: {exc_ov}")
        finally:
            try:
                override_file.unlink(missing_ok=True)
            except Exception:
                pass

    script_file = out_dir / "01_naskah_dan_prompt.md"
    script_file.write_text(
        raw_draft or f"# Storyboard Prompt ({mode})\n\n{sb_prompt}\n\n# Flow Prompt ({mode})\n\n{fl_prompt}\n",
        encoding="utf-8",
    )
    print(f"[+] Naskah & prompt disimpan ke: {script_file}")

    raw_prod_path = out_dir / "00_product_raw.jpg"
    prod_set_path = out_dir / "01_product_set.png"
    sb_path = out_dir / "02_storyboard.png"
    ff_path = out_dir / "03_first_frame.png"
    vid_path = out_dir / "04_video.mp4"

    char_path: Path | None = None
    char_paths: list[Path] = []
    env_path: Path | None = None

    results: dict[str, Any] = {
        "task_id": clean_tid,
        "project_type": mode,
        "output_dir": str(out_dir),
        "script_saved": True,
        "product_set_saved": False,
        "character_asset": "",
        "character_assets": [],
        "environment_asset": "",
        "storyboard_saved": False,
        "first_frame_saved": False,
        "video_saved": False,
    }

    def has_valid_file(p: Path) -> bool:
        return (not force_regenerate) and p.exists() and p.stat().st_size > 10_240

    cdp_url = ensure_flow_chrome_running()

    if True:  # Koneksi CDP dikelola per tahap: Patchright stealth untuk Gemini Web, AsyncRemoteSession khusus Google Flow
        # (b-pre) Jika CHARACTER / ENVIRONMENT diawali NEW:, cek stok lokal dulu sebelum buka Notebook
        want_new_char = char_spec.upper().startswith("NEW:")
        want_new_env = env_spec.upper().startswith("NEW:")
        new_char_path = CONFIG["char_assets_dir"] / f"{sanitize_name(clean_tid)}-character.png"
        new_env_path = CONFIG["env_assets_dir"] / f"{sanitize_name(clean_tid)}-environment.png"

        need_new_char = False
        if want_new_char:
            if has_valid_file(new_char_path):
                print(f"[SKIP] Menggunakan aset lokal yang sudah tersedia: {new_char_path}")
                char_path = new_char_path
                char_paths = [new_char_path]
            else:
                need_new_char = True

        need_new_env = False
        if want_new_env:
            if has_valid_file(new_env_path):
                print(f"[SKIP] Menggunakan aset lokal yang sudah tersedia: {new_env_path}")
                env_path = new_env_path
            else:
                need_new_env = True

        abort_reason = ""
        failed_stage = ""

        # Pre-Flight Gate (khusus hybrid / http_only): panen cookie bila perlu & cek kuota harian
        if GEMINI_IMAGE_DRIVER in ("hybrid", "http_only"):
            pf = await preflight_gemini_http_gate()
            if pf.get("limit_reached"):
                q = pf.get("quota") or {}
                failed_stage = "quota_limit"
                abort_reason = f"Kuota gambar harian Gemini habis (reset: {q.get('reset_at') or '-'})"
                results["gemini_error_reason"] = abort_reason

        if not abort_reason and (need_new_char or need_new_env):
            if need_new_char:
                desc = clean_new_asset_description(char_spec.split(":", 1)[1].strip())
                ok_c, lim_c = await generate_image_asset_hybrid(
                    prompt_text=build_11panel_character_prompt(desc, project_type=mode),
                    out_path=new_char_path,
                    label=f"NEW 11-Panel Character [{mode}] ({new_char_path.name})",
                    aspect_ratio="16:9",
                    fallback_url=CONFIG["asset_notebook_url"],
                    force_regenerate=force_regenerate,
                )
                if lim_c:
                    failed_stage = "quota_limit"
                    abort_reason = f"Kuota gambar harian Gemini habis saat membuat {new_char_path.name}"
                    results["gemini_error_reason"] = abort_reason
                elif ok_c:
                    char_path = new_char_path
                    char_paths = [new_char_path]

            if not abort_reason and need_new_env and not (need_new_char and not char_path):
                if need_new_char:
                    cool_s = random.uniform(7.0, 10.0)
                    print(f"[*] [Cooldown] Jeda pendinginan {cool_s:.1f} detik sebelum NEW Environment...")
                    await asyncio.sleep(cool_s)
                desc = clean_new_asset_description(env_spec.split(":", 1)[1].strip())
                ok_e, lim_e = await generate_image_asset_hybrid(
                    prompt_text=build_11panel_environment_prompt(desc, project_type=mode),
                    out_path=new_env_path,
                    label=f"NEW 11-Panel Environment [{mode}] ({new_env_path.name})",
                    aspect_ratio="16:9",
                    fallback_url=CONFIG["asset_notebook_url"],
                    force_regenerate=force_regenerate,
                )
                if lim_e:
                    failed_stage = "quota_limit"
                    abort_reason = f"Kuota gambar harian Gemini habis saat membuat {new_env_path.name}"
                    results["gemini_error_reason"] = abort_reason
                elif ok_e:
                    env_path = new_env_path

            if not abort_reason and need_new_char and not char_path:
                failed_stage = "character_asset"
                abort_reason = f"NEW Character-Set ({new_char_path.name}) gagal dibuat: {LAST_GEMINI_ERROR.get('reason') or 'error Gemini Web'}"
                results["gemini_error_reason"] = abort_reason
                print(f"[!] [FAIL-SAFE HARD-STOP] {abort_reason}. Menghentikan pipeline sebelum Storyboard/Flow.")
            elif not abort_reason and need_new_env and not env_path:
                failed_stage = "environment_asset"
                abort_reason = f"NEW Environment-Set ({new_env_path.name}) gagal dibuat: {LAST_GEMINI_ERROR.get('reason') or 'error Gemini Web'}"
                results["gemini_error_reason"] = abort_reason
                print(f"[!] [FAIL-SAFE HARD-STOP] {abort_reason}. Menghentikan pipeline sebelum Storyboard/Flow.")

        if not want_new_char:
            if mode == "affiliate":
                if char_mode == "stock_file" and char_spec:
                    # Hanya lampirkan stok karakter jika nama file stok benar-benar cocok (bukan fallback acak)
                    matched_c = resolve_multiple_assets(CONFIG["char_assets_dir"], char_spec)
                    exact_c = [
                        p for p in matched_c
                        if char_spec.strip().strip('"\'`').lower() in p.name.lower()
                        or p.stem.lower() in char_spec.lower()
                    ]
                    char_paths = exact_c[:1]
                    char_path = char_paths[0] if char_paths else None
                    if not char_path:
                        print(f"[*] [Engine V2] CHARACTER '{char_spec}' bukan file stok di Drive — lanjut mode deskripsi teks tanpa sheet karakter.")
                else:
                    print(f"[*] [Engine V2] CHARACTER mode={char_mode.upper()} — tanpa lampiran sheet karakter 11-panel.")
            elif mode in ("short", "animation") and re.search(r"[,;+]", char_spec or ""):
                char_paths = resolve_multiple_assets(CONFIG["char_assets_dir"], char_spec)
                char_path = char_paths[0] if char_paths else None
            else:
                char_path = resolve_existing_asset(CONFIG["char_assets_dir"], char_spec)
                char_paths = [char_path] if char_path else []
        if not want_new_env:
            if mode == "affiliate":
                if env_mode == "stock_file" and env_spec:
                    matched_e = resolve_multiple_assets(CONFIG["env_assets_dir"], env_spec)
                    exact_e = [
                        p for p in matched_e
                        if env_spec.strip().strip('"\'`').lower() in p.name.lower()
                        or p.stem.lower() in env_spec.lower()
                    ]
                    env_path = exact_e[0] if exact_e else None
                    if not env_path:
                        print(f"[*] [Engine V2] ENVIRONMENT '{env_spec}' bukan file stok di Drive — lanjut mode TEXT_CONCRETE tanpa sheet kamar stok.")
                else:
                    print("[*] [Engine V2] ENVIRONMENT mode=TEXT_CONCRETE — tanpa lampiran gambar kamar stok lama (anti-IKEA).")
            else:
                env_path = resolve_existing_asset(CONFIG["env_assets_dir"], env_spec)

        results["character_asset"] = str(char_path) if char_path else char_mode.upper()
        results["character_assets"] = [str(p) for p in char_paths]
        results["environment_asset"] = str(env_path) if env_path else env_mode.upper()

        # Cek Smart Resume & aturan per mode untuk 01_product_set.png
        _sync_selected_product_raw_image(out_dir, raw_draft, product_hint)
        need_prod_set = False
        use_product_ref = False
        if mode == "animation":
            print("[*] Mode ANIMATION: melewati generasi 01_product_set.png (pure 3D animation).")
        elif mode == "short":
            if has_valid_file(prod_set_path):
                print(f"[SKIP] Mode SHORT (Endorse): {prod_set_path.name} sudah tersedia, memakai file lokal.")
                results["product_set_saved"] = True
                use_product_ref = True
            elif raw_prod_path.exists():
                print("[*] Mode SHORT (Endorse): foto produk ditemukan, menjadwalkan 01_product_set.png.")
                need_prod_set = True
                use_product_ref = True
            else:
                print("[*] Mode SHORT (Organic Drama): tanpa produk endorse, melewati 01_product_set.png.")
        else:
            if has_valid_file(prod_set_path):
                print(f"[SKIP] {prod_set_path.name} sudah tersedia (> 10 KB), memakai file lokal.")
                results["product_set_saved"] = True
                use_product_ref = True
            elif raw_prod_path.exists():
                need_prod_set = True
                use_product_ref = True
            else:
                print(f"[*] {raw_prod_path} belum ada, melewati generasi 01_product_set.png.")

        print(
            f"[*] [Parser Prompt] sb_prompt={len(sb_prompt)} char | ff_prompt={len(ff_prompt)} char | "
            f"fl_prompt={len(fl_prompt)} char"
        )

        need_sb = False
        if has_valid_file(sb_path):
            print(f"[SKIP] {sb_path.name} sudah tersedia (> 10 KB), memakai file lokal.")
            results["storyboard_saved"] = True
        elif sb_prompt:
            need_sb = True
        else:
            print("[!] [SKIP-WARN] 02_storyboard.png dilewati karena sb_prompt kosong dari draf Eksekusi.")

        need_ff = False
        scene_ff_paths: list[Path] = []
        if num_scenes == 1:
            scene_ff_paths = [ff_path]
            if has_valid_file(ff_path):
                print(f"[SKIP] {ff_path.name} sudah tersedia (> 10 KB), memakai file lokal.")
                results["first_frame_saved"] = True
            elif ff_prompt:
                need_ff = True
            else:
                print("[!] [SKIP-WARN] 03_first_frame.png dilewati karena ff_prompt kosong dari draf Eksekusi.")
        else:
            scene_ff_paths = [out_dir / f"03_first_frame_s{i}.png" for i in range(1, num_scenes + 1)]
            # Sinkronkan 03_first_frame.png <-> 03_first_frame_s1.png bila salah satu sudah ada
            if has_valid_file(ff_path) and not has_valid_file(scene_ff_paths[0]):
                try:
                    shutil.copy2(ff_path, scene_ff_paths[0])
                except Exception:
                    pass
            elif has_valid_file(scene_ff_paths[0]) and not has_valid_file(ff_path):
                try:
                    shutil.copy2(scene_ff_paths[0], ff_path)
                except Exception:
                    pass
            missing_sff = [p for p in scene_ff_paths if not has_valid_file(p)]
            if not missing_sff:
                print(f"[SKIP] Seluruh {num_scenes} First Frame Multi-Shot (03_first_frame_s1..s{num_scenes}.png) sudah tersedia.")
                results["first_frame_saved"] = True
            elif scene_ff_prompts:
                need_ff = True
            else:
                print("[!] [SKIP-WARN] First Frame Multi-Shot dilewati karena prompt kosong.")

        # (a) & (c): GEMINI GAMBAR HYBRID 2-NYAWA (Nyawa 1: HTTP Engine -> Nyawa 2: Patchright Chrome)
        if not abort_reason and (need_prod_set or need_sb or need_ff):
            try:
                generated_any_img = False
                if need_prod_set:
                    ok_ps, lim_ps = await generate_image_asset_hybrid(
                        prompt_text=prod_set_custom_prompt or build_11panel_product_prompt(product_hint),
                        out_path=prod_set_path,
                        label="[11-Panel Product Set]",
                        attach_files=[raw_prod_path],
                        aspect_ratio="16:9",
                        task_id=task_id or clean_tid,
                        fallback_url=CONFIG["gemini_url"],
                        force_regenerate=force_regenerate,
                    )
                    results["product_set_saved"] = ok_ps
                    if lim_ps:
                        failed_stage = "quota_limit"
                        abort_reason = "Kuota gambar harian Gemini habis saat membuat 01_product_set.png"
                        results["gemini_error_reason"] = abort_reason
                    elif not ok_ps:
                        if LAST_GEMINI_ERROR.get("reason"):
                            results["gemini_error_reason"] = LAST_GEMINI_ERROR["reason"]
                        if mode == "affiliate":
                            failed_stage = "product_set"
                            abort_reason = f"01_product_set.png gagal dibuat ({results.get('gemini_error_reason') or 'error Gemini Web'})"
                            print(
                                f"[!] [FAIL-SAFE HARD-STOP] Mode AFFILIATE: {abort_reason}. "
                                f"Menghentikan pipeline (tidak lanjut ke 02_storyboard.png, 03_first_frame.png, maupun Google Flow)."
                            )
                    else:
                        generated_any_img = True

                if not abort_reason:
                    if mode == "affiliate":
                        ff_prod_ref = (
                            raw_prod_path
                            if (use_product_ref and raw_prod_path.exists())
                            else (prod_set_path if (use_product_ref and prod_set_path.exists()) else None)
                        )
                        sb_prod_ref = ff_prod_ref
                        sb_ref_sheets = [p for p in (*char_paths, env_path, sb_prod_ref) if p and p.exists()]
                        ff_ref_sheets = [p for p in (ff_prod_ref, *char_paths, env_path) if p and p.exists()]
                        print(
                            f"[*] [Engine V2 Attachments] Storyboard={[p.name for p in sb_ref_sheets]} | "
                            f"FirstFrame={[p.name for p in ff_ref_sheets]}"
                        )
                    else:
                        prod_ref = (prod_set_path if prod_set_path.exists() else raw_prod_path) if use_product_ref else None
                        sb_ref_sheets = [p for p in (*char_paths, env_path, prod_ref) if p and p.exists()]
                        ff_ref_sheets = sb_ref_sheets

                if not abort_reason and need_sb:
                    if generated_any_img:
                        cool_s = random.uniform(7.0, 10.0)
                        print(f"[*] [Cooldown] Jeda pendinginan {cool_s:.1f} detik sebelum 02_storyboard.png...")
                        await asyncio.sleep(cool_s)
                    ok_sb, lim_sb = await generate_image_asset_hybrid(
                        prompt_text=build_split_storyboard_prompt(
                            sb_prompt,
                            project_type=mode,
                            has_product=bool(use_product_ref and (raw_prod_path.exists() or prod_set_path.exists())),
                            has_char_ref=bool(char_paths),
                            has_env_ref=bool(env_path and env_path.exists()),
                        ),
                        out_path=sb_path,
                        label=f"[Storyboard 9:16] [{mode}] ({'3-Vertical-Row V2' if mode == 'affiliate' else '75/25 Split'})",
                        attach_files=sb_ref_sheets,
                        aspect_ratio="9:16",
                        require_portrait_9_16=(mode != "affiliate"),
                        task_id=task_id or clean_tid,
                        fallback_url=CONFIG["gemini_url"],
                        force_regenerate=force_regenerate,
                    )
                    results["storyboard_saved"] = ok_sb
                    if lim_sb:
                        results["storyboard_saved"] = False
                        failed_stage = "quota_limit"
                        abort_reason = "Kuota gambar harian Gemini habis saat membuat 02_storyboard.png"
                        results["gemini_error_reason"] = abort_reason
                    elif (not ok_sb) or (not sb_path.exists()) or sb_path.stat().st_size <= 10_240:
                        results["storyboard_saved"] = False
                        if LAST_GEMINI_ERROR.get("reason"):
                            results["gemini_error_reason"] = LAST_GEMINI_ERROR["reason"]
                        failed_stage = "storyboard"
                        abort_reason = f"02_storyboard.png gagal dibuat ({results.get('gemini_error_reason') or 'file tidak ada / <= 10 KB'})"
                        print(
                            f"[!] [FAIL-SAFE HARD-STOP] {abort_reason}. "
                            f"Menghentikan pipeline (DILARANG lanjut ke 03_first_frame.png maupun Google Flow)."
                        )
                    else:
                        generated_any_img = True

                if not abort_reason and need_ff:
                    if num_scenes == 1:
                        if generated_any_img:
                            cool_s = random.uniform(7.0, 10.0)
                            print(f"[*] [Cooldown] Jeda pendinginan {cool_s:.1f} detik sebelum 03_first_frame.png...")
                            await asyncio.sleep(cool_s)
                        ok_ff, lim_ff = await generate_image_asset_hybrid(
                            prompt_text=ff_prompt,
                            out_path=ff_path,
                            label=f"[First Frame Scene 1] [{mode}] (Single 9:16 Candid Raw)",
                            attach_files=ff_ref_sheets,
                            aspect_ratio="9:16",
                            require_portrait_9_16=True,
                            task_id=task_id or clean_tid,
                            fallback_url=CONFIG["gemini_url"],
                            force_regenerate=force_regenerate,
                        )
                        results["first_frame_saved"] = ok_ff
                        if lim_ff:
                            results["first_frame_saved"] = False
                            failed_stage = "quota_limit"
                            abort_reason = "Kuota gambar harian Gemini habis saat membuat 03_first_frame.png"
                            results["gemini_error_reason"] = abort_reason
                        elif (not ok_ff) or (not ff_path.exists()) or ff_path.stat().st_size <= 10_240:
                            results["first_frame_saved"] = False
                            if LAST_GEMINI_ERROR.get("reason"):
                                results["gemini_error_reason"] = LAST_GEMINI_ERROR["reason"]
                            failed_stage = "first_frame"
                            abort_reason = f"03_first_frame.png gagal dibuat ({results.get('gemini_error_reason') or 'file tidak ada / <= 10 KB'})"
                            print(
                                f"[!] [FAIL-SAFE HARD-STOP] {abort_reason}. "
                                f"Menghentikan pipeline (DILARANG lanjut ke Google Flow)."
                            )
                    else:
                        all_ff_ok = True
                        for s_idx in range(1, num_scenes + 1):
                            target_sff_path = scene_ff_paths[s_idx - 1]
                            if has_valid_file(target_sff_path):
                                print(f"[SKIP] {target_sff_path.name} sudah tersedia (> 10 KB), memakai file lokal.")
                                if s_idx == 1 and not has_valid_file(ff_path):
                                    try:
                                        shutil.copy2(target_sff_path, ff_path)
                                    except Exception:
                                        pass
                                continue
                            if generated_any_img:
                                cool_s = random.uniform(7.0, 10.0)
                                print(f"[*] [Cooldown] Jeda pendinginan {cool_s:.1f} detik sebelum {target_sff_path.name}...")
                                await asyncio.sleep(cool_s)
                            s_refs = list(ff_ref_sheets)
                            if s_idx >= 2 and use_product_ref and prod_set_path.exists() and prod_set_path not in s_refs:
                                s_refs.append(prod_set_path)
                            s_prompt_txt = scene_ff_prompts[s_idx - 1] if (s_idx - 1) < len(scene_ff_prompts) else ff_prompt
                            ok_sff, lim_sff = await generate_image_asset_hybrid(
                                prompt_text=s_prompt_txt,
                                out_path=target_sff_path,
                                label=f"[First Frame Scene {s_idx}/{num_scenes}] [{mode}] (Single 9:16 Candid Raw)",
                                attach_files=s_refs,
                                aspect_ratio="9:16",
                                require_portrait_9_16=True,
                                task_id=task_id or clean_tid,
                                fallback_url=CONFIG["gemini_url"],
                                force_regenerate=force_regenerate,
                            )
                            if lim_sff:
                                all_ff_ok = False
                                failed_stage = "quota_limit"
                                abort_reason = f"Kuota gambar harian Gemini habis saat membuat {target_sff_path.name}"
                                results["gemini_error_reason"] = abort_reason
                                break
                            if (not ok_sff) or (not target_sff_path.exists()) or target_sff_path.stat().st_size <= 10_240:
                                all_ff_ok = False
                                if LAST_GEMINI_ERROR.get("reason"):
                                    results["gemini_error_reason"] = LAST_GEMINI_ERROR["reason"]
                                failed_stage = f"first_frame_s{s_idx}"
                                abort_reason = f"{target_sff_path.name} gagal dibuat ({results.get('gemini_error_reason') or 'file tidak ada / <= 10 KB'})"
                                print(
                                    f"[!] [FAIL-SAFE HARD-STOP] {abort_reason}. "
                                    f"Menghentikan pipeline (DILARANG lanjut ke Google Flow)."
                                )
                                break
                            generated_any_img = True
                            if s_idx == 1:
                                try:
                                    shutil.copy2(target_sff_path, ff_path)
                                except Exception:
                                    pass
                        results["first_frame_saved"] = all_ff_ok
            except Exception as exc_gp:
                print(f"[!] [ERROR] Exception pada tahap gambar hybrid: {exc_gp}\n{traceback.format_exc()}")
                results["gemini_error_reason"] = f"EXCEPTION: {exc_gp}"
                abort_reason = f"Exception di tahap gambar Gemini: {exc_gp}"
        elif not abort_reason:
            print("[SKIP] Semua gambar proyek sudah lengkap, langsung lompat ke Google Flow.")

        # (c-post) CHECKPOINT VISUAL BOARD -> Jalankan HANYA setelah storyboard atau first_frame tersedia & tidak abort
        cached_public_urls: dict[str, str] = {}
        if not abort_reason and (results["storyboard_saved"] or results["first_frame_saved"]):
            cached_public_urls = sync_project_assets_to_storage(
                clean_tid=clean_tid,
                char_path=char_path,
                env_path=env_path,
                prod_set_path=prod_set_path if use_product_ref else None,
                sb_path=sb_path,
                ff_path=ff_path,
                vid_path=None,
                audit_grid_path=None,
                extra_char_paths=char_paths[1:] if len(char_paths) > 1 else None,
                extra_first_frame_paths=scene_ff_paths if num_scenes >= 2 else None,
            )
            if cached_public_urls:
                pre_files = [f.name for f in sorted(out_dir.iterdir()) if f.is_file() and f.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp")]
                pre_summary = (
                    f"Visual Board & Aset 11-Panel untuk {clean_tid} sudah siap (Mode: {mode.upper()}). "
                    f"Melanjutkan render video ke Google Flow...\n"
                    f"Aset Dipakai: Character={', '.join(p.name for p in char_paths) if char_paths else '-'}, "
                    f"Environment={Path(results['environment_asset']).name if results['environment_asset'] else '-'}\n"
                    f"File tersimpan: {', '.join(pre_files) if pre_files else '-'}"
                )
                post_to_muse_bridge(
                    sender="Eksekusi",
                    recipient="Manager",
                    task_id=task_id or clean_tid,
                    event_type="FLOW_VISUAL_ASSETS_READY",
                    content=pre_summary,
                    metadata={
                        "stage": "visual_board_ready",
                        "project_type": mode,
                        "character_asset": results["character_asset"],
                        "environment_asset": results["environment_asset"],
                        "files": pre_files,
                        "public_urls": cached_public_urls,
                    },
                )
        else:
            print("[*] Checkpoint FLOW_VISUAL_ASSETS_READY ditunda karena 02_storyboard.png & 03_first_frame.png belum tersedia.")

        # (d) GOOGLE FLOW (Pakai Flow Credits khusus Video)
        audit_grid_path = out_dir / "05_video_audit_frames.png"
        browser_grid_done = False

        if not abort_reason and (need_ff or mode == "affiliate") and not ff_path.exists():
            abort_reason = (
                f"03_first_frame.png tidak tersedia ({results.get('gemini_error_reason') or 'gagal dibuat di Gemini Web'}). "
                f"Google Flow dibatalkan agar tidak membuang kredit untuk text-to-video tanpa First Frame."
            )
            print(f"[!] [FAIL-SAFE HARD-STOP] {abort_reason}")

        if abort_reason:
            print(f"[!] [Google Flow] Dilewati karena Fail-Safe Hard-Stop aktif: {abort_reason}")
        elif scene_fl_prompts:
            prod_extra = prod_set_path if (use_product_ref and prod_set_path.exists()) else None
            extra_refs = [p for p in (prod_extra, *char_paths, env_path) if p and p.exists()]
            rendered_clips: list[Path] = []
            results["durasi_mode"] = durasi_mode
            results["clip_count"] = num_scenes
            results["has_auto_vo"] = False
            results["duration_sec"] = 0.0

            if num_scenes == 1:
                raw_single_clip = out_dir / "04_video_raw.mp4" if (format_audio == "AMBIENT_PLUS_AUTO_VO" and vo_segments) else vid_path
                if (not force_regenerate) and raw_single_clip.exists() and raw_single_clip.stat().st_size > 100_000:
                    print(f"[SKIP] {raw_single_clip.name} sudah tersedia (> 100 KB), memakai file lokal.")
                    rendered_clips.append(raw_single_clip)
                else:
                    print(f"[*] [Google Flow] Memulai render video 1/1 ({durasi_mode} | fl_prompt={len(scene_fl_prompts[0])} char, first_frame={'ADA' if ff_path.exists() else 'TIDAK ADA'})...")

                    async def flow_action_single(page):
                        nonlocal browser_grid_done
                        try:
                            ok_v = await generate_video_on_flow(
                                page,
                                flow_prompt=scene_fl_prompts[0],
                                first_frame_path=ff_path if ff_path.exists() else None,
                                out_video_path=raw_single_clip,
                                extra_ingredients=extra_refs,
                                format_audio=format_audio,
                                project_type=mode,
                            )
                            if ok_v and raw_single_clip.exists():
                                rendered_clips.append(raw_single_clip)
                            elif LAST_FLOW_ERROR.get("reason"):
                                results["flow_error_reason"] = LAST_FLOW_ERROR["reason"]
                        except Exception as exc_fl:
                            print(f"[!] [ERROR] Exception pada flow_action: {exc_fl}\n{traceback.format_exc()}")
                            results["flow_error_reason"] = f"EXCEPTION: {exc_fl}"

                    await run_flow_with_stealth_cdp(cdp_url, CONFIG["flow_url"], flow_action_single)
            else:
                all_clips_ok = True
                for s_idx in range(1, num_scenes + 1):
                    clip_p = out_dir / f"04_clip_s{s_idx}.mp4"
                    s_ff_p = scene_ff_paths[s_idx - 1] if (s_idx - 1) < len(scene_ff_paths) else ff_path
                    if (not force_regenerate) and clip_p.exists() and clip_p.stat().st_size > 100_000:
                        print(f"[SKIP] [Google Flow] {clip_p.name} sudah tersedia (> 100 KB), memakai klip lokal (hemat kredit Flow).")
                        rendered_clips.append(clip_p)
                        continue

                    print(f"[*] [Google Flow] Multi-Shot {s_idx}/{num_scenes} ({durasi_mode}) | FirstFrame={s_ff_p.name}...")
                    clip_ok = False

                    async def flow_action_multi(page, _fp=scene_fl_prompts[s_idx - 1], _ff=s_ff_p, _out=clip_p):
                        nonlocal clip_ok
                        try:
                            clip_ok = await generate_video_on_flow(
                                page,
                                flow_prompt=_fp,
                                first_frame_path=_ff if _ff.exists() else None,
                                out_video_path=_out,
                                extra_ingredients=extra_refs,
                                format_audio=format_audio,
                                project_type=mode,
                            )
                            if not clip_ok and LAST_FLOW_ERROR.get("reason"):
                                results["flow_error_reason"] = LAST_FLOW_ERROR["reason"]
                        except Exception as exc_fl:
                            print(f"[!] [ERROR] Exception pada Multi-Shot {s_idx}/{num_scenes}: {exc_fl}\n{traceback.format_exc()}")
                            results["flow_error_reason"] = f"EXCEPTION: {exc_fl}"

                    await run_flow_with_stealth_cdp(cdp_url, CONFIG["flow_url"], flow_action_multi)
                    if clip_ok and clip_p.exists() and clip_p.stat().st_size > 50_000:
                        rendered_clips.append(clip_p)
                    else:
                        all_clips_ok = False
                        failed_stage = f"video_s{s_idx}"
                        abort_reason = f"Klip Multi-Shot {s_idx}/{num_scenes} ({clip_p.name}) gagal dirender di Google Flow ({results.get('flow_error_reason') or 'error Flow'})."
                        print(f"[!] [FAIL-SAFE HARD-STOP] {abort_reason}")
                        break

                if not all_clips_ok:
                    rendered_clips = []

            if len(rendered_clips) == num_scenes:
                stitch_res = await build_auto_vo_and_stitch_video(
                    project_dir=out_dir,
                    clip_paths=rendered_clips,
                    vo_segments=vo_segments,
                    format_audio=format_audio,
                    voice_gender=voice_gender,
                )
                results["video_saved"] = bool(stitch_res.get("ok"))
                results["duration_sec"] = stitch_res.get("duration_sec", 0.0)
                results["clip_count"] = stitch_res.get("clip_count", num_scenes)
                results["has_auto_vo"] = bool(stitch_res.get("has_auto_vo", False))
                if results["video_saved"] and vid_path.exists():
                    extract_video_audit_grid(vid_path, audit_grid_path)
            else:
                results["video_saved"] = False
        else:
            print("[!] [SKIP-WARN] Google Flow dilewati karena fl_prompt kosong dari draf Eksekusi.")

        # (e) AUTO-AUDIT VISUAL VIDEO DI GEMINI WEB -> KIRIM FLOW_VIDEO_QA_CHECK KE QA
        if results["video_saved"] and vid_path.exists():
            if not audit_grid_path.exists() and not browser_grid_done:
                extract_video_audit_grid(vid_path, audit_grid_path)

            if audit_grid_path.exists():
                audit_report = ""

                # Nyawa 1: Vision Teks Langsung via HTTP untuk Audit Frame Video
                if GEMINI_IMAGE_DRIVER in ("hybrid", "http_only") and ghttp is not None:
                    audit_imgs = [str(p) for p in (audit_grid_path, prod_set_path) if p and p.exists()]
                    ares = await ghttp.analyze_vision_http(
                        prompt=VIDEO_AUDIT_PROMPT,
                        image_paths=audit_imgs,
                        model="gemini-flash",
                        timeout=90,
                    )
                    if ares.get("ok") and ares.get("text"):
                        cand_txt = clean_gemini_audit_dom_text(ares["text"])
                        bad_a, _ = _is_invalid_video_audit_response(cand_txt)
                        if not bad_a:
                            audit_report = cand_txt
                            print(f"[+] [HTTP_ENGINE] Video Audit sukses via {ares.get('model_used')} ({len(audit_report)} char).")
                    if not audit_report:
                        print(f"[!] [FALLBACK_TO_BROWSER] Video Audit HTTP gagal ({ares.get('reason')}) — beralih ke Patchright Chrome :9223...")

                if not audit_report:
                    async def video_audit_action(page):
                        nonlocal audit_report
                        audit_report = await audit_video_frames_on_gemini(
                            page,
                            grid_path=audit_grid_path,
                            product_set_path=prod_set_path if prod_set_path.exists() else None,
                        )

                    await run_gemini_with_stealth_cdp(cdp_url, CONFIG["gemini_url"], video_audit_action)

                upper_rep = (audit_report or "").strip().upper()
                if upper_rep.startswith("AUDIT_FAILED"):
                    audit_status = "AUDIT_FAILED"
                elif "VISUAL_PASS" in upper_rep:
                    audit_status = "VISUAL_PASS"
                elif "VISUAL_GLITCH" in upper_rep:
                    audit_status = "VISUAL_GLITCH"
                else:
                    audit_status = "AUDIT_FAILED"

                results["video_audit_status"] = audit_status
                results["video_audit_grid"] = str(audit_grid_path)

                public_urls = sync_project_assets_to_storage(
                    clean_tid=clean_tid,
                    char_path=char_path,
                    env_path=env_path,
                    prod_set_path=prod_set_path if use_product_ref else None,
                    sb_path=sb_path,
                    ff_path=ff_path,
                    vid_path=vid_path,
                    audit_grid_path=audit_grid_path,
                    extra_char_paths=char_paths[1:] if len(char_paths) > 1 else None,
                    existing_urls=cached_public_urls,
                )
                cached_public_urls = public_urls
                results["public_urls"] = public_urls

                if audit_status == "AUDIT_FAILED":
                    print(
                        f"[!] [Video Audit] Status AUDIT_FAILED ({audit_report[:160]}). "
                        f"Tidak mengirim laporan FLOW_VIDEO_QA_CHECK palsu ke QA."
                    )
                else:
                    audit_range_lbl = get_video_audit_range_label(vid_path)
                    qa_content = (
                        f"[FLOW_VIDEO_QA_CHECK] Status Awal Gemini: {audit_status}\n"
                        f"Video: {public_urls.get('video') or vid_path} "
                        f"(Durasi: {results.get('duration_sec', 0)}s | Klip: {results.get('clip_count', 1)} | Auto-VO: {'YA' if results.get('has_auto_vo') else 'TIDAK'})\n"
                        f"Grid Audit Frame ({audit_range_lbl}): {public_urls.get('audit_frames') or audit_grid_path}\n\n"
                        f"Hasil Audit Visual:\n{audit_report}"
                    )
                    post_to_muse_bridge(
                        sender="FlowWorker",
                        recipient="QA",
                        task_id=task_id or clean_tid,
                        event_type="FLOW_VIDEO_QA_CHECK",
                        content=qa_content,
                        metadata={
                            "audit_status": audit_status,
                            "video_path": str(vid_path),
                            "audit_grid_path": str(audit_grid_path),
                            "product_set_path": str(prod_set_path) if prod_set_path.exists() else "",
                            "duration_sec": results.get("duration_sec", 0.0),
                            "clip_count": results.get("clip_count", 1),
                            "has_auto_vo": bool(results.get("has_auto_vo", False)),
                            "durasi_mode": results.get("durasi_mode", durasi_mode),
                            "public_urls": public_urls,
                            "audit_report": audit_report,
                        },
                    )
            else:
                print("[!] [Video Audit] Gagal membuat 05_video_audit_frames.png (cv2/ffmpeg/browser fallback tidak menghasilkan grid).")

    if "public_urls" not in results:
        results["public_urls"] = sync_project_assets_to_storage(
            clean_tid=clean_tid,
            char_path=char_path,
            env_path=env_path,
            prod_set_path=prod_set_path if use_product_ref else None,
            sb_path=sb_path,
            ff_path=ff_path,
            vid_path=vid_path,
            audit_grid_path=audit_grid_path,
            extra_char_paths=char_paths[1:] if len(char_paths) > 1 else None,
            existing_urls=cached_public_urls,
        )

    saved_list = [f.name for f in sorted(out_dir.iterdir()) if f.is_file()]
    char_names = ", ".join(p.name for p in char_paths) if char_paths else "-"
    missing_reasons: list[str] = []
    if abort_reason:
        missing_reasons.append(f"HARD-STOP: {abort_reason}")
    else:
        if not results["storyboard_saved"]:
            missing_reasons.append(f"02_storyboard.png ({'prompt kosong' if not sb_prompt else results.get('gemini_error_reason') or 'gagal generate'})")
        if not results["first_frame_saved"]:
            missing_reasons.append(f"03_first_frame.png ({'prompt kosong' if not ff_prompt else results.get('gemini_error_reason') or 'gagal generate'})")
        if not results["video_saved"]:
            missing_reasons.append(f"04_video.mp4 ({'prompt Flow kosong' if not fl_prompt else results.get('flow_error_reason') or 'gagal render Flow'})")

    if job_gen != JOB_GENERATION:
        print(f"[ABORTED-BY-STOP] Buang hasil FLOW_RENDER_READY ({clean_tid}) karena /stop-all diterima.")
        return {"aborted": True, "reason": "aborted_by_stop", "task_id": clean_tid}

    if not missing_reasons:
        summary = (
            f"[STATUS: {clean_tid}] Pipeline Aset Drive & Flow Studio selesai (Mode: {mode.upper()}).\n"
            f"Folder Project: {out_dir}\n"
            f"Aset Dipakai: Character={char_names}, "
            f"Environment={Path(results['environment_asset']).name if results['environment_asset'] else '-'}\n"
            f"File tersimpan: {', '.join(saved_list) if saved_list else 'belum ada'}\n"
            f"Status: ProductSet={'OK' if results['product_set_saved'] else 'Skip/Cek'}, "
            f"Storyboard=OK, FirstFrame=OK, Video=OK."
        )
        post_to_muse_bridge(
            sender="Eksekusi",
            recipient="Manager",
            task_id=task_id or clean_tid,
            event_type="FLOW_RENDER_READY",
            content=summary,
            metadata={**results, "stage": "awaiting_video_audit", "files": saved_list, "public_urls": results.get("public_urls") or {}},
        )
    else:
        results["stage"] = "incomplete"
        results["failed_stage"] = failed_stage or (
            "storyboard" if not results["storyboard_saved"]
            else ("first_frame" if not results["first_frame_saved"] else "video")
        )
        results["missing_reasons"] = missing_reasons
        summary = (
            f"[FLOW_RENDER_INCOMPLETE] Pipeline {clean_tid} belum lengkap (Mode: {mode.upper()}), status proyek TIDAK diubah menjadi completed.\n"
            f"Failed stage: {results['failed_stage']}\n"
            f"Tahap gagal/terlewat: {'; '.join(missing_reasons)}\n"
            f"File tersimpan sejauh ini: {', '.join(saved_list) if saved_list else 'belum ada'}"
        )
        print(f"[!] {summary}")
        post_to_muse_bridge(
            sender="FlowWorker",
            recipient="Manager",
            task_id=task_id or clean_tid,
            event_type="FLOW_RENDER_INCOMPLETE",
            content=summary,
            metadata={
                **results,
                "stage": "incomplete",
                "failed_stage": results["failed_stage"],
                "files": saved_list,
                "public_urls": results.get("public_urls") or {},
            },
        )
    return results


# ==============================================================================
# LOCAL HTTP SERVER (:8766)
# ==============================================================================
def _has_service_token_configured() -> bool:
    key = str(CONFIG.get("supabase_key") or "").strip()
    if not key:
        return False
    if key.startswith("sb_secret_") or bool(os.getenv("SUPABASE_SERVICE_ROLE_KEY") or _DOTENV.get("SUPABASE_SERVICE_ROLE_KEY")):
        return True
    return len(key) > 100


class QuietThreadingHTTPServer(ThreadingHTTPServer):
    """Abaikan exception disconnect normal klien (WinError 10053/10054) agar SSE log tetap bersih."""

    def handle_error(self, request: Any, client_address: Any) -> None:
        exc = sys.exc_info()[1]
        if isinstance(exc, (ConnectionAbortedError, ConnectionResetError, BrokenPipeError)):
            return
        if isinstance(exc, OSError) and getattr(exc, "winerror", None) in (10053, 10054):
            return
        super().handle_error(request, client_address)


async def run_daemon() -> None:
    sys.stdout = _StdoutLogTee(sys.stdout)  # type: ignore[assignment]
    main_loop = asyncio.get_running_loop()

    class FlowStudioHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            return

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
            global BROWSER_STATE
            route = urlparse(self.path).path.rstrip("/")
            if route == "/health":
                if not is_port_open("127.0.0.1", CONFIG["cdp_port"]) and BROWSER_STATE != "stopped":
                    BROWSER_STATE = "stopped"
                self._send_json(
                    200,
                    {
                        "status": "ok",
                        "cdp_port": CONFIG["cdp_port"],
                        "cdp_engine": CDP_ENGINE,
                        "token_configured": _has_service_token_configured(),
                        "output_root": str(CONFIG["output_root"]),
                        "cv2_ready": DEPS_STATUS["cv2_ready"],
                        "ffmpeg_ready": DEPS_STATUS["ffmpeg_ready"],
                        "headless_mode": HEADLESS_MODE,
                        "browser_state": BROWSER_STATE,
                        "browser_mode": "hidden_native_running" if BROWSER_STATE == "headless_running" else BROWSER_STATE,
                        "active_job": ACTIVE_JOB,
                        "needs_manual_action": NEEDS_MANUAL_ACTION,
                        "manual_reason": MANUAL_REASON,
                        "self_heal_stats": get_self_heal_stats(),
                        "image_driver": GEMINI_IMAGE_DRIVER,
                        "http_engine_status": ghttp.get_http_engine_status(GEMINI_IMAGE_DRIVER) if ghttp else "missing_dependency",
                        "gemini_quota": ghttp.get_cached_quota() if ghttp else None,
                        "assets": list_asset_stocks(),
                    },
                )
            elif route == "/gemini-quota":
                if ghttp is None:
                    self._send_json(503, {"ok": False, "error": "Modul gemini_http_engine tidak tersedia."})
                    return
                fut = asyncio.run_coroutine_threadsafe(ghttp.check_daily_quota(force_refresh=True), main_loop)
                try:
                    q_res = fut.result(timeout=18)
                    self._send_json(
                        200,
                        {
                            "ok": True,
                            "image_driver": GEMINI_IMAGE_DRIVER,
                            "http_engine_status": ghttp.get_http_engine_status(GEMINI_IMAGE_DRIVER),
                            "cookie_present": ghttp.has_valid_cookie_set(),
                            "quota": q_res,
                        },
                    )
                except Exception as exc_q:
                    self._send_json(500, {"ok": False, "error": str(exc_q)})
            elif route == "/project-product-image":
                qs = parse_qs(urlparse(self.path).query)
                req_tid = str((qs.get("task_id") or [""])[0]).strip()
                if not req_tid:
                    self._send_json(400, {"ok": False, "error": "task_id wajib diisi"})
                    return
                clean_tid_req = sanitize_name(req_tid)
                img_path = CONFIG["output_root"] / clean_tid_req / "00_product_raw.jpg"
                if not img_path.exists() or img_path.stat().st_size < 1024:
                    self._send_json(404, {"ok": False, "error": "00_product_raw.jpg belum ada di Drive."})
                    return
                try:
                    img_bytes = img_path.read_bytes()
                    self.send_response(200)
                    self.send_header("Content-Type", "image/jpeg")
                    self.send_header("Access-Control-Allow-Origin", "*")
                    self.send_header("Cache-Control", "no-store")
                    self.send_header("Content-Length", str(len(img_bytes)))
                    self.end_headers()
                    self.wfile.write(img_bytes)
                except (ConnectionAbortedError, BrokenPipeError):
                    pass
            elif route == "/assets":
                self._send_json(200, {"ok": True, "assets": list_asset_stocks()})
            elif route == "/logs":
                with LOG_LOCK:
                    items = list(LOG_BUFFER)[-100:]
                self._send_json(200, {"ok": True, "logs": items})
            elif route == "/live-logs":
                q: queue.Queue[dict[str, Any]] = queue.Queue(maxsize=250)
                try:
                    self.send_response(200)
                    self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                    self.send_header("Cache-Control", "no-cache")
                    self.send_header("Connection", "keep-alive")
                    self.send_header("Access-Control-Allow-Origin", "*")
                    self.end_headers()
                    with LOG_LOCK:
                        snapshot = list(LOG_BUFFER)[-100:]
                        SSE_SUBSCRIBERS.add(q)
                    for item in snapshot:
                        self.wfile.write(f"data: {json.dumps(item, ensure_ascii=False)}\n\n".encode("utf-8"))
                    self.wfile.flush()
                    while True:
                        try:
                            item = q.get(timeout=15)
                            self.wfile.write(f"data: {json.dumps(item, ensure_ascii=False)}\n\n".encode("utf-8"))
                            self.wfile.flush()
                        except queue.Empty:
                            self.wfile.write(b": keepalive\n\n")
                            self.wfile.flush()
                except (ConnectionAbortedError, BrokenPipeError, OSError):
                    pass
                finally:
                    with LOG_LOCK:
                        SSE_SUBSCRIBERS.discard(q)
            elif route == "/screenshot":
                if not is_port_open("127.0.0.1", CONFIG["cdp_port"]):
                    self._send_json(404, {"ok": False, "error": "Chrome FlowStudio sedang tidur/mati."})
                    return
                fut = asyncio.run_coroutine_threadsafe(capture_flow_screenshot(), main_loop)
                try:
                    png = fut.result(timeout=18)
                except Exception as exc:
                    self._send_json(500, {"ok": False, "error": str(exc)})
                    return
                if not png:
                    self._send_json(404, {"ok": False, "error": "Screenshot FlowStudio tidak tersedia."})
                    return
                try:
                    self.send_response(200)
                    self.send_header("Content-Type", "image/png")
                    self.send_header("Access-Control-Allow-Origin", "*")
                    self.send_header("Cache-Control", "no-store")
                    self.send_header("Content-Length", str(len(png)))
                    self.end_headers()
                    self.wfile.write(png)
                except (ConnectionAbortedError, BrokenPipeError):
                    pass
            else:
                self._send_json(404, {"error": "Not found"})

        def do_POST(self):
            global STOP_REQUESTED, NEEDS_MANUAL_ACTION, MANUAL_REASON, ACTIVE_JOB, LAST_ACTIVITY_TS
            route = urlparse(self.path).path.rstrip("/")
            length = int(self.headers.get("Content-Length", 0))
            raw_body = self.rfile.read(length).decode("utf-8") if length else "{}"
            try:
                body = json.loads(raw_body) if raw_body.strip() else {}
            except json.JSONDecodeError:
                self._send_json(400, {"error": "Invalid JSON"})
                return

            if route == "/refresh-gemini-cookies":
                if ghttp is None:
                    self._send_json(503, {"ok": False, "error": "Modul gemini_http_engine tidak tersedia."})
                    return
                LAST_ACTIVITY_TS = time.time()

                async def _do_refresh_cookies():
                    cdp_u = ensure_flow_chrome_running()
                    h_res = await ghttp.harvest_cookies_from_flowstudio_cdp(cdp_u)
                    if not h_res.get("ok"):
                        return {
                            "ok": False,
                            "error": h_res.get("error") or "Gagal memanen cookie dari Chrome FlowStudio.",
                            "cookie_count": h_res.get("cookie_count", 0),
                        }
                    q_res = await ghttp.check_daily_quota(force_refresh=True)
                    return {
                        "ok": True,
                        "cookie_count": h_res.get("cookie_count", 0),
                        "harvested_at": h_res.get("harvested_at"),
                        "http_engine_status": ghttp.get_http_engine_status(GEMINI_IMAGE_DRIVER),
                        "quota": q_res,
                    }

                fut = asyncio.run_coroutine_threadsafe(_do_refresh_cookies(), main_loop)
                try:
                    out_r = fut.result(timeout=35)
                    self._send_json(200 if out_r.get("ok") else 400, out_r)
                except Exception as exc_rc:
                    self._send_json(500, {"ok": False, "error": str(exc_rc)})
            elif route == "/stop-all":
                trigger_emergency_stop("HTTP POST /stop-all")
                ACTIVE_JOB = None
                self._send_json(200, {"ok": True, "stopped": True, "worker": "flow_studio", "job_generation": JOB_GENERATION})
            elif route == "/show-browser":
                try:
                    if is_port_open("127.0.0.1", CONFIG["cdp_port"]):
                        set_flow_chrome_window_visibility(True)
                    else:
                        ensure_flow_chrome_running(force_visible=True)
                    self._send_json(200, {"ok": True, "browser_state": BROWSER_STATE})
                except Exception as exc:
                    self._send_json(500, {"ok": False, "error": str(exc)})
            elif route == "/hide-browser":
                NEEDS_MANUAL_ACTION = False
                MANUAL_REASON = ""
                if is_port_open("127.0.0.1", CONFIG["cdp_port"]):
                    set_flow_chrome_window_visibility(False)
                self._send_json(200, {"ok": True, "browser_state": BROWSER_STATE, "needs_manual_action": False})
            elif route == "/generate-asset":
                STOP_REQUESTED = False
                LAST_ACTIVITY_TS = time.time()
                asset_type = str(body.get("type") or "").strip().lower()
                description = str(body.get("description") or "").strip()
                filename = str(body.get("filename") or "").strip()
                asset_project_type = str(body.get("project_type") or "").strip().lower()
                if asset_type not in ("character", "environment") or not description:
                    self._send_json(400, {"error": "type ('character'|'environment') dan description wajib diisi"})
                    return

                async def _wrapped_asset():
                    global ACTIVE_JOB, LAST_ACTIVITY_TS
                    ACTIVE_JOB = {
                        "task_id": filename or f"{asset_type}-asset",
                        "stage": "generate_asset",
                        "percent": 30,
                        "detail": f"Generate 11-panel {asset_type}",
                    }
                    try:
                        return await run_generate_asset(
                            asset_type=asset_type,
                            description=description,
                            filename=filename,
                            project_type=asset_project_type,
                        )
                    finally:
                        ACTIVE_JOB = None
                        LAST_ACTIVITY_TS = time.time()

                fut = asyncio.run_coroutine_threadsafe(_wrapped_asset(), main_loop)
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
            elif route == "/analyze-reference-frames":
                STOP_REQUESTED = False
                LAST_ACTIVITY_TS = time.time()
                sheet_path = str(body.get("contact_sheet_path") or "").strip()
                if not sheet_path:
                    self._send_json(400, {"ok": False, "error": "contact_sheet_path wajib diisi"})
                    return

                async def _wrapped_vision():
                    global ACTIVE_JOB, LAST_ACTIVITY_TS
                    ACTIVE_JOB = {
                        "task_id": body.get("keyword") or "vision-analyzer",
                        "stage": "analyze_reference_frames",
                        "percent": 40,
                        "detail": f"Vision Analyzer: {body.get('keyword') or Path(sheet_path).name}",
                    }
                    try:
                        return await run_analyze_reference_frames(
                            contact_sheet_path=sheet_path,
                            keyword=str(body.get("keyword") or ""),
                            product_category=str(body.get("product_category") or "general"),
                            caption=str(body.get("caption") or ""),
                            views_text=str(body.get("views_text") or ""),
                        )
                    finally:
                        ACTIVE_JOB = None
                        LAST_ACTIVITY_TS = time.time()

                fut = asyncio.run_coroutine_threadsafe(_wrapped_vision(), main_loop)
                ACTIVE_FUTURES.add(fut)
                fut.add_done_callback(lambda f: ACTIVE_FUTURES.discard(f))
                try:
                    res = fut.result(timeout=210)
                    self._send_json(200 if res.get("ok") else 500, res)
                except Exception as exc:
                    self._send_json(500, {"ok": False, "error": str(exc)})
            elif route == "/render-pipeline":
                STOP_REQUESTED = False
                LAST_ACTIVITY_TS = time.time()
                req_project_type = normalize_project_type(
                    str(body.get("project_type") or ""),
                    str(body.get("raw_draft") or ""),
                )

                async def _wrapped_render():
                    global ACTIVE_JOB, LAST_ACTIVITY_TS
                    ACTIVE_JOB = {
                        "task_id": body.get("task_id") or "render",
                        "stage": "render_pipeline",
                        "percent": 20,
                        "detail": f"Pipeline {req_project_type} ({body.get('task_id') or '-'})",
                    }
                    try:
                        return await run_render_pipeline(
                            task_id=body.get("task_id"),
                            raw_draft=body.get("raw_draft", ""),
                            storyboard_prompt=body.get("storyboard_prompt", ""),
                            first_frame_prompt=body.get("first_frame_prompt", ""),
                            flow_prompt=body.get("flow_prompt", ""),
                            force_regenerate=bool(body.get("force_regenerate", False)),
                            project_type=req_project_type,
                        )
                    finally:
                        ACTIVE_JOB = None
                        LAST_ACTIVITY_TS = time.time()

                fut = asyncio.run_coroutine_threadsafe(_wrapped_render(), main_loop)
                ACTIVE_FUTURES.add(fut)
                fut.add_done_callback(lambda f: ACTIVE_FUTURES.discard(f))
                self._send_json(
                    202,
                    {
                        "ok": True,
                        "queued": True,
                        "task_id": body.get("task_id"),
                        "project_type": req_project_type,
                        "output_root": str(CONFIG["output_root"]),
                    },
                )
            elif route == "/retry-stage":
                STOP_REQUESTED = False
                LAST_ACTIVITY_TS = time.time()
                req_tid = str(body.get("task_id") or "").strip()
                stage = str(body.get("stage") or "").strip().lower()
                custom_prompt = str(body.get("custom_prompt") or "").strip()
                draft_text = str(body.get("draft_text") or "").strip()
                cascade = bool(body.get("cascade", False))
                stage_file_map = {
                    "product_set": ["01_product_set.png"],
                    "storyboard": ["02_storyboard.png"],
                    "first_frame": ["03_first_frame.png"],
                    "video": ["04_video.mp4", "05_video_audit_frames.png"],
                }
                if not req_tid or stage not in stage_file_map:
                    self._send_json(
                        400,
                        {"ok": False, "error": "task_id wajib diisi dan stage harus salah satu dari product_set|storyboard|first_frame|video"},
                    )
                    return

                clean_tid_req = sanitize_name(req_tid)
                proj_dir = CONFIG["output_root"] / clean_tid_req
                proj_dir.mkdir(parents=True, exist_ok=True)

                to_delete = list(stage_file_map[stage])
                if cascade:
                    order = ["product_set", "storyboard", "first_frame", "video"]
                    for downstream in order[order.index(stage) + 1 :]:
                        to_delete.extend(stage_file_map[downstream])

                deleted_files: list[str] = []
                for fname in to_delete:
                    fp = proj_dir / fname
                    if fp.exists():
                        try:
                            fp.unlink()
                            deleted_files.append(fname)
                        except Exception as exc_del:
                            print(f"[!] [Retry-Stage] Gagal hapus {fname}: {exc_del}")

                if custom_prompt:
                    ov_path = proj_dir / "_stage_prompt_overrides.json"
                    ov_payload = {}
                    if ov_path.exists():
                        try:
                            ov_payload = json.loads(ov_path.read_text(encoding="utf-8"))
                            if not isinstance(ov_payload, dict):
                                ov_payload = {}
                        except Exception:
                            ov_payload = {}
                    ov_payload[stage] = custom_prompt
                    ov_path.write_text(json.dumps(ov_payload, ensure_ascii=False, indent=2), encoding="utf-8")

                if not draft_text:
                    saved_script = proj_dir / "01_naskah_dan_prompt.md"
                    if saved_script.exists():
                        try:
                            draft_text = saved_script.read_text(encoding="utf-8")
                        except Exception:
                            draft_text = ""

                req_project_type = normalize_project_type(str(body.get("project_type") or ""), draft_text)
                print(
                    f"[*] [POST /retry-stage] task_id={req_tid} | stage={stage} | cascade={cascade} | "
                    f"deleted={deleted_files} | custom_prompt={len(custom_prompt)} char"
                )

                async def _wrapped_retry_stage():
                    global ACTIVE_JOB, LAST_ACTIVITY_TS
                    ACTIVE_JOB = {
                        "task_id": req_tid,
                        "stage": f"retry_{stage}",
                        "percent": 25,
                        "detail": f"Retry {stage} ({req_tid})",
                    }
                    try:
                        return await run_render_pipeline(
                            task_id=req_tid,
                            raw_draft=draft_text,
                            force_regenerate=False,
                            project_type=req_project_type,
                        )
                    finally:
                        ACTIVE_JOB = None
                        LAST_ACTIVITY_TS = time.time()

                fut = asyncio.run_coroutine_threadsafe(_wrapped_retry_stage(), main_loop)
                ACTIVE_FUTURES.add(fut)
                fut.add_done_callback(lambda f: ACTIVE_FUTURES.discard(f))
                self._send_json(
                    202,
                    {
                        "ok": True,
                        "queued": True,
                        "task_id": req_tid,
                        "stage": stage,
                        "deleted_files": deleted_files,
                        "custom_prompt_saved": bool(custom_prompt),
                    },
                )
            elif route == "/select-product-image":
                req_tid = str(body.get("task_id") or "").strip()
                image_url = str(body.get("image_url") or "").strip()
                image_b64 = str(body.get("image_base64") or "").strip()
                if not req_tid or (not image_url and not image_b64):
                    self._send_json(
                        400,
                        {"ok": False, "error": "task_id dan salah satu dari image_url atau image_base64 wajib diisi"},
                    )
                    return

                clean_tid_req = sanitize_name(req_tid)
                proj_dir = CONFIG["output_root"] / clean_tid_req
                proj_dir.mkdir(parents=True, exist_ok=True)
                target_raw = proj_dir / "00_product_raw.jpg"

                try:
                    raw_bytes: bytes = b""
                    source_label = "upload_base64"
                    if image_b64:
                        b64_clean = image_b64.split(",", 1)[1] if "," in image_b64 and image_b64.lower().startswith("data:") else image_b64
                        raw_bytes = base64.b64decode(b64_clean)
                    else:
                        clean_url = _normalize_shopee_img_url(image_url)
                        source_label = clean_url
                        dl_headers = {
                            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/134.0.0.0 Safari/537.36",
                            "Accept": "image/avif,image/webp,image/apng,image/*,*/*;q=0.8",
                            "Referer": "https://shopee.co.id/",
                        }
                        try:
                            import httpx  # type: ignore

                            with httpx.Client(timeout=15.0, follow_redirects=True, headers=dl_headers) as hcli:
                                r_dl = hcli.get(clean_url)
                                r_dl.raise_for_status()
                                raw_bytes = r_dl.content
                        except ImportError:
                            req_dl = Request(clean_url, headers=dl_headers)
                            with urlopen(req_dl, timeout=15) as resp_dl:
                                raw_bytes = resp_dl.read()

                    if len(raw_bytes) < 2048:
                        self._send_json(400, {"ok": False, "error": f"Ukuran gambar terlalu kecil ({len(raw_bytes)} bytes)"})
                        return

                    from io import BytesIO
                    from PIL import Image  # type: ignore

                    with Image.open(BytesIO(raw_bytes)) as pil_im:
                        rgb_im = pil_im.convert("RGB")
                        img_w, img_h = rgb_im.size
                        rgb_im.save(target_raw, "JPEG", quality=92)

                    saved_at = datetime.now().isoformat()
                    lock_file = proj_dir / ".product_image_locked_by_owner"
                    try:
                        lock_file.write_text(
                            json.dumps({"saved_at": saved_at, "source": source_label}, ensure_ascii=False, indent=2),
                            encoding="utf-8",
                        )
                    except Exception:
                        pass

                    old_prod_set = proj_dir / "01_product_set.png"
                    removed_prod_set = False
                    if old_prod_set.exists():
                        try:
                            old_prod_set.unlink()
                            removed_prod_set = True
                        except Exception:
                            pass

                    saved_size = target_raw.stat().st_size
                    print(
                        f"[+] [POST /select-product-image] Foto produk baru disimpan: {target_raw} "
                        f"({img_w}x{img_h}, {saved_size} bytes, locked=True, removed_product_set={removed_prod_set})"
                    )
                    self._send_json(
                        200,
                        {
                            "ok": True,
                            "task_id": req_tid,
                            "saved_path": str(target_raw),
                            "width": img_w,
                            "height": img_h,
                            "bytes": saved_size,
                            "saved_at": saved_at,
                            "removed_product_set": removed_prod_set,
                        },
                    )
                except Exception as exc_sel:
                    self._send_json(500, {"ok": False, "error": f"Gagal menyimpan foto produk: {exc_sel}"})
            else:
                self._send_json(404, {"error": f"Unknown route: {self.path}"})

    deps = check_media_dependencies()
    server = QuietThreadingHTTPServer((CONFIG["local_host"], CONFIG["local_port"]), FlowStudioHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    print(
        f"[*] Muse Flow Studio Worker aktif di http://{CONFIG['local_host']}:{CONFIG['local_port']} "
        f"(HEADLESS_MODE={HEADLESS_MODE}, Auto-Close Idle={IDLE_CLOSE_SEC}s)"
    )
    print(f"[*] Folder proyek Drive: {CONFIG['output_root']}")
    print(f"[*] Folder stok aset: {CONFIG['char_assets_dir']} & {CONFIG['env_assets_dir']}")
    print(
        f"[*] Dependensi media startup: cv2={'READY' if deps['cv2_ready'] else 'MISSING'} | "
        f"ffmpeg={'READY' if deps['ffmpeg_ready'] else 'MISSING'}"
    )

    if not HEADLESS_MODE:
        try:
            ensure_flow_chrome_running(force_visible=True)
            print(f"[+] Chrome profil FlowStudio siap di port {CONFIG['cdp_port']}.")
        except Exception as exc:
            print(f"[!] Gagal membuka Chrome FlowStudio saat startup: {exc}")
    else:
        print("[*] Mode On-Demand Headless aktif: Chrome FlowStudio standby (belum dibuka hingga ada job).")

    reaper_task = asyncio.create_task(idle_flow_chrome_reaper())

    # Poller Supabase untuk [STOP_SEMUA_AGENT], cek hibernasi global, dan auto-trigger [RUN_FLOW_RENDER: <TASK_ID>]
    if CONFIG["supabase_key"]:
        global STOP_REQUESTED, STOP_CUTOFF_TS
        loaded_ts, loaded_ids = _load_flow_stop_state()
        if loaded_ts and loaded_ts > STOP_CUTOFF_TS:
            STOP_CUTOFF_TS = loaded_ts
        seen_ids: set[Any] = set(loaded_ids)
        processed_render_msgs: set[Any] = set()
        initialized = False
        backoff_sec = 0.0
        last_hib_logged: bool | None = None
        print("[*] Memantau antrean Supabase untuk [RUN_FLOW_RENDER: ...] dan [STOP_SEMUA_AGENT]...")
        while True:
            rows, http_status, retry_after = supabase_rest_get_ex(
                "/rest/v1/messages?select=id,sender,body,task_id,created_at&order=id.desc&limit=20"
            )
            if http_status == 0 or http_status == 429 or http_status >= 500 or not isinstance(rows, list):
                if retry_after > 0:
                    sleep_sec = min(60.0, retry_after + random.uniform(0.2, 1.5))
                else:
                    backoff_sec = 2.0 if backoff_sec <= 0 else min(60.0, backoff_sec * 2.0)
                    sleep_sec = min(60.0, backoff_sec + random.uniform(0.0, min(2.0, backoff_sec * 0.25)))
                print(
                    f"[!] [Poller Backoff :8766] Supabase HTTP {http_status or 'NETWORK_ERR'}, "
                    f"coba lagi dalam {sleep_sec:.1f} detik..."
                )
                await asyncio.sleep(sleep_sec)
                continue

            backoff_sec = 0.0
            hib_paused = is_global_hibernation_paused()
            if hib_paused != last_hib_logged:
                if hib_paused:
                    print("[*] [Hibernasi ON :8766] Mode Hibernasi global aktif. Auto-trigger render dijeda (standby [STOP_SEMUA_AGENT]).")
                elif last_hib_logged is True:
                    print("[+] [Hibernasi OFF :8766] Mode Hibernasi dimatikan. Poller kembali aktif normal.")
                last_hib_logged = hib_paused

            if not initialized:
                for r in rows:
                    seen_ids.add(r.get("id"))
                initialized = True
            else:
                rows_asc = sorted(rows, key=lambda x: int(x.get("id") or 0))
                latest_stop_ts = ""
                for r in rows_asc:
                    mid = r.get("id")
                    if mid in seen_ids:
                        continue
                    if "[STOP_SEMUA_AGENT]" in str(r.get("body") or ""):
                        ts = str(r.get("created_at") or "")
                        if ts >= latest_stop_ts:
                            latest_stop_ts = ts

                if latest_stop_ts:
                    STOP_CUTOFF_TS = latest_stop_ts
                    for r in rows_asc:
                        ts = str(r.get("created_at") or "")
                        if not ts or ts <= STOP_CUTOFF_TS:
                            seen_ids.add(r.get("id"))
                    _save_flow_stop_state(STOP_CUTOFF_TS, seen_ids)
                    trigger_emergency_stop("Supabase [STOP_SEMUA_AGENT]")
                elif not hib_paused:
                    for r in rows_asc:
                        mid = r.get("id")
                        if mid in seen_ids:
                            continue
                        seen_ids.add(mid)
                        row_ts = str(r.get("created_at") or "")
                        if STOP_CUTOFF_TS and row_ts and row_ts <= STOP_CUTOFF_TS:
                            continue
                        body_txt = str(r.get("body") or "")
                        m_run = re.search(r"\[RUN_FLOW_RENDER:\s*([A-Za-z0-9._-]+)\]", body_txt, flags=re.IGNORECASE)
                        if m_run and mid not in processed_render_msgs:
                            processed_render_msgs.add(mid)
                            target_tid = m_run.group(1).strip()
                            print(f"[+] [Auto-Trigger] Terdeteksi [RUN_FLOW_RENDER: {target_tid}] (pesan #{mid}). Mencari draf Eksekusi...")
                            draft_txt = fetch_latest_eksekusi_draft(target_tid)
                            if not draft_txt:
                                print(f"[!] [Auto-Trigger] Draf Eksekusi untuk {target_tid} belum ditemukan di tabel messages.")
                            else:
                                STOP_REQUESTED = False
                                auto_pt = detect_task_project_type(target_tid, draft_txt)
                                fut = asyncio.run_coroutine_threadsafe(
                                    run_render_pipeline(
                                        task_id=target_tid,
                                        raw_draft=draft_txt,
                                        project_type=auto_pt,
                                    ),
                                    main_loop,
                                )
                                ACTIVE_FUTURES.add(fut)
                                fut.add_done_callback(lambda f: ACTIVE_FUTURES.discard(f))

            await asyncio.sleep(15 if hib_paused else 6)
    else:
        await asyncio.Event().wait()


def main() -> None:
    parser = argparse.ArgumentParser(description="Muse Creative Lab - Flow Studio Worker (Google Drive + 11-Panel)")
    parser.add_argument("--mode", choices=["daemon"], default="daemon")
    parser.parse_args()
    asyncio.run(run_daemon())


if __name__ == "__main__":
    main()
