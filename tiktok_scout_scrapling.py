import argparse
import asyncio
import base64
import ctypes
import io
import json
import mimetypes
import os
import queue
import random
import re
import socket
import subprocess
import sys
import threading
import time
import traceback
from collections import deque
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.error import HTTPError
from urllib.parse import parse_qs, quote, unquote, urlparse
from urllib.request import Request, urlopen

try:
    from patchright.async_api import async_playwright as _stealth_async_playwright
    CDP_ENGINE = "patchright"
except ImportError:
    from playwright.async_api import async_playwright as _stealth_async_playwright
    CDP_ENGINE = "playwright_fallback"


# ==============================================================================
# KONFIGURASI TIKTOK SCOUT WORKER (:8768 | CHROME CDP :9228 | C:\TikTokScout)
# ==============================================================================
def _load_dotenv_fallback() -> dict[str, str]:
    env_map: dict[str, str] = {}
    root = Path(__file__).resolve().parent
    for fname in (".env", ".env.local"):
        env_path = root / fname
        if env_path.exists():
            try:
                for line in env_path.read_text(encoding="utf-8").splitlines():
                    s = line.strip()
                    if not s or s.startswith("#") or "=" not in s:
                        continue
                    k, v = s.split("=", 1)
                    env_map[k.strip()] = v.strip().strip('"').strip("'")
            except Exception:
                pass
    for ps_name in ("start-scout.ps1", "start-flow-studio.ps1"):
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

DRIVE_ROOT = Path(os.getenv("MUSE_DRIVE_ROOT", r"G:\My Drive\Muse-Creative-Lab"))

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
    "flow_studio_url": os.getenv("FLOW_STUDIO_URL", "http://127.0.0.1:8766").rstrip("/"),
    "chrome_exe": os.getenv("CHROME_EXE_PATH", r"C:\Program Files\Google\Chrome\Application\chrome.exe"),
    "chrome_profile_dir": os.getenv("TIKTOK_PROFILE_DIR", r"C:\TikTokScout"),
    "cdp_port": int(os.getenv("TIKTOK_CDP_PORT", "9228")),
    "local_host": "127.0.0.1",
    "local_port": int(os.getenv("TIKTOK_SCOUT_PORT", "8768")),
    "poll_interval_sec": 7,
    "references_root": DRIVE_ROOT / "References",
}

HEADLESS_MODE = os.getenv("HEADLESS_MODE", "false").strip().lower() in ("1", "true", "yes")
IDLE_CLOSE_SEC = int(os.getenv("TIKTOK_IDLE_CLOSE_SEC", "300"))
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

STOP_REQUESTED = False
STOP_CUTOFF_TS = 0.0
JOB_GENERATION = 0
STARTUP_CUTOFF_TS = time.time() - 300.0
ACTIVE_FUTURES: set[Any] = set()
RECENT_DISCOVER_KEYWORDS: dict[str, float] = {}
IN_FLIGHT_KEYWORDS: set[str] = set()
PROCESSED_MESSAGE_IDS: set[str] = set()
AUTO_CHAINED_TASKS: set[str] = set()
STATE_FILE = Path(__file__).resolve().parent / "logs" / "tiktok_scout_state.json"


def _load_tiktok_stop_state() -> None:
    global STOP_CUTOFF_TS
    try:
        if STATE_FILE.exists():
            data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
            ts = float(data.get("last_stop_ts") or 0.0)
            if ts > STOP_CUTOFF_TS:
                STOP_CUTOFF_TS = ts
            for x in data.get("processed_message_ids") or []:
                PROCESSED_MESSAGE_IDS.add(str(x))
    except Exception:
        pass


def _save_tiktok_stop_state(stop_ts: float | None = None) -> None:
    global STOP_CUTOFF_TS
    if stop_ts is not None and stop_ts > STOP_CUTOFF_TS:
        STOP_CUTOFF_TS = stop_ts
    try:
        STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "last_stop_ts": STOP_CUTOFF_TS,
            "processed_message_ids": list(PROCESSED_MESSAGE_IDS)[-400:],
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }
        STATE_FILE.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass


_load_tiktok_stop_state()


def trigger_emergency_stop_tiktok(reason: str = "manual") -> None:
    global STOP_REQUESTED, JOB_GENERATION, ACTIVE_JOB
    STOP_REQUESTED = True
    JOB_GENERATION += 1
    ACTIVE_JOB = None
    IN_FLIGHT_KEYWORDS.clear()
    if BATCH_QUEUE is not None:
        while not BATCH_QUEUE.empty():
            try:
                BATCH_QUEUE.get_nowait()
                BATCH_QUEUE.task_done()
            except Exception:
                break
    for f in list(ACTIVE_FUTURES):
        try:
            f.cancel()
        except Exception:
            pass
    ACTIVE_FUTURES.clear()
    _save_tiktok_stop_state(time.time())
    if is_port_open("127.0.0.1", CONFIG["cdp_port"]):
        close_tiktok_chrome(f"stop-all ({reason})")
    print(f"[!] [EMERGENCY STOP] TikTok Scout dihentikan ({reason}, gen={JOB_GENERATION}). Chrome & antrean ditutup.")

BATCH_QUEUE: asyncio.Queue[dict[str, Any]] | None = None


# ==============================================================================
# LOGGING & SSE STREAMING
# ==============================================================================
def emit_worker_log(message: str, level: str = "info") -> None:
    txt = str(message).strip()
    if not txt:
        return
    lvl = level
    if txt.startswith("[!]"):
        lvl = "warn"
    entry = {
        "ts": datetime.now(timezone.utc).isoformat(),
        "worker": "tiktok_scout",
        "role": "TikTokScout",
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
        if self._orig:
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
        if self._orig:
            try:
                self._orig.flush()
            except Exception:
                pass


def _has_service_token_configured() -> bool:
    return bool((CONFIG.get("supabase_key") or "").strip())


def sanitize_slug(text: str, fallback: str = "trend") -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9._-]+", "-", (text or "").strip().lower()).strip("-")
    return cleaned[:60] or fallback


FASHION_CATEGORY_RE = re.compile(
    r"\b(?:tanktop|tank top|daster|outer|celana|rok|blouse|dress|kemeja|kaos|cardigan|hoodie|sweater|kulot|gamis|hijab|baju|atasan|jaket|tas|dompet|fashion)\b",
    re.IGNORECASE,
)


def detect_product_category(text: str) -> str:
    low = (text or "").lower()
    if any(k in low for k in ("motor", "jok", "handgrip", "spion", "helm", "plat nomor", "knalpot", "lampu motor", "otomotif", "mobil", "stang", "velg", "ban motor")):
        return "automotive"
    if any(k in low for k in ("sepatu", "sandal", "sneaker", "loafer", "boots", "heels", "footwear", "selop")):
        return "footwear"
    if FASHION_CATEGORY_RE.search(low):
        return "fashion"
    if any(k in low for k in ("serum", "sunscreen", "skincare", "toner", "moisturizer", "lip", "cushion", "parfum", "sabun", "facial", "cream")):
        return "skincare"
    if any(k in low for k in ("tws", "earbuds", "powerbank", "charger", "kabel", "hp", "casing", "tripod", "mic", "smartwatch", "gadget", "lampu led")):
        return "gadget"
    if any(k in low for k in ("tumbler", "botol", "panci", "wajan", "blender", "rak", "sprei", "bantal", "dapur", "home", "vacuum", "kipas")):
        return "home_living"
    return "general"


def extract_core_keywords(product_name: str, max_words: int = 4) -> str:
    cleaned = re.sub(r"\[[^\]]*\]|\([^)]*\)", " ", product_name or "")
    cleaned = re.sub(r"[^a-zA-Z0-9\s]", " ", cleaned)
    stop = {
        "dan", "yang", "untuk", "dengan", "murah", "termurah", "promo", "gratis", "cod",
        "terlaris", "original", "ori", "new", "terbaru", "free", "bisa", "pria", "wanita",
        "anti", "best", "seller", "ready", "stok", "stock", "diskon", "sale", "hot",
    }
    words = [w for w in cleaned.split() if len(w) > 2 and w.lower() not in stop]
    if not words:
        words = [w for w in cleaned.split() if len(w) > 1]
    return " ".join(words[:max_words]).strip() or "produk viral"


def parse_views_text(raw: str | int | float) -> int:
    if isinstance(raw, (int, float)):
        return max(0, int(raw))
    txt = str(raw or "").strip().upper().replace(",", ".")
    m = re.search(r"(\d+(?:\.\d+)?)\s*([KMB]|RB|JT)?", txt)
    if not m:
        return 0
    val = float(m.group(1))
    unit = m.group(2) or ""
    mult = {"K": 1_000, "RB": 1_000, "M": 1_000_000, "JT": 1_000_000, "B": 1_000_000_000}.get(unit, 1)
    return int(val * mult)


def format_views_compact(count: int) -> str:
    if count >= 1_000_000:
        return f"{count / 1_000_000:.1f}M"
    if count >= 1_000:
        return f"{count / 1_000:.1f}K"
    return str(count)


# ==============================================================================
# WIN32 HIDDEN NATIVE CHROME (ZERO-TASKBAR) + PATCHRIGHT CDP STEALTH (:9228)
# ==============================================================================
def is_port_open(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(1.2)
        return s.connect_ex((host, port)) == 0


def _list_tiktok_chrome_pids() -> set[int]:
    pids: set[int] = set()
    port = CONFIG["cdp_port"]
    if CHROME_PROC is not None and CHROME_PROC.poll() is None:
        pids.add(int(CHROME_PROC.pid))
    if sys.platform == "win32":
        try:
            ps_cmd = (
                f"Get-CimInstance Win32_Process -Filter \"Name='chrome.exe'\" | "
                f"Where-Object {{ $_.CommandLine -like '*--remote-debugging-port={port}*' -or $_.CommandLine -like '*TikTokScout*' }} | "
                f"Select-Object -ExpandProperty ProcessId"
            )
            out = subprocess.check_output(
                ["powershell", "-NoProfile", "-Command", ps_cmd],
                stderr=subprocess.DEVNULL,
                text=True,
                timeout=6,
            )
            for line in out.splitlines():
                line = line.strip()
                if line.isdigit():
                    pids.add(int(line))
        except Exception:
            pass
    return pids


def _find_tiktok_chrome_hwnds() -> list[int]:
    if sys.platform != "win32":
        return []
    target_pids = _list_tiktok_chrome_pids()
    if not target_pids:
        return []
    user32 = ctypes.windll.user32
    hwnds: list[int] = []
    EnumWindowsProc = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

    def _cb(hwnd, _lparam):
        pid = ctypes.c_ulong(0)
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value not in target_pids:
            return True
        cls_buf = ctypes.create_unicode_buffer(128)
        user32.GetClassNameW(hwnd, cls_buf, 128)
        if cls_buf.value != "Chrome_WidgetWin_1":
            return True
        title_buf = ctypes.create_unicode_buffer(256)
        user32.GetWindowTextW(hwnd, title_buf, 256)
        if title_buf.value.strip():
            hwnds.append(int(hwnd))
        return True

    try:
        user32.EnumWindows(EnumWindowsProc(_cb), 0)
    except Exception:
        pass
    return hwnds


def _get_win_exstyle(user32, hwnd: int) -> int:
    GWL_EXSTYLE = -20
    if ctypes.sizeof(ctypes.c_void_p) == 8 and hasattr(user32, "GetWindowLongPtrW"):
        user32.GetWindowLongPtrW.restype = ctypes.c_longlong
        user32.GetWindowLongPtrW.argtypes = [ctypes.c_void_p, ctypes.c_int]
        return int(user32.GetWindowLongPtrW(ctypes.c_void_p(hwnd), GWL_EXSTYLE))
    return int(user32.GetWindowLongW(hwnd, GWL_EXSTYLE))


def _set_win_exstyle(user32, hwnd: int, new_style: int) -> None:
    GWL_EXSTYLE = -20
    if ctypes.sizeof(ctypes.c_void_p) == 8 and hasattr(user32, "SetWindowLongPtrW"):
        user32.SetWindowLongPtrW.restype = ctypes.c_longlong
        user32.SetWindowLongPtrW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_longlong]
        user32.SetWindowLongPtrW(ctypes.c_void_p(hwnd), GWL_EXSTYLE, ctypes.c_longlong(new_style))
    else:
        user32.SetWindowLongW(hwnd, GWL_EXSTYLE, int(new_style))


def hide_tiktok_window_completely(hwnd: int, keep_rendered: bool = True) -> None:
    if sys.platform != "win32":
        return
    user32 = ctypes.windll.user32
    SW_HIDE, SW_SHOWNOACTIVATE = 0, 4
    WS_EX_TOOLWINDOW, WS_EX_APPWINDOW = 0x00000080, 0x00040000
    SWP_FLAGS = 0x0020 | 0x0010 | 0x0004
    user32.ShowWindow(ctypes.c_void_p(hwnd), SW_HIDE)
    ex_style = _get_win_exstyle(user32, hwnd)
    _set_win_exstyle(user32, hwnd, (ex_style | WS_EX_TOOLWINDOW) & ~WS_EX_APPWINDOW)
    user32.SetWindowPos(ctypes.c_void_p(hwnd), ctypes.c_void_p(0), -32000, -32000, 1280, 900, SWP_FLAGS)
    if keep_rendered:
        user32.ShowWindow(ctypes.c_void_p(hwnd), SW_SHOWNOACTIVATE)


def show_tiktok_window_normally(hwnd: int) -> None:
    if sys.platform != "win32":
        return
    user32 = ctypes.windll.user32
    SW_HIDE, SW_RESTORE = 0, 9
    WS_EX_TOOLWINDOW, WS_EX_APPWINDOW = 0x00000080, 0x00040000
    SWP_FLAGS = 0x0020 | 0x0004
    user32.ShowWindow(ctypes.c_void_p(hwnd), SW_HIDE)
    ex_style = _get_win_exstyle(user32, hwnd)
    _set_win_exstyle(user32, hwnd, (ex_style | WS_EX_APPWINDOW) & ~WS_EX_TOOLWINDOW)
    user32.SetWindowPos(ctypes.c_void_p(hwnd), ctypes.c_void_p(0), 120, 70, 1280, 820, SWP_FLAGS)
    user32.ShowWindow(ctypes.c_void_p(hwnd), SW_RESTORE)
    user32.SetForegroundWindow(ctypes.c_void_p(hwnd))


def set_tiktok_chrome_window_visibility(visible: bool, wait_sec: float = 4.0) -> bool:
    global BROWSER_STATE
    if sys.platform != "win32":
        return False
    deadline = time.time() + max(0.5, wait_sec)
    hwnds: list[int] = []
    while time.time() < deadline:
        hwnds = _find_tiktok_chrome_hwnds()
        if hwnds:
            break
        time.sleep(0.35)
    if not hwnds:
        return False
    for hwnd in hwnds:
        try:
            if visible:
                show_tiktok_window_normally(hwnd)
            else:
                hide_tiktok_window_completely(hwnd, keep_rendered=True)
        except Exception:
            pass
    BROWSER_STATE = "visible_manual" if visible else "headless_running"
    return True


def close_tiktok_chrome(reason: str = "idle") -> None:
    global BROWSER_STATE, CHROME_PROC
    pids = _list_tiktok_chrome_pids()
    if sys.platform == "win32":
        for pid in pids:
            try:
                subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5)
            except Exception:
                pass
    elif CHROME_PROC is not None:
        try:
            CHROME_PROC.terminate()
        except Exception:
            pass
    CHROME_PROC = None
    BROWSER_STATE = "stopped"
    print(f"[*] Chrome TikTokScout ditutup ({reason}).")


def ensure_tiktok_chrome_running(force_visible: bool = False) -> str:
    global BROWSER_STATE, LAST_ACTIVITY_TS, CHROME_PROC
    port = CONFIG["cdp_port"]
    cdp_url = f"http://127.0.0.1:{port}"
    LAST_ACTIVITY_TS = time.time()

    if is_port_open("127.0.0.1", port):
        if force_visible:
            set_tiktok_chrome_window_visibility(True, wait_sec=3.0)
        elif BROWSER_STATE == "stopped":
            BROWSER_STATE = "headless_running" if HEADLESS_MODE else "visible_manual"
        return cdp_url

    chrome_exe = Path(CONFIG["chrome_exe"])
    if not chrome_exe.exists():
        raise FileNotFoundError(f"Chrome executable tidak ditemukan: {chrome_exe}")

    profile_dir = Path(CONFIG["chrome_profile_dir"])
    profile_dir.mkdir(parents=True, exist_ok=True)
    use_offscreen = HEADLESS_MODE and not force_visible

    args = [
        str(chrome_exe),
        f"--remote-debugging-port={port}",
        f"--user-data-dir={profile_dir}",
        "--no-first-run",
        "--no-default-browser-check",
        "--window-size=1280,900",
    ]
    if use_offscreen:
        args.append("--window-position=-32000,-32000")
    args.append("about:blank")

    print(f"[*] Membuka Chrome Native profil '{profile_dir}' ({'hidden zero-taskbar' if use_offscreen else 'terlihat'}) pada CDP port {port}...")
    si = None
    creationflags = 0
    if sys.platform == "win32":
        si = subprocess.STARTUPINFO()
        si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        si.wShowWindow = 7 if use_offscreen else 1
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)

    CHROME_PROC = subprocess.Popen(
        args,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        startupinfo=si,
        creationflags=creationflags,
    )

    for _ in range(40):
        if is_port_open("127.0.0.1", port):
            BROWSER_STATE = "headless_running" if use_offscreen else "visible_manual"
            if use_offscreen:
                set_tiktok_chrome_window_visibility(False, wait_sec=8.0)
            return cdp_url
        time.sleep(0.5)

    raise RuntimeError(f"Gagal membuka Chrome TikTokScout CDP di port {port}.")


async def connect_tiktok_cdp_stealth(cdp_url: str, silent: bool = False):
    pw = await _stealth_async_playwright().start()
    try:
        browser = await pw.chromium.connect_over_cdp(cdp_url)
        context = browser.contexts[0] if browser.contexts else await browser.new_context()
        pages = list(context.pages)
        page = pages[-1] if pages else await context.new_page()
        if not silent:
            print(f"[*] [CDP Stealth] Terhubung ke Chrome TikTokScout :{CONFIG['cdp_port']} ({CDP_ENGINE}).")
        return pw, browser, page
    except Exception:
        try:
            await pw.stop()
        except Exception:
            pass
        raise


async def detach_tiktok_cdp_stealth(pw, browser) -> None:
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


async def capture_tiktok_screenshot() -> bytes | None:
    port = CONFIG["cdp_port"]
    if not is_port_open("127.0.0.1", port):
        return None
    pw = browser = None
    try:
        pw, browser, page = await connect_tiktok_cdp_stealth(f"http://127.0.0.1:{port}", silent=True)
        return await page.screenshot(type="png", full_page=False)
    except Exception as exc:
        print(f"[!] Gagal ambil screenshot TikTokScout: {exc}")
        return None
    finally:
        await detach_tiktok_cdp_stealth(pw, browser)


async def idle_tiktok_chrome_reaper() -> None:
    while True:
        await asyncio.sleep(30)
        if (
            BROWSER_STATE == "headless_running"
            and ACTIVE_JOB is None
            and not NEEDS_MANUAL_ACTION
            and LAST_ACTIVITY_TS > 0
            and (time.time() - LAST_ACTIVITY_TS) > IDLE_CLOSE_SEC
        ):
            close_tiktok_chrome(f"idle > {IDLE_CLOSE_SEC // 60} menit")


# ==============================================================================
# KONEKTOR SUPABASE BRIDGE, STORAGE, & FLOW STUDIO VISION ANALYZER
# ==============================================================================
def supabase_rest_get_ex(path: str, timeout: int = 12) -> tuple[int, Any, float | None]:
    url = f"{CONFIG['supabase_url']}{path}"
    key = CONFIG["supabase_key"]
    headers = {"Accept": "application/json"}
    if key:
        headers["apikey"] = key
        headers["Authorization"] = f"Bearer {key}"
    req = Request(url, headers=headers, method="GET")
    try:
        with urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="ignore")
            return int(resp.status), (json.loads(raw) if raw.strip() else None), None
    except HTTPError as err:
        ra = err.headers.get("Retry-After") if err.headers else None
        try:
            ra_f = float(ra) if ra else None
        except Exception:
            ra_f = None
        return int(err.code), None, ra_f
    except Exception:
        return 0, None, None


def is_global_hibernation_paused() -> bool:
    code, data, _ = supabase_rest_get_ex(f"{CONFIG['bridge_function']}/hibernation", timeout=8)
    if code == 200 and isinstance(data, dict):
        return bool(data.get("paused"))
    return False


def post_to_muse_bridge(
    *,
    sender: str,
    recipient: str,
    task_id: str | None,
    event_type: str,
    content: str,
    metadata: dict[str, Any] | None = None,
    action: str | None = None,
    extra_payload: dict[str, Any] | None = None,
) -> dict[str, Any]:
    url = f"{CONFIG['supabase_url']}{CONFIG['bridge_function']}"
    key = CONFIG["supabase_key"]
    payload: dict[str, Any] = {
        "sender": sender,
        "recipient": recipient,
        "task_id": task_id,
        "event_type": event_type,
        "body": content,
        "content": content,
        "metadata": metadata or {},
    }
    if action:
        payload["action"] = action
    if extra_payload:
        payload.update(extra_payload)

    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    if key:
        headers["apikey"] = key
        headers["Authorization"] = f"Bearer {key}"
    req = Request(url, data=json.dumps(payload, ensure_ascii=False).encode("utf-8"), headers=headers, method="POST")
    try:
        with urlopen(req, timeout=20) as resp:
            raw = resp.read().decode("utf-8", errors="ignore")
            print(f"[+] Terkirim ke Muse Bridge ({sender} -> {recipient} | {action or event_type}): {raw[:160]}")
            return json.loads(raw) if raw.strip() else {"ok": True}
    except HTTPError as err:
        err_txt = err.read().decode("utf-8", errors="ignore")[:240]
        print(f"[!] Bridge HTTP {err.code} ({action or event_type}): {err_txt}")
        return {"ok": False, "status": err.code, "error": err_txt}
    except Exception as exc:
        print(f"[!] Gagal kirim ke Muse Bridge ({action or event_type}): {exc}")
        return {"ok": False, "error": str(exc)}


def upload_file_to_supabase_storage(local_path: Path, storage_rel_path: str) -> str:
    key = CONFIG["supabase_key"]
    if not key or not local_path.exists() or local_path.stat().st_size < 1000:
        return ""
    clean_rel = storage_rel_path.lstrip("/")
    upload_url = f"{CONFIG['supabase_url']}/storage/v1/object/project-assets/{clean_rel}"
    public_url = f"{CONFIG['supabase_url']}/storage/v1/object/public/project-assets/{clean_rel}"
    ctype = mimetypes.guess_type(str(local_path))[0] or "image/png"
    headers = {
        "apikey": key,
        "Authorization": f"Bearer {key}",
        "Content-Type": ctype,
        "x-upsert": "true",
    }
    try:
        req = Request(upload_url, data=local_path.read_bytes(), headers=headers, method="POST")
        with urlopen(req, timeout=60) as resp:
            if 200 <= int(resp.status) < 300:
                print(f"[+] [Storage] Upload sukses -> {public_url}")
                return public_url
    except Exception as exc:
        print(f"[!] [Storage] Gagal upload {clean_rel}: {exc}")
    return ""


def call_flow_vision_analyzer(
    contact_sheet_path: Path,
    keyword: str,
    product_category: str,
    caption: str,
    views_text: str,
) -> dict[str, Any]:
    url = f"{CONFIG['flow_studio_url']}/analyze-reference-frames"
    payload = {
        "contact_sheet_path": str(contact_sheet_path),
        "keyword": keyword,
        "product_category": product_category,
        "caption": caption[:600],
        "views_text": views_text,
    }
    req = Request(
        url,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        print(f"[*] Memanggil Vision Cinematography Analyzer (:8766) untuk {contact_sheet_path.name}...")
        with urlopen(req, timeout=240) as resp:
            raw = resp.read().decode("utf-8", errors="ignore")
            return json.loads(raw) if raw.strip() else {"ok": False}
    except Exception as exc:
        print(f"[!] Gagal memanggil :8766/analyze-reference-frames ({exc}).")
        return {"ok": False, "error": str(exc)}


# ==============================================================================
# EKSTRAKSI CONTACT SHEET 3x3 (ref_frames.png) & THUMBNAIL (thumb.jpg)
# ==============================================================================
def build_3x3_contact_sheet_from_frames(frames_rgb: list[Any], out_grid_path: Path, out_thumb_path: Path) -> bool:
    """Susun 9 frame PIL.Image menjadi 1 contact sheet 3x3 berlabel timestamp + simpan thumb.jpg."""
    if not frames_rgb:
        return False
    try:
        from PIL import Image, ImageDraw  # type: ignore

        target_w, target_h = 360, 640
        resized: list[Image.Image] = []
        for idx in range(9):
            src = frames_rgb[min(idx, len(frames_rgb) - 1)]
            im = src.convert("RGB")
            im.thumbnail((target_w, target_h))
            canvas = Image.new("RGB", (target_w, target_h), (18, 18, 18))
            ox = (target_w - im.width) // 2
            oy = (target_h - im.height) // 2
            canvas.paste(im, (ox, oy))
            draw = ImageDraw.Draw(canvas)
            label = f"00:0{idx}"
            draw.rectangle([(10, 10), (96, 40)], fill=(0, 0, 0))
            draw.text((20, 18), label, fill=(255, 255, 255))
            resized.append(canvas)

        out_grid_path.parent.mkdir(parents=True, exist_ok=True)
        resized[0].save(out_thumb_path, "JPEG", quality=88)

        grid = Image.new("RGB", (target_w * 3, target_h * 3), (12, 12, 12))
        for idx, tile in enumerate(resized):
            r, c = divmod(idx, 3)
            grid.paste(tile, (c * target_w, r * target_h))
        grid.save(out_grid_path, "PNG")
        return out_grid_path.exists() and out_grid_path.stat().st_size > 10_000
    except Exception as exc:
        print(f"[!] Gagal menyusun grid 3x3 PIL: {exc}")
        return False


def extract_9_frames_from_mp4(video_path: Path, out_grid_path: Path, out_thumb_path: Path) -> bool:
    """Ekstrak 9 frame berurutan (00:00..00:08) dari MP4 memakai cv2 lalu susun 3x3."""
    try:
        import cv2  # type: ignore
        from PIL import Image  # type: ignore

        cap = cv2.VideoCapture(str(video_path))
        if not cap.isOpened():
            return False
        fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
        total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        dur = (total / fps) if (fps > 0 and total > 0) else 9.0
        step = min(1.0, max(0.35, dur / 9.0))
        frames: list[Any] = []
        for idx in range(9):
            t_ms = min(dur * 1000.0 - 50.0, idx * step * 1000.0)
            cap.set(cv2.CAP_PROP_POS_MSEC, max(0.0, t_ms))
            ok, bgr = cap.read()
            if ok and bgr is not None:
                rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
                frames.append(Image.fromarray(rgb))
        cap.release()
        if len(frames) >= 3:
            return build_3x3_contact_sheet_from_frames(frames, out_grid_path, out_thumb_path)
    except Exception as exc:
        print(f"[*] Ekstraksi cv2 gagal ({exc}).")
    return False


async def capture_9_frames_from_browser_video(page, out_grid_path: Path, out_thumb_path: Path) -> bool:
    """Fallback aman: putar halaman video TikTok di Chrome dan ambil 9 screenshot elemen <video> tiap ~1 detik."""
    try:
        from PIL import Image  # type: ignore

        vid = page.locator("video").first
        if await vid.count() == 0:
            return False
        try:
            await vid.evaluate("v => { v.muted = true; v.play().catch(()=>{}); }")
        except Exception:
            pass

        frames: list[Any] = []
        for _ in range(9):
            if STOP_REQUESTED:
                break
            try:
                raw_png = await vid.screenshot(type="png", timeout=6000)
                frames.append(Image.open(io.BytesIO(raw_png)))
            except Exception:
                try:
                    raw_png = await page.screenshot(type="png", full_page=False)
                    frames.append(Image.open(io.BytesIO(raw_png)))
                except Exception:
                    pass
            await page.wait_for_timeout(1000)
        if len(frames) >= 3:
            return build_3x3_contact_sheet_from_frames(frames, out_grid_path, out_thumb_path)
    except Exception as exc:
        print(f"[!] Fallback screenshot <video> TikTok gagal: {exc}")
    return False


# ==============================================================================
# PENCARIAN & KURASI VIDEO VIRAL TIKTOK
# ==============================================================================
def _parse_tiktok_api_items(payload: Any) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    if not isinstance(payload, dict):
        return items
    raw_list = payload.get("item_list") or payload.get("data") or []
    if not isinstance(raw_list, list):
        return items
    for entry in raw_list:
        if not isinstance(entry, dict):
            continue
        item = entry.get("item") if isinstance(entry.get("item"), dict) else entry
        if not isinstance(item, dict):
            continue
        if item.get("imagePost"):
            continue
        vid_id = str(item.get("id") or "").strip()
        if not vid_id:
            continue
        video_obj = item.get("video") or {}
        duration = int(video_obj.get("duration") or 0)
        stats = item.get("stats") or {}
        views = parse_views_text(stats.get("playCount") or 0)
        likes = parse_views_text(stats.get("diggCount") or 0)
        author = (item.get("author") or {}).get("uniqueId") or "creator"
        desc = str(item.get("desc") or "").strip()
        play_addr = str(video_obj.get("playAddr") or video_obj.get("downloadAddr") or "").strip()
        items.append(
            {
                "video_id": vid_id,
                "author": author,
                "video_url": f"https://www.tiktok.com/@{author}/video/{vid_id}",
                "views_count": views,
                "views_text": format_views_compact(views),
                "likes_count": likes,
                "duration": duration,
                "caption": desc[:500],
                "play_addr": play_addr,
            }
        )
    return items


async def _detect_tiktok_captcha_or_login(page) -> bool:
    try:
        return bool(
            await page.evaluate(
                """() => {
                    const txt = (document.body?.innerText || '').toLowerCase();
                    if (txt.includes('drag the slider') || txt.includes('verify to continue') || txt.includes('fit the puzzle')) return true;
                    if (document.querySelector('#captcha-verify-image, .captcha_verify_container, [id*="secsdk-captcha"]')) return true;
                    return false;
                }"""
            )
        )
    except Exception:
        return False


async def _extract_tiktok_search_dom(page) -> list[dict[str, Any]]:
    try:
        rows = await page.evaluate(
            """() => {
                const links = Array.from(document.querySelectorAll('a[href*="/video/"]'));
                const seen = new Set();
                const out = [];
                for (const a of links) {
                    const href = a.href || '';
                    const m = href.match(/tiktok\\.com\\/@([^/]+)\\/video\\/(\\d+)/);
                    if (!m || seen.has(m[2])) continue;
                    seen.add(m[2]);
                    const card = a.closest('[data-e2e="search_video-item"], [class*="ItemContainer"], div') || a.parentElement;
                    const txt = (card?.innerText || a.innerText || '').replace(/\\s+/g, ' ').trim();
                    const vm = txt.match(/(\\d+(?:[.,]\\d+)?\\s*[KMBkmb])/);
                    out.push({
                        video_id: m[2],
                        author: m[1],
                        video_url: href.split('?')[0],
                        views_raw: vm ? vm[1] : '0',
                        caption: txt.slice(0, 300),
                    });
                }
                return out.slice(0, 30);
            }"""
        )
        parsed: list[dict[str, Any]] = []
        for r in rows or []:
            vc = parse_views_text(r.get("views_raw") or "0")
            parsed.append(
                {
                    "video_id": str(r.get("video_id") or ""),
                    "author": str(r.get("author") or "creator"),
                    "video_url": str(r.get("video_url") or ""),
                    "views_count": vc,
                    "views_text": format_views_compact(vc),
                    "likes_count": 0,
                    "duration": 15,
                    "caption": str(r.get("caption") or ""),
                    "play_addr": "",
                }
            )
        return parsed
    except Exception:
        return []


# ==============================================================================
# NO-LOGIN MULTI-SOURCE DISCOVERY + YT-DLP METADATA & DOWNLOADER
# ==============================================================================
DESKTOP_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


def _extract_tiktok_video_urls_from_html(html_text: str) -> list[str]:
    if not html_text:
        return []
    found: list[str] = []
    seen_ids: set[str] = set()

    # Decode DuckDuckGo uddg= redirect URLs first
    expanded = html_text
    for enc in re.findall(r"uddg=([^&\"'\s<>]+)", html_text):
        try:
            expanded += "\n" + unquote(enc)
        except Exception:
            pass

    for m in re.finditer(r"https?://(?:www\.|m\.)?tiktok\.com/@([A-Za-z0-9._-]+)/video/(\d{8,24})", expanded):
        user, vid_id = m.group(1), m.group(2)
        if vid_id in seen_ids:
            continue
        seen_ids.add(vid_id)
        found.append(f"https://www.tiktok.com/@{user}/video/{vid_id}")
    return found


def _discover_tiktok_urls_via_web_search(keyword: str, max_urls: int = 8) -> list[str]:
    """Jalur Utama Tanpa Chrome & Tanpa Login: cari URL video publik TikTok via DuckDuckGo HTML & Bing."""
    queries = [
        f"site:tiktok.com/*/video {keyword} review",
        f"site:tiktok.com {keyword} review video",
    ]
    urls: list[str] = []
    seen: set[str] = set()

    def _add(list_u: list[str]) -> None:
        for u in list_u:
            if u not in seen:
                seen.add(u)
                urls.append(u)

    for q in queries:
        if len(urls) >= max_urls:
            break
        # 1) DuckDuckGo HTML
        try:
            ddg_url = f"https://html.duckduckgo.com/html/?q={quote(q)}"
            req = Request(ddg_url, headers={"User-Agent": DESKTOP_UA, "Accept-Language": "id-ID,id;q=0.9,en;q=0.8"})
            with urlopen(req, timeout=15) as resp:
                html_txt = resp.read().decode("utf-8", errors="ignore")
            _add(_extract_tiktok_video_urls_from_html(html_txt))
        except Exception as exc:
            print(f"[*] [Web Discovery] DuckDuckGo gagal ({exc}), lanjut Bing...")

        if len(urls) >= max_urls:
            break

        # 2) Bing Web Search
        try:
            bing_url = f"https://www.bing.com/search?q={quote(q)}&count=15"
            req = Request(bing_url, headers={"User-Agent": DESKTOP_UA, "Accept-Language": "id-ID,id;q=0.9,en;q=0.8"})
            with urlopen(req, timeout=15) as resp:
                html_txt = resp.read().decode("utf-8", errors="ignore")
            _add(_extract_tiktok_video_urls_from_html(html_txt))
        except Exception as exc:
            print(f"[*] [Web Discovery] Bing gagal ({exc}).")

    print(f"[TikTok Scout] [No-Login Web Search] Ditemukan {len(urls[:max_urls])} kandidat URL video TikTok untuk '{keyword}'.")
    return urls[:max_urls]


def _probe_tiktok_metadata_ytdlp_sync(video_url: str) -> dict[str, Any] | None:
    try:
        import yt_dlp  # type: ignore
    except ImportError:
        print("[!] [yt-dlp] Paket yt-dlp belum terpasang di Python environment.")
        return None

    opts = {
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "noplaylist": True,
        "socket_timeout": 15,
        "extractor_retries": 1,
    }
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(video_url, download=False)
        if not isinstance(info, dict):
            return None
        vid_id = str(info.get("id") or "").strip()
        if not vid_id:
            m = re.search(r"/video/(\d+)", video_url)
            vid_id = m.group(1) if m else f"vid-{int(time.time())}"
        views = int(info.get("view_count") or 0)
        likes = int(info.get("like_count") or 0)
        duration = int(info.get("duration") or 0)
        author = str(info.get("uploader_id") or info.get("uploader") or info.get("creator") or "creator").lstrip("@")
        caption = str(info.get("description") or info.get("title") or "").strip()[:500]
        return {
            "video_id": vid_id,
            "author": author,
            "video_url": str(info.get("webpage_url") or video_url).split("?")[0],
            "views_count": views,
            "views_text": format_views_compact(views),
            "likes_count": likes,
            "duration": duration,
            "caption": caption,
            "thumbnail": str(info.get("thumbnail") or ""),
        }
    except Exception as exc:
        print(f"[*] [yt-dlp probe] Gagal baca metadata {video_url[:70]}: {exc}")
        return None


def inspect_and_download_tiktok_ytdlp(video_url: str, out_dir: Path) -> dict[str, Any] | None:
    """Ambil metadata publik TikTok tanpa login + unduh MP4 ke out_dir/video.mp4 via yt-dlp."""
    try:
        import yt_dlp  # type: ignore
    except ImportError:
        print("[!] [yt-dlp] Paket yt-dlp belum terpasang di Python environment.")
        return None

    out_dir.mkdir(parents=True, exist_ok=True)
    target_mp4 = out_dir / "video.mp4"
    if target_mp4.exists():
        try:
            target_mp4.unlink()
        except Exception:
            pass

    opts = {
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "socket_timeout": 20,
        "retries": 2,
        "format": "mp4/best[ext=mp4]/best",
        "outtmpl": str(out_dir / "video.%(ext)s"),
        "merge_output_format": "mp4",
    }
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(video_url, download=True)
        if not isinstance(info, dict):
            return None

        downloaded_path = target_mp4 if target_mp4.exists() else None
        if downloaded_path is None:
            for p in out_dir.glob("video.*"):
                if p.is_file() and p.suffix.lower() in (".mp4", ".webm", ".mkv", ".mov") and p.stat().st_size > 20_000:
                    downloaded_path = p
                    break

        vid_id = str(info.get("id") or "").strip()
        if not vid_id:
            m = re.search(r"/video/(\d+)", video_url)
            vid_id = m.group(1) if m else f"vid-{int(time.time())}"
        views = int(info.get("view_count") or 0)
        likes = int(info.get("like_count") or 0)
        duration = int(info.get("duration") or 0)
        author = str(info.get("uploader_id") or info.get("uploader") or info.get("creator") or "creator").lstrip("@")
        caption = str(info.get("description") or info.get("title") or "").strip()[:500]
        return {
            "video_id": vid_id,
            "author": author,
            "video_url": str(info.get("webpage_url") or video_url).split("?")[0],
            "views_count": views,
            "views_text": format_views_compact(views),
            "likes_count": likes,
            "duration": duration,
            "caption": caption,
            "thumbnail": str(info.get("thumbnail") or ""),
            "video_path": downloaded_path,
        }
    except Exception as exc:
        print(f"[*] [yt-dlp download] Gagal unduh {video_url[:70]}: {exc}")
        return None


def _download_tiktok_via_tikwm_fallback(video_url: str, out_mp4_path: Path) -> dict[str, Any] | None:
    """Fallback Mobile API (TikWM) untuk video TikTok Shop yang diblokir di web desktop."""
    api_url = f"https://www.tikwm.com/api/?url={quote(video_url, safe='')}"
    try:
        req = Request(api_url, headers={"User-Agent": DESKTOP_UA, "Accept": "application/json"})
        with urlopen(req, timeout=15) as resp:
            raw = resp.read().decode("utf-8", errors="ignore")
        payload = json.loads(raw) if raw.strip() else {}
        data = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(data, dict):
            return None

        mp4_url = str(data.get("play") or data.get("hdplay") or "").strip()
        if not mp4_url:
            return None
        if mp4_url.startswith("/"):
            mp4_url = f"https://www.tikwm.com{mp4_url}"

        out_mp4_path.parent.mkdir(parents=True, exist_ok=True)
        dl_req = Request(mp4_url, headers={"User-Agent": DESKTOP_UA, "Referer": "https://www.tikwm.com/"})
        with urlopen(dl_req, timeout=30) as dl_resp:
            video_bytes = dl_resp.read()

        if not video_bytes or len(video_bytes) <= 50_000:
            print(f"[*] [TikWM Fallback] File terlalu kecil ({len(video_bytes) if video_bytes else 0} bytes).")
            return None

        out_mp4_path.write_bytes(video_bytes)

        # Validasi bisa dibuka cv2.VideoCapture
        try:
            import cv2  # type: ignore

            cap = cv2.VideoCapture(str(out_mp4_path))
            ok_open = bool(cap.isOpened())
            cap.release()
            if not ok_open:
                out_mp4_path.unlink(missing_ok=True)
                print("[*] [TikWM Fallback] File tidak valid untuk cv2.VideoCapture.")
                return None
        except Exception:
            pass

        views = int(data.get("play_count") or 0)
        likes = int(data.get("digg_count") or 0)
        duration = int(data.get("duration") or 0)
        author_obj = data.get("author") if isinstance(data.get("author"), dict) else {}
        author = str(author_obj.get("unique_id") or author_obj.get("nickname") or "").lstrip("@")
        caption = str(data.get("title") or "").strip()[:500]
        print(f"[+] [TikWM Fallback] Berhasil unduh MP4 ({len(video_bytes)} bytes) untuk {video_url[:70]}")
        return {
            "video_path": out_mp4_path,
            "author": author,
            "views_count": views,
            "views_text": format_views_compact(views) if views else "",
            "likes_count": likes,
            "duration": duration,
            "caption": caption,
        }
    except Exception as exc:
        print(f"[*] [TikWM Fallback] Gagal untuk {video_url[:70]}: {exc}")
        return None


async def run_analyze_local_video(
    filename: str,
    video_base64: str,
    keyword: str = "",
    product_category: str = "general",
    source_url: str = "",
    is_gold: bool = True,
) -> dict[str, Any]:
    """Bedah video MP4 lokal (TikTok Shop / Reels / Shopee Video) -> contact sheet 3x3 -> Vision Analyzer -> Supabase."""
    global ACTIVE_JOB, LAST_ACTIVITY_TS
    if not video_base64 or not video_base64.strip():
        return {"ok": False, "error": "video_base64 kosong."}

    ts_slug = f"local-{datetime.now().strftime('%Y%m%d-%H%M%S')}"
    kw = (keyword or Path(filename or ts_slug).stem).strip()
    cat = (product_category or "").strip().lower() or detect_product_category(kw)
    ref_dir = CONFIG["references_root"] / ts_slug
    ref_dir.mkdir(parents=True, exist_ok=True)
    mp4_path = ref_dir / "video.mp4"
    grid_path = ref_dir / "ref_frames.png"
    thumb_path = ref_dir / "thumb.jpg"

    ACTIVE_JOB = {
        "task_id": ts_slug,
        "stage": "analyze_local_video",
        "percent": 25,
        "detail": f"Bedah Video Lokal: {kw}",
    }
    LAST_ACTIVITY_TS = time.time()

    try:
        b64_clean = video_base64.split(",", 1)[1] if "," in video_base64[:100] else video_base64
        raw_bytes = base64.b64decode(b64_clean)
        if len(raw_bytes) <= 20_000:
            return {"ok": False, "error": "Ukuran file video terlalu kecil / tidak valid."}
        mp4_path.write_bytes(raw_bytes)
        print(f"[+] [Local Video] Tersimpan sementara: {mp4_path} ({len(raw_bytes)} bytes)")

        grid_ok = await asyncio.to_thread(extract_9_frames_from_mp4, mp4_path, grid_path, thumb_path)
        try:
            mp4_path.unlink(missing_ok=True)
        except Exception:
            pass

        if not grid_ok:
            return {"ok": False, "error": "Gagal mengekstrak 9 frame dari video lokal via cv2."}

        ACTIVE_JOB["percent"] = 55
        thumb_url = await asyncio.to_thread(upload_file_to_supabase_storage, thumb_path, f"references/{ts_slug}/thumb.jpg")
        frames_url = await asyncio.to_thread(upload_file_to_supabase_storage, grid_path, f"references/{ts_slug}/ref_frames.png")

        ACTIVE_JOB["percent"] = 75
        analysis = await asyncio.to_thread(
            call_flow_vision_analyzer,
            grid_path,
            kw,
            cat,
            f"Local Upload ({filename}): {kw}",
            "Local MP4",
        )

        ref_record = {
            "video_id": ts_slug,
            "platform": "local_mp4",
            "keyword": kw,
            "product_category": cat,
            "author": "local_upload",
            "video_url": (source_url or "").strip(),
            "views_count": 0,
            "views_text": "Local MP4",
            "likes_count": 0,
            "duration": 15,
            "caption": f"Video referensi lokal ({filename}): {kw}",
            "thumb_url": thumb_url,
            "contact_sheet_url": frames_url,
            "local_dir": str(ref_dir),
            "is_gold": bool(is_gold),
            "visual_dna": analysis.get("visual_dna") or {},
            "prompt_blueprint": analysis.get("prompt_blueprint") or {},
            "anti_animation_cues": analysis.get("anti_animation_cues") or [],
        }
        (ref_dir / "visual_dna.json").write_text(json.dumps(ref_record, ensure_ascii=False, indent=2), encoding="utf-8")

        save_res = await asyncio.to_thread(
            post_to_muse_bridge,
            sender="TikTokScout",
            recipient="Manager",
            task_id="general",
            event_type="SAVE_VIRAL_REFERENCE",
            content=f"[SAVE_VIRAL_REFERENCE] {kw} ({ts_slug})",
            action="save_viral_reference",
            extra_payload={"reference": ref_record},
            metadata={"reference": ref_record},
        )

        saved_id = (save_res.get("reference") or {}).get("id") if isinstance(save_res, dict) else None
        if is_gold and saved_id:
            await asyncio.to_thread(
                post_to_muse_bridge,
                sender="Owner",
                recipient="Manager",
                task_id="general",
                event_type="TOGGLE_GOLD_REFERENCE",
                content=f"[TOGGLE_GOLD] {ts_slug}",
                action="toggle_gold_reference",
                extra_payload={"id": saved_id, "is_gold": True},
            )

        return {"ok": True, "video_id": ts_slug, "reference": ref_record, "vision_ok": bool(analysis.get("ok"))}
    except Exception as exc:
        print(f"[!] [Local Video] Error: {exc}\n{traceback.format_exc()}")
        return {"ok": False, "error": str(exc)}
    finally:
        ACTIVE_JOB = None
        LAST_ACTIVITY_TS = time.time()


async def _dismiss_tiktok_guest_login_modal(page) -> None:
    """Tutup otomatis popup 'Log in' pada mode tamu TikTok tanpa meminta login akun."""
    close_sels = (
        '[data-e2e="modal-close-inner-button"]',
        'button[aria-label="Close"]',
        'div[role="dialog"] button:has-text("Close")',
        'button:has-text("Continue as guest")',
    )
    for sel in close_sels:
        try:
            btn = page.locator(sel).first
            if await btn.count() > 0 and await btn.is_visible():
                await btn.click(timeout=2500)
                await page.wait_for_timeout(500)
                return
        except Exception:
            continue
    try:
        await page.keyboard.press("Escape")
    except Exception:
        pass


async def _discover_tiktok_urls_via_guest_chrome(keyword: str, max_urls: int = 8) -> list[str]:
    """Jalur Cadangan (Hanya jika Web Search 0 URL): buka pencarian Bing/TikTok Guest Mode di Chrome tanpa login."""
    cdp_url = ensure_tiktok_chrome_running()
    pw = browser = None
    urls: list[str] = []
    try:
        pw, browser, page = await connect_tiktok_cdp_stealth(cdp_url, silent=False)
        # Coba Bing di Chrome guest dulu (tidak pernah minta login TikTok)
        bing_q = quote(f"site:tiktok.com/*/video {keyword} review")
        await page.goto(f"https://www.bing.com/search?q={bing_q}", wait_until="domcontentloaded", timeout=25000)
        await page.wait_for_timeout(2500)
        urls = _extract_tiktok_video_urls_from_html(await page.content())

        # Jika masih 0, buka TikTok search guest mode & tutup popup login otomatis
        if not urls:
            search_url = f"https://www.tiktok.com/search/video?q={quote(f'{keyword} review')}"
            print(f"[TikTok Scout] [Guest Fallback] Membuka TikTok Guest Mode: {search_url}")
            await page.goto(search_url, wait_until="domcontentloaded", timeout=30000)
            await page.wait_for_timeout(4000)
            await _dismiss_tiktok_guest_login_modal(page)
            dom_rows = await _extract_tiktok_search_dom(page)
            urls = [r["video_url"] for r in dom_rows if r.get("video_url")]
    except Exception as exc:
        print(f"[*] [Guest Fallback] Gagal ambil URL cadangan: {exc}")
    finally:
        await detach_tiktok_cdp_stealth(pw, browser)
    return urls[:max_urls]


async def run_discover_trend(
    keyword: str,
    product_category: str = "",
    max_videos: int = 2,
    task_id: str | None = "general",
    video_urls: list[str] | None = None,
) -> dict[str, Any]:
    global NEEDS_MANUAL_ACTION, MANUAL_REASON, ACTIVE_JOB, LAST_ACTIVITY_TS

    kw = (keyword or "").strip()
    cat = (product_category or "").strip().lower() or detect_product_category(kw)
    limit = max(1, min(5, int(max_videos or 2)))
    origin_tid = (task_id or "general").strip() or "general"
    norm_kw = re.sub(r"\s+", " ", kw.lower())
    job_gen = JOB_GENERATION

    now_ts = time.time()
    if norm_kw and not video_urls:
        if norm_kw in IN_FLIGHT_KEYWORDS:
            return {"ok": True, "skipped": True, "reason": "in_flight", "keyword": kw}
        if norm_kw in RECENT_DISCOVER_KEYWORDS and (now_ts - RECENT_DISCOVER_KEYWORDS[norm_kw]) < 60:
            return {"ok": True, "skipped": True, "reason": "cooldown_60s", "keyword": kw}
        IN_FLIGHT_KEYWORDS.add(norm_kw)
        RECENT_DISCOVER_KEYWORDS[norm_kw] = now_ts

    NEEDS_MANUAL_ACTION = False
    MANUAL_REASON = ""
    ACTIVE_JOB = {
        "task_id": origin_tid,
        "stage": "discover_trend",
        "percent": 15,
        "detail": f"TikTok Scout (No-Login): {kw or 'manual URL'} ({cat})",
    }
    LAST_ACTIVITY_TS = time.time()
    saved_refs: list[dict[str, Any]] = []

    try:
        candidates: list[dict[str, Any]] = []

        if video_urls:
            raw_urls = [u.strip() for u in video_urls if u and u.strip().startswith("http")][:limit]
            for u in raw_urls:
                meta = await asyncio.wait_for(asyncio.to_thread(_probe_tiktok_metadata_ytdlp_sync, u), timeout=28)
                if meta:
                    candidates.append(meta)
                else:
                    m = re.search(r"/video/(\d+)", u)
                    candidates.append(
                        {
                            "video_id": m.group(1) if m else f"manual-{int(time.time())}",
                            "author": "creator",
                            "video_url": u,
                            "views_count": 0,
                            "views_text": "Manual",
                            "likes_count": 0,
                            "duration": 15,
                            "caption": kw,
                        }
                    )
        else:
            # Jalur Utama 100% Tanpa Login: Web Search (DuckDuckGo/Bing) -> Kurasi Views via yt-dlp
            found_urls = await asyncio.to_thread(_discover_tiktok_urls_via_web_search, kw, 8)
            if not found_urls:
                print(f"[*] Web Search 0 URL untuk '{kw}', mencoba jalur cadangan Guest Mode Chrome...")
                found_urls = await _discover_tiktok_urls_via_guest_chrome(kw, 8)

            probed_list: list[dict[str, Any]] = []
            for u in found_urls[:6]:
                if STOP_REQUESTED:
                    break
                try:
                    meta = await asyncio.wait_for(asyncio.to_thread(_probe_tiktok_metadata_ytdlp_sync, u), timeout=25)
                except Exception:
                    meta = None
                if meta:
                    print(
                        f"[+] [yt-dlp] @{meta['author']} | {meta['views_text']} views | "
                        f"{meta['duration']}s | {meta['video_url']}"
                    )
                    probed_list.append(meta)

            # Filter durasi 6-60 detik, sortir berdasarkan views_count tertinggi (JANGAN potong [:limit] sebelum ekstraksi agar bisa auto-geser bila video terkunci)
            filtered = [c for c in probed_list if (c.get("duration", 15) == 0 or 6 <= c.get("duration", 15) <= 60)]
            if not filtered:
                filtered = probed_list
            filtered.sort(key=lambda x: int(x.get("views_count") or 0), reverse=True)
            candidates = filtered
            print(f"[TikTok Scout] Siap memproses {len(candidates)} kandidat berurutan (target {limit} video sukses) untuk '{kw}'.")

        if not candidates:
            post_to_muse_bridge(
                sender="TikTokScout",
                recipient="Manager" if str(origin_tid or "").upper().startswith("PROJECT-") else "semua",
                task_id=origin_tid,
                event_type="TIKTOK_SCOUT_ERROR",
                content=(
                    f"[TIKTOK_SCOUT_ERROR] Tidak ditemukan video TikTok publik untuk '{kw}' lewat No-Login Web Discovery. "
                    f"Coba keyword yang lebih spesifik atau tempel 1 URL TikTok manual di Trend & Prompt Lab."
                ),
                metadata={"stage": "no_candidates", "keyword": kw, "category": cat, "db_saved": False, "saved_count": 0},
            )
            return {"ok": False, "error": "no_candidates", "keyword": kw}

        is_project_room = str(origin_tid or "").upper().startswith("PROJECT-")
        if is_project_room:
            post_to_muse_bridge(
                sender="TikTokScout",
                recipient="Manager",
                task_id=origin_tid,
                event_type="TIKTOK_SCOUT_STARTED",
                content=f"[STATUS: TIKTOK_SCOUT_STARTED] Mengambil & membedah Visual DNA TikTok untuk '{kw}' (Kategori: {cat})...",
                metadata={"stage": "awaiting_tiktok_dna", "keyword": kw, "category": cat},
            )

        saved_reference_ids: list[str] = []
        slug_kw = sanitize_slug(kw or cat)
        for idx, cand in enumerate(candidates, start=1):
            if STOP_REQUESTED or len(saved_refs) >= limit:
                break
            vid_id = cand["video_id"]
            ACTIVE_JOB = {
                "task_id": origin_tid,
                "stage": "extract_and_analyze",
                "percent": 30 + int((len(saved_refs) / max(1, limit)) * 60),
                "detail": f"Unduh & Bedah ({len(saved_refs) + 1}/{limit}): @{cand.get('author')} ({cand.get('views_text')})",
            }
            ref_dir = CONFIG["references_root"] / slug_kw / vid_id
            ref_dir.mkdir(parents=True, exist_ok=True)
            grid_path = ref_dir / "ref_frames.png"
            thumb_path = ref_dir / "thumb.jpg"

            print(f"[TikTok Scout] (Kandidat {idx}/{len(candidates)}, target {len(saved_refs) + 1}/{limit}) Mengunduh via yt-dlp: {cand['video_url']} ({cand['views_text']} views)...")
            dl_info = None
            try:
                dl_info = await asyncio.wait_for(
                    asyncio.to_thread(inspect_and_download_tiktok_ytdlp, cand["video_url"], ref_dir),
                    timeout=50,
                )
            except Exception as exc_to:
                print(f"[*] [yt-dlp] Timeout/error unduh {vid_id}: {exc_to}")

            if dl_info:
                for k in ("author", "views_count", "views_text", "likes_count", "duration", "caption"):
                    if dl_info.get(k):
                        cand[k] = dl_info[k]

            grid_ok = False
            dl_video_path = dl_info.get("video_path") if isinstance(dl_info, dict) else None
            if dl_video_path and Path(dl_video_path).exists():
                grid_ok = extract_9_frames_from_mp4(Path(dl_video_path), grid_path, thumb_path)
                try:
                    Path(dl_video_path).unlink(missing_ok=True)
                except Exception:
                    pass

            # Fallback 1: Mobile API (TikWM) untuk video TikTok Shop yang diblokir di desktop
            if not grid_ok:
                print(f"[*] [TikWM Fallback] yt-dlp gagal untuk {vid_id}, mencoba Mobile API tikwm.com...")
                tikwm_mp4 = ref_dir / "_tikwm_video.mp4"
                tw_info = await asyncio.to_thread(_download_tiktok_via_tikwm_fallback, cand["video_url"], tikwm_mp4)
                if tw_info and tw_info.get("video_path") and Path(tw_info["video_path"]).exists():
                    for k in ("author", "views_count", "views_text", "likes_count", "duration", "caption"):
                        if tw_info.get(k) and not cand.get(k):
                            cand[k] = tw_info[k]
                    grid_ok = extract_9_frames_from_mp4(Path(tw_info["video_path"]), grid_path, thumb_path)
                    try:
                        Path(tw_info["video_path"]).unlink(missing_ok=True)
                    except Exception:
                        pass

            # Fallback 2: Chrome Guest Mode HANYA jika yt-dlp & TikWM gagal menghasilkan MP4
            if not grid_ok:
                print(f"[*] [Fallback Guest] yt-dlp & TikWM tidak menghasilkan MP4 untuk {vid_id}, mencoba screenshot <video> mode tamu...")
                pw = browser = None
                try:
                    cdp_url = ensure_tiktok_chrome_running()
                    pw, browser, page = await connect_tiktok_cdp_stealth(cdp_url, silent=True)
                    await page.goto(cand["video_url"], wait_until="domcontentloaded", timeout=30000)
                    await page.wait_for_timeout(3500)
                    await _dismiss_tiktok_guest_login_modal(page)
                    grid_ok = await capture_9_frames_from_browser_video(page, grid_path, thumb_path)
                except Exception as exc_fb:
                    print(f"[!] Fallback Guest Mode gagal untuk {vid_id}: {exc_fb}")
                finally:
                    await detach_tiktok_cdp_stealth(pw, browser)

            if not grid_ok:
                print(f"[!] Gagal mengekstrak ref_frames.png untuk {vid_id}, lewati.")
                continue

            thumb_url = upload_file_to_supabase_storage(thumb_path, f"references/{vid_id}/thumb.jpg")
            frames_url = upload_file_to_supabase_storage(grid_path, f"references/{vid_id}/ref_frames.png")

            analysis = call_flow_vision_analyzer(
                contact_sheet_path=grid_path,
                keyword=kw,
                product_category=cat,
                caption=cand.get("caption") or "",
                views_text=cand.get("views_text") or "",
            )

            ref_record = {
                "video_id": vid_id,
                "platform": "tiktok",
                "keyword": kw,
                "product_category": cat,
                "author": cand.get("author") or "",
                "video_url": cand.get("video_url") or "",
                "views_count": cand.get("views_count") or 0,
                "views_text": cand.get("views_text") or "",
                "likes_count": cand.get("likes_count") or 0,
                "duration": cand.get("duration") or 0,
                "caption": cand.get("caption") or "",
                "thumb_url": thumb_url,
                "contact_sheet_url": frames_url,
                "local_dir": str(ref_dir),
                "visual_dna": analysis.get("visual_dna") or {},
                "prompt_blueprint": analysis.get("prompt_blueprint") or {},
                "anti_animation_cues": analysis.get("anti_animation_cues") or [],
            }
            (ref_dir / "visual_dna.json").write_text(json.dumps(ref_record, ensure_ascii=False, indent=2), encoding="utf-8")

            if job_gen != JOB_GENERATION:
                print(f"[ABORTED-BY-STOP] Buang hasil TIKTOK_TREND_READY '{kw}' ({vid_id}) karena /stop-all diterima.")
                return {"aborted": True, "reason": "aborted_by_stop", "keyword": kw}

            if not (isinstance(ref_record.get("visual_dna"), dict) and len(ref_record["visual_dna"]) > 0):
                print(f"[!] [TikTok Scout] Visual DNA kosong untuk {vid_id}, lewati simpan DB.")
                continue

            save_resp = post_to_muse_bridge(
                sender="TikTokScout",
                recipient="Manager",
                task_id=origin_tid,
                event_type="SAVE_VIRAL_REFERENCE",
                content=f"[SAVE_VIRAL_REFERENCE] {kw} ({vid_id})",
                action="save_viral_reference",
                extra_payload={"reference": ref_record},
                metadata={"reference": ref_record},
            )
            if isinstance(save_resp, dict) and save_resp.get("ok") is True:
                ref_id_saved = str(
                    save_resp.get("id")
                    or (save_resp.get("reference") or {}).get("id")
                    or vid_id
                )
                saved_reference_ids.append(ref_id_saved)
                saved_refs.append(ref_record)
            else:
                print(f"[!] [TikTok Scout] Gagal simpan referensi {vid_id} ke DB: {save_resp}")

        if saved_refs and job_gen != JOB_GENERATION:
            print(f"[ABORTED-BY-STOP] Buang broadcast TIKTOK_TREND_READY '{kw}' karena /stop-all diterima.")
            return {"aborted": True, "reason": "aborted_by_stop", "keyword": kw}

        if saved_refs and len(saved_reference_ids) > 0:
            lines = [f"[TIKTOK_TREND_READY] Selesai membedah & menyimpan {len(saved_reference_ids)} referensi Visual DNA TikTok ke database untuk '{kw}' (Kategori: {cat}):"]
            for i, r in enumerate(saved_refs, start=1):
                vdna = r.get("visual_dna") or {}
                pblue = r.get("prompt_blueprint") or {}
                hook = vdna.get("viral_hook_0_3s") or "-"
                audio_rec = vdna.get("audio_format_recommendation") or pblue.get("audio_format_recommendation") or "AMBIENT_PLUS_AUTO_VO"
                phys_act = vdna.get("physical_product_action") or pblue.get("physical_product_action") or "-"
                req_frame = vdna.get("required_framing_for_product") or pblue.get("required_framing_for_product") or vdna.get("framing_and_angle") or "-"
                optics = vdna.get("phone_optics_and_imperfections") or vdna.get("camera_lens_feel") or "-"
                lines.append(
                    f"{i}. @{r['author']} ({r['views_text']} views) — {r['video_url']}\n"
                    f"   • Format Audio V2: {audio_rec} | Framing Wajib: {req_frame}\n"
                    f"   • Aksi Fisik Produk: {phys_act}\n"
                    f"   • Hook 0-3s: {hook}\n"
                    f"   • Optik HP Mentah: {optics}\n"
                    f"   • Contact Sheet: {r.get('contact_sheet_url') or r['local_dir']}"
                )
            post_to_muse_bridge(
                sender="TikTokScout",
                recipient="Manager" if is_project_room else "semua",
                task_id=origin_tid,
                event_type="TIKTOK_TREND_READY",
                content="\n".join(lines),
                metadata={
                    "stage": "tiktok_trend_ready",
                    "keyword": kw,
                    "product_category": cat,
                    "db_saved": True,
                    "saved_count": len(saved_reference_ids),
                    "saved_reference_ids": saved_reference_ids,
                    "total_references": len(saved_refs),
                    "references": saved_refs,
                },
            )
        else:
            post_to_muse_bridge(
                sender="TikTokScout",
                recipient="Manager" if is_project_room else "semua",
                task_id=origin_tid,
                event_type="TIKTOK_SCOUT_ERROR",
                content=(
                    f"[TIKTOK_SCOUT_ERROR] Gagal menyimpan Visual DNA ke database untuk '{kw}' "
                    f"(0 referensi tersimpan). Gerbang dibuka dengan status gagal agar proyek bisa dilanjutkan atau diulang."
                ),
                metadata={
                    "stage": "db_save_failed",
                    "keyword": kw,
                    "product_category": cat,
                    "db_saved": False,
                    "saved_count": 0,
                },
            )
        return {"ok": len(saved_reference_ids) > 0, "keyword": kw, "category": cat, "count": len(saved_reference_ids), "references": saved_refs}
    except Exception as exc:
        print(f"[!] [TikTok Scout] Error run_discover_trend: {exc}\n{traceback.format_exc()}")
        return {"ok": False, "error": str(exc)}
    finally:
        IN_FLIGHT_KEYWORDS.discard(norm_kw)
        ACTIVE_JOB = None
        LAST_ACTIVITY_TS = time.time()


# ==============================================================================
# POLLER SUPABASE (ZERO-CLICK: [SCOUT-TIKTOK: ...] + AUTO-CHAIN SHOPEE ENRICHED)
# ==============================================================================
def _parse_iso_ts(raw: Any) -> float:
    if not raw:
        return 0.0
    try:
        s = str(raw).strip().replace("Z", "+00:00")
        return datetime.fromisoformat(s).timestamp()
    except Exception:
        return 0.0


def _has_fresh_reference_in_bridge(category: str) -> bool:
    code, data, _ = supabase_rest_get_ex(f"{CONFIG['bridge_function']}/references?category={quote(category)}&limit=3", timeout=10)
    if code != 200 or not isinstance(data, dict):
        return False
    refs = data.get("references") or data.get("data") or []
    if not isinstance(refs, list) or not refs:
        return False
    cutoff = time.time() - 7 * 86400
    for r in refs:
        ts = _parse_iso_ts(r.get("created_at") or r.get("updated_at"))
        if ts >= cutoff:
            return True
    return False


async def batch_queue_worker() -> None:
    global BATCH_QUEUE
    BATCH_QUEUE = asyncio.Queue()
    while True:
        item = await BATCH_QUEUE.get()
        try:
            if STOP_REQUESTED:
                continue
            await run_discover_trend(
                keyword=item.get("keyword", ""),
                product_category=item.get("product_category", ""),
                max_videos=int(item.get("max_videos", 2)),
                task_id=item.get("task_id", "general"),
                video_urls=item.get("video_urls"),
            )
        except Exception as exc:
            print(f"[!] [Batch Worker] Error: {exc}")
        finally:
            BATCH_QUEUE.task_done()


async def supabase_tiktok_poller() -> None:
    global STOP_REQUESTED, STOP_CUTOFF_TS
    print("[*] Memantau antrean perintah TikTok Scout di Supabase tabel 'messages'...")
    backoff_sec = 0.0

    while True:
        try:
            if is_global_hibernation_paused():
                await asyncio.sleep(15)
                continue

            code, rows, retry_after = supabase_rest_get_ex(
                "/rest/v1/messages?select=*&order=id.desc&limit=25",
                timeout=12,
            )
            if code != 200 or not isinstance(rows, list):
                backoff_sec = min(60.0, max(2.0, retry_after or (backoff_sec * 2.0 if backoff_sec else 2.0)))
                await asyncio.sleep(backoff_sec + random.uniform(0.2, 1.2))
                continue

            backoff_sec = 0.0
            for msg in reversed(rows):
                mid = str(msg.get("id") or "")
                if not mid or mid in PROCESSED_MESSAGE_IDS:
                    continue
                created_ts = _parse_iso_ts(msg.get("created_at"))
                body = str(msg.get("body") or msg.get("content") or "")
                sender = str(msg.get("sender") or "")
                tid = str(msg.get("task_id") or "general").strip() or "general"
                meta = msg.get("metadata") if isinstance(msg.get("metadata"), dict) else {}

                if created_ts and created_ts < max(STARTUP_CUTOFF_TS, STOP_CUTOFF_TS):
                    PROCESSED_MESSAGE_IDS.add(mid)
                    continue

                if "[STOP_SEMUA_AGENT]" in body.upper():
                    PROCESSED_MESSAGE_IDS.add(mid)
                    trigger_emergency_stop_tiktok(f"Supabase [STOP_SEMUA_AGENT] #{mid}")
                    continue

                # Trigger 1: [SCOUT-TIKTOK: <keyword>]
                m_scout = re.search(r"\[SCOUT-TIKTOK:\s*([^\]]+)\]", body, flags=re.IGNORECASE)
                if m_scout and sender.lower() in ("rnd", "manager", "owner", "pak bos tias", ""):
                    PROCESSED_MESSAGE_IDS.add(mid)
                    kw = m_scout.group(1).strip()
                    if kw and BATCH_QUEUE is not None:
                        print(f"[+] [Poller] Terdeteksi [SCOUT-TIKTOK: {kw}] (msg #{mid}, task={tid})")
                        await BATCH_QUEUE.put({"keyword": kw, "max_videos": 2, "task_id": tid})
                    continue

                # Trigger 2 (Auto-Chain Manager -> Eksekusi) dinonaktifkan agar tidak bertabrakan dengan Freeze Gate [SCOUT-TIKTOK: ...]
                PROCESSED_MESSAGE_IDS.add(mid)
        except Exception as exc:
            print(f"[*] [Poller TikTok] Error sementara: {exc}")
        await asyncio.sleep(CONFIG["poll_interval_sec"])


# ==============================================================================
# LOCAL HTTP SERVER (:8768)
# ==============================================================================
class QuietThreadingHTTPServer(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address) -> None:
        _, exc, _ = sys.exc_info()
        if isinstance(exc, (ConnectionAbortedError, ConnectionResetError, BrokenPipeError)):
            return
        if isinstance(exc, OSError) and getattr(exc, "winerror", None) in (10053, 10054):
            return
        super().handle_error(request, client_address)


async def run_daemon() -> None:
    sys.stdout = _StdoutLogTee(sys.stdout)  # type: ignore[assignment]
    main_loop = asyncio.get_running_loop()

    class TikTokScoutHandler(BaseHTTPRequestHandler):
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
                        "worker": "tiktok_scout",
                        "cdp_port": CONFIG["cdp_port"],
                        "cdp_engine": CDP_ENGINE,
                        "token_configured": _has_service_token_configured(),
                        "headless_mode": HEADLESS_MODE,
                        "browser_state": BROWSER_STATE,
                        "browser_mode": "hidden_native_running" if BROWSER_STATE == "headless_running" else BROWSER_STATE,
                        "active_job": ACTIVE_JOB,
                        "needs_manual_action": NEEDS_MANUAL_ACTION,
                        "manual_reason": MANUAL_REASON,
                    },
                )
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
                    self._send_json(404, {"ok": False, "error": "Chrome TikTokScout sedang tidur/mati."})
                    return
                fut = asyncio.run_coroutine_threadsafe(capture_tiktok_screenshot(), main_loop)
                try:
                    png = fut.result(timeout=18)
                except Exception as exc:
                    self._send_json(500, {"ok": False, "error": str(exc)})
                    return
                if not png:
                    self._send_json(404, {"ok": False, "error": "Screenshot TikTokScout tidak tersedia."})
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
            global STOP_REQUESTED, STOP_CUTOFF_TS, NEEDS_MANUAL_ACTION, MANUAL_REASON, ACTIVE_JOB, LAST_ACTIVITY_TS
            route = urlparse(self.path).path.rstrip("/")
            length = int(self.headers.get("Content-Length", 0))
            raw_body = self.rfile.read(length).decode("utf-8") if length else "{}"
            try:
                body = json.loads(raw_body) if raw_body.strip() else {}
            except json.JSONDecodeError:
                self._send_json(400, {"error": "Invalid JSON"})
                return

            if route == "/stop-all":
                trigger_emergency_stop_tiktok("HTTP POST /stop-all")
                self._send_json(200, {"ok": True, "stopped": True, "worker": "tiktok_scout", "job_generation": JOB_GENERATION})
            elif route == "/show-browser":
                try:
                    if is_port_open("127.0.0.1", CONFIG["cdp_port"]):
                        set_tiktok_chrome_window_visibility(True)
                    else:
                        ensure_tiktok_chrome_running(force_visible=True)
                    self._send_json(200, {"ok": True, "browser_state": BROWSER_STATE})
                except Exception as exc:
                    self._send_json(500, {"ok": False, "error": str(exc)})
            elif route == "/hide-browser":
                NEEDS_MANUAL_ACTION = False
                MANUAL_REASON = ""
                if is_port_open("127.0.0.1", CONFIG["cdp_port"]):
                    set_tiktok_chrome_window_visibility(False)
                self._send_json(200, {"ok": True, "browser_state": BROWSER_STATE, "needs_manual_action": False})
            elif route == "/discover-trend":
                STOP_REQUESTED = False
                LAST_ACTIVITY_TS = time.time()
                kw = str(body.get("keyword") or "").strip()
                video_urls = body.get("video_urls") if isinstance(body.get("video_urls"), list) else []
                if not kw and not video_urls:
                    self._send_json(400, {"error": "keyword atau video_urls wajib diisi"})
                    return
                item = {
                    "keyword": kw,
                    "product_category": str(body.get("product_category") or "").strip().lower(),
                    "max_videos": int(body.get("max_videos") or 2),
                    "task_id": str(body.get("task_id") or "general").strip() or "general",
                    "video_urls": video_urls,
                }
                if BATCH_QUEUE is not None:
                    main_loop.call_soon_threadsafe(BATCH_QUEUE.put_nowait, item)
                self._send_json(202, {"ok": True, "queued": True, "keyword": kw, "task_id": item["task_id"]})
            elif route == "/analyze-local-video":
                STOP_REQUESTED = False
                LAST_ACTIVITY_TS = time.time()
                v_b64 = str(body.get("video_base64") or "").strip()
                if not v_b64:
                    self._send_json(400, {"ok": False, "error": "video_base64 wajib diisi"})
                    return
                fut = asyncio.run_coroutine_threadsafe(
                    run_analyze_local_video(
                        filename=str(body.get("filename") or "local.mp4"),
                        video_base64=v_b64,
                        keyword=str(body.get("keyword") or ""),
                        product_category=str(body.get("product_category") or "general"),
                        source_url=str(body.get("source_url") or ""),
                        is_gold=bool(body.get("is_gold", True)),
                    ),
                    main_loop,
                )
                ACTIVE_FUTURES.add(fut)
                fut.add_done_callback(lambda f: ACTIVE_FUTURES.discard(f))
                try:
                    res = fut.result(timeout=240)
                    self._send_json(200 if res.get("ok") else 500, res)
                except Exception as exc:
                    self._send_json(500, {"ok": False, "error": str(exc)})
            elif route == "/batch-scout":
                STOP_REQUESTED = False
                LAST_ACTIVITY_TS = time.time()
                presets = body.get("presets") if isinstance(body.get("presets"), list) else []
                if not presets:
                    self._send_json(400, {"error": "presets array wajib diisi"})
                    return
                queued = 0
                for p in presets:
                    if not isinstance(p, dict) or not str(p.get("keyword") or "").strip():
                        continue
                    item = {
                        "keyword": str(p.get("keyword") or "").strip(),
                        "product_category": str(p.get("product_category") or "").strip().lower(),
                        "max_videos": int(p.get("max_videos") or 2),
                        "task_id": str(p.get("task_id") or body.get("task_id") or "general").strip() or "general",
                    }
                    if BATCH_QUEUE is not None:
                        main_loop.call_soon_threadsafe(BATCH_QUEUE.put_nowait, item)
                        queued += 1
                self._send_json(202, {"ok": True, "queued": queued})
            else:
                self._send_json(404, {"error": "Not found"})

    server = QuietThreadingHTTPServer((CONFIG["local_host"], CONFIG["local_port"]), TikTokScoutHandler)
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    print(f"[*] Muse Creative Lab TikTok Scout Bridge aktif di http://{CONFIG['local_host']}:{CONFIG['local_port']}")
    print(f"[*] CDP Engine: {CDP_ENGINE} | Headless: {HEADLESS_MODE} | Profile: {CONFIG['chrome_profile_dir']} (:{CONFIG['cdp_port']})")

    await asyncio.gather(
        batch_queue_worker(),
        supabase_tiktok_poller(),
        idle_tiktok_chrome_reaper(),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Muse Creative Lab TikTok Scout Worker (:8768)")
    parser.add_argument("--mode", default="daemon", choices=["daemon"])
    parser.parse_args()
    asyncio.run(run_daemon())
