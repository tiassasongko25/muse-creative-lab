"""
Gemini Web HTTP Engine (Nyawa 1 — Rp 0 Biaya API) untuk Muse Creative Lab Flow Studio (:8766).

Mengadopsi pola terbaik:
- Penyimpanan cookie terisolasi di ~/.muse-gemini-session/ (terkunci icacls di Windows, luar repo & luar Drive)
- Auto-harvest full cookie set pasca-build 20261119 dari Chrome C:\\FlowStudio (:9223) via CDP stealth
- Pre-flight daily quota check (cache 60 detik, fail-open aman saat format Google berubah)
- Direct HTTP image generation & multimodal vision via gemini-webapi (temporary chat bersih)
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import subprocess
import tempfile
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

SESSION_DIR = Path.home() / ".muse-gemini-session"
COOKIE_FILE = SESSION_DIR / "cookies.json"
CACHE_DIR = SESSION_DIR / "cache"

_SESSION_SECURED = False
_QUOTA_CACHE: dict[str, Any] = {"ts": 0.0, "data": None}
_QUOTA_CACHE_TTL_SEC = 60.0
_LAST_AUTH_EXPIRED = False
_MODELS_LOGGED_ONCE = False
_CACHED_MODELS_INFO: list[tuple[str, str]] = []

REQUIRED_PRIMARY_COOKIE = "__Secure-1PSID"
REQUIRED_SECONDARY_COOKIES = ("SID", "APISID", "__Secure-1PSIDTS")

# Exit code kontrak standar untuk dispatcher Hybrid 2-Nyawa
EXIT_OK = 0
EXIT_NO_IMAGE = 1
EXIT_AUTH_EXPIRED = 2
EXIT_MISSING_DEP = 3
EXIT_LIMIT_REACHED = 4
EXIT_HTTP_BROKEN = 5


def ensure_secure_session_dir() -> None:
    """Buat ~/.muse-gemini-session & cache/ lalu kunci izin Windows via icacls (hanya user aktif)."""
    global _SESSION_SECURED
    SESSION_DIR.mkdir(parents=True, exist_ok=True)
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    if _SESSION_SECURED:
        return
    _SESSION_SECURED = True
    if os.name == "nt":
        username = os.getenv("USERNAME") or ""
        if username:
            try:
                subprocess.run(
                    [
                        "icacls",
                        str(SESSION_DIR),
                        "/inheritance:r",
                        "/grant:r",
                        f"{username}:(OI)(CI)F",
                    ],
                    capture_output=True,
                    text=True,
                    timeout=8,
                    check=False,
                )
            except Exception:
                pass


def _redirect_gemini_cache_dir() -> None:
    """Arahkan cache internal gemini-webapi ke ~/.muse-gemini-session/cache (bukan %TEMP%)."""
    ensure_secure_session_dir()
    os.environ["GEMINI_WEBAPI_CACHE_DIR"] = str(CACHE_DIR)
    try:
        import gemini_webapi.utils.rotate_1psidts as rot_mod  # type: ignore

        if hasattr(rot_mod, "CACHE_DIR"):
            rot_mod.CACHE_DIR = CACHE_DIR
    except Exception:
        pass


def has_gemini_webapi() -> bool:
    try:
        import gemini_webapi  # type: ignore  # noqa: F401

        return True
    except Exception:
        return False


def load_saved_cookies() -> dict[str, Any]:
    """Muat payload cookie tersimpan dari COOKIE_FILE (JANGAN pernah print nilainya)."""
    if not COOKIE_FILE.exists():
        return {}
    try:
        data = json.loads(COOKIE_FILE.read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("cookies"), list):
            return data
    except Exception:
        pass
    return {}


def _cookies_to_map(cookie_list: list[dict[str, Any]]) -> dict[str, str]:
    out: dict[str, str] = {}
    for c in cookie_list:
        if not isinstance(c, dict):
            continue
        name = str(c.get("name") or "").strip()
        val = str(c.get("value") or "")
        if name and val:
            out[name] = val
    return out


def has_valid_cookie_set(cookie_list: list[dict[str, Any]] | None = None) -> bool:
    if cookie_list is None:
        cookie_list = load_saved_cookies().get("cookies") or []
    cmap = _cookies_to_map(cookie_list)
    if REQUIRED_PRIMARY_COOKIE not in cmap:
        return False
    return any(k in cmap for k in REQUIRED_SECONDARY_COOKIES)


def get_http_engine_status(driver: str = "hybrid") -> str:
    """Status ringkas mesin HTTP untuk GET /health."""
    drv = (driver or "hybrid").strip().lower()
    if drv == "browser_only":
        return "browser_only"
    if not has_gemini_webapi():
        return "missing_dependency"
    if not has_valid_cookie_set():
        return "cookie_missing"
    if _LAST_AUTH_EXPIRED:
        return "cookie_expired"
    return "ready"


def get_cached_quota() -> dict[str, Any]:
    """Kembalikan cache kuota terakhir tanpa melakukan panggilan jaringan (untuk /health cepat)."""
    cached = _QUOTA_CACHE.get("data")
    if isinstance(cached, dict):
        return dict(cached)
    return {
        "status": "unknown",
        "pct_left": None,
        "credits_left": None,
        "credits_total": None,
        "reset_at": None,
        "checked_at": None,
    }


async def harvest_cookies_from_flowstudio_cdp(
    cdp_url: str = "http://127.0.0.1:9223",
) -> dict[str, Any]:
    """
    Panen full cookie set Google/Gemini dari Chrome C:\\FlowStudio (:9223) via CDP stealth.
    Hanya detach klien CDP di akhir (JANGAN kill proses Chrome).
    """
    global _LAST_AUTH_EXPIRED
    ensure_secure_session_dir()

    pw = None
    browser = None
    try:
        try:
            from patchright.async_api import async_playwright  # type: ignore
        except Exception:
            from playwright.async_api import async_playwright  # type: ignore

        pw = await async_playwright().start()
        browser = await pw.chromium.connect_over_cdp(cdp_url, timeout=15000)
        contexts = browser.contexts
        if not contexts:
            return {"ok": False, "error": "Tidak ada browser context aktif di Chrome FlowStudio."}

        raw_cookies = await contexts[0].cookies(
            [
                "https://gemini.google.com",
                "https://google.com",
                "https://accounts.google.com",
            ]
        )
        # Deduplikasi berdasarkan (name, domain, path)
        dedup: dict[tuple[str, str, str], dict[str, Any]] = {}
        for c in raw_cookies or []:
            if not isinstance(c, dict):
                continue
            name = str(c.get("name") or "").strip()
            val = str(c.get("value") or "")
            if not name or not val:
                continue
            domain = str(c.get("domain") or ".google.com")
            path = str(c.get("path") or "/")
            dedup[(name, domain, path)] = {
                "name": name,
                "value": val,
                "domain": domain,
                "path": path,
                "secure": bool(c.get("secure", True)),
                "httpOnly": bool(c.get("httpOnly", False)),
                "expires": c.get("expires"),
            }

        cookie_list = list(dedup.values())
        if not has_valid_cookie_set(cookie_list):
            return {
                "ok": False,
                "cookie_count": len(cookie_list),
                "error": "Cookie wajib (__Secure-1PSID + SID/APISID/__Secure-1PSIDTS) belum ditemukan. Pastikan akun Google sudah login di Chrome FlowStudio.",
            }

        harvested_at = datetime.now().isoformat()
        payload = {
            "harvested_at": harvested_at,
            "cookie_count": len(cookie_list),
            "cookies": cookie_list,
        }
        COOKIE_FILE.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        _LAST_AUTH_EXPIRED = False
        _QUOTA_CACHE["ts"] = 0.0
        print(f"[+] [HTTP_ENGINE] Berhasil panen {len(cookie_list)} cookie sesi Google ke {COOKIE_FILE.name} (tanpa log nilai).")
        return {
            "ok": True,
            "cookie_count": len(cookie_list),
            "harvested_at": harvested_at,
        }
    except Exception as exc:
        return {"ok": False, "error": f"Gagal panen cookie CDP: {exc}"}
    finally:
        try:
            if browser is not None:
                await browser.close()
        except Exception:
            pass
        try:
            if pw is not None:
                await pw.stop()
        except Exception:
            pass


def _build_gemini_client_from_cookies(cookie_list: list[dict[str, Any]]):
    """Instansiasi GeminiClient dan injeksi full cookie set pasca-build 20261119."""
    _redirect_gemini_cache_dir()
    from gemini_webapi import GeminiClient  # type: ignore

    cmap = _cookies_to_map(cookie_list)
    psid = cmap.get("__Secure-1PSID")
    psidts = cmap.get("__Secure-1PSIDTS")
    client = GeminiClient(secure_1psid=psid, secure_1psidts=psidts)

    # Injeksi seluruh cookie pendukung (SID, HSID, SSID, APISID, SAPISID, dll.)
    if hasattr(client, "_cookies") and client._cookies is not None:
        for c in cookie_list:
            name = str(c.get("name") or "").strip()
            val = str(c.get("value") or "")
            if not name or not val:
                continue
            domain = str(c.get("domain") or ".google.com")
            secure = bool(c.get("secure", True))
            try:
                client._cookies.set(name, val, domain=domain, secure=secure)
            except Exception:
                try:
                    client._cookies.set(name, val)
                except Exception:
                    pass
    return client


async def _resolve_model_for_client(client, requested_model: str) -> tuple[Any, str]:
    """
    Resolusi model dinamis via client.list_models():
    Prioritas case-insensitive terhadap model_name/display_name/aliases:
    requested_model -> 'neon' -> 'carbon' -> 'pro' -> fallback default.
    """
    global _MODELS_LOGGED_ONCE, _CACHED_MODELS_INFO
    req = (requested_model or "neon").strip().lower()
    try:
        from gemini_webapi.constants import Model  # type: ignore
    except Exception:
        return requested_model or "unspecified", requested_model or "unspecified"

    models_list: list[Any] = []
    try:
        lm_fn = getattr(client, "list_models", None)
        if callable(lm_fn):
            raw_m = lm_fn()
            if asyncio.iscoroutine(raw_m):
                raw_m = await raw_m
            if isinstance(raw_m, list):
                models_list = [m for m in raw_m if getattr(m, "is_available", True) is not False]
    except Exception as exc_lm:
        if not _MODELS_LOGGED_ONCE:
            print(f"[*] [HTTP_ENGINE] list_models() dilewati ({exc_lm}).")

    if models_list:
        _CACHED_MODELS_INFO = [
            (str(getattr(m, "model_name", "") or ""), str(getattr(m, "display_name", "") or ""))
            for m in models_list
        ]
        if not _MODELS_LOGGED_ONCE:
            _MODELS_LOGGED_ONCE = True
            summary_m = ", ".join(f"({mn} | {dn})" for mn, dn in _CACHED_MODELS_INFO)
            print(f"[+] [HTTP_ENGINE] Model tersedia di akun ({len(_CACHED_MODELS_INFO)}): {summary_m}")
            print("[*] [HTTP_ENGINE] Info Thinking: gemini-webapi hanya mendukung boolean extended_thinking (tanpa dropdown Thinking level); memakai mode default cepat.")

        def _find_matching(keyword: str):
            kw = keyword.lower().strip()
            if not kw:
                return None
            # 1) Exact match pada model_name / display_name / aliases
            for m in models_list:
                mn = str(getattr(m, "model_name", "") or "").lower()
                dn = str(getattr(m, "display_name", "") or "").lower()
                aliases = [str(a).lower() for a in (getattr(m, "aliases", None) or [])]
                if kw == mn or kw == dn or kw in aliases:
                    return m
            # 2) Substring match pada model_name / display_name / aliases
            for m in models_list:
                mn = str(getattr(m, "model_name", "") or "").lower()
                dn = str(getattr(m, "display_name", "") or "").lower()
                aliases = [str(a).lower() for a in (getattr(m, "aliases", None) or [])]
                if kw in mn or kw in dn or any(kw in a for a in aliases):
                    return m
            return None

        # Jika diminta flash (mis. Vision Analyzer), prioritaskan flash
        if "flash" in req:
            prefs = [req, "flash"]
        else:
            prefs = [req, "neon", "carbon", "pro"]

        seen_p: set[str] = set()
        for p in prefs:
            if not p or p in seen_p:
                continue
            seen_p.add(p)
            hit = _find_matching(p)
            if hit is not None:
                mn = str(getattr(hit, "model_name", "") or p)
                dn = str(getattr(hit, "display_name", "") or mn)
                return hit, f"{mn} | {dn}"

    # Fallback bila list_models() kosong
    if "flash" in req:
        return Model.BASIC_FLASH, f"{Model.BASIC_FLASH.model_name} | Flash (fallback)"
    return Model.UNSPECIFIED, "unspecified | default-pro (fallback)"


def _classify_exception(exc: Exception) -> tuple[int, str, str]:
    """Klasifikasikan error gemini_webapi / httpx ke exit_code 1-5."""
    global _LAST_AUTH_EXPIRED
    cls_name = type(exc).__name__
    msg = str(exc or "").strip()
    low = f"{cls_name} {msg}".lower()

    if any(k in low for k in ("autherror", "401", "403", "unauthorized", "unauthenticated", "cookie", "expired", "login", "snlm0e")):
        _LAST_AUTH_EXPIRED = True
        return EXIT_AUTH_EXPIRED, "AUTH_EXPIRED", f"{cls_name}: {msg[:240]}"
    if any(k in low for k in ("usagelimit", "limit reached", "quota", "429", "daily limit", "exhausted", "too many requests")):
        return EXIT_LIMIT_REACHED, "LIMIT_REACHED", f"{cls_name}: {msg[:240]}"
    if any(k in low for k in ("modulenotfounderror", "importerror")):
        return EXIT_MISSING_DEP, "MISSING_DEPENDENCY", f"{cls_name}: {msg[:240]}"
    return EXIT_HTTP_BROKEN, "HTTP_PROTOCOL_BROKEN", f"{cls_name}: {msg[:240]}"


def _parse_quota_from_client(client) -> dict[str, Any]:
    """Ekstrak metrik kuota harian dari client.quotas / client.usage_info secara fail-open aman."""
    checked_at = datetime.now().isoformat()
    base: dict[str, Any] = {
        "status": "unknown",
        "pct_left": None,
        "credits_left": None,
        "credits_total": None,
        "reset_at": None,
        "checked_at": checked_at,
    }
    try:
        quotas = getattr(client, "quotas", None) or {}
        usage_info = getattr(client, "_usage_info", None) or {}

        # Cari bucket gambar atau bucket paling ketat di client.quotas
        best_bucket: dict[str, Any] | None = None
        if isinstance(quotas, dict) and quotas:
            for key, val in quotas.items():
                if not isinstance(val, dict):
                    continue
                k_low = str(key).lower()
                if any(w in k_low for w in ("image", "imagen", "banana", "generate")):
                    best_bucket = val
                    break
            if best_bucket is None:
                for val in quotas.values():
                    if isinstance(val, dict):
                        best_bucket = val
                        break

        if isinstance(best_bucket, dict):
            rem = best_bucket.get("remaining")
            tot = best_bucket.get("limit") or best_bucket.get("total")
            pct = best_bucket.get("remaining_pct") or best_bucket.get("pct_left")
            reset_raw = best_bucket.get("reset_at") or best_bucket.get("reset_time") or best_bucket.get("resets_at")

            if rem is not None and tot:
                try:
                    rem_i = int(rem)
                    tot_i = int(tot)
                    base["credits_left"] = max(0, rem_i)
                    base["credits_total"] = max(1, tot_i)
                    base["pct_left"] = max(0, min(100, int(round((rem_i / float(tot_i)) * 100))))
                except Exception:
                    pass
            elif pct is not None:
                try:
                    base["pct_left"] = max(0, min(100, int(round(float(pct)))))
                except Exception:
                    pass

            if reset_raw:
                base["reset_at"] = str(reset_raw)

        # Fallback: baca usage_info bila pct_left masih None
        if base["pct_left"] is None and isinstance(usage_info, dict) and usage_info:
            for val in usage_info.values():
                if isinstance(val, dict):
                    used_pct = val.get("used_pct") or val.get("percent_used")
                    rem_pct = val.get("remaining_pct") or val.get("percent_remaining")
                    if rem_pct is not None:
                        try:
                            base["pct_left"] = max(0, min(100, int(round(float(rem_pct)))))
                        except Exception:
                            pass
                    elif used_pct is not None:
                        try:
                            base["pct_left"] = max(0, min(100, int(round(100.0 - float(used_pct)))))
                        except Exception:
                            pass
                    if not base["reset_at"] and (val.get("reset_at") or val.get("resets_at")):
                        base["reset_at"] = str(val.get("reset_at") or val.get("resets_at"))
                    if base["pct_left"] is not None:
                        break

        if base["credits_left"] == 0 or base["pct_left"] == 0:
            base["status"] = "limit_reached"
        elif base["pct_left"] is not None or base["credits_left"] is not None:
            base["status"] = "ok"
        else:
            # Fail-open: sesi init berhasil tetapi struktur kuota tidak mencantumkan angka
            base["status"] = "unknown"
    except Exception:
        base["status"] = "unknown"
    return base


async def check_daily_quota(force_refresh: bool = False) -> dict[str, Any]:
    """
    Pre-flight cek sisa kuota harian Gemini Web via HTTP (timeout 12 dtk, cache 60 dtk).
    Fail-open aman: mengembalikan status='unknown' jika format respons berubah (tidak memblokir pipeline).
    """
    global _LAST_AUTH_EXPIRED
    now = time.time()
    if (
        not force_refresh
        and _QUOTA_CACHE.get("data") is not None
        and (now - float(_QUOTA_CACHE.get("ts") or 0.0)) < _QUOTA_CACHE_TTL_SEC
    ):
        return dict(_QUOTA_CACHE["data"])

    checked_at = datetime.now().isoformat()
    if not has_gemini_webapi():
        res = {
            "status": "unknown",
            "pct_left": None,
            "credits_left": None,
            "credits_total": None,
            "reset_at": None,
            "checked_at": checked_at,
        }
        _QUOTA_CACHE.update({"ts": now, "data": res})
        return res

    saved = load_saved_cookies()
    cookie_list = saved.get("cookies") or []
    if not has_valid_cookie_set(cookie_list):
        res = {
            "status": "auth_expired",
            "pct_left": None,
            "credits_left": None,
            "credits_total": None,
            "reset_at": None,
            "checked_at": checked_at,
        }
        _QUOTA_CACHE.update({"ts": now, "data": res})
        return res

    client = None
    try:
        client = _build_gemini_client_from_cookies(cookie_list)
        await asyncio.wait_for(
            client.init(timeout=12, auto_close=False, auto_refresh=True, verbose=False),
            timeout=12.0,
        )
        _LAST_AUTH_EXPIRED = False
        res = _parse_quota_from_client(client)
    except Exception as exc:
        code, _, _ = _classify_exception(exc)
        status = "auth_expired" if code == EXIT_AUTH_EXPIRED else ("limit_reached" if code == EXIT_LIMIT_REACHED else "unknown")
        res = {
            "status": status,
            "pct_left": 0 if status == "limit_reached" else None,
            "credits_left": 0 if status == "limit_reached" else None,
            "credits_total": None,
            "reset_at": None,
            "checked_at": checked_at,
        }
    finally:
        if client is not None:
            try:
                await client.close()
            except Exception:
                pass

    _QUOTA_CACHE.update({"ts": time.time(), "data": res})
    return dict(res)


def _prepare_lightweight_jpegs(ref_paths: list[str] | None) -> tuple[list[Path], list[Path]]:
    """
    Siapkan salinan JPEG ringan (<= 1280px) di CACHE_DIR untuk upload cepat & anti-overload.
    Mengembalikan (paths_to_upload, temp_files_to_cleanup).
    """
    ensure_secure_session_dir()
    upload_list: list[Path] = []
    temp_files: list[Path] = []
    for raw_p in ref_paths or []:
        if not raw_p:
            continue
        p = Path(raw_p)
        if not p.exists() or not p.is_file():
            continue
        try:
            from PIL import Image  # type: ignore

            with Image.open(p) as im:
                rgb = im.convert("RGB")
                w, h = rgb.size
                max_side = max(w, h)
                if max_side > 1280:
                    scale = 1280.0 / float(max_side)
                    rgb = rgb.resize((max(1, int(w * scale)), max(1, int(h * scale))), Image.Resampling.LANCZOS)
                tmp_jpg = CACHE_DIR / f"ref_{uuid.uuid4().hex[:10]}.jpg"
                rgb.save(tmp_jpg, "JPEG", quality=88, optimize=True)
                upload_list.append(tmp_jpg)
                temp_files.append(tmp_jpg)
        except Exception:
            upload_list.append(p)
    return upload_list, temp_files


async def generate_image_http(
    prompt: str,
    ref_paths: list[str] | None = None,
    output_path: str = "",
    aspect_ratio: str = "9:16",
    model: str = "neon",
    timeout: int = 180,
    require_portrait: bool = False,
) -> dict[str, Any]:
    """
    Generate gambar langsung via HTTP (gemini-webapi) memakai sesi chat bersih (temporary=True).
    Mengembalikan dict terstruktur dengan exit_code 0-5.
    """
    global _LAST_AUTH_EXPIRED
    if not has_gemini_webapi():
        return {
            "ok": False,
            "exit_code": EXIT_MISSING_DEP,
            "reason": "MISSING_DEPENDENCY",
            "detail": "Paket gemini-webapi belum terpasang di .venv.",
            "model_used": model,
            "response_snippet": "",
        }

    saved = load_saved_cookies()
    cookie_list = saved.get("cookies") or []
    if not has_valid_cookie_set(cookie_list):
        return {
            "ok": False,
            "exit_code": EXIT_AUTH_EXPIRED,
            "reason": "AUTH_EXPIRED",
            "detail": "Cookie sesi Gemini belum tersedia atau tidak lengkap.",
            "model_used": model,
            "response_snippet": "",
        }

    out_p = Path(output_path)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    upload_files, temp_files = _prepare_lightweight_jpegs(ref_paths)

    final_prompt = (prompt or "").strip()
    if aspect_ratio and aspect_ratio not in final_prompt:
        final_prompt = f"{final_prompt}\nAspect ratio: {aspect_ratio}."
    if not final_prompt.lower().startswith("generate an image:"):
        final_prompt = f"Generate an image: {final_prompt}"

    client = None
    model_used = model
    try:
        client = _build_gemini_client_from_cookies(cookie_list)
        await asyncio.wait_for(
            client.init(timeout=min(45, timeout), auto_close=False, auto_refresh=True, verbose=False),
            timeout=45.0,
        )
        _LAST_AUTH_EXPIRED = False

        # Perbarui cache kuota dari metadata init sekaligus
        q_snapshot = _parse_quota_from_client(client)
        _QUOTA_CACHE.update({"ts": time.time(), "data": q_snapshot})
        if q_snapshot.get("status") == "limit_reached":
            return {
                "ok": False,
                "exit_code": EXIT_LIMIT_REACHED,
                "reason": "LIMIT_REACHED",
                "detail": f"Kuota gambar harian Gemini habis (reset: {q_snapshot.get('reset_at') or '-'}).",
                "model_used": model_used,
                "response_snippet": "",
            }

        resolved_model, model_used = await _resolve_model_for_client(client, model)
        response = await asyncio.wait_for(
            client.generate_content(
                final_prompt,
                files=upload_files if upload_files else None,
                model=resolved_model,
                temporary=True,
            ),
            timeout=float(timeout),
        )

        resp_text = str(getattr(response, "text", "") or "").strip()
        resp_low = resp_text.lower()
        images = list(getattr(response, "images", None) or [])

        if not images:
            if any(k in resp_low for k in ("limit was reached", "daily limit", "quota", "reached your limit")):
                return {
                    "ok": False,
                    "exit_code": EXIT_LIMIT_REACHED,
                    "reason": "LIMIT_REACHED",
                    "detail": resp_text[:240],
                    "model_used": model_used,
                    "response_snippet": resp_text[:240],
                }
            return {
                "ok": False,
                "exit_code": EXIT_NO_IMAGE,
                "reason": "NO_IMAGE_GENERATED",
                "detail": resp_text[:240] or "Gemini HTTP tidak mengembalikan gambar.",
                "model_used": model_used,
                "response_snippet": resp_text[:240],
            }

        # Simpan gambar resolusi penuh (full_size=True)
        first_img = images[0]
        try:
            saved_path_str = await asyncio.wait_for(
                first_img.save(path=str(out_p.parent), filename=out_p.name, full_size=True, verbose=False),
                timeout=60.0,
            )
        except TypeError:
            saved_path_str = await asyncio.wait_for(
                first_img.save(path=str(out_p.parent), filename=out_p.name, verbose=False),
                timeout=60.0,
            )
        actual_p = Path(saved_path_str) if saved_path_str else out_p
        if actual_p.exists() and actual_p.resolve() != out_p.resolve():
            out_p.write_bytes(actual_p.read_bytes())
            try:
                actual_p.unlink(missing_ok=True)
            except Exception:
                pass

        if not out_p.exists() or out_p.stat().st_size <= 10_240:
            try:
                out_p.unlink(missing_ok=True)
            except Exception:
                pass
            return {
                "ok": False,
                "exit_code": EXIT_NO_IMAGE,
                "reason": "NO_IMAGE_GENERATED",
                "detail": "File gambar hasil unduhan HTTP <= 10 KB.",
                "model_used": model_used,
                "response_snippet": resp_text[:240],
            }

        # Validasi dimensi, konversi bersih ke PNG bila ekstensi .png, & cek require_portrait
        img_w, img_h = 0, 0
        try:
            from PIL import Image  # type: ignore

            with Image.open(out_p) as pil_im:
                pil_im.load()
                img_w, img_h = pil_im.size
                src_fmt = (pil_im.format or "").upper()
                if out_p.suffix.lower() == ".png" and src_fmt != "PNG":
                    pil_im.convert("RGBA" if pil_im.mode in ("RGBA", "LA") else "RGB").save(out_p, "PNG")
        except Exception as exc_pil:
            try:
                out_p.unlink(missing_ok=True)
            except Exception:
                pass
            return {
                "ok": False,
                "exit_code": EXIT_HTTP_BROKEN,
                "reason": "HTTP_PROTOCOL_BROKEN",
                "detail": f"Header gambar tidak valid (PIL gagal: {exc_pil}).",
                "model_used": model_used,
                "response_snippet": resp_text[:240],
            }

        if require_portrait and img_w > 0 and img_h > 0 and img_w > img_h:
            try:
                out_p.unlink(missing_ok=True)
            except Exception:
                pass
            return {
                "ok": False,
                "exit_code": EXIT_NO_IMAGE,
                "reason": "WRONG_ASPECT_RATIO",
                "detail": f"Hasil HTTP keluar landscape ({img_w}x{img_h}), wajib portrait 9:16.",
                "model_used": model_used,
                "response_snippet": resp_text[:240],
            }

        final_bytes = out_p.stat().st_size
        return {
            "ok": True,
            "exit_code": EXIT_OK,
            "reason": "OK",
            "detail": f"Tersimpan {out_p.name} ({img_w}x{img_h}, {final_bytes} bytes)",
            "width": img_w,
            "height": img_h,
            "bytes": final_bytes,
            "model_used": model_used,
            "response_snippet": resp_text[:240],
        }
    except asyncio.TimeoutError:
        return {
            "ok": False,
            "exit_code": EXIT_HTTP_BROKEN,
            "reason": "HTTP_PROTOCOL_BROKEN",
            "detail": f"Timeout HTTP {timeout} detik menunggu respons gambar Gemini.",
            "model_used": model_used,
            "response_snippet": "",
        }
    except Exception as exc:
        code, reason, detail = _classify_exception(exc)
        return {
            "ok": False,
            "exit_code": code,
            "reason": reason,
            "detail": detail,
            "model_used": model_used,
            "response_snippet": "",
        }
    finally:
        for tf in temp_files:
            try:
                tf.unlink(missing_ok=True)
            except Exception:
                pass
        if client is not None:
            try:
                await client.close()
            except Exception:
                pass


async def analyze_vision_http(
    prompt: str,
    image_paths: list[str],
    model: str = "gemini-flash",
    timeout: int = 90,
) -> dict[str, Any]:
    """
    Analisis multimodal vision (teks murni bebas artefak DOM) langsung via HTTP gemini-webapi.
    """
    global _LAST_AUTH_EXPIRED
    if not has_gemini_webapi():
        return {
            "ok": False,
            "exit_code": EXIT_MISSING_DEP,
            "reason": "MISSING_DEPENDENCY",
            "text": "",
            "model_used": model,
        }

    saved = load_saved_cookies()
    cookie_list = saved.get("cookies") or []
    if not has_valid_cookie_set(cookie_list):
        return {
            "ok": False,
            "exit_code": EXIT_AUTH_EXPIRED,
            "reason": "AUTH_EXPIRED",
            "text": "",
            "model_used": model,
        }

    upload_files, temp_files = _prepare_lightweight_jpegs(image_paths)
    if not upload_files:
        return {
            "ok": False,
            "exit_code": EXIT_NO_IMAGE,
            "reason": "NO_IMAGE_GENERATED",
            "text": "",
            "model_used": model,
        }

    client = None
    model_used = model
    try:
        client = _build_gemini_client_from_cookies(cookie_list)
        await asyncio.wait_for(
            client.init(timeout=min(30, timeout), auto_close=False, auto_refresh=True, verbose=False),
            timeout=30.0,
        )
        _LAST_AUTH_EXPIRED = False
        resolved_model, model_used = await _resolve_model_for_client(client, model)
        response = await asyncio.wait_for(
            client.generate_content(
                prompt,
                files=upload_files,
                model=resolved_model,
                temporary=True,
            ),
            timeout=float(timeout),
        )
        txt = str(getattr(response, "text", "") or "").strip()
        if not txt:
            return {
                "ok": False,
                "exit_code": EXIT_NO_IMAGE,
                "reason": "NO_IMAGE_GENERATED",
                "text": "",
                "model_used": model_used,
            }
        return {
            "ok": True,
            "exit_code": EXIT_OK,
            "reason": "OK",
            "text": txt,
            "model_used": model_used,
        }
    except asyncio.TimeoutError:
        return {
            "ok": False,
            "exit_code": EXIT_HTTP_BROKEN,
            "reason": "HTTP_PROTOCOL_BROKEN",
            "text": "",
            "model_used": model_used,
        }
    except Exception as exc:
        code, reason, detail = _classify_exception(exc)
        return {
            "ok": False,
            "exit_code": code,
            "reason": reason,
            "text": "",
            "detail": detail,
            "model_used": model_used,
        }
    finally:
        for tf in temp_files:
            try:
                tf.unlink(missing_ok=True)
            except Exception:
                pass
        if client is not None:
            try:
                await client.close()
            except Exception:
                pass
