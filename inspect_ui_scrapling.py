import asyncio
import json
import socket
from datetime import datetime
from pathlib import Path
from typing import Any

from scrapling.fetchers import AsyncRemoteSession

CDP_HOST = "127.0.0.1"
CDP_PORT = 9223
CDP_URL = f"http://{CDP_HOST}:{CDP_PORT}"
NOTEBOOK_URL = "https://gemini.google.com/u/0/notebook/dade7c7a-e7a1-4a91-b0ea-712804259f93"
OUT_JSON = Path(__file__).resolve().parent / "debug_ui_gemini_neon.json"

HARVEST_JS = """(rootSelector) => {
    const INTERACTIVE = 'button, a, [role="menuitem"], [role="option"], [role="radio"], [role="combobox"], [role="listbox"], [role="switch"], [contenteditable="true"], textarea, input';
    const root = rootSelector ? document.querySelector(rootSelector) : document.body;
    if (!root) return [];

    function isVisible(el) {
        if (!el || !el.getBoundingClientRect) return false;
        const style = window.getComputedStyle(el);
        if (!style || style.display === 'none' || style.visibility === 'hidden' || style.opacity === '0') return false;
        const r = el.getBoundingClientRect();
        return r.width > 1 && r.height > 1;
    }

    function collectDeep(node, out = []) {
        if (!node) return out;
        if (node.querySelectorAll) {
            for (const el of node.querySelectorAll(INTERACTIVE)) {
                out.push(el);
            }
            for (const el of node.querySelectorAll('*')) {
                if (el.shadowRoot) collectDeep(el.shadowRoot, out);
            }
        }
        return out;
    }

    const seen = new Set();
    const items = [];
    for (const el of collectDeep(root)) {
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
        const subEl = el.querySelector ? el.querySelector('.sublabel, .subtitle, .description') : null;
        const sublabel = subEl ? (subEl.innerText || '').replace(/\\s+/g, ' ').trim().slice(0, 100) : '';
        if (!text && !ariaLabel && !dataTestId && !href && tag !== 'input' && tag !== 'textarea' && !el.isContentEditable) {
            continue;
        }
        const rect = el.getBoundingClientRect();
        items.push({
            tag,
            text,
            aria_label: ariaLabel,
            role,
            data_test_id: dataTestId,
            href,
            sublabel,
            x: Math.round(rect.x),
            y: Math.round(rect.y),
            w: Math.round(rect.width),
            h: Math.round(rect.height),
        });
    }
    return items.slice(0, 180);
}"""


def is_port_open(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(1.5)
        return s.connect_ex((host, port)) == 0


async def find_and_click_model_picker(page) -> dict[str, Any]:
    """Cari tombol pemilih model Gemini secara semantik dan klik dengan Playwright real click."""
    loc = page.locator('button[data-test-id="bard-mode-menu-button"], button[aria-label*="Open mode picker" i], button[aria-label*="mode picker" i]').first
    if await loc.count() > 0:
        aria = (await loc.get_attribute("aria-label") or "").strip()
        txt = (await loc.inner_text() or "").replace("\n", " ").strip()
        await loc.click()
        return {"clicked": True, "text": txt, "aria_label": aria, "method": "playwright_locator"}

    picked = await page.evaluate(
        """() => {
            const buttons = Array.from(document.querySelectorAll('button, [role="button"]'));
            const candidates = [];
            for (const b of buttons) {
                const r = b.getBoundingClientRect();
                if (r.width < 2 || r.height < 2) continue;
                const txt = (b.innerText || '').replace(/\\s+/g, ' ').trim();
                const aria = (b.getAttribute('aria-label') || '').trim();
                const hay = (txt + ' ' + aria).toLowerCase();
                if (/open mode picker|mode picker|helium|hydrogen|neon|carbon/.test(hay) && txt.length <= 60) {
                    candidates.push({ b, txt, aria, y: Math.round(r.y) });
                }
            }
            if (!candidates.length) return { clicked: false };
            const top = candidates[0];
            top.b.click();
            return { clicked: true, text: top.txt, aria_label: top.aria, method: 'js_click' };
        }"""
    )
    return picked or {"clicked": False}


async def inspect_overlay_for_neon_and_thinking(page) -> dict[str, Any]:
    """Panen seluruh elemen menu setelah klik mode picker (termasuk luar .cdk-overlay-container), lalu pilih Neon & cek Thinking High."""
    MENU_JS = """() => {
        const out = [];
        function walk(node) {
            if (!node || !node.querySelectorAll) return;
            for (const el of node.querySelectorAll('[role="menuitem"], [role="menuitemradio"], [role="option"], [role="radio"], gem-menu-item, .mat-mdc-menu-item, button')) {
                const r = el.getBoundingClientRect();
                if (r.width < 2 || r.height < 2) continue;
                const txt = (el.innerText || el.textContent || '').replace(/\\s+/g, ' ').trim();
                const aria = (el.getAttribute('aria-label') || '').trim();
                const role = (el.getAttribute('role') || '').trim();
                const tag = (el.tagName || '').toLowerCase();
                if (/menuitem|option|radio/i.test(role) || tag === 'gem-menu-item' || /neon|helium|hydrogen|carbon|thinking|fast|pro|flash|high|medium|low/i.test(txt + ' ' + aria)) {
                    out.push({ tag, role, text: txt.slice(0, 120), aria_label: aria.slice(0, 120), x: Math.round(r.x), y: Math.round(r.y) });
                }
            }
            for (const el of node.querySelectorAll('*')) {
                if (el.shadowRoot) walk(el.shadowRoot);
            }
        }
        walk(document.body);
        return out;
    }"""

    await page.wait_for_timeout(1200)
    menu_initial = await page.evaluate(MENU_JS)

    neon_clicked: dict[str, Any] = {"clicked": False}
    neon_loc = page.locator('[role="menuitem"], [role="menuitemradio"], [role="option"], [role="radio"], gem-menu-item, button').filter(has_text="Neon").first
    if await neon_loc.count() > 0:
        txt = (await neon_loc.inner_text() or "").replace("\n", " ").strip()[:120]
        await neon_loc.hover()
        await page.wait_for_timeout(400)
        await neon_loc.click()
        neon_clicked = {"clicked": True, "text": txt, "method": "playwright_locator"}

    await page.wait_for_timeout(1000)
    reopen = await find_and_click_model_picker(page)
    await page.wait_for_timeout(1000)
    menu_after_neon = await page.evaluate(MENU_JS)

    thinking_trigger: dict[str, Any] = {"clicked": False}
    think_loc = page.locator('gem-menu-item, [role="menuitem"], [role="menuitemradio"], button').filter(has_text="Thinking level").first
    if await think_loc.count() > 0:
        t_txt = (await think_loc.inner_text() or "").replace("\n", " ").strip()[:80]
        await think_loc.hover()
        await page.wait_for_timeout(400)
        await think_loc.click()
        thinking_trigger = {"clicked": True, "text": t_txt}

    menu_thinking = []
    if thinking_trigger.get("clicked"):
        await page.wait_for_timeout(1000)
        menu_thinking = await page.evaluate(MENU_JS)

    return {
        "overlay_initial": menu_initial,
        "neon_clicked": neon_clicked,
        "reopen_picker": reopen,
        "overlay_after_neon": menu_after_neon,
        "thinking_trigger": thinking_trigger,
        "overlay_thinking": menu_thinking,
    }


async def run_inspect() -> None:
    if not is_port_open(CDP_HOST, CDP_PORT):
        raise RuntimeError(
            f"Chrome FlowStudio tidak terdeteksi di {CDP_URL}. Jalankan mulai-semua-worker.bat terlebih dahulu."
        )

    snapshot: dict[str, Any] = {
        "inspected_at": datetime.now().isoformat(),
        "cdp_url": CDP_URL,
        "requested_url": NOTEBOOK_URL,
        "open_tabs": [],
        "final_url": "",
        "page_title": "",
        "interactive_elements": [],
        "model_picker_click": {},
        "overlay_inspection": {},
    }

    async with AsyncRemoteSession(cdp_url=CDP_URL, new_context=False) as session:
        async def inspect_action(page):
            snapshot["open_tabs"] = [p.url for p in page.context.pages]
            try:
                await page.wait_for_selector('button[aria-label*="Open mode picker" i]', timeout=15000)
            except Exception:
                pass
            await page.wait_for_timeout(1000)
            snapshot["final_url"] = page.url
            snapshot["page_title"] = await page.title()
            snapshot["interactive_elements"] = await page.evaluate(HARVEST_JS, None)
            snapshot["model_picker_click"] = await find_and_click_model_picker(page)
            if snapshot["model_picker_click"].get("clicked"):
                snapshot["overlay_inspection"] = await inspect_overlay_for_neon_and_thinking(page)

        await session.fetch(NOTEBOOK_URL, page_action=inspect_action, network_idle=False, timeout=60000)

    OUT_JSON.write_text(json.dumps(snapshot, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[+] UI Tree disimpan ke: {OUT_JSON}")
    print(f"[*] Final URL: {snapshot['final_url']}")
    print(f"[*] Title: {snapshot['page_title']}")
    print(f"[*] Open tabs: {len(snapshot['open_tabs'])} | Interactive elems: {len(snapshot['interactive_elements'])}")
    print(f"[*] Model picker clicked: {snapshot['model_picker_click']}")
    ov = snapshot.get("overlay_inspection") or {}
    print(f"[*] Overlay items: {len(ov.get('overlay_initial') or [])} | Neon clicked: {ov.get('neon_clicked')} | Thinking trigger: {ov.get('thinking_trigger')}")


if __name__ == "__main__":
    asyncio.run(run_inspect())
