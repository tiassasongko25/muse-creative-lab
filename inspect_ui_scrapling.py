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
NOTEBOOK_URL = "https://gemini.google.com/u/2/notebook/dade7c7a-e7a1-4a91-b0ea-712804259f93"
OUT_JSON = Path(__file__).resolve().parent / "debug_ui_tree.json"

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
    loc = page.locator('button[aria-label*="Open mode picker" i], button[aria-label*="mode picker" i], button[aria-label*="model" i]').first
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


async def inspect_overlay_for_helium_and_thinking(page) -> dict[str, Any]:
    """Panen seluruh elemen baru di halaman & overlay setelah klik mode picker, lalu pilih Helium & cek Thinking High."""
    await page.wait_for_timeout(1200)
    overlay_initial = await page.evaluate(HARVEST_JS, ".cdk-overlay-container")
    full_after_picker = await page.evaluate(HARVEST_JS, None)

    helium_clicked: dict[str, Any] = {"clicked": False}
    helium_loc = page.locator('button, [role="menuitem"], [role="menuitemradio"], [role="option"], [role="radio"]').filter(has_text="Helium").first
    if await helium_loc.count() > 0:
        txt = (await helium_loc.inner_text() or "").replace("\n", " ").strip()[:100]
        await helium_loc.hover()
        await page.wait_for_timeout(500)
        await helium_loc.click()
        helium_clicked = {"clicked": True, "text": txt, "method": "playwright_locator"}
    else:
        helium_clicked = await page.evaluate(
            """() => {
                const nodes = Array.from(document.querySelectorAll('button, [role="menuitem"], [role="menuitemradio"], [role="option"], [role="radio"], .sublabel, div'));
                for (const el of nodes) {
                    const txt = (el.innerText || '').replace(/\\s+/g, ' ').trim();
                    if (/helium/i.test(txt) && txt.length <= 120) {
                        const target = el.closest('button, [role="menuitem"], [role="menuitemradio"], [role="option"], [role="radio"]') || el;
                        const r = target.getBoundingClientRect();
                        if (r.width > 2 && r.height > 2) {
                            target.click();
                            return { clicked: true, text: (target.innerText || '').replace(/\\s+/g, ' ').trim().slice(0, 100), method: 'js_click' };
                        }
                    }
                }
                return { clicked: false };
            }"""
        )

    await page.wait_for_timeout(1200)
    overlay_after_helium = await page.evaluate(HARVEST_JS, ".cdk-overlay-container")
    full_after_helium = await page.evaluate(HARVEST_JS, None)

    thinking_trigger: dict[str, Any] = {"clicked": False}
    think_loc = page.locator(
        'button[aria-label*="thinking" i], button[aria-label*="reasoning" i], button[aria-label*="effort" i], button:has-text("Medium"), button:has-text("Low"), button:has-text("High"), button:has-text("Thinking")'
    ).first
    if await think_loc.count() > 0:
        t_aria = (await think_loc.get_attribute("aria-label") or "").strip()
        t_txt = (await think_loc.inner_text() or "").replace("\n", " ").strip()[:60]
        await think_loc.click()
        thinking_trigger = {"clicked": True, "text": t_txt, "aria_label": t_aria}

    overlay_thinking = []
    if thinking_trigger.get("clicked"):
        await page.wait_for_timeout(1000)
        overlay_thinking = await page.evaluate(HARVEST_JS, None)

    return {
        "overlay_initial": overlay_initial,
        "full_after_picker": full_after_picker,
        "helium_clicked": helium_clicked,
        "overlay_after_helium": overlay_after_helium,
        "full_after_helium": full_after_helium,
        "thinking_trigger": thinking_trigger,
        "overlay_thinking": overlay_thinking,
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
                snapshot["overlay_inspection"] = await inspect_overlay_for_helium_and_thinking(page)

        await session.fetch(NOTEBOOK_URL, page_action=inspect_action, network_idle=False, timeout=60000)

    OUT_JSON.write_text(json.dumps(snapshot, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[+] UI Tree disimpan ke: {OUT_JSON}")
    print(f"[*] Final URL: {snapshot['final_url']}")
    print(f"[*] Title: {snapshot['page_title']}")
    print(f"[*] Open tabs: {len(snapshot['open_tabs'])} | Interactive elems: {len(snapshot['interactive_elements'])}")
    print(f"[*] Model picker clicked: {snapshot['model_picker_click']}")
    ov = snapshot.get("overlay_inspection") or {}
    print(f"[*] Overlay items: {len(ov.get('overlay_initial') or [])} | Helium clicked: {ov.get('helium_clicked')} | Thinking trigger: {ov.get('thinking_trigger')}")


if __name__ == "__main__":
    asyncio.run(run_inspect())
