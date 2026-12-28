import argparse
import asyncio
import json
import os
import queue
import random
import re
import socket
import subprocess
import sys
import threading
import time
from collections import deque
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.error import HTTPError
from urllib.parse import quote_plus, urlparse
from urllib.request import Request, urlopen

from scrapling.fetchers import AsyncRemoteSession


# ==============================================================================
# KONFIGURASI MUSE CREATIVE LAB & SUPABASE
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
    # Konfigurasi Chrome CDP khusus profil ShopeeScout (Windows)
    "chrome_exe": os.getenv("CHROME_EXE_PATH", r"C:\Program Files\Google\Chrome\Application\chrome.exe"),
    "chrome_profile_dir": os.getenv("SHOPEE_PROFILE_DIR", r"C:\ShopeeScout"),
    "cdp_port": int(os.getenv("SHOPEE_CDP_PORT", "9222")),
    # Local HTTP Bridge untuk dipanggil langsung dari Web App Muse Creative Lab
    "local_host": "127.0.0.1",
    "local_port": 8765,
    "poll_interval_sec": 6,
    # Google Drive lokal untuk aset & proyek Muse Creative Lab
    "drive_root": Path(os.getenv("MUSE_DRIVE_ROOT", r"G:\My Drive\Muse-Creative-Lab")),
}
CONFIG["projects_root"] = CONFIG["drive_root"] / "Projects"
CONFIG["char_assets_dir"] = CONFIG["drive_root"] / "Assets" / "Character-Set"
CONFIG["env_assets_dir"] = CONFIG["drive_root"] / "Assets" / "Environment-Set"


def sanitize_task_folder(task_id: str | None) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9._-]+", "-", (task_id or "").strip()).strip("-")
    return cleaned or f"PROJECT-{datetime.now().strftime('%Y%m%d-%H%M%S')}"


def list_drive_asset_stocks() -> dict[str, list[str]]:
    """Membaca daftar file stok Character-Set & Environment-Set dari Google Drive lokal."""
    exts = {".png", ".jpg", ".jpeg", ".webp"}
    result: dict[str, list[str]] = {"character_set": [], "environment_set": []}
    for key, folder in (("character_set", CONFIG["char_assets_dir"]), ("environment_set", CONFIG["env_assets_dir"])):
        try:
            folder.mkdir(parents=True, exist_ok=True)
            result[key] = sorted(
                p.name for p in folder.iterdir() if p.is_file() and p.suffix.lower() in exts
            )
        except Exception as exc:
            print(f"[!] Gagal membaca stok aset {folder}: {exc}")
    return result


def download_product_raw_image(image_url: str, dest_path: Path) -> bool:
    if not image_url or not image_url.startswith("http"):
        return False
    try:
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        req = Request(image_url, headers={"User-Agent": "Mozilla/5.0"})
        with urlopen(req, timeout=25) as resp:
            data = resp.read()
        if data and len(data) > 2000:
            dest_path.write_bytes(data)
            print(f"[+] Foto utama produk disimpan ke: {dest_path}")
            return True
    except Exception as exc:
        print(f"[!] Gagal unduh foto utama produk ({image_url}): {exc}")
    return False

SELECTORS = {
    "login_form": 'input[name="loginKey"], form input[type="password"], [class*="login"]',
    "captcha_wall": '[id*="captcha"], [class*="captcha"], [class*="verify"], iframe[src*="captcha"]',
    "sort_terlaris": (
        '//div[contains(@class, "shopee-sort-by-options")]//div[contains(text(), "Terlaris")]'
        ' | //button[contains(text(), "Terlaris")]'
    ),
    "product_cards": '[data-sqe="item"], .shopee-search-item-result__item',
}

DETECTED_MESSAGE_SCHEMA: dict[str, str] = {
    "id_col": "id",
    "content_col": "content",
    "sender_col": "sender",
    "has_role": "false",
    "has_task_id": "true",
}


# ==============================================================================
# MANAJEMEN CHROME CDP (ON-DEMAND HEADLESS + AUTO-CLOSE IDLE + LIVE MONITORING)
# ==============================================================================
HEADLESS_MODE = os.getenv("HEADLESS_MODE", "false").strip().lower() in ("1", "true", "yes")
IDLE_CLOSE_SEC = int(os.getenv("SCOUT_IDLE_CLOSE_SEC", "300"))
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
    elif txt.startswith("[+]"):
        lvl = "info"
    entry = {
        "ts": datetime.now(timezone.utc).isoformat(),
        "worker": "shopee_scout",
        "role": "ShopeeScout",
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


def close_chrome_cdp(reason: str = "idle") -> None:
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
            f"Where-Object {{ $_.CommandLine -like '*--remote-debugging-port={port}*' -or $_.CommandLine -like '*ShopeeScout*' }} | "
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
    print(f"[*] Chrome ShopeeScout CDP :{port} ditutup ({reason}).")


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


def _find_shopee_chrome_pids() -> set[int]:
    port = CONFIG["cdp_port"]
    pids: set[int] = set()
    if CHROME_PROC is not None and CHROME_PROC.poll() is None:
        pids.add(int(CHROME_PROC.pid))
    try:
        ps_cmd = (
            f"Get-CimInstance Win32_Process -Filter \"Name='chrome.exe' OR Name='msedge.exe'\" | "
            f"Where-Object {{ $_.CommandLine -like '*--remote-debugging-port={port}*' -or $_.CommandLine -like '*ShopeeScout*' }} | "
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


def _find_shopee_chrome_hwnds(wait_sec: float = 0.0) -> list[int]:
    """Cari HWND jendela utama Chrome_WidgetWin_1 khusus milik PID profil C:\\ShopeeScout (:9222)."""
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    deadline = time.time() + max(0.0, float(wait_sec))

    while True:
        pids = _find_shopee_chrome_pids()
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


def hide_shopee_window_completely(hwnd: int, keep_rendered: bool = False) -> None:
    """Hilangkan jendela Chrome ShopeeScout dari desktop, Alt+Tab, dan Windows Taskbar secara bersih."""
    user32, get_long, set_long = _get_win32_style_funcs()
    GWL_EXSTYLE = -20
    WS_EX_TOOLWINDOW = 0x00000080
    WS_EX_APPWINDOW = 0x00040000
    SW_HIDE = 0
    SW_SHOWNOACTIVATE = 4
    SWP_FLAGS = 0x0020 | 0x0010 | 0x0004  # SWP_FRAMECHANGED | SWP_NOACTIVATE | SWP_NOZORDER

    # a) Wajib SW_HIDE dulu agar Windows Explorer langsung menghapus ikon taskbar
    user32.ShowWindow(hwnd, SW_HIDE)
    # b) Ubah GWL_EXSTYLE ke WS_EX_TOOLWINDOW (hapus WS_EX_APPWINDOW)
    ex_style = int(get_long(hwnd, GWL_EXSTYLE))
    new_style = (ex_style | WS_EX_TOOLWINDOW) & ~WS_EX_APPWINDOW
    set_long(hwnd, GWL_EXSTYLE, new_style)
    # c) Pindahkan off-screen & terapkan frame change
    user32.SetWindowPos(hwnd, 0, -32000, -32000, 1366, 900, SWP_FLAGS)
    # d) Jika ada job scraping aktif, tampilkan off-screen tanpa aktivasi agar Chromium tidak throttle DOM
    if keep_rendered:
        user32.ShowWindow(hwnd, SW_SHOWNOACTIVATE)


def show_shopee_window_normally(hwnd: int) -> None:
    """Kembalikan jendela Chrome ShopeeScout ke style normal + tampilkan di layar (120,80) tanpa kill proses."""
    user32, get_long, set_long = _get_win32_style_funcs()
    GWL_EXSTYLE = -20
    WS_EX_TOOLWINDOW = 0x00000080
    WS_EX_APPWINDOW = 0x00040000
    SW_HIDE = 0
    SW_RESTORE = 9
    SWP_FLAGS = 0x0020 | 0x0004  # SWP_FRAMECHANGED | SWP_NOZORDER

    # a) SW_HIDE sesaat untuk refresh taskbar icon
    user32.ShowWindow(hwnd, SW_HIDE)
    # b) Kembalikan WS_EX_APPWINDOW & hapus WS_EX_TOOLWINDOW
    ex_style = int(get_long(hwnd, GWL_EXSTYLE))
    new_style = (ex_style | WS_EX_APPWINDOW) & ~WS_EX_TOOLWINDOW
    set_long(hwnd, GWL_EXSTYLE, new_style)
    # c) Pindahkan ke posisi normal di layar
    user32.SetWindowPos(hwnd, 0, 120, 80, 1280, 820, SWP_FLAGS)
    # d) Restore & bawa ke depan
    user32.ShowWindow(hwnd, SW_RESTORE)
    try:
        user32.SetForegroundWindow(hwnd)
    except Exception:
        pass


def set_shopee_chrome_window_visibility(show: bool, wait_sec: float = 0.0) -> bool:
    """Tampilkan atau sembunyikan total (desktop + Alt+Tab + taskbar) jendela Chrome ShopeeScout tanpa kill proses."""
    global BROWSER_STATE
    try:
        matched_hwnds = _find_shopee_chrome_hwnds(wait_sec=wait_sec)
        if not matched_hwnds:
            return False

        keep_rendered = ACTIVE_JOB is not None
        for hwnd in matched_hwnds:
            if show:
                show_shopee_window_normally(hwnd)
            else:
                hide_shopee_window_completely(hwnd, keep_rendered=keep_rendered)

        BROWSER_STATE = "visible_manual" if show else "headless_running"
        print(
            f"[*] Jendela Chrome ShopeeScout {'ditampilkan normal (120,80)' if show else 'disembunyikan total dari taskbar & Alt+Tab'} "
            f"({len(matched_hwnds)} hwnd, tanpa menutup proses)."
        )
        return True
    except Exception as exc:
        print(f"[!] Gagal ubah visibilitas jendela Chrome ShopeeScout: {exc}")
        return False


def ensure_chrome_cdp_running(force_visible: bool | None = None) -> str:
    """
    Memastikan Chrome dengan profil C:\\ShopeeScout berjalan di port 9222.
    Khusus Shopee: gunakan Stealth Off-Screen Native Chrome (non-headless) agar tidak diblokir verify/traffic/error.
    """
    global BROWSER_STATE, LAST_ACTIVITY_TS, CHROME_PROC
    port = CONFIG["cdp_port"]
    cdp_url = f"http://127.0.0.1:{port}"
    use_offscreen = (not force_visible) if force_visible is not None else HEADLESS_MODE
    desired_state = "headless_running" if use_offscreen else "visible_manual"
    LAST_ACTIVITY_TS = time.time()

    if is_port_open("127.0.0.1", port):
        if force_visible is True:
            set_shopee_chrome_window_visibility(True)
        elif force_visible is False:
            set_shopee_chrome_window_visibility(False)
        elif BROWSER_STATE == "stopped":
            BROWSER_STATE = desired_state
        print(f"[*] Port {port} sudah aktif (terhubung ke Chrome yang sudah terbuka).")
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
        "--disable-blink-features=AutomationControlled",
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
    args.append("https://shopee.co.id")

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
                set_shopee_chrome_window_visibility(False, wait_sec=8.0)
            return cdp_url
        time.sleep(0.5)

    raise RuntimeError(f"Gagal membuka Chrome CDP di port {port}. Pastikan tidak ada proses Chrome terkunci.")


async def capture_scout_screenshot() -> bytes | None:
    """Ambil screenshot tab aktif ShopeeScout TANPA navigasi (tidak memutus job yang sedang berjalan)."""
    port = CONFIG["cdp_port"]
    if not is_port_open("127.0.0.1", port):
        return None
    cdp_url = f"http://127.0.0.1:{port}"
    shot: bytes | None = None
    pw = None
    browser = None
    try:
        try:
            from patchright.async_api import async_playwright as _shot_pw_factory  # type: ignore
        except ImportError:
            from playwright.async_api import async_playwright as _shot_pw_factory  # type: ignore
        pw = await _shot_pw_factory().start()
        browser = await pw.chromium.connect_over_cdp(cdp_url)
        pages = [pg for ctx in browser.contexts for pg in ctx.pages]
        if pages:
            shot = await pages[-1].screenshot(type="png", full_page=False, timeout=8000)
    except Exception as exc:
        print(f"[!] Gagal ambil screenshot ShopeeScout: {exc}")
    finally:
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
    return shot


async def idle_chrome_reaper() -> None:
    """Tutup Chrome headless ShopeeScout jika idle > 5 menit dan tidak butuh aksi manual."""
    while True:
        await asyncio.sleep(30)
        if (
            BROWSER_STATE == "headless_running"
            and ACTIVE_JOB is None
            and not NEEDS_MANUAL_ACTION
            and LAST_ACTIVITY_TS > 0
            and (time.time() - LAST_ACTIVITY_TS) > IDLE_CLOSE_SEC
        ):
            close_chrome_cdp(f"idle > {IDLE_CLOSE_SEC // 60} menit")


# ==============================================================================
# KONEKTOR SUPABASE (EDGE FUNCTION BRIDGE & AUTO-SCHEMA MESSAGES)
# ==============================================================================
def supabase_request_ex(
    path: str,
    method: str = "GET",
    payload: dict[str, Any] | None = None,
    extra_headers: dict[str, str] | None = None,
) -> tuple[Any, int, float]:
    if not CONFIG["supabase_key"]:
        print("[!] SUPABASE_SERVICE_ROLE_KEY / SUPABASE_ANON_KEY belum di-set. Melewati sync Supabase.")
        return None, 0, 0.0

    url = f"{CONFIG['supabase_url']}{path}"
    key = CONFIG["supabase_key"]
    headers = {
        "Content-Type": "application/json",
        "apikey": key,
    }
    if not (path.startswith("/rest/v1/") and key.startswith("sb_secret_")):
        headers["Authorization"] = f"Bearer {key}"
    if extra_headers:
        headers.update(extra_headers)

    data_bytes = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
    req = Request(url, data=data_bytes, headers=headers, method=method)

    try:
        with urlopen(req, timeout=30) as resp:
            raw = resp.read().decode("utf-8")
            parsed = json.loads(raw) if raw else {"status": resp.status}
            return parsed, int(resp.status or 200), 0.0
    except HTTPError as http_err:
        err_body = http_err.read().decode("utf-8", errors="replace")
        retry_after = 0.0
        try:
            ra_hdr = http_err.headers.get("Retry-After") if http_err.headers else None
            if ra_hdr:
                retry_after = float(ra_hdr)
        except Exception:
            retry_after = 0.0
        print(f"[!] Supabase HTTP {http_err.code} ({method} {path}): {err_body}")
        return None, int(http_err.code or 500), retry_after
    except Exception as exc:
        print(f"[!] Supabase request error ({method} {path}): {exc}")
        return None, 0, 0.0


def supabase_request(
    path: str,
    method: str = "GET",
    payload: dict[str, Any] | None = None,
    extra_headers: dict[str, str] | None = None,
) -> Any:
    data, _, _ = supabase_request_ex(path, method=method, payload=payload, extra_headers=extra_headers)
    return data


def is_global_hibernation_paused() -> bool:
    """Cek saklar hibernasi global (public.app_settings, key = agent_hibernation)."""
    rows, status, _ = supabase_request_ex(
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


def detect_message_columns(sample_row: dict[str, Any]) -> None:
    """Menyesuaikan nama kolom secara otomatis berdasarkan baris aktual dari tabel messages."""
    keys = set(sample_row.keys())
    for candidate in ("id", "message_id", "uuid"):
        if candidate in keys:
            DETECTED_MESSAGE_SCHEMA["id_col"] = candidate
            break
    for candidate in ("content", "message", "text", "body"):
        if candidate in keys:
            DETECTED_MESSAGE_SCHEMA["content_col"] = candidate
            break
    for candidate in ("sender", "agent", "agent_name", "from_agent", "role"):
        if candidate in keys:
            DETECTED_MESSAGE_SCHEMA["sender_col"] = candidate
            break
    DETECTED_MESSAGE_SCHEMA["has_role"] = "true" if "role" in keys else "false"
    DETECTED_MESSAGE_SCHEMA["has_task_id"] = "true" if "task_id" in keys else "false"


def dispatch_to_muse_bridge(
    sender_agent: str,
    target_agent: str,
    task_id: str | None,
    event_type: str,
    summary_text: str,
    structured_data: dict[str, Any],
) -> None:
    """
    Mengirim hasil scraping ke Edge Function 'bridge' Muse Creative Lab,
    dengan fallback otomatis ke tabel REST 'messages' sesuai kolom yang terdeteksi.
    """
    bridge_payload = {
        "action": "agent_message",
        "event_type": event_type,
        "task_id": task_id,
        "sender": sender_agent,
        "recipient": target_agent,
        "content": summary_text,
        "metadata": structured_data,
        "timestamp": datetime.now().isoformat(),
    }

    res = supabase_request(CONFIG["bridge_function"], method="POST", payload=bridge_payload)
    if res is not None:
        print(f"[+] Terkirim ke Muse Bridge ({sender_agent} -> {target_agent} | {event_type})")
        return

    content_col = DETECTED_MESSAGE_SCHEMA["content_col"]
    sender_col = DETECTED_MESSAGE_SCHEMA["sender_col"]
    tag_prefix = f"[{event_type}] " if event_type and f"[{event_type}]" not in summary_text else ""
    body_fallback = f"{tag_prefix}{summary_text}".strip()
    if structured_data:
        body_fallback = f"{body_fallback}\n\n```json\n{json.dumps(structured_data, ensure_ascii=False)}\n```"
    message_row: dict[str, Any] = {
        sender_col: sender_agent,
        "recipient": target_agent,
        content_col: body_fallback,
        "metadata": structured_data,
    }
    if DETECTED_MESSAGE_SCHEMA["has_role"] == "true" and sender_col != "role":
        message_row["role"] = sender_agent
    if DETECTED_MESSAGE_SCHEMA["has_task_id"] == "true" and task_id:
        message_row["task_id"] = task_id

    supabase_request(
        "/rest/v1/messages",
        method="POST",
        payload=message_row,
        extra_headers={"Prefer": "return=representation"},
    )


def normalize_origin_room_task_id(raw_task_id: Any, preserve_general: bool = False) -> str:
    """Jika preserve_general=True (Mode Opsi A), task_id kosong/null/'general' dipertahankan sebagai 'general'."""
    val = str(raw_task_id or "").strip()
    if not val or val.lower() in ("null", "none", "general") or val.startswith("--"):
        if preserve_general or val.lower() == "general":
            return "general"
        return f"PROJECT-{datetime.now().strftime('%Y%m%d-%H%M%S')}"
    return val


def parse_iso_utc(ts_str: str) -> datetime | None:
    s = (ts_str or "").strip()
    if not s:
        return None
    try:
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except Exception:
        return None


def report_scout_error_to_room(keyword: str, room_task_id: str, err_detail: str) -> None:
    """Kirim pesan error terstruktur beserta langkah perbaikan ke ruang asal (#general atau #PROJECT-...)."""
    low = (err_detail or "").lower()
    if any(k in low for k in ("login", "verifikasi", "captcha", "batas waktu tunggu login")):
        diagnosis = "Chrome ShopeeScout tertahan di halaman Login / Verifikasi CAPTCHA Shopee."
        fix_steps = (
            "1. Buka jendela Chrome profil C:\\ShopeeScout (port 9222).\n"
            "2. Selesaikan login atau puzzle verifikasi Shopee secara manual sampai halaman produk terbuka.\n"
            f"3. Kirim ulang perintah [CEK-SHOPEE: {keyword}]."
        )
    elif any(k in low for k in ("port 9222", "cdp", "gagal membuka chrome", "connection refused")):
        diagnosis = "Browser Chrome ShopeeScout (CDP port 9222) belum aktif atau terkunci."
        fix_steps = (
            "1. Jalankan ulang mulai-semua-worker.bat dari Windows Explorer.\n"
            "2. Pastikan jendela Chrome ShopeeScout terbuka normal.\n"
            f"3. Kirim ulang perintah [CEK-SHOPEE: {keyword}]."
        )
    else:
        diagnosis = f"Pencarian Shopee untuk '{keyword}' gagal atau tidak menemukan kartu produk ({err_detail})."
        fix_steps = (
            "1. Cek tab Chrome ShopeeScout (pastikan Shopee sudah login, koneksi stabil, dan halaman tidak terkena CAPTCHA).\n"
            f"2. Ulangi perintah [CEK-SHOPEE: {keyword}] dengan kata kunci yang lebih spesifik."
        )

    msg = (
        f"[SHOPEE_SCOUT_ERROR] Gagal memproses cek Shopee untuk keyword '{keyword}'.\n"
        f"Penyebab: {diagnosis}\n"
        f"Langkah Perbaikan:\n{fix_steps}"
    )
    dispatch_to_muse_bridge(
        sender_agent="Scout",
        target_agent="semua",
        task_id=room_task_id,
        event_type="SHOPEE_SCOUT_ERROR",
        summary_text=msg,
        structured_data={
            "stage": "SCOUT_ERROR",
            "task_id": room_task_id,
            "keyword": keyword,
            "error": err_detail,
            "failed_at": datetime.now().isoformat(),
        },
    )


# ==============================================================================
# INSPEKSI DOM & BACKGROUND API CAPTURE (SCRAPLING)
# ==============================================================================
async def inspect_and_wait_human_check(page, timeout_sec: int = 120) -> None:
    """Mendeteksi form login atau CAPTCHA Shopee dan menunggu penyelesaian manual di Chrome."""
    await page.wait_for_timeout(1800)
    current_url = page.url.lower()

    has_login = "/buyer/login" in current_url or await page.locator(SELECTORS["login_form"]).count() > 0
    has_captcha = "/verify/" in current_url or await page.locator(SELECTORS["captcha_wall"]).count() > 0

    if has_login or has_captcha:
        global NEEDS_MANUAL_ACTION, MANUAL_REASON
        status = "Form Login" if has_login else "Verifikasi / CAPTCHA"
        NEEDS_MANUAL_ACTION = True
        MANUAL_REASON = "Login / CAPTCHA Shopee terdeteksi"
        print(f"\n[!] Terdeteksi {status} pada: {page.url}")
        print("[!] Selesaikan secara manual di jendela Chrome profil ShopeeScout...")

        elapsed = 0
        while elapsed < timeout_sec:
            await page.wait_for_timeout(2000)
            elapsed += 2
            url_now = page.url.lower()
            still_login = "/buyer/login" in url_now or await page.locator(SELECTORS["login_form"]).count() > 0
            still_captcha = "/verify/" in url_now or await page.locator(SELECTORS["captcha_wall"]).count() > 0

            if not still_login and not still_captcha:
                NEEDS_MANUAL_ACTION = False
                MANUAL_REASON = ""
                print("[+] Login/verifikasi selesai! Melanjutkan pipeline...\n")
                await page.wait_for_timeout(1500)
                return

        raise TimeoutError("Batas waktu tunggu login/verifikasi Shopee terlampaui.")


async def auto_scroll(page, steps: int = 5, delay_ms: int = 850) -> None:
    for _ in range(steps):
        await page.evaluate("window.scrollBy(0, window.innerHeight * 0.85)")
        await page.wait_for_timeout(delay_ms)


def extract_ids_from_url(product_url: str) -> tuple[int | None, int | None]:
    match = re.search(r"-i\.(\d+)\.(\d+)", product_url)
    if match:
        return int(match.group(1)), int(match.group(2))
    return None, None


RECENT_DISCOVER_JOBS: dict[str, float] = {}
RECENT_KEYWORD_COOLDOWN: dict[str, float] = {}
IN_FLIGHT_KEYWORDS: set[str] = set()


DISCOVER_COOLDOWN_SEC = 300  # 5 menit cooldown per pasangan (task_id, keyword)
PENDING_QA_ENRICH_QUEUE: dict[str, dict[str, Any]] = {}


def parse_sold_text(text: str) -> int:
    if not text:
        return 0
    s = re.sub(r"\s+", " ", text.lower()).strip()
    # Tangkap format "10RB+ terjual", "1,5RB+ terjual", "500+ terjual", "100+ terjual"
    m = re.search(r"(\d+(?:[.,]\d+)?)\s*(rb|k|jt|m)?\s*\+?\s*(?:terjual|sold)", s)
    if not m:
        m = re.search(r"(\d+(?:[.,]\d+)?)\s*(rb|k|jt|m)\+?", s)
    if not m:
        return 0
    raw_num = m.group(1)
    unit = m.group(2) or ""
    if unit:
        val = float(raw_num.replace(",", "."))
        if unit in ("rb", "k"):
            val *= 1000
        elif unit in ("jt", "m"):
            val *= 1000000
        return int(round(val))
    digits = re.sub(r"[^\d]", "", raw_num)
    return int(digits) if digits else 0


def parse_price_text(text: str) -> int:
    """Parse harga Indonesia: Rp35.000, Rp 35.000, rentang Rp35.000 - Rp55.000 (ambil terendah), Rp35rb / Rp35,5rb."""
    if not text:
        return 0
    s = re.sub(r"\s+", " ", text).strip()
    # Rentang harga: ambil bagian kiri/awal
    if "-" in s:
        left = s.split("-", 1)[0].strip()
        if re.search(r"\d", left):
            s = left

    # Format singkatan: Rp35rb / Rp 35,5rb / Rp35k
    m_rb = re.search(r"(?:rp\.?\s*)?(\d+(?:[.,]\d+)?)\s*(rb|k|jt|m)\b", s, flags=re.IGNORECASE)
    if m_rb:
        val = float(m_rb.group(1).replace(",", "."))
        unit = m_rb.group(2).lower()
        mult = 1000 if unit in ("rb", "k") else 1000000
        res = int(round(val * mult))
        return res if res >= 500 else 0

    # Format Rupiah standar: Rp35.000 / Rp 125.500
    m_rp = re.search(r"(?:rp\.?\s*)(\d{1,3}(?:[.,]\d{3})+|\d{3,8})", s, flags=re.IGNORECASE)
    if m_rp:
        digits = re.sub(r"[^\d]", "", m_rp.group(1))
        val = int(digits) if digits else 0
        return val if val >= 500 else 0

    # Fallback angka murni bila string berasal dari elemen harga
    m_num = re.search(r"\b(\d{1,3}(?:\.\d{3})+|\d{4,8})\b", s)
    if m_num:
        digits = re.sub(r"[^\d]", "", m_num.group(1))
        val = int(digits) if digits else 0
        return val if val >= 500 else 0
    return 0


def extract_valid_qa_approved_payload(content: str) -> dict[str, Any] | None:
    """Validasi ketat [QA_APPROVED_PRODUCTS]: harus ada JSON valid dengan array approved_products non-kosong."""
    if "[QA_APPROVED_PRODUCTS]" not in (content or "").upper():
        return None
    candidates: list[str] = []
    fenced = re.search(r"```json\s*([\s\S]*?)```", content, flags=re.IGNORECASE)
    if fenced and fenced.group(1):
        candidates.append(fenced.group(1).strip())
    tag_idx = content.upper().find("[QA_APPROVED_PRODUCTS]")
    region = content[tag_idx:] if tag_idx >= 0 else content
    b0 = region.find("{")
    b1 = region.rfind("}")
    if b0 >= 0 and b1 > b0:
        candidates.append(region[b0 : b1 + 1])

    for raw_j in candidates:
        try:
            parsed = json.loads(raw_j)
            if isinstance(parsed, dict) and isinstance(parsed.get("approved_products"), list) and len(parsed["approved_products"]) > 0:
                return parsed
        except Exception:
            continue
    return None


def parse_search_network(captured_responses: list[tuple[str, str]], limit: int) -> list[dict[str, Any]]:
    products: list[dict[str, Any]] = []
    seen_ids: set[int] = set()

    for url, body in captured_responses:
        if ("search_items" not in url and "search_prefills" not in url) or not body:
            continue

        try:
            payload = json.loads(body) if isinstance(body, str) else body
        except (json.JSONDecodeError, TypeError):
            continue

        for entry in payload.get("items") or (payload.get("data") or {}).get("items") or []:
            item = entry.get("item_basic") or entry.get("item_card_full") or entry
            if not isinstance(item, dict):
                continue
            item_id = item.get("itemid") or entry.get("itemid")
            shop_id = item.get("shopid") or entry.get("shopid")
            if not item_id or item_id in seen_ids:
                continue

            seen_ids.add(item_id)
            raw_price = (
                item.get("price_min")
                or item.get("price")
                or (item.get("item_card_display_price") or {}).get("price")
                or 0
            )
            price_idr = int(raw_price // 100000) if raw_price and int(raw_price) >= 100000 else int(raw_price or 0)
            name = (item.get("name") or item.get("display_name") or "").strip()
            slug = re.sub(r"[^a-zA-Z0-9]+", "-", name).strip("-")
            image_hash = item.get("image") or ""
            sold_obj = item.get("item_card_display_sold_count") or {}
            hist_sold = (
                item.get("historical_sold")
                or item.get("global_sold_count")
                or sold_obj.get("historical_sold_count")
                or item.get("sold")
                or 0
            )
            month_sold = item.get("sold") or sold_obj.get("monthly_sold_count") or 0
            rating_val = (item.get("item_rating") or {}).get("rating_star") or 0

            products.append({
                "item_id": int(item_id),
                "shop_id": int(shop_id or 0),
                "name": name,
                "price_idr": price_idr if price_idr >= 500 else 0,
                "historical_sold": int(hist_sold or 0),
                "monthly_sold": int(month_sold or 0),
                "rating": round(float(rating_val or 0), 2),
                "shop_location": item.get("shop_location") or "",
                "is_official_shop": bool(item.get("is_official_shop", False)),
                "product_url": f"https://shopee.co.id/{slug}-i.{shop_id}.{item_id}",
                "thumbnail_url": f"https://down-id.img.susercontent.com/file/{image_hash}" if image_hash else "",
                "_price_source": "API" if price_idr >= 500 else "",
            })

            if len(products) >= limit:
                return products

    return products


async def extract_search_dom(page, limit: int) -> tuple[list[dict[str, Any]], str]:
    """Fallback & pelengkap dari DOM kartu produk Shopee dengan ekstraksi harga aktif & terjual yang kuat."""
    raw_res = await page.evaluate(
        """(maxCount) => {
            const links = Array.from(document.querySelectorAll('a[href*="-i."]'));
            const out = [];
            const seen = new Set();
            let firstCardSample = '';

            const BADGE_RE = /(diskon|cashback|voucher|min\\.?\\s*blj|off|gratis\\s*ongkir|hemat|potongan|koin|bonus)/i;

            function isStrikethrough(el) {
                let cur = el;
                while (cur && cur !== document.body) {
                    const tag = (cur.tagName || '').toLowerCase();
                    if (tag === 'del' || tag === 's' || tag === 'strike') return true;
                    const st = window.getComputedStyle(cur);
                    if (st && ((st.textDecorationLine || '').includes('line-through') || (st.textDecoration || '').includes('line-through'))) {
                        return true;
                    }
                    cur = cur.parentElement;
                }
                return false;
            }

            function extractActivePrice(card, nameText) {
                // 1) Cari elemen yang memuat teks "Rp" diikuti angka (termasuk <span>Rp</span><span>35.000</span> dalam 1 parent)
                const nodes = Array.from(card.querySelectorAll('div, span, p'));
                const candidates = [];
                for (const el of nodes) {
                    if (isStrikethrough(el)) continue;
                    const txt = (el.innerText || el.textContent || '').replace(/\\s+/g, ' ').trim();
                    if (!txt || txt.length > 42) continue;
                    if (BADGE_RE.test(txt)) continue;
                    if (nameText && txt === nameText) continue;
                    if (/^rp\\.?\\s*\\d/i.test(txt)) {
                        // Prioritaskan node terdalam (paling sedikit child) yang menggabungkan Rp + angka
                        candidates.push({ txt, depth: el.querySelectorAll('*').length });
                    }
                }
                if (candidates.length) {
                    candidates.sort((a, b) => a.depth - b.depth);
                    return candidates[0].txt;
                }

                // 2) Gabungkan baris berurutan pada card.innerText jika <span>Rp</span> dan <span>35.000</span> terpisah newline
                const lines = (card.innerText || '').split('\\n').map(s => s.trim()).filter(Boolean);
                for (let i = 0; i < lines.length; i++) {
                    const line = lines[i];
                    if (BADGE_RE.test(line)) continue;
                    if (/^rp\\.?$/i.test(line) && i + 1 < lines.length) {
                        const nxt = lines[i + 1];
                        if (/^\\d[\\d.,]*(?:\\s*(?:rb|k|jt))?/i.test(nxt) && !BADGE_RE.test(nxt)) {
                            return 'Rp' + nxt;
                        }
                    }
                    if (/^rp\\.?\\s*\\d/i.test(line)) {
                        return line;
                    }
                }
                return '';
            }

            for (const a of links) {
                const href = a.getAttribute('href') || '';
                const m = href.match(/-i\\.(\\d+)\\.(\\d+)/);
                if (!m) continue;
                const shopId = Number(m[1]);
                const itemId = Number(m[2]);
                if (seen.has(itemId)) continue;
                seen.add(itemId);

                const card = a.closest('li, [data-sqe="item"], .shopee-search-item-result__item') || a.parentElement || a;
                const fullNormText = (card.innerText || '').replace(/\\s+/g, ' ').trim();
                if (!firstCardSample && fullNormText) {
                    firstCardSample = fullNormText.slice(0, 400);
                }
                const textLines = (card.innerText || '')
                    .split('\\n')
                    .map(s => s.trim())
                    .filter(Boolean);

                const img = card.querySelector('img[src*="susercontent"], img[src*="shopee"], img');
                const imgAlt = img ? (img.getAttribute('alt') || '').trim() : '';
                const imgSrc = img ? (img.getAttribute('src') || '') : '';

                let soldText = '';
                let ratingText = '';
                let locationText = '';
                let nameText = imgAlt;

                for (let i = 0; i < textLines.length; i++) {
                    const line = textLines[i];
                    if (!soldText && /terjual/i.test(line)) {
                        soldText = line;
                    } else if (!soldText && /^\\d+(?:[.,]\\d+)?\\s*(?:rb|k|jt)\\+?$/i.test(line) && i + 1 < textLines.length && /terjual/i.test(textLines[i + 1])) {
                        soldText = line + ' ' + textLines[i + 1];
                    } else if (!ratingText && /^[1-5][.,]\\d$/.test(line)) {
                        ratingText = line;
                    } else if (
                        !locationText &&
                        /(kota|kab\\.|jakarta|bandung|surabaya|tangerang|bekasi|semarang|medan|depok|bogor|yogyakarta|solo|malang|batam|makassar|palembang|denpasar|cirebon|sidoarjo)/i.test(line)
                    ) {
                        locationText = line;
                    }
                }
                if (!soldText) {
                    const sm = fullNormText.match(/\\d+(?:[.,]\\d+)?\\s*(?:rb|k|jt)?\\+?\\s*terjual/i);
                    if (sm) soldText = sm[0];
                }

                if (!nameText || nameText.length < 6) {
                    const candidateNames = textLines.filter(l =>
                        l.length >= 10 &&
                        !/^rp/i.test(l) &&
                        !/terjual/i.test(l) &&
                        !/^\\d+%$/.test(l) &&
                        !/^(mall|star|star\\+|cod|gratis ongkir|iklan|ad|voucher)/i.test(l)
                    );
                    nameText = candidateNames[0] || textLines[0] || '';
                }

                const priceText = extractActivePrice(card, nameText);
                const cleanHref = href.startsWith('http') ? href.split('?')[0] : ('https://shopee.co.id' + href.split('?')[0]);
                out.push({
                    item_id: itemId,
                    shop_id: shopId,
                    name: nameText,
                    price_text: priceText,
                    sold_text: soldText,
                    rating_text: ratingText,
                    shop_location: locationText,
                    product_url: cleanHref,
                    thumbnail_url: imgSrc,
                });
                if (out.length >= maxCount) break;
            }
            return { cards: out, firstCardSample };
        }""",
        limit * 2,
    )
    raw_cards = (raw_res or {}).get("cards") or []
    first_sample = str((raw_res or {}).get("firstCardSample") or "")
    parsed: list[dict[str, Any]] = []
    for c in raw_cards:
        rating_str = str(c.get("rating_text") or "").replace(",", ".")
        try:
            rating_num = round(float(rating_str), 2) if rating_str else 0.0
        except ValueError:
            rating_num = 0.0
        p_val = parse_price_text(c.get("price_text") or "")
        parsed.append({
            "item_id": int(c["item_id"]),
            "shop_id": int(c["shop_id"]),
            "name": (c.get("name") or "").strip(),
            "price_idr": p_val,
            "historical_sold": parse_sold_text(c.get("sold_text") or ""),
            "sold_display": _fmt_sold_display(c.get("sold_text")),
            "monthly_sold": 0,
            "rating": rating_num,
            "shop_location": (c.get("shop_location") or "").strip(),
            "is_official_shop": False,
            "product_url": c.get("product_url") or f"https://shopee.co.id/product-i.{c['shop_id']}.{c['item_id']}",
            "thumbnail_url": c.get("thumbnail_url") or "",
            "_price_source": "DOM" if p_val >= 500 else "",
        })
    return parsed[:limit], first_sample


def parse_pdp_network(captured_responses: list[tuple[str, str]], target_item_id: int | None) -> dict[str, Any] | None:
    for url, body in reversed(captured_responses):
        if ("api/v4/pdp/get_pc" not in url and "api/v4/item/get" not in url) or not body:
            continue

        try:
            payload = json.loads(body) if isinstance(body, str) else body
        except (json.JSONDecodeError, TypeError):
            continue

        data = payload.get("data") or payload
        item = data.get("item") or data
        if not isinstance(item, dict) or not item.get("itemid"):
            continue

        if target_item_id and int(item.get("itemid")) != int(target_item_id):
            continue

        tier_variations = []
        for tier in item.get("tier_variations") or []:
            tier_images = tier.get("images") or []
            options = tier.get("options") or []
            opt_list = []
            for idx, opt_name in enumerate(options):
                img_hash = tier_images[idx] if idx < len(tier_images) and tier_images[idx] else ""
                opt_list.append({
                    "label": opt_name,
                    "image_url": f"https://down-id.img.susercontent.com/file/{img_hash}" if img_hash else "",
                })
            tier_variations.append({
                "group_name": tier.get("name", ""),
                "options": opt_list,
            })

        sku_models = []
        for model in item.get("models") or []:
            raw_p = model.get("price", 0)
            p_idr = int(raw_p / 100000) if raw_p and raw_p > 100000 else raw_p
            sku_models.append({
                "model_id": model.get("modelid"),
                "variant_name": model.get("name", ""),
                "price_idr": p_idr,
                "stock": model.get("stock", 0),
            })

        specs = {}
        for attr in data.get("product_specifications") or item.get("attributes") or []:
            if attr.get("name") and attr.get("value"):
                specs[attr["name"]] = attr["value"]

        gallery_urls = [
            f"https://down-id.img.susercontent.com/file/{img_h}"
            for img_h in (item.get("images") or [])
            if img_h
        ]
        variant_urls = []
        seen_v = set()
        for tv in tier_variations:
            for opt in tv.get("options") or []:
                u = (opt.get("image_url") or "").strip()
                if u and u not in seen_v:
                    seen_v.add(u)
                    variant_urls.append(u)

        raw_price = item.get("price", 0)
        price_idr = int(raw_price / 100000) if raw_price and raw_price > 100000 else raw_price

        return {
            "item_id": item.get("itemid"),
            "shop_id": item.get("shopid"),
            "title": (item.get("title") or item.get("name") or "").strip(),
            "brand": item.get("brand") or specs.get("Merek", ""),
            "price_idr": price_idr,
            "historical_sold": item.get("historical_sold", 0),
            "rating": round(float((item.get("item_rating") or {}).get("rating_star") or 0), 2),
            "stock_total": item.get("stock", 0),
            "variations": tier_variations,
            "sku_models": sku_models,
            "specifications": specs,
            "description": (item.get("description") or "").strip(),
            "gallery_images": gallery_urls,
            "variant_images": variant_urls,
        }

    return None


async def progressive_scroll_until_ready(page, target_limit: int) -> None:
    """Progressive Scroll + Conditional Wait hingga kartu produk Shopee ter-render penuh (bukan skeleton)."""
    await page.wait_for_selector('a[href*="-i."]', timeout=15000)
    goal = target_limit + 4

    async def inspect_dom_cards() -> dict[str, Any]:
        return await page.evaluate(
            """() => {
                const links = Array.from(document.querySelectorAll('a[href*="-i."]'));
                const seen = new Set();
                let rendered = 0;
                for (const a of links) {
                    const href = a.getAttribute('href') || '';
                    const m = href.match(/-i\\.(\\d+)\\.(\\d+)/);
                    if (!m) continue;
                    const itemId = m[2];
                    if (seen.has(itemId)) continue;
                    seen.add(itemId);

                    const card = a.closest('li, [data-sqe="item"], .shopee-search-item-result__item') || a;
                    const img = card.querySelector('img');
                    const alt = img ? (img.getAttribute('alt') || '').trim() : '';
                    const txt = (card.innerText || '').trim();
                    const hasRealTitle = alt.length >= 6 || txt.length >= 15;
                    if (hasRealTitle) rendered += 1;
                }
                const scrollY = window.scrollY || window.pageYOffset || 0;
                const innerH = window.innerHeight || 800;
                const docH = Math.max(document.body.scrollHeight || 0, document.documentElement.scrollHeight || 0);
                const atBottom = (scrollY + innerH) >= (docH - 120);
                return { totalUnique: seen.size, rendered, atBottom };
            }"""
        )

    stall_at_bottom = 0
    last_logged = -1
    for _ in range(35):
        state = await inspect_dom_cards()
        rendered = int(state.get("rendered", 0))
        if rendered != last_logged:
            print(f"[Shopee Scout] Terdeteksi {rendered}/{target_limit} kartu produk ter-render di DOM...")
            last_logged = rendered

        if rendered >= goal:
            break

        prev_rendered = rendered
        await page.evaluate("window.scrollBy(0, 800)")

        # Conditional wait: cek tiap 0.25 detik, maks 4 detik per scroll
        grew = False
        for _ in range(16):
            await page.wait_for_timeout(250)
            cur = await inspect_dom_cards()
            cur_rendered = int(cur.get("rendered", 0))
            if cur_rendered > prev_rendered or cur_rendered >= goal:
                grew = True
                state = cur
                break
            state = cur

        if grew:
            stall_at_bottom = 0
            continue

        if state.get("atBottom"):
            stall_at_bottom += 1
            if stall_at_bottom >= 3:
                print(f"[Shopee Scout] Mencapai dasar halaman setelah 3 upaya scroll ({state.get('rendered', 0)}/{target_limit} kartu).")
                break
            # Sedikit scroll-up 200px lalu scroll-down untuk memicu observer lazy-load Shopee
            await page.evaluate("window.scrollBy(0, -200)")
            await page.wait_for_timeout(350)
            await page.evaluate("window.scrollBy(0, 500)")
            await page.wait_for_timeout(600)


# ==============================================================================
# TAHAP 1: DISCOVER TERLARIS -> KIRIM KE AGEN QA DI MUSE CREATIVE LAB
# ==============================================================================
async def run_stage1_discover(
    keyword: str,
    max_products: int = 20,
    task_id: str | None = None,
    output_file: str = "shopee_candidates.json",
    preserve_general_room: bool = False,
) -> dict[str, Any]:
    clean_kw = (keyword or "").strip()
    if not clean_kw:
        return {"skipped": True, "reason": "empty_keyword"}
    job_gen = JOB_GENERATION

    task_id = normalize_origin_room_task_id(task_id, preserve_general=preserve_general_room)
    is_general_room = task_id.lower() == "general"

    kw_norm = re.sub(r"\s+", " ", clean_kw.lower())
    job_key = f"{kw_norm}::{task_id}"
    now_ts = time.time()
    if kw_norm in IN_FLIGHT_KEYWORDS:
        print(f"[SKIP-DUP] Lewati discover '{clean_kw}' ({task_id}): sedang berjalan.")
        return {"skipped": True, "reason": "in_flight_duplicate", "keyword": clean_kw, "task_id": task_id}
    if (
        (job_key in RECENT_DISCOVER_JOBS and (now_ts - RECENT_DISCOVER_JOBS[job_key]) < DISCOVER_COOLDOWN_SEC)
        or (kw_norm in RECENT_KEYWORD_COOLDOWN and (now_ts - RECENT_KEYWORD_COOLDOWN[kw_norm]) < DISCOVER_COOLDOWN_SEC)
    ):
        print(f"[SKIP-DUP] Lewati discover '{clean_kw}' ({task_id}): cooldown 5 menit masih aktif.")
        return {"skipped": True, "reason": "duplicate_within_300s", "keyword": clean_kw, "task_id": task_id}
    RECENT_DISCOVER_JOBS[job_key] = now_ts
    RECENT_KEYWORD_COOLDOWN[kw_norm] = now_ts
    IN_FLIGHT_KEYWORDS.add(kw_norm)

    try:
        cdp_url = ensure_chrome_cdp_running()
        target_url = f"https://shopee.co.id/search?keyword={quote_plus(clean_kw)}&sortBy=sales"

        dom_products: list[dict[str, Any]] = []
        first_card_sample = ""

        async def search_action(page):
            nonlocal dom_products, first_card_sample
            print(f"[RnD Scout] Mencari produk terlaris: '{clean_kw}' (Ruang: {task_id})")
            await inspect_and_wait_human_check(page)

            terlaris_btn = page.locator(f"xpath={SELECTORS['sort_terlaris']}").first
            if await terlaris_btn.count() > 0:
                await terlaris_btn.click()
                await page.wait_for_timeout(1800)
                await inspect_and_wait_human_check(page)

            await progressive_scroll_until_ready(page, max_products)
            dom_products, first_card_sample = await extract_search_dom(page, limit=max_products + 4)

        captured_responses: list[tuple[str, str]] = []

        async def on_response(resp):
            try:
                u = resp.url or ""
                if "search_items" in u or "search_prefills" in u:
                    txt = await resp.text()
                    if txt:
                        captured_responses.append((u, txt))
            except Exception:
                pass

        async def setup_capture(page):
            page.on("response", lambda r: asyncio.create_task(on_response(r)))

        api_products = []
        for _attempt in range(2):
            try:
                async with AsyncRemoteSession(cdp_url=cdp_url, new_context=False) as session:
                    await session.fetch(target_url, page_setup=setup_capture, page_action=search_action, network_idle=True)
                    api_products = parse_search_network(captured_responses, limit=max_products + 8)
                break
            except asyncio.CancelledError:
                raise
            except Exception as exc_try:
                if _attempt == 0 and is_target_closed_error(exc_try):
                    print(f"[!] [Auto-Relaunch 1x] Chrome ShopeeScout tertutup di tengah job ({exc_try}). Menyalakan ulang & mengulang sekali...")
                    dom_products = []
                    first_card_sample = ""
                    captured_responses.clear()
                    await asyncio.sleep(2.0)
                    cdp_url = ensure_chrome_cdp_running()
                    continue
                raise
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        print(f"[!] Gagal scraping Shopee untuk '{clean_kw}' ({task_id}): {exc}")
        report_scout_error_to_room(clean_kw, task_id, str(exc))
        return {"ok": False, "error": str(exc), "keyword": clean_kw, "task_id": task_id}
    finally:
        IN_FLIGHT_KEYWORDS.discard(kw_norm)
        # Perbarui timestamp cooldown saat selesai agar 5 menit dihitung dari mulai maupun selesai
        fin_ts = time.time()
        RECENT_DISCOVER_JOBS[job_key] = fin_ts
        RECENT_KEYWORD_COOLDOWN[kw_norm] = fin_ts

    dom_by_id = {p["item_id"]: p for p in dom_products}
    api_by_id = {p["item_id"]: p for p in api_products}
    products: list[dict[str, Any]] = []
    added_ids: set[int] = set()
    if api_products:
        for p in api_products:
            d = dom_by_id.get(p["item_id"])
            if d:
                if not p["name"]:
                    p["name"] = d["name"]
                if not p["price_idr"] and d.get("price_idr", 0) >= 500:
                    p["price_idr"] = d["price_idr"]
                    p["_price_source"] = "DOM"
                if not p["historical_sold"] and d.get("historical_sold", 0) > 0:
                    p["historical_sold"] = d["historical_sold"]
                if not p["rating"]:
                    p["rating"] = d["rating"]
                if not p.get("sold_display") and d.get("sold_display"):
                    p["sold_display"] = d["sold_display"]
                if not p["shop_location"]:
                    p["shop_location"] = d["shop_location"]
                if not p["thumbnail_url"]:
                    p["thumbnail_url"] = d["thumbnail_url"]
                if p["product_url"].endswith(f"/-i.{p['shop_id']}.{p['item_id']}") and d["product_url"]:
                    p["product_url"] = d["product_url"]
            if (p["name"] or p["price_idr"]) and p["item_id"] not in added_ids:
                products.append(p)
                added_ids.add(p["item_id"])

    # Lengkapi kekurangan dari extract_search_dom & merge harga/terjual dari API bila cocok
    if len(products) < max_products and dom_products:
        for d in dom_products:
            if len(products) >= max_products:
                break
            a = api_by_id.get(d["item_id"])
            if a:
                if (not d.get("price_idr") or d["price_idr"] < 500) and a.get("price_idr", 0) >= 500:
                    d["price_idr"] = a["price_idr"]
                    d["_price_source"] = "API"
                if a.get("historical_sold", 0) > d.get("historical_sold", 0):
                    d["historical_sold"] = a["historical_sold"]
            if (d.get("name") or d.get("price_idr")) and d["item_id"] not in added_ids:
                products.append(d)
                added_ids.add(d["item_id"])

    products = products[:max_products]
    api_priced = sum(1 for p in products if p.get("price_idr", 0) >= 500 and p.get("_price_source") == "API")
    dom_priced = sum(1 for p in products if p.get("price_idr", 0) >= 500 and p.get("_price_source") == "DOM")
    total_priced = api_priced + dom_priced
    src_label = "API+DOM" if (api_priced and dom_priced) else ("API" if api_priced else ("DOM" if dom_priced else "NONE"))
    print(f"[Shopee Scout] Harga terisi: {total_priced}/{len(products)} kandidat (sumber: {src_label})")
    if total_priced == 0 and first_card_sample:
        print(f"[Shopee Scout] [DIAG-CARD-0] {first_card_sample[:400]}")
    for p in products:
        p.pop("_price_source", None)
    products.sort(key=lambda x: x.get("historical_sold", 0), reverse=True)

    if not products:
        report_scout_error_to_room(
            clean_kw,
            task_id,
            "0 kartu produk terbaca (kemungkinan halaman Shopee meminta login ulang, CAPTCHA, atau kata kunci kosong).",
        )
        return {"ok": False, "error": "zero_products_extracted", "keyword": clean_kw, "task_id": task_id}

    result_payload = {
        "stage": "GENERAL_DISCUSSION_CANDIDATES" if is_general_room else "QA_CANDIDATE_REVIEW",
        "task_id": task_id,
        "keyword": clean_kw,
        "scraped_at": datetime.now().isoformat(),
        "total_candidates": len(products),
        "candidates": products,
    }

    if job_gen != JOB_GENERATION:
        print(f"[ABORTED-BY-STOP] Buang hasil SHOPEE_CANDIDATES_READY '{clean_kw}' ({task_id}) karena /stop-all diterima.")
        return {"aborted": True, "reason": "aborted_by_stop", "keyword": clean_kw, "task_id": task_id}

    Path(output_file).write_text(json.dumps(result_payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[RnD Scout] {len(products)} kandidat tersimpan ke '{output_file}' (task_id={task_id})")

    if is_general_room:
        summary = (
            f"[SHOPEE_SCOUT_CANDIDATES] Ditemukan {len(products)} produk terlaris di Shopee untuk keyword '{clean_kw}'. "
            f"Silakan bahas di #general dulu; jika sudah cocok, ajukan [USUL-TASK] atau klik Lanjut Jadikan Task untuk pindah ke ruang proyek."
        )
        dispatch_to_muse_bridge(
            sender_agent="Scout",
            target_agent="semua",
            task_id="general",
            event_type="SHOPEE_CANDIDATES_READY",
            summary_text=summary,
            structured_data=result_payload,
        )
    else:
        summary = (
            f"[SHOPEE_SCOUT_CANDIDATES] Ditemukan {len(products)} produk terlaris untuk keyword '{clean_kw}'. "
            f"Silakan Agen QA pilih produk yang layak affiliate (kembalikan list product_url + qa_notes)."
        )
        dispatch_to_muse_bridge(
            sender_agent="RnD",
            target_agent="QA",
            task_id=task_id,
            event_type="SHOPEE_CANDIDATES_READY",
            summary_text=summary,
            structured_data=result_payload,
        )

    return result_payload


def is_target_closed_error(exc: BaseException) -> bool:
    """Deteksi error sesi Chrome/CDP tertutup (TargetClosedError) agar job bisa di-retry 1x."""
    name = type(exc).__name__.lower()
    msg = str(exc).lower()
    return (
        "targetclosed" in name
        or "target page, context or browser has been closed" in msg
        or "browser has been closed" in msg
        or "target closed" in msg
    )


def _fmt_sold_display(raw_sold: Any) -> str:
    """Teks terjual mentah UI Shopee (mis. '10RB+ terjual') agar agen tahu angka itu pembulatan bucket."""
    txt = re.sub(r"\s+", " ", str(raw_sold or "")).strip()
    if not txt:
        return ""
    if not re.search(r"terjual|sold", txt, re.IGNORECASE):
        txt = f"{txt} terjual"
    return txt


def load_candidates_meta(path: str = "shopee_candidates.json") -> dict[int, dict[str, Any]]:
    out: dict[int, dict[str, Any]] = {}
    try:
        fp = Path(path)
        if fp.exists():
            data = json.loads(fp.read_text(encoding="utf-8"))
            for c in data.get("candidates") or []:
                if c.get("item_id"):
                    out[int(c["item_id"])] = c
    except Exception as exc:
        print(f"[*] Gagal baca metadata kandidat untuk fallback rating/terjual: {exc}")
    return out


def apply_candidate_fallbacks(detail: dict[str, Any], cand_meta: dict[int, dict[str, Any]], item_id: Any) -> dict[str, Any]:
    """Isi rating / sold_display / historical_sold dari kandidat /discover bila PDP gagal membacanya."""
    try:
        iid = int(detail.get("item_id") or item_id or 0)
    except (TypeError, ValueError):
        iid = 0
    cand = cand_meta.get(iid) or {}
    if cand:
        if not float(detail.get("rating") or 0) and cand.get("rating"):
            detail["rating"] = cand.get("rating")
            detail["rating_source"] = "discover_fallback"
        if not detail.get("sold_display") and cand.get("sold_display"):
            detail["sold_display"] = cand.get("sold_display")
        if not detail.get("historical_sold") and cand.get("historical_sold"):
            detail["historical_sold"] = cand.get("historical_sold")
    sold_disp = str(detail.get("sold_display") or "")
    detail["sold_is_rounded_bucket"] = bool(re.search(r"rb|\bk\b|jt|\+", sold_disp, re.IGNORECASE))
    return detail


async def extract_pdp_dom(page, shop_id: int | None, item_id: int | None) -> dict[str, Any] | None:
    """Fallback ekstraktor detail produk langsung dari DOM halaman PDP Shopee."""
    raw = await page.evaluate(
        """() => {
            const bodyText = (document.body.innerText || '').trim();
            if (!bodyText || bodyText.length < 100) return null;

            const h1 = document.querySelector('h1');
            const title = (h1 ? h1.innerText : (document.title || '')).replace(/\\s*\\|\\s*Shopee Indonesia.*$/i, '').trim();

            const priceMatch = bodyText.match(/Rp\\s*[\\d.,]+(?:\\s*-\\s*Rp\\s*[\\d.,]+)?/i);
            const priceText = priceMatch ? priceMatch[0] : '';

            const soldMatch = bodyText.match(/([\\d.,]+\\s*(?:rb|k|jt)?\\+?)\\s*terjual/i);
            const soldText = soldMatch ? soldMatch[1] : '';
            const soldDisplay = soldMatch ? soldMatch[0].replace(/\\s+/g, ' ').trim() : '';

            const ratingMatch =
                bodyText.match(/(\\d(?:[.,]\\d{1,2})?)\\s*(?:\\/\\s*5)?\\s*[\\r\\n ]+\\s*[\\d.,]+\\s*(?:rb|k|jt)?\\+?\\s*Penilaian/i) ||
                bodyText.match(/Penilaian[\\s\\S]{0,40}?(\\d\\.\\d{1,2})/i);
            let ratingVal = 0;
            if (ratingMatch) {
                const rv = parseFloat(String(ratingMatch[1]).replace(',', '.'));
                if (rv >= 1 && rv <= 5) ratingVal = rv;
            }

            const stockMatch =
                bodyText.match(/tersisa\\s*(\\d[\\d.,]*)\\s*(?:buah|pcs|pc)?/i) ||
                bodyText.match(/(\\d[\\d.,]*)\\s*(?:buah|pcs)?\\s*tersisa/i) ||
                bodyText.match(/Stok\\s*[:\\n ]\\s*(\\d[\\d.,]*)\\b/i);
            const stockNum = stockMatch ? (parseInt(String(stockMatch[1]).replace(/[.,]/g, ''), 10) || 0) : 0;

            const varGroups = [];
            const sections = Array.from(document.querySelectorAll('section, div')).filter(el => {
                const btns = el.querySelectorAll(':scope > div > button, :scope > button');
                return btns.length >= 2 && btns.length <= 30 && (el.innerText || '').length < 800;
            });
            const seenVarOpts = new Set();
            for (const sec of sections) {
                const optBtns = Array.from(sec.querySelectorAll('button'))
                    .map(b => (b.innerText || '').trim())
                    .filter(t => t && t.length <= 45 && !/^(beli|masukkan|chat|laporkan|kunjungi)$/i.test(t));
                let label = '';
                for (const kid of Array.from(sec.children)) {
                    if (kid.tagName === 'BUTTON' || kid.querySelector('button')) continue;
                    const t = (kid.innerText || '').replace(/\\s+/g, ' ').trim();
                    if (t && t.length <= 35) { label = t; break; }
                }
                if (!label) {
                    const prev = sec.previousElementSibling;
                    if (prev && prev.tagName !== 'BUTTON' && !prev.querySelector('button')) {
                        const t = (prev.innerText || '').replace(/\\s+/g, ' ').trim();
                        if (t && t.length <= 35) label = t;
                    }
                }
                if (!label) {
                    const hEl = sec.querySelector('h3, label');
                    if (hEl && !hEl.closest('button')) label = (hEl.innerText || '').trim();
                }
                label = label.split(':')[0].trim();
                if (!label) label = 'Varian';
                if (label.length > 35 || optBtns.includes(label) || /pengiriman|kuantitas|jumlah|bagikan|favorit|beli|keranjang/i.test(label)) continue;
                const opts = optBtns;
                const uniq = [...new Set(opts)].filter(o => !seenVarOpts.has(label + ':' + o));
                if (uniq.length >= 2) {
                    uniq.forEach(o => seenVarOpts.add(label + ':' + o));
                    varGroups.push({ name: label, options: uniq });
                }
            }

            const specs = {};
            const specHeading = Array.from(document.querySelectorAll('h2, h3, div, span')).find(
                el => /^spesifikasi\\s+produk$/i.test((el.innerText || '').trim())
            );
            const specContainer = specHeading
                ? (specHeading.closest('section') || specHeading.parentElement?.parentElement || specHeading.parentElement)
                : null;
            if (specContainer) {
                const candidateRows = Array.from(specContainer.querySelectorAll('div'));
                for (const row of candidateRows) {
                    const kids = Array.from(row.children || []);
                    if (kids.length !== 2) continue;
                    const k = (kids[0].innerText || '').replace(/\\s+/g, ' ').trim();
                    const v = (kids[1].innerText || '').replace(/\\s+/g, ' ').trim();
                    if (!k || !v) continue;
                    if (/^spesifikasi\\s+produk$/i.test(k) || /^deskripsi\\s+produk$/i.test(k)) continue;
                    if (k.length < 45 && v.length < 220 && !(k in specs)) {
                        specs[k] = v;
                    }
                }
            }
            if (Object.keys(specs).length === 0) {
                const specMatch = bodyText.match(/Spesifikasi Produk([\\s\\S]*?)(?:Deskripsi Produk|Penilaian Produk|$)/i);
                if (specMatch) {
                    const lines = specMatch[1].split('\\n').map(s => s.trim()).filter(Boolean);
                    let idx = 0;
                    while (idx < lines.length - 1) {
                        const k = lines[idx];
                        let v = lines[idx + 1];
                        if (/^kategori$/i.test(k)) {
                            const crumbs = [];
                            let j = idx + 1;
                            while (j < lines.length && j < idx + 8 && !/^(merek|stok|dikirim\\s+dari|masa\\s+garansi|bahan|ukuran|berat|negara\\s+asal)/i.test(lines[j])) {
                                crumbs.push(lines[j]);
                                j += 1;
                            }
                            if (crumbs.length > 0) {
                                specs[k] = crumbs.join(' > ').slice(0, 200);
                                idx = j;
                                continue;
                            }
                        }
                        if (k && v && k.length < 40 && v.length < 180) {
                            specs[k] = v;
                        }
                        idx += 2;
                    }
                }
            }

            let description = '';
            const descMatch = bodyText.match(/Deskripsi Produk([\\s\\S]*?)(?:Penilaian Produk|Produk Lain dari Toko|Kamu Mungkin Juga Suka|$)/i);
            if (descMatch) {
                description = descMatch[1].trim().slice(0, 2000);
            }

            // Lapis 1: Isolasi ketat foto produk hanya dari galeri media utama atas lipatan & thumbnail variasi SKU
            let descCutY = 0;
            const cutHeadings = Array.from(document.querySelectorAll('h2, h3, div, span, section')).filter(el => {
                const t = (el.innerText || '').trim();
                return /^(?:spesifikasi\\s+produk|deskripsi\\s+produk|penilaian\\s+produk)$/i.test(t);
            });
            for (const h of cutHeadings) {
                const hr = h.getBoundingClientRect();
                const hy = hr.top + window.scrollY;
                if (hy > 400 && (descCutY === 0 || hy < descCutY)) {
                    descCutY = hy;
                }
            }

            const rawImgs = Array.from(document.querySelectorAll('img[src*="susercontent"], picture img'));
            const scored = [];
            const variantImgs = [];
            const seenSrc = new Set();
            for (const img of rawImgs) {
                if (
                    img.closest(
                        'header, nav, [role="banner"], [class*="navbar"], [class*="header"], [class*="avatar"], ' +
                        '.product-detail, [class*="description"], [class*="product-rating"], [class*="review"], ' +
                        '[class*="shop-page"], [class*="similar"], [class*="recommend"]'
                    )
                ) {
                    continue;
                }
                const r = img.getBoundingClientRect();
                const docY = r.top + window.scrollY;
                if (docY >= 1050) continue;
                if (descCutY > 0 && docY >= descCutY - 20) continue;

                const src = (img.currentSrc || img.getAttribute('src') || '').trim();
                if (!src.startsWith('http')) continue;
                const cleanUrl = src.split('?')[0];
                if (/11134233-|avatar|icon|badge|flag|logo/i.test(cleanUrl)) continue;
                const isTnThumb = /_tn(?:@|\\.[a-z0-9]+)?$/i.test(cleanUrl) || cleanUrl.toLowerCase().endsWith('_tn');
                const finalSrc = isTnThumb ? src.replace(/_tn(?=@|\\.[a-z0-9]+|\\?|$)/i, '') : src;
                if (seenSrc.has(finalSrc)) continue;

                const nw = img.naturalWidth || 0;
                const nh = img.naturalHeight || 0;
                const cw = r.width || 0;
                const ch = r.height || 0;
                const isVariant = Boolean(img.closest('button, [class*="variation"], [class*="tier"]'));
                const inHeroZone = docY >= 70 && docY <= 980 ? 1 : 0;
                if (!isVariant && nw < 250 && cw < 250 && !(isTnThumb && inHeroZone)) continue;
                if (docY < 110 && ch < 120) continue;

                seenSrc.add(finalSrc);
                const area = Math.max(nw * nh, cw * ch);
                scored.push({ src: finalSrc, inHeroZone, isVariant, area });
                if (isVariant) variantImgs.push(finalSrc);
            }
            scored.sort((a, b) => (b.inHeroZone - a.inHeroZone) || ((a.isVariant ? 1 : 0) - (b.isVariant ? 1 : 0)) || (b.area - a.area));
            const gallery = scored.map(x => x.src).slice(0, 8);

            return {
                title,
                price_text: priceText,
                sold_text: soldText,
                sold_display: soldDisplay,
                rating: ratingVal,
                stock_text: stockNum,
                variations: varGroups,
                specifications: specs,
                description,
                gallery_images: gallery,
                variant_images: variantImgs.slice(0, 6),
            };
        }"""
    )
    if not raw or not raw.get("title"):
        return None
    first_price = (raw.get("price_text") or "").split("-")[0]
    return {
        "item_id": item_id,
        "shop_id": shop_id,
        "title": raw.get("title", ""),
        "brand": (raw.get("specifications") or {}).get("Merek", ""),
        "price_idr": parse_price_text(first_price),
        "historical_sold": parse_sold_text(raw.get("sold_text") or ""),
        "sold_display": str(raw.get("sold_display") or ""),
        "rating": round(float(raw.get("rating") or 0), 2),
        "stock_total": int(raw.get("stock_text") or 0),
        "variations": raw.get("variations") or [],
        "sku_models": [],
        "specifications": raw.get("specifications") or {},
        "description": raw.get("description") or "",
        "gallery_images": raw.get("gallery_images") or [],
        "variant_images": raw.get("variant_images") or [],
    }


def clean_pdp_detail(detail: dict[str, Any]) -> dict[str, Any]:
    """Bersihkan variasi dari teks tombol/rating UI Shopee dan perbaiki indikator stock_total."""
    noise_pattern = re.compile(
        r"(penilaian|terjual|masukkan\s*keranjang|beli\s*sekarang|beli\s*dengan\s*voucher|"
        r"chat\s*sekarang|kunjungi\s*toko|favorit|bagikan|laporkan|gratis\s*ongkir|"
        r"^\d+(?:[.,]\d+)?\s*(?:rb|k|jt)?\+?$|^[1-5][.,]\d$|^\d+\s*bintang$)",
        re.IGNORECASE,
    )
    cleaned_vars: list[dict[str, Any]] = []
    for grp in detail.get("variations") or []:
        gname = str(grp.get("name") or "").strip()
        if not gname or noise_pattern.search(gname):
            continue
        opts = []
        for o in grp.get("options") or []:
            txt = str(o or "").strip()
            if not txt or len(txt) > 50 or noise_pattern.search(txt):
                continue
            if txt not in opts:
                opts.append(txt)
        if opts:
            cleaned_vars.append({"name": gname, "options": opts})
    detail["variations"] = cleaned_vars

    stock_val = int(detail.get("stock_total") or 0)
    if stock_val > 0:
        detail["stock_source"] = "numeric"
    else:
        specs = detail.get("specifications") or {}
        for sk, sv in specs.items():
            if re.search(r"stok|stock", str(sk), re.IGNORECASE):
                m_num = re.search(r"\d[\d.,]*", str(sv))
                if m_num:
                    n_stock = int(re.sub(r"[^\d]", "", m_num.group(0)) or 0)
                    if n_stock > 0:
                        detail["stock_total"] = n_stock
                        detail["stock_source"] = "spec_numeric"
                        break
        if int(detail.get("stock_total") or 0) <= 0:
            specs_blob = " ".join(f"{k} {v}" for k, v in specs.items())
            if "tersedia" in specs_blob.lower():
                detail["stock_total"] = 99
                detail["stock_source"] = "available_flag"
    return detail


# ==============================================================================
# LAPIS 2 & 3: FILTER & SKORING KEBERSIHAN FOTO PRODUK (ANTI INFOGRAFIS / KOLASE)
# ==============================================================================
def _fetch_image_bytes(url: str, timeout_sec: float = 8.0) -> bytes | None:
    if not url or not url.startswith("http"):
        return None
    req = Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0 Safari/537.36",
            "Referer": "https://shopee.co.id/",
        },
        method="GET",
    )
    try:
        with urlopen(req, timeout=timeout_sec) as resp:
            data = resp.read()
            if data and len(data) >= 2000:
                return data
    except Exception:
        return None
    return None


_HAAR_FACE_CASCADE = None
_HAAR_FACE_LOAD_ATTEMPTED = False


def _get_haar_face_cascade():
    """Lazy-cached OpenCV Haar Cascade frontalface untuk deteksi wajah manusia/bayi pada slide produk."""
    global _HAAR_FACE_CASCADE, _HAAR_FACE_LOAD_ATTEMPTED
    if _HAAR_FACE_LOAD_ATTEMPTED:
        return _HAAR_FACE_CASCADE
    _HAAR_FACE_LOAD_ATTEMPTED = True
    try:
        import cv2  # type: ignore

        xml_path = Path(cv2.data.haarcascades) / "haarcascade_frontalface_default.xml"
        if xml_path.exists():
            clf = cv2.CascadeClassifier(str(xml_path))
            if not clf.empty():
                _HAAR_FACE_CASCADE = clf
    except Exception:
        _HAAR_FACE_CASCADE = None
    return _HAAR_FACE_CASCADE


def evaluate_product_image_bytes(
    img_bytes: bytes,
    is_variant: bool = False,
) -> dict[str, Any]:
    """Evaluasi 1 kandidat foto produk memakai PIL + cv2/numpy (graceful fallback PIL-only bila cv2 absen)."""
    try:
        from io import BytesIO
        from PIL import Image  # type: ignore

        with Image.open(BytesIO(img_bytes)) as pil_im:
            rgb_im = pil_im.convert("RGB")
            w, h = rgb_im.size
    except Exception as exc:
        return {"rejected": True, "score": 0, "reason": f"decode_err({exc})", "tags": ["decode_err"], "w": 0, "h": 0}

    if min(w, h) < 350:
        return {
            "rejected": True,
            "score": 0,
            "reason": f"small={w}x{h}",
            "tags": [f"small={w}x{h}"],
            "w": w,
            "h": h,
        }

    aspect_ratio = w / float(h)
    if aspect_ratio < 0.72 or aspect_ratio > 1.38:
        return {
            "rejected": True,
            "score": 0,
            "reason": f"ratio={aspect_ratio:.2f} infographic",
            "tags": ["infographic_ratio"],
            "w": w,
            "h": h,
            "aspect_ratio": round(aspect_ratio, 3),
        }

    score = 100
    tags: list[str] = []
    if 0.90 <= aspect_ratio <= 1.12:
        score += 10

    text_density = 0.0
    white_ratio = 0.0
    collage_detected = False

    try:
        import cv2  # type: ignore
        import numpy as np  # type: ignore

        arr_rgb = np.array(rgb_im)
        max_dim = 600
        scale = min(1.0, max_dim / float(max(w, h)))
        if scale < 1.0:
            work_rgb = cv2.resize(arr_rgb, (max(1, int(w * scale)), max(1, int(h * scale))), interpolation=cv2.INTER_AREA)
        else:
            work_rgb = arr_rgb

        wh, ww = work_rgb.shape[:2]
        gray = cv2.cvtColor(work_rgb, cv2.COLOR_RGB2GRAY)

        # 1) Deteksi rasio piksel putih polos (RGB > 245)
        white_mask = (work_rgb[:, :, 0] > 245) & (work_rgb[:, :, 1] > 245) & (work_rgb[:, :, 2] > 245)
        white_ratio = float(np.mean(white_mask))

        # 2) Deteksi Kolase / Multi-Grid:
        #    (a) Garis gutter putih/polos internal di 20%-80% sumbu X/Y yang memisahkan 2 sisi konten non-putih
        y0, y1 = int(wh * 0.20), int(wh * 0.80)
        x0, x1 = int(ww * 0.20), int(ww * 0.80)

        h_gutter = False
        if y1 > y0:
            row_means = gray[y0:y1, :].mean(axis=1)
            row_stds = gray[y0:y1, :].std(axis=1)
            row_bright_frac = (gray[y0:y1, :] > 235).mean(axis=1)
            cand_rows = np.where((row_means > 235) & (row_stds < 8.0) & (row_bright_frac >= 0.75))[0]
            if len(cand_rows) > 0:
                gy = y0 + int(cand_rows[len(cand_rows) // 2])
                top_nonwhite = float((gray[:gy, :] < 230).mean()) if gy > 10 else 0.0
                bot_nonwhite = float((gray[gy + 1 :, :] < 230).mean()) if (wh - gy) > 10 else 0.0
                if top_nonwhite > 0.22 and bot_nonwhite > 0.22:
                    h_gutter = True

        v_gutter = False
        if x1 > x0:
            col_means = gray[:, x0:x1].mean(axis=0)
            col_stds = gray[:, x0:x1].std(axis=0)
            col_bright_frac = (gray[:, x0:x1] > 235).mean(axis=0)
            cand_cols = np.where((col_means > 235) & (col_stds < 8.0) & (col_bright_frac >= 0.75))[0]
            if len(cand_cols) > 0:
                gx = x0 + int(cand_cols[len(cand_cols) // 2])
                left_nonwhite = float((gray[:, :gx] < 230).mean()) if gx > 10 else 0.0
                right_nonwhite = float((gray[:, gx + 1 :] < 230).mean()) if (ww - gx) > 10 else 0.0
                if left_nonwhite > 0.22 and right_nonwhite > 0.22:
                    v_gutter = True

        #    (b) Deteksi >= 3 kotak foto besar terpisah berbingkai putih
        non_white_bin = (gray < 238).astype(np.uint8) * 255
        contours, _ = cv2.findContours(non_white_bin, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        total_area = float(ww * wh)
        photo_boxes = 0
        for cnt in contours:
            cx, cy, cw_box, ch_box = cv2.boundingRect(cnt)
            box_area = float(cw_box * ch_box)
            frac = box_area / total_area
            if 0.05 <= frac <= 0.45 and cw_box >= 50 and ch_box >= 50:
                extent = float(cv2.contourArea(cnt)) / max(1.0, box_area)
                if extent >= 0.65:
                    photo_boxes += 1

        if h_gutter or v_gutter or photo_boxes >= 3:
            collage_detected = True
            score -= 50
            tags.append("collage_grid")

        # 3) Deteksi Kepadatan Teks / Infografis / Size Chart
        bin_txt = cv2.adaptiveThreshold(
            gray,
            255,
            cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
            cv2.THRESH_BINARY_INV,
            15,
            12,
        )
        num_labels, _, stats, _ = cv2.connectedComponentsWithStats(bin_txt, connectivity=8)
        glyph_area = 0.0
        for lbl_i in range(1, num_labels):
            cw_c = int(stats[lbl_i, cv2.CC_STAT_WIDTH])
            ch_c = int(stats[lbl_i, cv2.CC_STAT_HEIGHT])
            area_c = int(stats[lbl_i, cv2.CC_STAT_AREA])
            if 7 <= ch_c <= 42 and 2 <= cw_c <= 48:
                ar_c = cw_c / float(ch_c)
                fill_c = area_c / float(max(1, cw_c * ch_c))
                if 0.15 <= ar_c <= 4.5 and 0.14 <= fill_c <= 0.85:
                    glyph_area += cw_c * ch_c
        text_density = glyph_area / total_area

        if text_density > 0.22:
            score -= 60
            tags.append("heavy_text_infographic")
        elif text_density > 0.10:
            score -= 30
            tags.append("moderate_text")
        elif text_density <= 0.06:
            score += 15

        # 4) Penalti Frame Promo Tebal / Latar Putih Kosong Berlebih + Teks
        if white_ratio > 0.55 and text_density > 0.08:
            score -= 25
            tags.append("white_promo_layout")

        # 4b) Deteksi Split 2-Panel (kiri vs kanan atau atas vs bawah: 1 sisi latar putih katalog, sisi lain foto penuh)
        split_detected = False
        half_w = int(ww * 0.45)
        right_start = int(ww * 0.55)
        if half_w > 20 and right_start < ww - 20:
            left_white = float(white_mask[:, :half_w].mean())
            right_white = float(white_mask[:, right_start:].mean())
            if (left_white > 0.62 and right_white < 0.25) or (right_white > 0.62 and left_white < 0.25):
                c0, c1 = int(ww * 0.42), int(ww * 0.58)
                col_prof = gray[:, c0:c1].mean(axis=0)
                if len(col_prof) >= 8:
                    step_dx = min(8, max(3, len(col_prof) // 3))
                    max_jump = float(np.max(np.abs(col_prof[step_dx:] - col_prof[:-step_dx])))
                    if max_jump >= 28.0:
                        split_detected = True

        if not split_detected:
            half_h = int(wh * 0.45)
            bot_start = int(wh * 0.55)
            if half_h > 20 and bot_start < wh - 20:
                top_white = float(white_mask[:half_h, :].mean())
                bot_white = float(white_mask[bot_start:, :].mean())
                if (top_white > 0.62 and bot_white < 0.25) or (bot_white > 0.62 and top_white < 0.25):
                    r0, r1 = int(wh * 0.42), int(wh * 0.58)
                    row_prof = gray[r0:r1, :].mean(axis=1)
                    if len(row_prof) >= 8:
                        step_dy = min(8, max(3, len(row_prof) // 3))
                        max_jump = float(np.max(np.abs(row_prof[step_dy:] - row_prof[:-step_dy])))
                        if max_jump >= 28.0:
                            split_detected = True

        if split_detected:
            score -= 45
            tags.append("split_two_panel")

        # 4c) Deteksi Wajah Manusia / Bayi (Haar Cascade) agar foto flat-lay/manekin menang vs model bayi/anak
        face_clf = _get_haar_face_cascade()
        if face_clf is not None:
            try:
                faces = face_clf.detectMultiScale(
                    gray,
                    scaleFactor=1.1,
                    minNeighbors=5,
                    minSize=(36, 36),
                )
                if len(faces) >= 1:
                    score -= 35
                    tags.append("contains_human_face")
            except Exception:
                pass
    except ImportError:
        tags.append("pil_only")
    except Exception as exc_cv:
        tags.append(f"cv_fallback({type(exc_cv).__name__})")

    # 5) Bonus Sumber Variasi SKU jika lolos cek & bukan teks padat
    if is_variant and text_density <= 0.22:
        score += 8

    final_score = max(0, min(100, int(score)))
    if not tags:
        tags.append("CLEAN")
    return {
        "rejected": False,
        "score": final_score,
        "reason": ",".join(tags),
        "tags": tags,
        "w": w,
        "h": h,
        "aspect_ratio": round(aspect_ratio, 3),
        "text_density": round(text_density, 3),
        "white_ratio": round(white_ratio, 3),
        "collage_detected": collage_detected,
    }


def score_and_select_clean_product_image(
    candidate_entries: list[tuple[str, bool]],
    product_idx: int = 1,
    fallback_thumb_url: str = "",
) -> dict[str, Any]:
    """Unduh & nilai maks 8 kandidat foto produk di memori; pilih foto paling bersih & urutkan ulang gallery_images."""
    deduped: list[tuple[str, bool]] = []
    seen_u: set[str] = set()
    for u, is_var in candidate_entries:
        if u and u not in seen_u:
            seen_u.add(u)
            deduped.append((u, is_var))
        if len(deduped) >= 8:
            break

    evaluated: list[dict[str, Any]] = []
    log_parts: list[str] = []

    for c_idx, (url, is_var) in enumerate(deduped, start=1):
        raw_bytes = _fetch_image_bytes(url, timeout_sec=8.0)
        if not raw_bytes:
            log_parts.append(f"#{c_idx}(SKIP fetch_fail)")
            continue
        ev = evaluate_product_image_bytes(raw_bytes, is_variant=is_var)
        ev["idx"] = c_idx
        ev["url"] = url
        ev["is_variant"] = is_var
        ev["bytes"] = raw_bytes
        evaluated.append(ev)
        if ev["rejected"]:
            log_parts.append(f"#{c_idx}(REJECT {ev['reason']})")
        else:
            log_parts.append(f"#{c_idx}(score={ev['score']}, {ev['reason']})")

    accepted = sorted(
        [e for e in evaluated if not e["rejected"]],
        key=lambda x: (x["score"], 1 if x["is_variant"] else 0, -x["idx"]),
        reverse=True,
    )
    clean_hits = [e for e in accepted if e["score"] >= 60]

    chosen: dict[str, Any] | None = None
    chosen_label = "NONE"
    if clean_hits:
        chosen = clean_hits[0]
        chosen_label = f"#{chosen['idx']}"
    elif accepted:
        chosen = accepted[0]
        chosen_label = f"#{chosen['idx']} (LOW-SCORE fallback)"
        print(
            f"[!] [ImageFilter] Produk #{product_idx}: tidak ada kandidat score>=60; "
            f"memakai kandidat terbaik lolos rasio #{chosen['idx']} (score={chosen['score']})."
        )
    elif fallback_thumb_url:
        fb_bytes = _fetch_image_bytes(fallback_thumb_url, timeout_sec=8.0)
        if fb_bytes:
            chosen = {"idx": 0, "url": fallback_thumb_url, "bytes": fb_bytes, "score": 50}
            chosen_label = "FALLBACK_CANDIDATE_THUMB"
            print(
                f"[!] [ImageFilter] Produk #{product_idx}: semua kandidat PDP gagal/tertolak; "
                f"memakai fallback thumbnail shopee_candidates.json: {fallback_thumb_url}"
            )

    summary_str = ", ".join(log_parts) if log_parts else "(0 kandidat terunduh)"
    print(f"[ImageFilter] Produk #{product_idx}: evaluasi {len(deduped)} kandidat -> {summary_str} => PILIH {chosen_label}")

    reordered_urls: list[str] = [e["url"] for e in accepted]
    for u, _ in deduped:
        if u not in reordered_urls and not any(e["url"] == u and e["rejected"] for e in evaluated):
            reordered_urls.append(u)
    if not reordered_urls and chosen and chosen.get("url"):
        reordered_urls = [chosen["url"]]

    backup_cand: dict[str, Any] | None = None
    if chosen is not None:
        for cand in accepted:
            if cand.get("url") and cand.get("url") != chosen.get("url") and cand.get("bytes"):
                backup_cand = cand
                break

    return {
        "chosen_url": chosen["url"] if chosen else "",
        "chosen_bytes": chosen["bytes"] if chosen else None,
        "chosen_score": chosen["score"] if chosen else 0,
        "backup_url": backup_cand["url"] if backup_cand else "",
        "backup_bytes": backup_cand["bytes"] if backup_cand else None,
        "reordered_gallery": reordered_urls,
    }


def save_product_image_bytes(img_bytes: bytes | None, out_path: Path) -> bool:
    if not img_bytes or len(img_bytes) < 2000:
        return False
    out_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        from io import BytesIO
        from PIL import Image  # type: ignore

        with Image.open(BytesIO(img_bytes)) as im:
            im.convert("RGB").save(out_path, "JPEG", quality=92)
    except Exception:
        out_path.write_bytes(img_bytes)
    print(f"[+] Foto utama produk bersih disimpan ke: {out_path}")
    return True


# ==============================================================================
# TAHAP 2: ENRICH DETAIL VARIASI & DESKRIPSI -> KIRIM KE AGEN EKSEKUSI
# ==============================================================================
async def run_stage2_enrich_for_eksekusi(
    approved_items: list[dict[str, Any]],
    task_id: str | None = None,
    output_file: str = "shopee_enriched_eksekusi.json",
) -> dict[str, Any]:
    job_gen = JOB_GENERATION
    if not task_id or not str(task_id).strip() or str(task_id).strip().startswith("--"):
        task_id = f"PROJECT-{datetime.now().strftime('%Y%m%d-%H%M%S')}"
    else:
        task_id = str(task_id).strip()

    cdp_url = ensure_chrome_cdp_running()
    enriched_products: list[dict[str, Any]] = []
    cand_meta = load_candidates_meta()

    async with AsyncRemoteSession(cdp_url=cdp_url, new_context=False) as session:
        for idx, entry in enumerate(approved_items, start=1):
            product_url = entry.get("product_url", "").strip()
            if not product_url:
                continue

            shop_id, item_id = extract_ids_from_url(product_url)
            item_id = entry.get("item_id") or item_id
            qa_notes = entry.get("qa_notes", "")

            captured_pdp: list[tuple[str, str]] = []
            dom_detail: dict[str, Any] | None = None

            async def on_pdp_response(resp):
                try:
                    u = resp.url or ""
                    if "api/v4/pdp/" in u or "api/v4/item/get" in u:
                        txt = await resp.text()
                        if txt:
                            captured_pdp.append((u, txt))
                except Exception:
                    pass

            async def setup_pdp_capture(page):
                page.on("response", lambda r: asyncio.create_task(on_pdp_response(r)))

            async def pdp_action(page):
                nonlocal dom_detail
                await inspect_and_wait_human_check(page)
                await auto_scroll(page, steps=4, delay_ms=800)
                dom_detail = await extract_pdp_dom(page, shop_id=shop_id, item_id=item_id)

            print(f"[QA -> Eksekusi] ({idx}/{len(approved_items)}) Menarik variasi & deskripsi: {product_url}")
            await session.fetch(product_url, page_setup=setup_pdp_capture, page_action=pdp_action, network_idle=True)

            detail = parse_pdp_network(captured_pdp, target_item_id=item_id) or dom_detail
            if detail:
                detail = clean_pdp_detail(detail)
                detail = apply_candidate_fallbacks(detail, cand_meta, item_id)
                detail["product_url"] = product_url
                detail["qa_notes"] = qa_notes
                enriched_products.append(detail)
            else:
                print(f"[!] Gagal membaca detail PDP (API & DOM) untuk {product_url}")

            await asyncio.sleep(2.5)

    def is_clean_product_url(u: str) -> bool:
        if not u or not u.startswith("http"):
            return False
        base = u.split("?")[0].lower()
        if "11134233-" in base or any(k in base for k in ("avatar", "icon", "badge", "flag")):
            return False
        if base.endswith("_tn") or re.search(r"_tn(?:@|\.[a-z0-9]+)?$", base):
            return False
        return True

    def normalize_shopee_image_url(u: str) -> str:
        """Hapus akhiran resize mini Shopee (@resize_w24_nl.webp) dan _tn agar resolusi penuh & bebas duplikat."""
        if not u:
            return ""
        base, *rest = u.strip().split("?", 1)
        cleaned = re.sub(r"@resize_w\d+_nl(?:\.[a-z0-9]+)?", "", base, flags=re.IGNORECASE)
        cleaned = re.sub(r"_tn(?=@|\.[a-z0-9]+|$)", "", cleaned, flags=re.IGNORECASE)
        return f"{cleaned}?{rest[0]}" if rest else cleaned

    def strip_tn_suffix(u: str) -> str:
        return normalize_shopee_image_url(u)

    candidates_thumb_map: dict[int, str] = {}
    cand_file = Path("shopee_candidates.json")
    if cand_file.exists():
        try:
            cand_data = json.loads(cand_file.read_text(encoding="utf-8"))
            for c in cand_data.get("candidates") or []:
                cid = c.get("item_id")
                turl = c.get("thumbnail_url") or ""
                if cid and turl:
                    candidates_thumb_map[int(cid)] = strip_tn_suffix(turl)
        except Exception as exc:
            print(f"[*] Gagal baca fallback thumbnail dari shopee_candidates.json: {exc}")

    project_folder = CONFIG["projects_root"] / sanitize_task_folder(task_id)
    raw_img_path = project_folder / "00_product_raw.jpg"
    raw_img_saved = False
    saved_product_images: list[str] = []
    for idx, prod in enumerate(enriched_products, start=1):
        variant_url_set = {
            strip_tn_suffix(u)
            for u in (prod.get("variant_images") or [])
            if is_clean_product_url(strip_tn_suffix(u))
        }
        candidate_entries: list[tuple[str, bool]] = []
        seen_cand: set[str] = set()
        for raw_u in prod.get("gallery_images") or []:
            cu = strip_tn_suffix(raw_u)
            if is_clean_product_url(cu) and cu not in seen_cand:
                seen_cand.add(cu)
                candidate_entries.append((cu, cu in variant_url_set))
        for raw_vu in prod.get("variant_images") or []:
            cu = strip_tn_suffix(raw_vu)
            if is_clean_product_url(cu) and cu not in seen_cand:
                seen_cand.add(cu)
                candidate_entries.append((cu, True))

        fb_thumb = ""
        if prod.get("item_id"):
            fb_cand = candidates_thumb_map.get(int(prod["item_id"]), "")
            if is_clean_product_url(fb_cand):
                fb_thumb = fb_cand

        sel = score_and_select_clean_product_image(
            candidate_entries,
            product_idx=idx,
            fallback_thumb_url=fb_thumb,
        )
        prod["gallery_images"] = sel["reordered_gallery"]
        prod.pop("variant_images", None)

        per_prod_path = project_folder / f"00_product_{idx}_raw.jpg"
        saved_ok = False
        if sel["chosen_bytes"]:
            saved_ok = save_product_image_bytes(sel["chosen_bytes"], per_prod_path)
        elif sel["chosen_url"]:
            saved_ok = download_product_raw_image(sel["chosen_url"], per_prod_path)

        if saved_ok:
            saved_product_images.append(str(per_prod_path))
            if not raw_img_saved:
                try:
                    raw_img_path.write_bytes(per_prod_path.read_bytes())
                    raw_img_saved = True
                except Exception as exc:
                    print(f"[!] Gagal salin {per_prod_path.name} ke 00_product_raw.jpg: {exc}")
                # Simpan foto cadangan terbaik #2 ke 00_product_2_raw.jpg bila belum ada (agar :8766 punya backup saat retry)
                backup_path = project_folder / "00_product_2_raw.jpg"
                if sel.get("backup_bytes") and not backup_path.exists():
                    if save_product_image_bytes(sel["backup_bytes"], backup_path):
                        saved_product_images.append(str(backup_path))

    available_assets = list_drive_asset_stocks()

    final_payload = {
        "stage": "READY_FOR_EKSEKUSI_STORYBOARD",
        "task_id": task_id,
        "enriched_at": datetime.now().isoformat(),
        "project_dir": str(project_folder),
        "raw_product_image": str(raw_img_path) if raw_img_saved else "",
        "raw_product_images": saved_product_images,
        "available_assets": available_assets,
        "total_products": len(enriched_products),
        "products": enriched_products,
    }

    Path(output_file).write_text(json.dumps(final_payload, ensure_ascii=False, indent=2), encoding="utf-8")
    try:
        project_folder.mkdir(parents=True, exist_ok=True)
        (project_folder / "shopee_enriched_eksekusi.json").write_text(
            json.dumps(final_payload, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    except Exception as exc:
        print(f"[!] Gagal salin JSON enrichment ke Drive ({project_folder}): {exc}")

    print(f"[QA -> Manager] {len(enriched_products)} detail produk lengkap tersimpan ke '{output_file}'")

    char_list = ", ".join(available_assets["character_set"]) if available_assets["character_set"] else "(kosong - gunakan prefix NEW: deskripsi)"
    env_list = ", ".join(available_assets["environment_set"]) if available_assets["environment_set"] else "(kosong - gunakan prefix NEW: deskripsi)"
    summary = (
        f"[SHOPEE_PRODUCT_ENRICHED] Detail lengkap (variasi, warna, SKU, foto, deskripsi) untuk "
        f"{len(enriched_products)} produk lolos QA siap dikurasi Manager (pilih 1 produk + 1 angle + durasi 8/15 detik sebelum menugaskan Eksekusi).\n"
        f"Folder Project: {project_folder}\n"
        f"Foto Produk Mentah: {raw_img_path if raw_img_saved else 'belum tersimpan'}\n"
        f"Stok Character-Set tersedia: {char_list}\n"
        f"Stok Environment-Set tersedia: {env_list}\n"
        f"(Pilih nama file stok di atas pada baris CHARACTER: / ENVIRONMENT:, atau awali dengan NEW: jika perlu buat aset 11-panel baru.)"
    )
    if job_gen != JOB_GENERATION:
        print(f"[ABORTED-BY-STOP] Buang hasil SHOPEE_ENRICHED_FOR_EKSEKUSI ({task_id}) karena /stop-all diterima.")
        return {"aborted": True, "reason": "aborted_by_stop", "task_id": task_id}

    dispatch_to_muse_bridge(
        sender_agent="QA",
        target_agent="Manager",
        task_id=task_id,
        event_type="SHOPEE_ENRICHED_FOR_EKSEKUSI",
        summary_text=summary,
        structured_data=final_payload,
    )

    return final_payload


# ==============================================================================
# DAEMON MODE: LOCAL WEBHOOK SERVER + SUPABASE POLLING WORKER
# ==============================================================================
STOP_REQUESTED = False
STOP_CUTOFF_TS = ""
JOB_GENERATION = 0
QUEUE: list[Any] = []
ACTIVE_FUTURES: set[Any] = set()
STATE_FILE = Path(__file__).resolve().parent / "logs" / "shopee_scout_state.json"
PERSISTED_SEEN_IDS: set[str] = set()


def _load_worker_stop_state() -> tuple[str, set[str]]:
    try:
        if STATE_FILE.exists():
            data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
            ts = str(data.get("last_stop_ts") or "")
            ids = {str(x) for x in (data.get("processed_message_ids") or [])}
            return ts, ids
    except Exception:
        pass
    return "", set()


def _save_worker_stop_state(last_stop_ts: str = "", extra_ids: set[Any] | None = None) -> None:
    global STOP_CUTOFF_TS
    if last_stop_ts and last_stop_ts > STOP_CUTOFF_TS:
        STOP_CUTOFF_TS = last_stop_ts
    if extra_ids:
        for x in extra_ids:
            PERSISTED_SEEN_IDS.add(str(x))
    try:
        STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "last_stop_ts": STOP_CUTOFF_TS,
            "processed_message_ids": list(PERSISTED_SEEN_IDS)[-400:],
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }
        STATE_FILE.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass


STOP_CUTOFF_TS, PERSISTED_SEEN_IDS = _load_worker_stop_state()


def trigger_emergency_stop(reason: str = "manual") -> None:
    global STOP_REQUESTED, JOB_GENERATION, STOP_CUTOFF_TS
    STOP_REQUESTED = True
    JOB_GENERATION += 1
    QUEUE.clear()
    PENDING_QA_ENRICH_QUEUE.clear()
    RECENT_DISCOVER_JOBS.clear()
    RECENT_KEYWORD_COOLDOWN.clear()
    IN_FLIGHT_KEYWORDS.clear()
    cancelled = 0
    for fut in list(ACTIVE_FUTURES):
        if not fut.done():
            fut.cancel()
            cancelled += 1
    ACTIVE_FUTURES.clear()
    now_iso = datetime.now(timezone.utc).isoformat()
    _save_worker_stop_state(now_iso)
    if is_port_open("127.0.0.1", CONFIG["cdp_port"]):
        close_chrome_cdp(f"stop-all ({reason})")
    print(f"[!] [EMERGENCY STOP] Shopee Scout dihentikan ({reason}, gen={JOB_GENERATION}). Antrean dibersihkan, {cancelled} proses aktif dibatalkan. Standby untuk task baru.")


async def supabase_queue_poller() -> None:
    """
    Memantau pesan baru di Supabase tabel 'messages' menggunakan select=*
    dan mendeteksi nama kolom otomatis agar tidak gagal akibat perbedaan skema.
    """
    global STOP_REQUESTED, STOP_CUTOFF_TS
    seen_message_ids: set[Any] = set(PERSISTED_SEEN_IDS)
    processed_cek_ids: set[Any] = set(PERSISTED_SEEN_IDS)
    worker_boot_utc = datetime.now(timezone.utc)
    startup_min_utc = worker_boot_utc - timedelta(minutes=5)
    schema_logged = False
    backoff_sec = 0.0
    last_hib_logged: bool | None = None
    print("[*] Memantau antrean perintah dari Supabase tabel 'messages' ([RUN_SHOPEE_SCOUT], [CEK-SHOPEE: ...], [QA_APPROVED_PRODUCTS])...")

    while True:
        rows, http_status, retry_after = supabase_request_ex("/rest/v1/messages?select=*&order=id.desc&limit=25")
        if http_status == 0 or http_status == 429 or http_status >= 500 or not isinstance(rows, list):
            if retry_after > 0:
                sleep_sec = min(60.0, retry_after + random.uniform(0.2, 1.5))
            else:
                backoff_sec = 2.0 if backoff_sec <= 0 else min(60.0, backoff_sec * 2.0)
                sleep_sec = min(60.0, backoff_sec + random.uniform(0.0, min(2.0, backoff_sec * 0.25)))
            print(
                f"[!] [Poller Backoff :8765] Supabase HTTP {http_status or 'NETWORK_ERR'}, "
                f"coba lagi dalam {sleep_sec:.1f} detik..."
            )
            await asyncio.sleep(sleep_sec)
            continue

        backoff_sec = 0.0
        hib_paused = is_global_hibernation_paused()
        if hib_paused != last_hib_logged:
            if hib_paused:
                print("[*] [Hibernasi ON :8765] Mode Hibernasi global aktif. Auto-scout dijeda (standby [STOP_SEMUA_AGENT]).")
            elif last_hib_logged is True:
                print("[+] [Hibernasi OFF :8765] Mode Hibernasi dimatikan. Poller kembali aktif normal.")
            last_hib_logged = hib_paused

        if isinstance(rows, list):
            if rows and not schema_logged:
                detect_message_columns(rows[0])
                print(f"[+] Terhubung ke tabel 'messages'. Kolom terdeteksi: {list(rows[0].keys())}")
                id_col_init = DETECTED_MESSAGE_SCHEMA["id_col"]
                for r in rows:
                    seen_message_ids.add(r.get(id_col_init) or json.dumps(r, sort_keys=True))
                schema_logged = True
                await asyncio.sleep(15 if hib_paused else CONFIG["poll_interval_sec"])
                continue

            rows_sorted = sorted(
                rows,
                key=lambda r: str(r.get("created_at") or r.get("timestamp") or r.get("id") or ""),
            )

            id_col = DETECTED_MESSAGE_SCHEMA["id_col"]
            content_col = DETECTED_MESSAGE_SCHEMA["content_col"]

            # Cek apakah ada sinyal [STOP_SEMUA_AGENT] baru terlebih dahulu
            latest_stop_ts = ""
            for row in rows_sorted:
                msg_id = row.get(id_col) or json.dumps(row, sort_keys=True)
                if msg_id in seen_message_ids:
                    continue
                content = str(row.get(content_col) or "")
                if "[STOP_SEMUA_AGENT]" in content:
                    ts = str(row.get("created_at") or row.get("timestamp") or "")
                    if ts >= latest_stop_ts:
                        latest_stop_ts = ts

            if latest_stop_ts:
                STOP_CUTOFF_TS = latest_stop_ts
                for row in rows_sorted:
                    ts = str(row.get("created_at") or row.get("timestamp") or "")
                    if ts <= STOP_CUTOFF_TS:
                        msg_id = row.get(id_col) or json.dumps(row, sort_keys=True)
                        seen_message_ids.add(msg_id)
                _save_worker_stop_state(STOP_CUTOFF_TS, seen_message_ids)
                trigger_emergency_stop("Supabase [STOP_SEMUA_AGENT]")
                STOP_REQUESTED = False
                await asyncio.sleep(15 if hib_paused else CONFIG["poll_interval_sec"])
                continue

            if hib_paused:
                await asyncio.sleep(15)
                continue

            for row in rows_sorted:
                msg_id = row.get(id_col) or json.dumps(row, sort_keys=True)
                if msg_id in seen_message_ids:
                    continue
                seen_message_ids.add(msg_id)

                row_ts = str(row.get("created_at") or row.get("timestamp") or "")
                if STOP_CUTOFF_TS and row_ts and row_ts <= STOP_CUTOFF_TS:
                    continue

                content = str(row.get(content_col) or "")
                sender_name = str(row.get(DETECTED_MESSAGE_SCHEMA.get("sender_col", "sender")) or "").strip()
                sender_low = sender_name.lower()
                task_id = row.get("task_id")

                if "[RUN_SHOPEE_SCOUT]" in content:
                    json_match = re.search(r"\{.*\}", content, re.DOTALL)
                    if json_match:
                        try:
                            STOP_REQUESTED = False
                            cmd = json.loads(json_match.group(0))
                            kw_run = str(cmd.get("keyword") or "").strip()
                            raw_tid = cmd.get("task_id") if cmd.get("task_id") is not None else task_id
                            is_gen = (raw_tid is None) or (str(raw_tid).strip().lower() in ("", "general", "null"))
                            origin_r = normalize_origin_room_task_id(raw_tid, preserve_general=is_gen)
                            kw_n = re.sub(r"\s+", " ", kw_run.lower())
                            jk = f"{kw_n}::{origin_r}"
                            now_p = time.time()
                            if (
                                kw_n in IN_FLIGHT_KEYWORDS
                                or (jk in RECENT_DISCOVER_JOBS and (now_p - RECENT_DISCOVER_JOBS[jk]) < DISCOVER_COOLDOWN_SEC)
                                or (kw_n in RECENT_KEYWORD_COOLDOWN and (now_p - RECENT_KEYWORD_COOLDOWN[kw_n]) < DISCOVER_COOLDOWN_SEC)
                            ):
                                print(f"[SKIP-DUP] Konsumsi RUN_SHOPEE_SCOUT duplikat #{msg_id} ('{kw_run}', {origin_r}).")
                                continue
                            await run_stage1_discover(
                                keyword=kw_run,
                                max_products=int(cmd.get("limit", 20)),
                                task_id=raw_tid,
                                preserve_general_room=is_gen and str(task_id or "").strip().lower() in ("", "general"),
                            )
                        except asyncio.CancelledError:
                            print("[!] RUN_SHOPEE_SCOUT dibatalkan oleh STOP_SEMUA_AGENT.")
                        except Exception as exc:
                            print(f"[!] Error eksekusi RUN_SHOPEE_SCOUT: {exc}")

                elif re.search(r"\[CEK-SHOPEE:\s*([^\]]+)\]", content, flags=re.IGNORECASE):
                    if msg_id in processed_cek_ids:
                        continue
                    processed_cek_ids.add(msg_id)

                    # Hanya terima perintah ringkas berdiri sendiri dari RnD / Owner
                    if sender_low not in ("rnd", "owner", "pak bos tias"):
                        print(f"[SKIP-DUP] Abaikan [CEK-SHOPEE] #{msg_id} dari sender '{sender_name}' (bukan RnD/Owner).")
                        continue
                    stripped_c = content.strip()
                    low_c = stripped_c.lower()
                    if (
                        len(stripped_c) > 160
                        or any(
                            tag in content
                            for tag in ("[SHOPEE_SCOUT_ERROR]", "[SHOPEE_CANDIDATES_READY]", "[SHOPEE_SCOUT_CANDIDATES]", "[HASIL-SHOPEE")
                        )
                        or any(
                            phrase in low_c
                            for phrase in ("sudah", "tidak saya kirim ulang", "tolong jalankan", "jangan kirim")
                        )
                    ):
                        print(f"[SKIP-DUP] Abaikan [CEK-SHOPEE] #{msg_id} (pesan panjang/kutipan/instruksi).")
                        continue

                    m_cek = re.match(r"^(?:\[[^\]]+\]\s*)*\[CEK-SHOPEE:\s*([^\]]+)\]", stripped_c, flags=re.IGNORECASE)
                    if not m_cek:
                        print(f"[SKIP-DUP] Abaikan [CEK-SHOPEE] #{msg_id} (tag tidak berdiri di awal pesan).")
                        continue

                    msg_dt = parse_iso_utc(row_ts)
                    if msg_dt and msg_dt < startup_min_utc:
                        print(f"[*] [Startup Guard] Abaikan [CEK-SHOPEE] lama #{msg_id} (created_at={row_ts} > 5 menit sebelum worker aktif).")
                        continue

                    kw_cek = (m_cek.group(1) or "").strip().strip('"\'`')
                    if kw_cek:
                        origin_room = normalize_origin_room_task_id(task_id, preserve_general=True)
                        kw_n = re.sub(r"\s+", " ", kw_cek.lower())
                        jk = f"{kw_n}::{origin_room}"
                        now_p = time.time()
                        if (
                            kw_n in IN_FLIGHT_KEYWORDS
                            or (jk in RECENT_DISCOVER_JOBS and (now_p - RECENT_DISCOVER_JOBS[jk]) < DISCOVER_COOLDOWN_SEC)
                            or (kw_n in RECENT_KEYWORD_COOLDOWN and (now_p - RECENT_KEYWORD_COOLDOWN[kw_n]) < DISCOVER_COOLDOWN_SEC)
                        ):
                            print(f"[SKIP-DUP] Konsumsi [CEK-SHOPEE: {kw_cek}] duplikat #{msg_id} ({origin_room}, cooldown 5 menit/sedang jalan).")
                            continue
                        print(f"[+] [Auto-Scout Opsi A] Terdeteksi [CEK-SHOPEE: {kw_cek}] di ruang '{origin_room}' (pesan #{msg_id}).")
                        try:
                            STOP_REQUESTED = False
                            await run_stage1_discover(
                                keyword=kw_cek,
                                max_products=20,
                                task_id=origin_room,
                                preserve_general_room=True,
                            )
                        except asyncio.CancelledError:
                            print("[!] CEK-SHOPEE dibatalkan oleh STOP_SEMUA_AGENT.")
                        except Exception as exc:
                            print(f"[!] Error eksekusi CEK-SHOPEE: {exc}")
                            report_scout_error_to_room(kw_cek, origin_room, str(exc))

                elif "[QA_APPROVED_PRODUCTS]" in content.upper():
                    cmd = extract_valid_qa_approved_payload(content)
                    if not cmd:
                        print(f"[SKIP-DUP] Abaikan [QA_APPROVED_PRODUCTS] #{msg_id} tanpa payload JSON approved_products valid (tanpa cooldown).")
                        continue
                    approved = cmd.get("approved_products") or []
                    qa_tid = str(cmd.get("task_id") or task_id or "").strip() or None
                    q_key = qa_tid or f"msg-{msg_id}"
                    if ACTIVE_JOB is not None:
                        PENDING_QA_ENRICH_QUEUE[q_key] = {"approved": approved, "task_id": qa_tid, "msg_id": msg_id}
                        print(f"[+] [QA-Queue] Worker sedang sibuk — antrekan [QA_APPROVED_PRODUCTS] #{msg_id} ({qa_tid}) agar tidak terlewat.")
                    else:
                        try:
                            STOP_REQUESTED = False
                            await run_stage2_enrich_for_eksekusi(
                                approved_items=approved,
                                task_id=qa_tid,
                            )
                        except asyncio.CancelledError:
                            print("[!] QA_APPROVED_PRODUCTS dibatalkan oleh STOP_SEMUA_AGENT.")
                        except Exception as exc:
                            print(f"[!] Error eksekusi QA_APPROVED_PRODUCTS: {exc}")

            # Kuras antrean pending [QA_APPROVED_PRODUCTS] segera setelah worker bebas
            if PENDING_QA_ENRICH_QUEUE and ACTIVE_JOB is None and not STOP_REQUESTED:
                next_key = next(iter(PENDING_QA_ENRICH_QUEUE))
                qa_job = PENDING_QA_ENRICH_QUEUE.pop(next_key)
                print(f"[+] [QA-Queue] Mengeksekusi antrean [QA_APPROVED_PRODUCTS] #{qa_job['msg_id']} ({qa_job['task_id']})...")
                try:
                    await run_stage2_enrich_for_eksekusi(
                        approved_items=qa_job["approved"],
                        task_id=qa_job["task_id"],
                    )
                except asyncio.CancelledError:
                    print("[!] QA-Queue dibatalkan oleh STOP_SEMUA_AGENT.")
                except Exception as exc:
                    print(f"[!] Error eksekusi QA-Queue ({qa_job['task_id']}): {exc}")

        await asyncio.sleep(CONFIG["poll_interval_sec"])


async def run_daemon_bridge(enable_supabase_poll: bool = True) -> None:
    """Menjalankan HTTP Bridge lokal (:8765) untuk Web App + opsional Supabase Poller."""
    sys.stdout = _StdoutLogTee(sys.stdout)  # type: ignore[assignment]
    main_loop = asyncio.get_running_loop()

    class MuseLocalHandler(BaseHTTPRequestHandler):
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
                        "token_configured": _has_service_token_configured(),
                        "headless_mode": HEADLESS_MODE,
                        "browser_state": BROWSER_STATE,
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
                    self._send_json(404, {"ok": False, "error": "Chrome ShopeeScout sedang tidur/mati."})
                    return
                fut = asyncio.run_coroutine_threadsafe(capture_scout_screenshot(), main_loop)
                try:
                    png = fut.result(timeout=18)
                except Exception as exc:
                    self._send_json(500, {"ok": False, "error": str(exc)})
                    return
                if not png:
                    self._send_json(404, {"ok": False, "error": "Screenshot ShopeeScout tidak tersedia."})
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

            try:
                if route == "/stop-all":
                    trigger_emergency_stop("HTTP POST /stop-all")
                    ACTIVE_JOB = None
                    self._send_json(200, {"ok": True, "stopped": True, "worker": "shopee_scout", "job_generation": JOB_GENERATION})

                elif route == "/show-browser":
                    if is_port_open("127.0.0.1", CONFIG["cdp_port"]):
                        set_shopee_chrome_window_visibility(True)
                    else:
                        ensure_chrome_cdp_running(force_visible=True)
                    self._send_json(200, {"ok": True, "browser_state": BROWSER_STATE})

                elif route == "/hide-browser":
                    NEEDS_MANUAL_ACTION = False
                    MANUAL_REASON = ""
                    if is_port_open("127.0.0.1", CONFIG["cdp_port"]):
                        if ACTIVE_JOB is not None:
                            set_shopee_chrome_window_visibility(False)
                        else:
                            set_shopee_chrome_window_visibility(False)
                    self._send_json(200, {"ok": True, "browser_state": BROWSER_STATE, "needs_manual_action": False})

                elif route == "/discover":
                    STOP_REQUESTED = False
                    LAST_ACTIVITY_TS = time.time()

                    async def _wrapped_discover():
                        global ACTIVE_JOB, LAST_ACTIVITY_TS
                        ACTIVE_JOB = {
                            "task_id": body.get("task_id") or "discover",
                            "stage": "discover",
                            "percent": 25,
                            "detail": f"Scout Terlaris: {body['keyword']}",
                        }
                        try:
                            return await run_stage1_discover(
                                keyword=body["keyword"],
                                max_products=int(body.get("max_products", 20)),
                                task_id=body.get("task_id"),
                            )
                        finally:
                            ACTIVE_JOB = None
                            LAST_ACTIVITY_TS = time.time()

                    fut = asyncio.run_coroutine_threadsafe(_wrapped_discover(), main_loop)
                    ACTIVE_FUTURES.add(fut)
                    fut.add_done_callback(lambda f: ACTIVE_FUTURES.discard(f))
                    self._send_json(202, {"ok": True, "queued": True, "keyword": body["keyword"], "task_id": body.get("task_id")})

                elif route == "/qa-approved":
                    STOP_REQUESTED = False
                    LAST_ACTIVITY_TS = time.time()
                    approved = body if isinstance(body, list) else body.get("approved_products", [])

                    async def _wrapped_enrich():
                        global ACTIVE_JOB, LAST_ACTIVITY_TS
                        ACTIVE_JOB = {
                            "task_id": (body.get("task_id") if isinstance(body, dict) else None) or "enrich",
                            "stage": "qa_enrich",
                            "percent": 50,
                            "detail": f"Tarik detail {len(approved)} produk Shopee",
                        }
                        try:
                            return await run_stage2_enrich_for_eksekusi(
                                approved_items=approved,
                                task_id=body.get("task_id") if isinstance(body, dict) else None,
                            )
                        finally:
                            ACTIVE_JOB = None
                            LAST_ACTIVITY_TS = time.time()

                    fut = asyncio.run_coroutine_threadsafe(_wrapped_enrich(), main_loop)
                    ACTIVE_FUTURES.add(fut)
                    fut.add_done_callback(lambda f: ACTIVE_FUTURES.discard(f))
                    self._send_json(202, {"ok": True, "queued": True, "count": len(approved)})
                else:
                    self._send_json(404, {"error": f"Unknown route: {self.path}"})
            except Exception as exc:
                self._send_json(500, {"error": str(exc)})

    server = QuietThreadingHTTPServer((CONFIG["local_host"], CONFIG["local_port"]), MuseLocalHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    print(
        f"[*] Muse Creative Lab Local Scout Bridge aktif di http://{CONFIG['local_host']}:{CONFIG['local_port']} "
        f"(HEADLESS_MODE={HEADLESS_MODE}, Auto-Close Idle={IDLE_CLOSE_SEC}s)"
    )

    if not HEADLESS_MODE:
        try:
            ensure_chrome_cdp_running(force_visible=True)
            print(f"[+] Chrome profil ShopeeScout siap di port {CONFIG['cdp_port']}.")
        except Exception as exc:
            print(f"[!] Gagal membuka Chrome otomatis saat startup: {exc}")
    else:
        print("[*] Mode On-Demand Headless aktif: Chrome ShopeeScout standby (belum dibuka hingga ada job).")

    reaper_task = asyncio.create_task(idle_chrome_reaper())
    try:
        if enable_supabase_poll and CONFIG["supabase_key"]:
            await supabase_queue_poller()
        else:
            await asyncio.Event().wait()
    finally:
        reaper_task.cancel()


# ==============================================================================
# CLI ENTRYPOINT
# ==============================================================================
def main() -> None:
    parser = argparse.ArgumentParser(description="Muse Creative Lab - Shopee Scout (Scrapling)")
    parser.add_argument("--mode", choices=["daemon", "discover", "detail"], default="daemon")
    parser.add_argument("--keyword", type=str, default="charger hp fast charging")
    parser.add_argument("--limit", type=int, default=20)
    parser.add_argument("--task-id", type=str, default=None)
    parser.add_argument("--input", type=str, default="qa_approved.json")
    args = parser.parse_args()

    if args.mode == "daemon":
        asyncio.run(run_daemon_bridge(enable_supabase_poll=True))
    elif args.mode == "discover":
        asyncio.run(run_stage1_discover(keyword=args.keyword, max_products=args.limit, task_id=args.task_id))
    elif args.mode == "detail":
        raw = json.loads(Path(args.input).read_text(encoding="utf-8"))
        approved_list = raw if isinstance(raw, list) else raw.get("approved_products", [])
        asyncio.run(run_stage2_enrich_for_eksekusi(approved_items=approved_list, task_id=args.task_id))


if __name__ == "__main__":
    main()