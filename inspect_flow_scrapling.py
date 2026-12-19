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
PRIORITY_PROJECT_ID = "ae5a77f8-8a30-4685-a0e9-beaa80a0005d"
FALLBACK_PROJECT_URL = f"https://flow.google.com/project/{PRIORITY_PROJECT_ID}"

BASE_DIR = Path(__file__).resolve().parent
OUT_JSON = BASE_DIR / "debug_flow_ui_tree.json"

HARVEST_FLOW_JS = """(rootSelector) => {
    const INTERACTIVE = 'button, a, [role="menuitem"], [role="menuitemradio"], [role="option"], [role="radio"], [role="tab"], [role="combobox"], [role="listbox"], [role="switch"], [contenteditable="true"], input, select, textarea, video';
    const root = rootSelector ? document.querySelector(rootSelector) : document.body;
    if (!root) return [];

    function isVisible(el) {
        if (!el || !el.getBoundingClientRect) return false;
        const tag = (el.tagName || '').toLowerCase();
        if (tag === 'input' && (el.getAttribute('type') || '').toLowerCase() === 'file') {
            return true;
        }
        const st = window.getComputedStyle(el);
        if (!st || st.display === 'none' || st.visibility === 'hidden' || st.opacity === '0') return false;
        const r = el.getBoundingClientRect();
        return r.width > 1 && r.height > 1;
    }

    function cleanClass(raw) {
        return String(raw || '')
            .split(/\\s+/)
            .filter(c => c && !/^_ngcontent-|^_nghost-|^ng-tns-/.test(c))
            .join(' ')
            .slice(0, 120);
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
    for (const el of collectDeep(root)) {
        if (seen.has(el)) continue;
        seen.add(el);
        if (!isVisible(el)) continue;
        const tag = (el.tagName || '').toLowerCase();
        if (tag === 'style' || tag === 'script') continue;
        const text = (el.innerText || el.textContent || '').replace(/\\s+/g, ' ').trim().slice(0, 120);
        const ariaLabel = (el.getAttribute('aria-label') || '').trim();
        const role = (el.getAttribute('role') || '').trim();
        const dataTestId = (el.getAttribute('data-test-id') || el.getAttribute('data-testid') || '').trim();
        const elType = (el.getAttribute('type') || '').trim();
        const disabled = Boolean(el.disabled || el.getAttribute('aria-disabled') === 'true' || el.hasAttribute('disabled'));
        const cls = cleanClass(el.className || '');
        const r = el.getBoundingClientRect();
        items.push({
            tag,
            text,
            aria_label: ariaLabel,
            role,
            data_test_id: dataTestId,
            type: elType,
            disabled,
            class: cls,
            x: Math.round(r.x),
            y: Math.round(r.y),
            w: Math.round(r.width),
            h: Math.round(r.height),
        });
    }
    return items.slice(0, 220);
}"""

HARVEST_MEDIA_JS = """() => {
    const tiles = document.querySelector('cdk-virtual-scroll-viewport.tiles-container, .tiles-container');
    const vsc = document.querySelector('.virtual-scroll-container');
    const videos = Array.from(document.querySelectorAll('video')).map(v => ({
        src: v.currentSrc || v.getAttribute('src') || '',
        readyState: v.readyState,
        w: Math.round(v.getBoundingClientRect().width),
        h: Math.round(v.getBoundingClientRect().height),
    }));
    const fileInputs = Array.from(document.querySelectorAll('input[type="file"]')).map(inp => ({
        accept: inp.getAttribute('accept') || '',
        multiple: Boolean(inp.multiple),
        id: inp.id || '',
        aria_label: inp.getAttribute('aria-label') || '',
    }));
    const prose = document.querySelector('flow-rich-text-editor div.ProseMirror, div.ProseMirror');
    return {
        has_tiles_container: Boolean(tiles),
        tiles_class: tiles ? String(tiles.className || '').replace(/_ng\\S+/g, '').trim() : '',
        has_virtual_scroll: Boolean(vsc),
        virtual_scroll_is_empty: vsc ? vsc.classList.contains('is-empty') : null,
        video_count: videos.length,
        videos,
        file_inputs: fileInputs,
        prosemirror: prose ? {
            aria_label: prose.getAttribute('aria-label') || '',
            role: prose.getAttribute('role') || '',
            text: (prose.innerText || '').trim().slice(0, 100),
        } : null,
    };
}"""


def is_port_open(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(1.5)
        return s.connect_ex((host, port)) == 0


async def safe_click_first(page, selectors: list[str], timeout_ms: int = 5000) -> dict[str, Any]:
    for sel in selectors:
        try:
            loc = page.locator(sel).first
            if await loc.count() > 0 and await loc.is_visible():
                txt = (await loc.inner_text() or "").replace("\n", " ").strip()[:80]
                aria = (await loc.get_attribute("aria-label") or "").strip()
                await loc.click(timeout=timeout_ms)
                return {"clicked": True, "selector": sel, "text": txt, "aria_label": aria}
        except Exception as exc:
            last_err = str(exc)
            continue
    return {"clicked": False, "error": locals().get("last_err", "not_found")}


async def run_inspect() -> None:
    if not is_port_open(CDP_HOST, CDP_PORT):
        raise RuntimeError(f"Chrome FlowStudio tidak terdeteksi di {CDP_URL}.")

    snapshot: dict[str, Any] = {
        "inspected_at": datetime.now().isoformat(),
        "cdp_url": CDP_URL,
        "open_tabs": [],
        "used_existing_tab": False,
        "target_url": "",
        "state_1_initial": {},
        "state_2_settings_open": {},
        "state_2b_video_submenu": {},
        "state_3_add_menu_open": {},
        "state_4_prompt_and_submit": {},
    }

    async with AsyncRemoteSession(cdp_url=CDP_URL, new_context=False) as session:
        async def inspect_action(fetched_page):
            pages = list(fetched_page.context.pages)
            snapshot["open_tabs"] = [p.url for p in pages]

            # Cari tab flow.google.com/project/ yang sudah terbuka (prioritas PRIORITY_PROJECT_ID)
            target_page = None
            for p in pages:
                if PRIORITY_PROJECT_ID in (p.url or ""):
                    target_page = p
                    break
            if target_page is None:
                for p in pages:
                    if "flow.google.com/project/" in (p.url or ""):
                        target_page = p
                        break

            if target_page is not None:
                snapshot["used_existing_tab"] = True
                try:
                    await target_page.bring_to_front()
                except Exception:
                    pass
                # Tutup tab sementara yang dibuka session.fetch jika berbeda
                if fetched_page != target_page:
                    try:
                        await fetched_page.close()
                    except Exception:
                        pass
            else:
                target_page = fetched_page
                await target_page.goto(FALLBACK_PROJECT_URL, wait_until="domcontentloaded", timeout=25000)

            await target_page.wait_for_timeout(1500)
            snapshot["target_url"] = target_page.url

            # STATE 1: Initial
            snapshot["state_1_initial"] = {
                "elements": await target_page.evaluate(HARVEST_FLOW_JS, None),
                "media_and_editor": await target_page.evaluate(HARVEST_MEDIA_JS),
            }

            # STATE 2: Settings Open
            settings_click = await safe_click_first(
                target_page,
                [
                    'button.settings-trigger-button',
                    'button[aria-label*="Settings" i]',
                    'button:has-text("Nano Banana")',
                    'button:has-text("Veo")',
                    'button:has-text("crop_16_9")',
                    'button:has-text("crop_9_16")',
                ],
                timeout_ms=6000,
            )
            await target_page.wait_for_timeout(1200)
            ov_settings = await target_page.evaluate(HARVEST_FLOW_JS, ".cdk-overlay-container")
            full_settings = await target_page.evaluate(HARVEST_FLOW_JS, None)
            await target_page.screenshot(path=str(BASE_DIR / "debug_flow_step2_settings.png"), full_page=False)
            snapshot["state_2_settings_open"] = {
                "click": settings_click,
                "overlay_elements": ov_settings,
                "all_visible_count": len(full_settings),
                "screenshot": "debug_flow_step2_settings.png",
            }

            # STATE 2B: Video / Veo / Frames submenu inside popover (jika ada)
            sub_click = await safe_click_first(
                target_page,
                [
                    '.cdk-overlay-container [role="tab"]:has-text("Video")',
                    '.cdk-overlay-container button:has-text("Video")',
                    '.cdk-overlay-container [role="menuitem"]:has-text("Video")',
                    '.cdk-overlay-container button:has-text("Veo")',
                    '.cdk-overlay-container button:has-text("Frames")',
                    '.cdk-overlay-container [role="tab"]:has-text("Frames")',
                    '.cdk-overlay-container button:has-text("Ingredients")',
                ],
                timeout_ms=5000,
            )
            await target_page.wait_for_timeout(1000)
            ov_sub = await target_page.evaluate(HARVEST_FLOW_JS, ".cdk-overlay-container")
            if sub_click.get("clicked"):
                await target_page.screenshot(path=str(BASE_DIR / "debug_flow_step2b_video.png"), full_page=False)
            snapshot["state_2b_video_submenu"] = {
                "click": sub_click,
                "overlay_elements": ov_sub,
                "screenshot": "debug_flow_step2b_video.png" if sub_click.get("clicked") else "",
            }

            # Tutup overlay settings
            await target_page.keyboard.press("Escape")
            await target_page.wait_for_timeout(600)
            await target_page.keyboard.press("Escape")
            await target_page.wait_for_timeout(500)

            # STATE 3: Add Menu Open (+)
            add_click = await safe_click_first(
                target_page,
                [
                    'button.add-menu-trigger',
                    'button[aria-label*="Add ingredients" i]',
                    'button[aria-label*="Add" i]',
                    'flow-add-menu button',
                ],
                timeout_ms=6000,
            )
            await target_page.wait_for_timeout(1200)
            ov_add = await target_page.evaluate(HARVEST_FLOW_JS, ".cdk-overlay-container")
            media_add = await target_page.evaluate(HARVEST_MEDIA_JS)
            await target_page.screenshot(path=str(BASE_DIR / "debug_flow_step3_upload.png"), full_page=False)
            snapshot["state_3_add_menu_open"] = {
                "click": add_click,
                "overlay_elements": ov_add,
                "file_inputs": media_add.get("file_inputs", []),
                "screenshot": "debug_flow_step3_upload.png",
            }

            # Tutup overlay add menu
            await target_page.keyboard.press("Escape")
            await target_page.wait_for_timeout(600)

            # STATE 4: Prompt & Submit (JANGAN KLIK GENERATE!)
            media_final = await target_page.evaluate(HARVEST_MEDIA_JS)
            submit_info = await target_page.evaluate(
                """() => {
                    const btns = Array.from(document.querySelectorAll('flow-generate-icon-button button, button[type="submit"], button[aria-label*="generation" i], button[aria-label*="Create" i]'));
                    return btns.map(b => ({
                        tag: b.tagName.toLowerCase(),
                        text: (b.innerText || '').replace(/\\s+/g, ' ').trim(),
                        aria_label: b.getAttribute('aria-label') || '',
                        type: b.getAttribute('type') || '',
                        disabled: Boolean(b.disabled || b.getAttribute('aria-disabled') === 'true' || b.hasAttribute('disabled')),
                    }));
                }"""
            )
            snapshot["state_4_prompt_and_submit"] = {
                "media_and_editor": media_final,
                "submit_buttons": submit_info,
            }

        await session.fetch(FALLBACK_PROJECT_URL, page_action=inspect_action, network_idle=False, timeout=60000)

    OUT_JSON.write_text(json.dumps(snapshot, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[+] Flow UI Tree disimpan ke: {OUT_JSON}")
    print(f"[*] Target URL: {snapshot['target_url']} (existing_tab={snapshot['used_existing_tab']})")
    print(f"[*] State 1 elems: {len(snapshot['state_1_initial'].get('elements') or [])}")
    print(f"[*] State 2 settings click: {snapshot['state_2_settings_open'].get('click')} | overlay={len(snapshot['state_2_settings_open'].get('overlay_elements') or [])}")
    print(f"[*] State 2b video click: {snapshot['state_2b_video_submenu'].get('click')} | overlay={len(snapshot['state_2b_video_submenu'].get('overlay_elements') or [])}")
    print(f"[*] State 3 add click: {snapshot['state_3_add_menu_open'].get('click')} | overlay={len(snapshot['state_3_add_menu_open'].get('overlay_elements') or [])} | file_inputs={len(snapshot['state_3_add_menu_open'].get('file_inputs') or [])}")
    print(f"[*] State 4 submit buttons: {snapshot['state_4_prompt_and_submit'].get('submit_buttons')}")


if __name__ == "__main__":
    asyncio.run(run_inspect())
