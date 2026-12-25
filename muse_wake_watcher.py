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
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlparse
from urllib.request import Request, urlopen

from scrapling.fetchers import AsyncRemoteSession


# ==============================================================================
# KONFIGURASI MUSE WAKE WATCHER (:8767) — 4 AKUN MUSE ON-DEMAND HEADLESS
# ==============================================================================
ROLES_ORDER = ("Manager", "RnD", "Eksekusi", "QA")
ROLE_CDP_PORTS: dict[str, int] = {
    "Manager": 9224,
    "RnD": 9225,
    "Eksekusi": 9226,
    "QA": 9227,
}
ROLE_ALIASES: dict[str, str] = {r.lower(): r for r in ROLES_ORDER}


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


def _resolve_chrome_exe() -> str:
    env_exe = os.getenv("CHROME_EXE_PATH", "").strip()
    if env_exe and Path(env_exe).exists():
        return env_exe
    candidates = [
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        str(Path(os.environ.get("LOCALAPPDATA", "")) / "Google" / "Chrome" / "Application" / "chrome.exe"),
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    ]
    for c in candidates:
        if c and Path(c).exists():
            return c
    return r"C:\Program Files\Google\Chrome\Application\chrome.exe"


def _resolve_profile_root() -> Path:
    local_app = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(os.getenv("MUSE_CHROME_PROFILE_ROOT", str(Path(local_app) / "MuseCreativeLab" / "ChromeProfiles")))


CONFIG: dict[str, Any] = {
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
    "muse_url": os.getenv("MUSE_TARGET_URL", "https://muse.ai/"),
    "chrome_exe": _resolve_chrome_exe(),
    "profile_root": _resolve_profile_root(),
    "local_host": "127.0.0.1",
    "local_port": int(os.getenv("MUSE_WATCHER_PORT", "8767")),
    "headless_default": os.getenv("HEADLESS_MODE", "true").strip().lower() in ("1", "true", "yes"),
    "idle_timeout_sec": int(os.getenv("MUSE_IDLE_CLOSE_SEC", "600")),
    "poll_interval_sec": int(os.getenv("MUSE_POLL_INTERVAL_SEC", "10")),
}

WAKE_PROMPT_NATURAL = (
    "Halo, ada pesan baru untukmu di bridge. "
    "Tolong jalankan cek bridge sekarang dan proses sesuai tugasmu ya."
)
WAKE_DEBOUNCE_SEC = float(os.getenv("MUSE_WAKE_DEBOUNCE_SEC", "4"))
WAKE_COOLDOWN_SEC = float(os.getenv("MUSE_WAKE_COOLDOWN_SEC", "25"))

PENDING_WAKE_QUEUE: dict[str, list[dict[str, Any]]] = {r: [] for r in ROLES_ORDER}
PENDING_WAKE_TIMERS: dict[str, asyncio.Task[Any] | None] = {r: None for r in ROLES_ORDER}
LAST_WAKE_SENT_TS: dict[str, float] = {r: 0.0 for r in ROLES_ORDER}


def build_smart_wake_prompt(items: list[dict[str, Any]]) -> str:
    """Bangun teks pemicu natural Bahasa Indonesia (tanpa tanda kurung siku) lengkap dengan nomor pesan, pengirim, & task_id."""
    if not items:
        return WAKE_PROMPT_NATURAL

    seen_ids_order: list[str] = []
    for it in items:
        mid_str = str(it.get("id") or "").strip()
        if mid_str and mid_str not in seen_ids_order:
            seen_ids_order.append(mid_str)
    ids_label = ", ".join(seen_ids_order) if seen_ids_order else "terbaru"

    latest_sender = str(items[-1].get("sender") or "tim").strip()
    # Bersihkan kurung siku bila ada agar 100% aman dari filter Muse
    latest_sender = re.sub(r"[\[\]]", "", latest_sender) or "tim"

    chosen_tid = ""
    for it in reversed(items):
        tid_cand = re.sub(r"[\[\]]", "", str(it.get("task_id") or "").strip())
        if tid_cand and tid_cand.lower() not in ("general", "null", "none"):
            chosen_tid = tid_cand
            break

    if chosen_tid:
        return (
            f"Halo, ada pesan baru nomor {ids_label} dari {latest_sender} untuk ruang proyek {chosen_tid}. "
            f"Tolong jalankan cek bridge dan baca paket konteks ruang {chosen_tid} lewat /bridge/context, "
            f"lalu proses sesuai tugasmu ya."
        )
    return (
        f"Halo, ada pesan baru nomor {ids_label} dari {latest_sender} di ruang general. "
        f"Tolong jalankan cek bridge sekarang dan proses sesuai tugasmu ya."
    )

# ==============================================================================
# RING-BUFFER LOGGER & SSE STREAMING
# ==============================================================================
LOG_BUFFER: deque[dict[str, Any]] = deque(maxlen=200)
LOG_LOCK = threading.Lock()
SSE_SUBSCRIBERS: set[queue.Queue[dict[str, Any]]] = set()
LOG_FILE_PATH = os.getenv("STUDIO_LOG_FILE", "").strip()


def emit_log(message: str, role: str = "system", level: str = "info") -> None:
    entry = {
        "ts": datetime.now(timezone.utc).isoformat(),
        "worker": "muse",
        "role": role,
        "level": level,
        "message": str(message),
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
    line = f"[{datetime.now().strftime('%H:%M:%S')}] [{role}] {message}"
    try:
        if sys.stdout:
            print(line, flush=True)
    except Exception:
        pass
    if LOG_FILE_PATH:
        try:
            p = Path(LOG_FILE_PATH)
            p.parent.mkdir(parents=True, exist_ok=True)
            with p.open("a", encoding="utf-8") as fh:
                fh.write(line + "\n")
        except Exception:
            pass


# ==============================================================================
# STATE PER AGEN & MANAJEMEN CHROME ON-DEMAND
# ==============================================================================
AGENT_STATE: dict[str, dict[str, Any]] = {}
AGENT_LOCKS: dict[str, asyncio.Lock] = {}
ACTIVE_WAKE_TASKS: set[asyncio.Task[Any]] = set()
REALTIME_CONNECTED = False
STOP_REQUESTED = False
STOP_CUTOFF_TS = ""


def init_agent_states() -> None:
    root = Path(CONFIG["profile_root"])
    for role in ROLES_ORDER:
        AGENT_STATE[role] = {
            "role": role,
            "cdp_port": ROLE_CDP_PORTS[role],
            "profile_dir": str(root / role),
            "status": "idle",  # idle | waking | warm_headless | visible_manual | needs_login
            "last_wake_at": "",
            "last_activity_ts": 0.0,
            "pid": None,
            "proc": None,
            "last_error": "",
        }


def is_port_open(host: str, port: int, timeout: float = 0.15) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(timeout)
        return sock.connect_ex((host, port)) == 0


def kill_chrome_by_cdp_port(port: int, tracked_proc: subprocess.Popen[Any] | None = None) -> None:
    """Hentikan HANYA proses Chrome yang berjalan pada --remote-debugging-port=<port>."""
    if tracked_proc is not None:
        try:
            if tracked_proc.poll() is None:
                tracked_proc.terminate()
                try:
                    tracked_proc.wait(timeout=4)
                except Exception:
                    tracked_proc.kill()
        except Exception:
            pass
    try:
        ps_cmd = (
            f"Get-CimInstance Win32_Process -Filter \"Name='chrome.exe' OR Name='msedge.exe'\" | "
            f"Where-Object {{ $_.CommandLine -like '*--remote-debugging-port={port}*' }} | "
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


def launch_agent_chrome(role: str, headless: bool = True) -> str:
    st = AGENT_STATE[role]
    port = int(st["cdp_port"])
    cdp_url = f"http://127.0.0.1:{port}"

    want_mode = "warm_headless" if headless else "visible_manual"
    if is_port_open("127.0.0.1", port):
        if st["status"] == want_mode or (headless and st["status"] in ("warm_headless", "waking")):
            return cdp_url
        # Berbeda mode (misal headless -> visible): tutup dulu instance lama
        kill_chrome_by_cdp_port(port, st.get("proc"))
        st["proc"] = None
        st["pid"] = None
        time.sleep(0.8)

    profile_dir = Path(st["profile_dir"])
    profile_dir.mkdir(parents=True, exist_ok=True)
    for lock_name in ("SingletonLock", "SingletonCookie", "SingletonSocket"):
        lf = profile_dir / lock_name
        if lf.exists():
            try:
                lf.unlink()
            except OSError:
                pass

    args = [
        CONFIG["chrome_exe"],
        f"--remote-debugging-port={port}",
        f"--user-data-dir={profile_dir}",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-blink-features=AutomationControlled",
        "--window-size=1366,900",
    ]
    if headless:
        args.append("--headless=new")
    else:
        args.append("--new-window")
    args.append(CONFIG["muse_url"])

    emit_log(
        f"Meluncurkan Chrome {'headless' if headless else 'terlihat'} pada CDP :{port} ({profile_dir.name})",
        role=role,
    )
    proc = subprocess.Popen(
        args,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if headless else 0,
    )
    st["proc"] = proc
    st["pid"] = proc.pid
    st["last_activity_ts"] = time.time()

    for _ in range(30):
        if is_port_open("127.0.0.1", port):
            time.sleep(1.0)
            st["status"] = want_mode
            return cdp_url
        time.sleep(0.5)

    st["last_error"] = f"Timeout menunggu Chrome CDP :{port}"
    raise RuntimeError(st["last_error"])


def close_agent_chrome(role: str, reason: str = "idle") -> None:
    st = AGENT_STATE[role]
    port = int(st["cdp_port"])
    if is_port_open("127.0.0.1", port) or st.get("proc") is not None:
        kill_chrome_by_cdp_port(port, st.get("proc"))
        emit_log(f"Menutup Chrome CDP :{port} ({reason}).", role=role)
    st["proc"] = None
    st["pid"] = None
    st["status"] = "idle"


# ==============================================================================
# WAKE AGENT VIA CDP + LIVE SCREENSHOT
# ==============================================================================
_CHAT_INPUT_SELECTORS = (
    'textarea[placeholder*="Message" i]:visible',
    'div[contenteditable="true"][aria-placeholder*="Message" i]:visible',
    'div[contenteditable="true"][data-placeholder*="Message" i]:visible',
    'textarea:visible',
    'div[contenteditable="true"][role="textbox"]:visible',
    'div[contenteditable="true"]:visible',
    '[role="textbox"]:visible',
)

_MAIN_CHAT_SELECTORS = (
    'button:has-text("Main chat"):visible',
    'a:has-text("Main chat"):visible',
    '[role="button"]:has-text("Main chat"):visible',
    '[role="listitem"]:has-text("Main chat"):visible',
    'div:text-is("Main chat"):visible',
    'span:text-is("Main chat"):visible',
)

_SEND_BTN_SELECTOR = (
    'button[type="submit"]:visible, button[aria-label*="Send" i]:visible, '
    'button[aria-label*="Kirim" i]:visible'
)


def _extract_verify_marker(prompt_text: str) -> str:
    """Ambil penanda unik dari prompt wake (prioritas 'nomor <id>') untuk verifikasi DOM."""
    m = re.search(r"nomor\s+\d+", prompt_text, flags=re.IGNORECASE)
    if m:
        return m.group(0).strip()
    cleaned = re.sub(r"\s+", " ", (prompt_text or "").strip())
    return cleaned[:40] if len(cleaned) > 40 else cleaned


async def _find_ready_editor(page: Any) -> Any:
    """Cari kotak input chat Muse yang sudah visible dan enabled."""
    for sel in _CHAT_INPUT_SELECTORS:
        try:
            loc = page.locator(sel).last
            if await loc.count() > 0 and await loc.is_visible():
                try:
                    if not await loc.is_enabled():
                        continue
                except Exception:
                    pass
                return loc
        except Exception:
            continue
    return None


async def _ensure_main_chat_active(page: Any, role: str) -> bool:
    """Pastikan fokus berada di 'Main chat' (klik item 'Main chat' di sidebar kiri bila tersedia)."""
    for sel in _MAIN_CHAT_SELECTORS:
        try:
            loc = page.locator(sel).first
            if await loc.count() > 0 and await loc.is_visible():
                await loc.click(timeout=3000)
                await page.wait_for_timeout(400)
                return True
        except Exception:
            continue
    return False


async def _is_agent_connected_in_dom(page: Any) -> bool:
    """Cek apakah indikator status 'Connected' muncul pada halaman Muse (bukan Disconnected)."""
    try:
        return bool(
            await page.evaluate(
                """() => {
                    const txt = (document.body && document.body.innerText) ? document.body.innerText : "";
                    return /\\bconnected\\b/i.test(txt) && !/\\bdisconnected\\b/i.test(txt);
                }"""
            )
        )
    except Exception:
        return False


async def _count_marker_in_chat_dom(page: Any, marker: str) -> int:
    """Hitung jumlah kemunculan marker di DOM chat (mengecualikan elemen input/textarea/contenteditable)."""
    if not marker:
        return 0
    try:
        return int(
            await page.evaluate(
                """(targetRaw) => {
                    const target = (targetRaw || "").toLowerCase();
                    if (!target || !document.body) return 0;
                    const inputEls = new Set(
                        Array.from(document.querySelectorAll('textarea, [contenteditable="true"], [role="textbox"]'))
                    );
                    const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
                    let chatText = "";
                    let node;
                    while ((node = walker.nextNode())) {
                        let p = node.parentElement;
                        let insideInput = false;
                        while (p) {
                            if (inputEls.has(p)) {
                                insideInput = true;
                                break;
                            }
                            p = p.parentElement;
                        }
                        if (!insideInput && node.nodeValue) {
                            chatText += node.nodeValue + "\\n";
                        }
                    }
                    const lowerChat = chatText.toLowerCase();
                    let count = 0;
                    let idx = 0;
                    while ((idx = lowerChat.indexOf(target, idx)) !== -1) {
                        count++;
                        idx += target.length;
                    }
                    return count;
                }""",
                marker,
            )
        )
    except Exception:
        return 0


async def _read_editor_value(editor: Any) -> str:
    """Baca teks saat ini di dalam kotak input chat (kosong = '' bila pesan sudah terkirim)."""
    try:
        val = await editor.evaluate(
            """(el) => {
                if (!el) return "";
                const tag = (el.tagName || "").toUpperCase();
                if (tag === "TEXTAREA" || tag === "INPUT") {
                    return (el.value || "").trim();
                }
                return (el.innerText || el.textContent || "").trim();
            }"""
        )
        return str(val or "").strip()
    except Exception:
        return ""


async def wake_agent(
    role: str,
    reason: str = "bridge_message",
    prompt_text: str | None = None,
) -> dict[str, Any]:
    if role not in AGENT_STATE:
        return {"ok": False, "error": f"Role tidak dikenal: {role}"}

    if role not in AGENT_LOCKS:
        AGENT_LOCKS[role] = asyncio.Lock()

    final_prompt = re.sub(r"[\[\]]", "", (prompt_text or WAKE_PROMPT_NATURAL).strip()) or WAKE_PROMPT_NATURAL
    verify_marker = _extract_verify_marker(final_prompt)

    async with AGENT_LOCKS[role]:
        st = AGENT_STATE[role]
        prev_status = st["status"]
        port = int(st["cdp_port"])
        is_cold_start = (prev_status == "idle") or (not is_port_open("127.0.0.1", port))
        use_headless = False if prev_status == "visible_manual" else CONFIG["headless_default"]
        st["status"] = "waking"
        st["last_error"] = ""
        emit_log(
            f"Membangunkan {role} ({reason}, {'cold-start' if is_cold_start else 'warm'})...",
            role=role,
        )

        try:
            cdp_url = launch_agent_chrome(role, headless=use_headless)
            sent_ok = False
            needs_login = False
            editor_found = False
            dom_verify_failed = False

            async with AsyncRemoteSession(cdp_url=cdp_url, new_context=False) as session:
                async def wake_action(page):
                    nonlocal sent_ok, needs_login, editor_found, dom_verify_failed
                    try:
                        await page.wait_for_load_state("domcontentloaded", timeout=15000)
                    except Exception:
                        pass
                    await page.wait_for_timeout(1500)

                    cur_url = (page.url or "").lower()
                    if any(k in cur_url for k in ("accounts.google.com", "/login", "/signin", "auth.")):
                        needs_login = True
                        return

                    # 1. Cold-Start Guard: tunggu kotak input visible & enabled
                    wait_editor_deadline = time.time() + (15.0 if is_cold_start else 8.0)
                    editor = None
                    while time.time() < wait_editor_deadline:
                        cur_url = (page.url or "").lower()
                        if any(k in cur_url for k in ("accounts.google.com", "/login", "/signin", "auth.")):
                            needs_login = True
                            return
                        editor = await _find_ready_editor(page)
                        if editor is not None:
                            break
                        await page.wait_for_timeout(500)

                    if editor is None:
                        body_txt = ""
                        try:
                            body_txt = (await page.inner_text("body") or "").lower()
                        except Exception:
                            pass
                        if any(k in body_txt for k in ("sign in", "log in", "masuk ke akun")):
                            needs_login = True
                        return

                    editor_found = True

                    # Pastikan fokus berada di 'Main chat' (bukan side chat)
                    await _ensure_main_chat_active(page, role)

                    # Tunggu indikator 'Connected' atau minimal jeda stabilitas 3 detik ekstra saat cold-start
                    conn_deadline = time.time() + (10.0 if is_cold_start else 3.0)
                    connected_seen = False
                    cold_start_mark = time.time()
                    while time.time() < conn_deadline:
                        if await _is_agent_connected_in_dom(page):
                            connected_seen = True
                            break
                        await page.wait_for_timeout(500)

                    if is_cold_start:
                        elapsed_extra = time.time() - cold_start_mark
                        if connected_seen:
                            # Tetap beri jeda singkat agar hydration & socket benar-benar mapan
                            await page.wait_for_timeout(1000)
                        elif elapsed_extra < 3.0:
                            await page.wait_for_timeout(int((3.0 - elapsed_extra) * 1000))
                        emit_log(
                            f"Cold-start guard {role} selesai (Connected={connected_seen}).",
                            role=role,
                            level="info",
                        )

                    # Re-check editor setelah memastikan Main chat aktif & halaman stabil
                    editor = await _find_ready_editor(page) or editor

                    # 2. Hitung jumlah kemunculan marker unik sebelum mengirim (baseline DOM)
                    before_count = await _count_marker_in_chat_dom(page, verify_marker)

                    # Kirim + verifikasi DOM (1 percobaan utama + maks 2x retry)
                    max_attempts = 3
                    for attempt in range(1, max_attempts + 1):
                        if attempt > 1:
                            emit_log(
                                f"Verifikasi DOM {role} belum lolos (percobaan {attempt - 1}), jeda 3 dtk lalu retry {attempt - 1}/2...",
                                role=role,
                                level="warn",
                            )
                            await page.wait_for_timeout(3000)
                            await _ensure_main_chat_active(page, role)
                            editor = await _find_ready_editor(page)
                            if editor is None:
                                continue

                        try:
                            await editor.click(timeout=4000)
                        except Exception:
                            pass
                        await page.wait_for_timeout(200)

                        # Isi ulang input bila kosong (atau belum berisi prompt)
                        existing_val = await _read_editor_value(editor)
                        if not existing_val or verify_marker.lower() not in existing_val.lower():
                            try:
                                await editor.fill(final_prompt)
                            except Exception:
                                try:
                                    await page.keyboard.press("Control+A")
                                    await page.keyboard.press("Backspace")
                                except Exception:
                                    pass
                                await page.keyboard.insert_text(final_prompt)
                            await page.wait_for_timeout(300)

                        # Kirim via tombol kirim (bila ada & enabled) + fallback Enter
                        clicked_send = False
                        try:
                            send_btn = page.locator(_SEND_BTN_SELECTOR).last
                            if await send_btn.count() > 0 and await send_btn.is_visible():
                                if await send_btn.is_enabled():
                                    await send_btn.click(timeout=4000)
                                    clicked_send = True
                        except Exception:
                            clicked_send = False

                        if not clicked_send:
                            await page.keyboard.press("Enter")
                        else:
                            await page.wait_for_timeout(400)
                            if await _read_editor_value(editor):
                                await page.keyboard.press("Enter")

                        # Verifikasi nyata di DOM hingga 6 detik (tiap 0.5 detik)
                        verify_deadline = time.time() + 6.0
                        while time.time() < verify_deadline:
                            after_count = await _count_marker_in_chat_dom(page, verify_marker)
                            after_input = await _read_editor_value(editor)
                            if after_count > before_count and after_input == "":
                                sent_ok = True
                                break
                            await page.wait_for_timeout(500)

                        if sent_ok:
                            break

                    if not sent_ok:
                        dom_verify_failed = True

                await session.fetch(CONFIG["muse_url"], page_action=wake_action, network_idle=False, timeout=90000)

            now_iso = datetime.now(timezone.utc).isoformat()
            st["last_activity_ts"] = time.time()
            if needs_login:
                st["status"] = "needs_login"
                st["last_error"] = "Sesi login Muse perlu dibuka manual (klik Buka Chrome Sebentar)."
                emit_log(st["last_error"], role=role, level="warn")
                return {"ok": False, "role": role, "needs_login": True, "error": st["last_error"]}

            st["status"] = "visible_manual" if not use_headless else "warm_headless"
            if sent_ok:
                st["last_wake_at"] = now_iso
                st["last_error"] = ""
                emit_log(f"Wake prompt berhasil dikirim ke {role}.", role=role, level="info")
                return {"ok": True, "role": role, "status": st["status"], "last_wake_at": now_iso}

            if dom_verify_failed or editor_found:
                st["last_error"] = "Verifikasi DOM gagal: pesan tidak muncul di Main chat"
                emit_log(
                    f"[ERROR] {st['last_error']} (role={role}, marker='{verify_marker}')",
                    role=role,
                    level="error",
                )
            else:
                st["last_error"] = "Kotak input chat Muse tidak ditemukan pada halaman aktif."
                emit_log(f"[ERROR] {st['last_error']} (role={role})", role=role, level="error")
            return {"ok": False, "role": role, "error": st["last_error"]}
        except Exception as exc:
            st["last_error"] = str(exc)
            st["status"] = "visible_manual" if not use_headless else (
                "warm_headless" if is_port_open("127.0.0.1", int(st["cdp_port"])) else "idle"
            )
            emit_log(f"[ERROR] Gagal membangunkan {role}: {exc}", role=role, level="error")
            return {"ok": False, "role": role, "error": str(exc)}


async def capture_agent_screenshot(role: str) -> bytes | None:
    if role not in AGENT_STATE:
        return None
    port = int(AGENT_STATE[role]["cdp_port"])
    if not is_port_open("127.0.0.1", port):
        return None
    cdp_url = f"http://127.0.0.1:{port}"
    shot_bytes: bytes | None = None
    try:
        async with AsyncRemoteSession(cdp_url=cdp_url, new_context=False) as session:
            async def grab(page):
                nonlocal shot_bytes
                pages = page.context.pages
                target = pages[-1] if pages else page
                shot_bytes = await target.screenshot(type="png", full_page=False)

            await session.fetch(CONFIG["muse_url"], page_action=grab, network_idle=False, timeout=15000)
    except Exception as exc:
        emit_log(f"Gagal ambil screenshot {role}: {exc}", role=role, level="warn")
    return shot_bytes


# ==============================================================================
# KONEKTOR SUPABASE (HIBERNASI + REST BACKOFF + REALTIME LISTENER)
# ==============================================================================
def supabase_rest_get_ex(path: str) -> tuple[Any, int, float]:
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


def check_global_hibernation() -> bool:
    """Cek GET /bridge/hibernation (fallback ke REST app_settings)."""
    key = CONFIG["supabase_key"]
    if key:
        try:
            url = f"{CONFIG['supabase_url']}{CONFIG['bridge_function']}/hibernation"
            req = Request(
                url,
                headers={"Authorization": f"Bearer {key}", "apikey": key},
                method="GET",
            )
            with urlopen(req, timeout=8) as resp:
                data = json.loads(resp.read().decode("utf-8") or "{}")
                if isinstance(data, dict) and "paused" in data:
                    return bool(data["paused"])
        except Exception:
            pass
    rows, status, _ = supabase_rest_get_ex(
        "/rest/v1/app_settings?select=value&key=eq.agent_hibernation&limit=1"
    )
    if status == 200 and isinstance(rows, list) and rows:
        val = rows[0].get("value")
        if isinstance(val, bool):
            return val
        if isinstance(val, dict):
            return val.get("paused") is True
    return False


def resolve_target_roles(row: dict[str, Any]) -> list[str]:
    """Filter ketat penerima: abaikan pengirim sendiri, METRICS, [STATUS:...], dan #general non-relevan."""
    sender = str(row.get("sender") or "").strip()
    sender_low = sender.lower()
    recipient = str(row.get("recipient") or "").strip()
    recipient_low = recipient.lower()
    body = str(row.get("body") or "").strip()
    tid = str(row.get("task_id") or "").strip()

    if not body:
        return []
    if tid.upper() == "METRICS" or re.match(r"^\[(?:STATUS|REACT|LOG)\b", body, flags=re.IGNORECASE):
        return []

    targets: list[str] = []
    has_all_mention = bool(re.search(r"@semua\b", body, flags=re.IGNORECASE))
    if recipient_low == "semua" or has_all_mention:
        targets = [r for r in ROLES_ORDER if r.lower() != sender_low]
    else:
        if recipient_low in ROLE_ALIASES and recipient_low != sender_low:
            targets.append(ROLE_ALIASES[recipient_low])
        for r in ROLES_ORDER:
            if r.lower() == sender_low or r in targets:
                continue
            if re.search(rf"@{re.escape(r)}\b", body, flags=re.IGNORECASE):
                targets.append(r)

    return targets


def clear_pending_wake_queues() -> None:
    for r in ROLES_ORDER:
        PENDING_WAKE_QUEUE[r].clear()
        tm = PENDING_WAKE_TIMERS.get(r)
        if tm is not None and not tm.done():
            tm.cancel()
        PENDING_WAKE_TIMERS[r] = None


async def _flush_role_wake_queue(role: str) -> None:
    """Tunggu debounce 4 detik (+ sisa cooldown 25 detik per role) lalu gabungkan semua pesan ke 1x wake."""
    try:
        since_last = time.time() - float(LAST_WAKE_SENT_TS.get(role, 0.0))
        wait_sec = max(WAKE_DEBOUNCE_SEC, WAKE_COOLDOWN_SEC - since_last)
        if wait_sec > WAKE_DEBOUNCE_SEC:
            emit_log(
                f"Coalescing/cooldown {role}: menunggu {wait_sec:.1f} dtk sebelum mengirim 1x wake gabungan...",
                role=role,
                level="info",
            )
        await asyncio.sleep(wait_sec)

        items = list(PENDING_WAKE_QUEUE[role])
        PENDING_WAKE_QUEUE[role].clear()
        if not items or STOP_REQUESTED:
            return
        if check_global_hibernation():
            return

        smart_prompt = build_smart_wake_prompt(items)
        ids_summary = ",".join(str(i.get("id")) for i in items if i.get("id") is not None)
        LAST_WAKE_SENT_TS[role] = time.time()
        await wake_agent(role, reason=f"coalesced msg #{ids_summary}", prompt_text=smart_prompt)
    except asyncio.CancelledError:
        pass
    finally:
        PENDING_WAKE_TIMERS[role] = None
        # Jika ada pesan baru masuk tepat saat wake berlangsung, jadwalkan flush berikutnya
        if PENDING_WAKE_QUEUE[role] and not STOP_REQUESTED:
            nxt = asyncio.create_task(_flush_role_wake_queue(role))
            PENDING_WAKE_TIMERS[role] = nxt
            ACTIVE_WAKE_TASKS.add(nxt)
            nxt.add_done_callback(lambda fut: ACTIVE_WAKE_TASKS.discard(fut))


def enqueue_role_wake(role: str, row: dict[str, Any]) -> None:
    if role not in PENDING_WAKE_QUEUE:
        return
    PENDING_WAKE_QUEUE[role].append(
        {
            "id": row.get("id"),
            "sender": row.get("sender"),
            "task_id": row.get("task_id"),
        }
    )
    existing_timer = PENDING_WAKE_TIMERS.get(role)
    if existing_timer is None or existing_timer.done():
        t = asyncio.create_task(_flush_role_wake_queue(role))
        PENDING_WAKE_TIMERS[role] = t
        ACTIVE_WAKE_TASKS.add(t)
        t.add_done_callback(lambda fut: ACTIVE_WAKE_TASKS.discard(fut))


async def handle_incoming_message_row(row: dict[str, Any], seen_ids: set[Any]) -> None:
    global STOP_REQUESTED, STOP_CUTOFF_TS
    mid = row.get("id")
    if mid is None or mid in seen_ids:
        return
    seen_ids.add(mid)

    body = str(row.get("body") or "")
    row_ts = str(row.get("created_at") or "")
    is_emergency_stop = "[STOP_SEMUA_AGENT]" in body
    is_resume = "[RESUME_AGENT]" in body

    if is_emergency_stop:
        STOP_REQUESTED = True
        if row_ts >= STOP_CUTOFF_TS:
            STOP_CUTOFF_TS = row_ts
        emit_log(f"Menerima [STOP_SEMUA_AGENT] (#{mid}). Membatalkan antrean wake.", level="warn")
        clear_pending_wake_queues()
        for t in list(ACTIVE_WAKE_TASKS):
            if not t.done():
                t.cancel()
        ACTIVE_WAKE_TASKS.clear()
        return

    if STOP_CUTOFF_TS and row_ts and row_ts <= STOP_CUTOFF_TS:
        return

    if check_global_hibernation() and not is_resume:
        return

    targets = resolve_target_roles(row)
    if not targets:
        return

    STOP_REQUESTED = False
    tid_log = str(row.get("task_id") or "general").strip() or "general"
    emit_log(
        f"Pesan baru #{mid} ({row.get('sender')} -> {targets} | ruang: {tid_log}), antre coalescing {int(WAKE_DEBOUNCE_SEC)}d/cooldown {int(WAKE_COOLDOWN_SEC)}d...",
        level="info",
    )
    for r in targets:
        enqueue_role_wake(r, row)


async def idle_reaper_loop() -> None:
    """Tutup Chrome headless yang idle > idle_timeout_sec (default 10 menit) untuk menghemat RAM."""
    while True:
        await asyncio.sleep(30)
        now = time.time()
        timeout_sec = int(CONFIG["idle_timeout_sec"])
        for role in ROLES_ORDER:
            st = AGENT_STATE[role]
            if st["status"] == "warm_headless" and st["last_activity_ts"] > 0:
                if (now - float(st["last_activity_ts"])) > timeout_sec:
                    close_agent_chrome(role, reason=f"idle > {timeout_sec // 60} menit")


async def realtime_ws_loop(seen_ids: set[Any]) -> None:
    """Listener Supabase Realtime WebSocket (postgres_changes INSERT public.messages) dengan reconnect backoff."""
    global REALTIME_CONNECTED
    try:
        import websockets  # type: ignore
    except Exception:
        emit_log("Paket 'websockets' tidak tersedia; menggunakan fallback REST poll 10 detik.", level="info")
        return

    if not CONFIG["supabase_key"]:
        return

    ws_base = CONFIG["supabase_url"].replace("https://", "wss://").replace("http://", "ws://")
    ws_url = f"{ws_base}/realtime/v1/websocket?apikey={CONFIG['supabase_key']}&vsn=1.0.0"
    backoff = 2.0

    while True:
        try:
            async with websockets.connect(ws_url, ping_interval=25, ping_timeout=20) as ws:
                REALTIME_CONNECTED = True
                backoff = 2.0
                emit_log("Terhubung ke Supabase Realtime WebSocket (public.messages).", level="info")
                join_msg = {
                    "topic": "realtime:public:messages",
                    "event": "phx_join",
                    "payload": {
                        "config": {
                            "postgres_changes": [
                                {"event": "INSERT", "schema": "public", "table": "messages"}
                            ]
                        }
                    },
                    "ref": "1",
                }
                await ws.send(json.dumps(join_msg))

                async def heartbeat():
                    ref_i = 2
                    while True:
                        await asyncio.sleep(25)
                        await ws.send(json.dumps({"topic": "phoenix", "event": "heartbeat", "payload": {}, "ref": str(ref_i)}))
                        ref_i += 1

                hb_task = asyncio.create_task(heartbeat())
                try:
                    async for raw in ws:
                        try:
                            pkt = json.loads(raw)
                        except Exception:
                            continue
                        if pkt.get("event") == "postgres_changes":
                            rec = (pkt.get("payload") or {}).get("data", {}).get("record")
                            if isinstance(rec, dict) and rec.get("id") is not None:
                                await handle_incoming_message_row(rec, seen_ids)
                finally:
                    hb_task.cancel()
        except Exception as exc:
            REALTIME_CONNECTED = False
            sleep_sec = min(60.0, backoff + random.uniform(0.2, 1.5))
            emit_log(f"Realtime WS terputus ({exc}); reconnect dalam {sleep_sec:.1f} dtk...", level="warn")
            await asyncio.sleep(sleep_sec)
            backoff = min(60.0, backoff * 2.0)


async def rest_fallback_poller(seen_ids: set[Any]) -> None:
    """Fallback REST poll tiap 10 detik dengan exponential backoff + jitter."""
    initialized = False
    backoff_sec = 0.0
    while True:
        rows, status, retry_after = supabase_rest_get_ex(
            "/rest/v1/messages?select=id,sender,recipient,body,task_id,created_at&order=id.desc&limit=20"
        )
        if status == 0 or status == 429 or status >= 500 or not isinstance(rows, list):
            if retry_after > 0:
                sleep_sec = min(60.0, retry_after + random.uniform(0.2, 1.5))
            else:
                backoff_sec = 2.0 if backoff_sec <= 0 else min(60.0, backoff_sec * 2.0)
                sleep_sec = min(60.0, backoff_sec + random.uniform(0.0, min(2.0, backoff_sec * 0.25)))
            emit_log(f"REST poll backoff (HTTP {status or 'NET_ERR'}), coba lagi {sleep_sec:.1f} dtk.", level="warn")
            await asyncio.sleep(sleep_sec)
            continue

        backoff_sec = 0.0
        if not initialized:
            for r in rows:
                seen_ids.add(r.get("id"))
            initialized = True
            emit_log(f"Poller siap (baseline {len(seen_ids)} pesan lama dilewati).", level="info")
        else:
            for r in sorted(rows, key=lambda x: int(x.get("id") or 0)):
                await handle_incoming_message_row(r, seen_ids)

        await asyncio.sleep(int(CONFIG["poll_interval_sec"]))


# ==============================================================================
# LOCAL HTTP SERVER (:8767) — HEALTH, SSE LIVE-LOGS, SCREENSHOT, WAKE, SHOW/HIDE
# ==============================================================================
def _has_service_token_configured() -> bool:
    key = str(CONFIG.get("supabase_key") or "").strip()
    if not key:
        return False
    if key.startswith("sb_secret_") or bool(os.getenv("SUPABASE_SERVICE_ROLE_KEY") or _DOTENV.get("SUPABASE_SERVICE_ROLE_KEY")):
        return True
    return len(key) > 100


ALLOWED_RESTART_ORIGINS = {
    "",
    "https://muse-creative-lab.netlify.app",
    "http://localhost:5173",
    "http://127.0.0.1:5173",
}
RESTART_LOCK = threading.Lock()
LAST_RESTART_TS = 0.0
RESTART_COOLDOWN_SEC = 15.0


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
    init_agent_states()
    main_loop = asyncio.get_running_loop()

    class MuseWatcherHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            return

        def _send_json(self, code: int, data: Any) -> None:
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
            parsed = urlparse(self.path)
            route = parsed.path.rstrip("/")
            qs = parse_qs(parsed.query)

            if route == "/health":
                agents_summary = {}
                for r in ROLES_ORDER:
                    st = AGENT_STATE[r]
                    effective_status = st["status"]
                    if effective_status in ("warm_headless", "visible_manual"):
                        if not is_port_open("127.0.0.1", int(st["cdp_port"]), timeout=0.12):
                            effective_status = "idle"
                            st["status"] = "idle"
                            st["proc"] = None
                            st["pid"] = None
                    agents_summary[r] = {
                        "status": effective_status,
                        "cdp_port": st["cdp_port"],
                        "last_wake_at": st["last_wake_at"],
                        "pid": st["pid"],
                        "last_error": st["last_error"],
                    }
                self._send_json(
                    200,
                    {
                        "status": "ok",
                        "worker": "muse_wake_watcher",
                        "port": CONFIG["local_port"],
                        "token_configured": _has_service_token_configured(),
                        "realtime_connected": REALTIME_CONNECTED,
                        "headless_default": CONFIG["headless_default"],
                        "agents": agents_summary,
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
                raw_role = (qs.get("role") or [""])[0].strip()
                role = ROLE_ALIASES.get(raw_role.lower(), "")
                if not role:
                    self._send_json(400, {"ok": False, "error": "Query role wajib: Manager|RnD|Eksekusi|QA"})
                    return
                if not is_port_open("127.0.0.1", int(AGENT_STATE[role]["cdp_port"])):
                    self._send_json(404, {"ok": False, "error": f"Chrome profil {role} sedang tidur/mati."})
                    return
                fut = asyncio.run_coroutine_threadsafe(capture_agent_screenshot(role), main_loop)
                try:
                    png_bytes = fut.result(timeout=18)
                except Exception as exc:
                    self._send_json(500, {"ok": False, "error": str(exc)})
                    return
                if not png_bytes:
                    self._send_json(404, {"ok": False, "error": f"Screenshot {role} tidak tersedia."})
                    return
                try:
                    self.send_response(200)
                    self.send_header("Content-Type", "image/png")
                    self.send_header("Access-Control-Allow-Origin", "*")
                    self.send_header("Cache-Control", "no-store")
                    self.send_header("Content-Length", str(len(png_bytes)))
                    self.end_headers()
                    self.wfile.write(png_bytes)
                except (ConnectionAbortedError, BrokenPipeError):
                    pass
            else:
                self._send_json(404, {"error": f"Unknown route: {route}"})

        def do_POST(self):
            parsed = urlparse(self.path)
            route = parsed.path.rstrip("/")
            length = int(self.headers.get("Content-Length", 0))
            raw_body = self.rfile.read(length).decode("utf-8") if length else "{}"
            try:
                body = json.loads(raw_body) if raw_body.strip() else {}
            except json.JSONDecodeError:
                self._send_json(400, {"error": "Invalid JSON"})
                return

            if route == "/wake":
                raw_role = str(body.get("role") or "semua").strip()
                if raw_role.lower() == "semua":
                    targets = list(ROLES_ORDER)
                else:
                    matched = ROLE_ALIASES.get(raw_role.lower())
                    if not matched:
                        self._send_json(400, {"ok": False, "error": "role harus Manager|RnD|Eksekusi|QA|semua"})
                        return
                    targets = [matched]
                for r in targets:
                    asyncio.run_coroutine_threadsafe(wake_agent(r, reason="manual_api"), main_loop)
                self._send_json(202, {"ok": True, "queued": True, "roles": targets})

            elif route == "/show-browser":
                raw_role = str(body.get("role") or "").strip()
                role = ROLE_ALIASES.get(raw_role.lower(), "")
                if not role:
                    self._send_json(400, {"ok": False, "error": "role wajib diisi (Manager|RnD|Eksekusi|QA)"})
                    return
                try:
                    launch_agent_chrome(role, headless=False)
                    self._send_json(200, {"ok": True, "role": role, "status": "visible_manual"})
                except Exception as exc:
                    self._send_json(500, {"ok": False, "error": str(exc)})

            elif route == "/hide-browser":
                raw_role = str(body.get("role") or "").strip()
                role = ROLE_ALIASES.get(raw_role.lower(), "")
                if not role:
                    self._send_json(400, {"ok": False, "error": "role wajib diisi (Manager|RnD|Eksekusi|QA)"})
                    return
                close_agent_chrome(role, reason="hide-browser")
                AGENT_STATE[role]["last_error"] = ""
                self._send_json(200, {"ok": True, "role": role, "status": "idle"})

            elif route == "/stop-all":
                global STOP_REQUESTED
                STOP_REQUESTED = True
                clear_pending_wake_queues()
                for t in list(ACTIVE_WAKE_TASKS):
                    if not t.done():
                        t.cancel()
                ACTIVE_WAKE_TASKS.clear()
                close_all = bool(body.get("close_browsers", True))
                if close_all:
                    for r in ROLES_ORDER:
                        if AGENT_STATE[r]["status"] != "visible_manual" or body.get("force_all", False):
                            close_agent_chrome(r, reason="stop-all")
                emit_log("Perintah /stop-all diterima. Antrean wake dibersihkan.", level="warn")
                self._send_json(200, {"ok": True, "stopped": True, "worker": "muse_wake_watcher"})

            elif route == "/restart-studio":
                global LAST_RESTART_TS
                origin = (self.headers.get("Origin") or "").strip().rstrip("/")
                if origin not in ALLOWED_RESTART_ORIGINS:
                    emit_log(f"Menolak /restart-studio dari Origin tidak diizinkan: {origin}", level="warn")
                    self._send_json(403, {"ok": False, "error": "Origin tidak diizinkan."})
                    return

                auth_hdr = (self.headers.get("Authorization") or "").strip()
                if auth_hdr:
                    tok = auth_hdr[7:].strip() if auth_hdr.lower().startswith("bearer ") else auth_hdr
                    if len(tok) < 16:
                        self._send_json(401, {"ok": False, "error": "Token tidak valid."})
                        return

                with RESTART_LOCK:
                    now_ts = time.time()
                    if (now_ts - LAST_RESTART_TS) < RESTART_COOLDOWN_SEC:
                        rem = int(RESTART_COOLDOWN_SEC - (now_ts - LAST_RESTART_TS))
                        self._send_json(429, {"ok": False, "error": f"Cooldown restart aktif ({rem} dtk lagi)."})
                        return
                    LAST_RESTART_TS = now_ts

                vbs_path = Path(__file__).resolve().parent / "restart-background-studio.vbs"
                if not vbs_path.exists():
                    self._send_json(500, {"ok": False, "error": "restart-background-studio.vbs tidak ditemukan."})
                    return

                try:
                    creationflags = 0
                    if sys.platform == "win32":
                        creationflags = (
                            getattr(subprocess, "DETACHED_PROCESS", 0x00000008)
                            | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
                            | getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
                        )
                    subprocess.Popen(
                        ["wscript.exe", str(vbs_path)],
                        cwd=str(vbs_path.parent),
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        creationflags=creationflags,
                    )
                    emit_log("Perintah /restart-studio diterima. Meluncurkan restart-background-studio.vbs secara detached...", level="warn")
                    self._send_json(202, {"ok": True, "status": "restarting"})
                except Exception as exc:
                    self._send_json(500, {"ok": False, "error": f"Gagal meluncurkan restart: {exc}"})

            else:
                self._send_json(404, {"error": f"Unknown route: {route}"})

    server = QuietThreadingHTTPServer((CONFIG["local_host"], CONFIG["local_port"]), MuseWatcherHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    emit_log(
        f"Muse Wake Watcher aktif di http://{CONFIG['local_host']}:{CONFIG['local_port']} "
        f"(On-Demand Headless={CONFIG['headless_default']}, Idle Close={CONFIG['idle_timeout_sec']}s)"
    )

    seen_ids: set[Any] = set()
    await asyncio.gather(
        idle_reaper_loop(),
        realtime_ws_loop(seen_ids),
        rest_fallback_poller(seen_ids),
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Muse Creative Lab - Wake Watcher (:8767)")
    parser.add_argument("--mode", choices=["daemon"], default="daemon")
    parser.parse_args()
    asyncio.run(run_daemon())


if __name__ == "__main__":
    main()
