import asyncio
import json
from datetime import datetime
from pathlib import Path
from typing import Any

from flow_studio_scrapling import (
    CDP_ENGINE,
    connect_flowstudio_cdp_stealth,
    detach_flowstudio_cdp_stealth,
    ensure_flow_chrome_running,
)

FLOW_HOME_URL = "https://flow.google.com/"
BASE_DIR = Path(__file__).resolve().parent
OUT_JSON = BASE_DIR / "debug_flow_ui_tree.json"

HARVEST_FLOW_JS = """(rootSelector) => {
    const INTERACTIVE = 'button, a, [role="menuitem"], [role="menuitemradio"], [role="option"], [role="radio"], [role="tab"], [role="combobox"], [role="listbox"], [role="switch"], [contenteditable="true"], [role="textbox"], input, select, textarea, video';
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
        const href = (el.getAttribute('href') || '').trim();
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
            href,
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
    const prose = document.querySelector('flow-rich-text-editor div.ProseMirror, div.ProseMirror, div[role="textbox"][contenteditable="true"]');
    return {
        has_tiles_container: Boolean(tiles),
        tiles_class: tiles ? String(tiles.className || '').replace(/_ng\\S+/g, '').trim() : '',
        has_virtual_scroll: Boolean(vsc),
        virtual_scroll_is_empty: vsc ? vsc.classList.contains('is-empty') : null,
        video_count: videos.length,
        videos,
        file_inputs: fileInputs,
        prosemirror: prose ? {
            tag: prose.tagName.toLowerCase(),
            class: String(prose.className || '').replace(/_ng\\S+/g, '').trim(),
            aria_label: prose.getAttribute('aria-label') || '',
            role: prose.getAttribute('role') || '',
            text: (prose.innerText || '').trim().slice(0, 100),
        } : null,
    };
}"""


async def safe_click_first(page, selectors: list[str], timeout_ms: int = 5000) -> dict[str, Any]:
    last_err = "not_found"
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
    return {"clicked": False, "error": last_err}


async def run_inspect() -> None:
    cdp_url = ensure_flow_chrome_running()
    snapshot: dict[str, Any] = {
        "inspected_at": datetime.now().isoformat(),
        "cdp_url": cdp_url,
        "cdp_engine": CDP_ENGINE,
        "home_url": FLOW_HOME_URL,
        "projects_tab_click": {},
        "projects_tab_elements": [],
        "new_project_click": {},
        "quick_flow_click": {},
        "target_url": "",
        "state_1_initial": {},
        "state_2_settings_open": {},
        "state_2b_video_submenu": {},
        "state_3_add_menu_open": {},
        "state_4_prompt_and_submit": {},
    }

    pw = None
    browser = None
    try:
        pw, browser, page = await connect_flowstudio_cdp_stealth(
            cdp_url,
            silent=False,
            prefer_url_substr="flow.google.com",
        )
        await page.goto(FLOW_HOME_URL, wait_until="domcontentloaded", timeout=30000)
        await page.wait_for_timeout(3000)
        snapshot["home_url_after_load"] = page.url

        # Langkah A: Klik tab "Projects" di beranda
        proj_tab = await safe_click_first(
            page,
            [
                'button[role="tab"]:has-text("Projects")',
                '[role="tab"]:has-text("Projects")',
                'button:has-text("Projects")',
            ],
            timeout_ms=6000,
        )
        snapshot["projects_tab_click"] = proj_tab
        await page.wait_for_timeout(2000)

        proj_elements = await page.evaluate(HARVEST_FLOW_JS, None)
        snapshot["projects_tab_elements"] = proj_elements

        # Langkah B: Cari & klik "New project" di dalam tab Projects
        new_proj = await safe_click_first(
            page,
            [
                'button:has-text("New project")',
                'a:has-text("New project")',
                'button[aria-label*="New project" i]',
                '[role="button"]:has-text("New project")',
                'button:has-text("Proyek baru")',
            ],
            timeout_ms=6000,
        )
        snapshot["new_project_click"] = new_proj

        if new_proj.get("clicked"):
            for _ in range(25):
                await page.wait_for_timeout(800)
                if "/project/" in (page.url or ""):
                    break
            await page.wait_for_timeout(2000)
        else:
            # Jika tidak ada "New project" di tab Projects, cek Quick Flows -> Animate Image / Create Video
            await safe_click_first(
                page,
                ['button[role="tab"]:has-text("Quick Flows")', '[role="tab"]:has-text("Quick Flows")'],
                timeout_ms=4000,
            )
            await page.wait_for_timeout(1500)
            qf_click = await safe_click_first(
                page,
                [
                    'button:has-text("Animate Image")',
                    'a:has-text("Animate Image")',
                    'button:has-text("Create Video")',
                    'a:has-text("Create Video")',
                ],
                timeout_ms=5000,
            )
            snapshot["quick_flow_click"] = qf_click
            await page.wait_for_timeout(3000)

        snapshot["target_url"] = page.url
        await page.screenshot(path=str(BASE_DIR / "debug_flow_new_project.png"), full_page=False)

        # STATE 1: Initial Project Editor
        snapshot["state_1_initial"] = {
            "elements": await page.evaluate(HARVEST_FLOW_JS, None),
            "media_and_editor": await page.evaluate(HARVEST_MEDIA_JS),
            "screenshot": "debug_flow_new_project.png",
        }

        # STATE 2: Settings Open
        settings_click = await safe_click_first(
            page,
            [
                "button.settings-trigger-button",
                'button[aria-label*="Settings" i]',
                'button:has-text("Nano Banana")',
                'button:has-text("Veo")',
                'button:has-text("crop_16_9")',
                'button:has-text("crop_9_16")',
            ],
            timeout_ms=5000,
        )
        await page.wait_for_timeout(1200)
        ov_settings = await page.evaluate(HARVEST_FLOW_JS, ".cdk-overlay-container")
        snapshot["state_2_settings_open"] = {
            "click": settings_click,
            "overlay_elements": ov_settings,
        }

        # STATE 2B: Video / Frames submenu inside popover (jika ada)
        sub_click = await safe_click_first(
            page,
            [
                '.cdk-overlay-container [role="radio"]:has-text("Video")',
                '.cdk-overlay-container [role="tab"]:has-text("Video")',
                '.cdk-overlay-container button:has-text("Video")',
                '.cdk-overlay-container [role="radio"]:has-text("Frames")',
            ],
            timeout_ms=4000,
        )
        await page.wait_for_timeout(1000)
        ov_sub = await page.evaluate(HARVEST_FLOW_JS, ".cdk-overlay-container")
        snapshot["state_2b_video_submenu"] = {
            "click": sub_click,
            "overlay_elements": ov_sub,
        }

        await page.keyboard.press("Escape")
        await page.wait_for_timeout(500)
        await page.keyboard.press("Escape")
        await page.wait_for_timeout(400)

        # STATE 3: Add Menu Open (+)
        add_click = await safe_click_first(
            page,
            [
                "button.add-menu-trigger",
                'button[aria-label*="Add ingredients" i]',
                'button[aria-label="Upload"]',
                'button:has-text("Start")',
                "flow-add-menu button",
            ],
            timeout_ms=5000,
        )
        await page.wait_for_timeout(1200)
        ov_add = await page.evaluate(HARVEST_FLOW_JS, ".cdk-overlay-container")
        media_add = await page.evaluate(HARVEST_MEDIA_JS)
        snapshot["state_3_add_menu_open"] = {
            "click": add_click,
            "overlay_elements": ov_add,
            "file_inputs": media_add.get("file_inputs", []),
        }

        await page.keyboard.press("Escape")
        await page.wait_for_timeout(400)

        # STATE 4: Prompt & Submit (0 KREDIT — JANGAN KLIK GENERATE!)
        media_final = await page.evaluate(HARVEST_MEDIA_JS)
        submit_info = await page.evaluate(
            """() => {
                const btns = Array.from(document.querySelectorAll('flow-generate-icon-button button, button[type="submit"], button[aria-label*="generation" i]'));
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
    finally:
        await detach_flowstudio_cdp_stealth(pw, browser)

    OUT_JSON.write_text(json.dumps(snapshot, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[OK] Flow DOM snapshot tersimpan ke: {OUT_JSON}")
    print(f"     projects_tab_click: {snapshot['projects_tab_click']}")
    print(f"     new_project_click : {snapshot['new_project_click']}")
    print(f"     quick_flow_click  : {snapshot['quick_flow_click']}")
    print(f"     target_url        : {snapshot['target_url']}")
    print(f"     prosemirror       : {snapshot['state_1_initial'].get('media_and_editor', {}).get('prosemirror')}")
    print(f"     settings_click    : {snapshot['state_2_settings_open'].get('click')}")
    print(f"     add_click         : {snapshot['state_3_add_menu_open'].get('click')}")


async def inspect_video_project(project_url: str) -> None:
    """Inspeksi DOM nyata tile video, hover, dan detail player pada project Flow yang sudah selesai (0 kredit)."""
    cdp_url = ensure_flow_chrome_running()
    out_video_json = BASE_DIR / "debug_flow_video_dom.json"
    result: dict[str, Any] = {
        "inspected_at": datetime.now().isoformat(),
        "project_url": project_url,
        "cdp_engine": CDP_ENGINE,
        "initial": {},
        "after_videos_filter": {},
        "after_hover_tile": {},
        "after_click_tile": {},
    }

    js_tile_summary = """() => {
        const tiles = Array.from(document.querySelectorAll('cdk-virtual-scroll-viewport.tiles-container .virtual-scroll-container > *, .tiles-container [role="gridcell"], .tiles-container .tile, .virtual-scroll-container img, .virtual-scroll-container video'));
        const videos = Array.from(document.querySelectorAll('video')).map(v => ({
            src: v.currentSrc || v.getAttribute('src') || '',
            sources: Array.from(v.querySelectorAll('source')).map(s => s.getAttribute('src') || ''),
            readyState: v.readyState,
            w: Math.round(v.getBoundingClientRect().width),
            h: Math.round(v.getBoundingClientRect().height),
        }));
        const playIcons = Array.from(document.querySelectorAll('mat-icon, span, button')).filter(el => {
            const t = (el.innerText || el.textContent || '').trim().toLowerCase();
            return t === 'play_arrow' || t === 'play_circle' || t === 'videocam' || t === 'download';
        }).map(el => {
            const r = el.getBoundingClientRect();
            return {
                tag: el.tagName.toLowerCase(),
                text: (el.innerText || el.textContent || '').trim().slice(0, 40),
                aria: el.getAttribute('aria-label') || '',
                cls: String(el.className || '').replace(/_ng\\S+/g, '').trim().slice(0, 80),
                x: Math.round(r.x), y: Math.round(r.y), w: Math.round(r.width), h: Math.round(r.height),
            };
        }).filter(i => i.w > 0 && i.h > 0);
        const dlBtns = Array.from(document.querySelectorAll('button, a, [role="menuitem"]')).filter(el => {
            const a = (el.getAttribute('aria-label') || '').toLowerCase();
            const t = (el.innerText || el.textContent || '').toLowerCase();
            return a.includes('download') || t.includes('download') || a.includes('more') || t.includes('more_vert');
        }).map(el => {
            const r = el.getBoundingClientRect();
            return {
                tag: el.tagName.toLowerCase(),
                text: (el.innerText || el.textContent || '').replace(/\\s+/g, ' ').trim().slice(0, 60),
                aria: el.getAttribute('aria-label') || '',
                cls: String(el.className || '').replace(/_ng\\S+/g, '').trim().slice(0, 80),
                x: Math.round(r.x), y: Math.round(r.y), w: Math.round(r.width), h: Math.round(r.height),
            };
        }).filter(i => i.w > 0 && i.h > 0);
        const vsc = document.querySelector('cdk-virtual-scroll-viewport.tiles-container .virtual-scroll-container, .virtual-scroll-container');
        const vscChildren = vsc ? Array.from(vsc.children).slice(0, 12).map(ch => {
            const r = ch.getBoundingClientRect();
            return {
                tag: ch.tagName.toLowerCase(),
                cls: String(ch.className || '').replace(/_ng\\S+/g, '').trim().slice(0, 100),
                text: (ch.innerText || '').replace(/\\s+/g, ' ').trim().slice(0, 100),
                has_video: Boolean(ch.querySelector('video')),
                has_img: Boolean(ch.querySelector('img')),
                img_src: (ch.querySelector('img')?.getAttribute('src') || '').slice(0, 120),
                x: Math.round(r.x), y: Math.round(r.y), w: Math.round(r.width), h: Math.round(r.height),
            };
        }) : [];
        return {
            url: location.href,
            has_videos_filter_btn: Boolean(document.querySelector('button[aria-label="Videos"]')),
            video_count: videos.length,
            videos,
            play_and_dl_icons: playIcons.slice(0, 30),
            download_and_more_btns: dlBtns.slice(0, 30),
            vsc_children: vscChildren,
            tiles_matched: tiles.length,
        };
    }"""

    pw = None
    browser = None
    try:
        pw, browser, page = await connect_flowstudio_cdp_stealth(
            cdp_url,
            silent=False,
            prefer_url_substr="flow.google.com",
        )
        await page.goto(project_url, wait_until="domcontentloaded", timeout=30000)
        await page.wait_for_timeout(4000)

        result["initial"] = await page.evaluate(js_tile_summary)

        # Klik filter button[aria-label="Videos"]
        vbtn = page.locator('button[aria-label="Videos"]').first
        if await vbtn.count() > 0 and await vbtn.is_visible():
            await vbtn.click(timeout=6000)
            await page.wait_for_timeout(2000)
        result["after_videos_filter"] = await page.evaluate(js_tile_summary)

        # Cari tile video pertama di area kiri (x < 850, y > 80) lalu hover & klik
        tile_coords = await page.evaluate(
            """() => {
                const cands = Array.from(document.querySelectorAll('cdk-virtual-scroll-viewport.tiles-container img, cdk-virtual-scroll-viewport.tiles-container video, .tiles-container [role="button"], .tiles-container .tile'));
                for (const el of cands) {
                    const r = el.getBoundingClientRect();
                    if (r.width >= 60 && r.height >= 60 && r.left < 850 && r.top > 70) {
                        return { cx: Math.round(r.left + r.width / 2), cy: Math.round(r.top + r.height / 2), tag: el.tagName.toLowerCase() };
                    }
                }
                return null;
            }"""
        )
        result["tile_coords"] = tile_coords

        if tile_coords:
            await page.mouse.move(tile_coords["cx"], tile_coords["cy"])
            await page.wait_for_timeout(1200)
            result["after_hover_tile"] = await page.evaluate(js_tile_summary)

            # Klik tile untuk membuka lightbox/detail player
            await page.mouse.click(tile_coords["cx"], tile_coords["cy"])
            await page.wait_for_timeout(2500)
            result["after_click_tile"] = await page.evaluate(js_tile_summary)
    finally:
        await detach_flowstudio_cdp_stealth(pw, browser)

    out_video_json.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[OK] Video DOM snapshot tersimpan ke: {out_video_json}")
    print("  initial videos        :", result["initial"].get("video_count"), "| filter_btn:", result["initial"].get("has_videos_filter_btn"))
    print("  after_filter videos   :", result["after_videos_filter"].get("video_count"), "| tile_coords:", result.get("tile_coords"))
    print("  after_hover videos    :", result["after_hover_tile"].get("video_count"))
    print("  after_click videos    :", result["after_click_tile"].get("video_count"), "| url:", result["after_click_tile"].get("url"))
    if result["after_click_tile"].get("videos"):
        print("  player video[0] src   :", str(result["after_click_tile"]["videos"][0].get("src", ""))[:120])


if __name__ == "__main__":
    import sys

    if len(sys.argv) >= 3 and sys.argv[1] == "--video-url":
        asyncio.run(inspect_video_project(sys.argv[2]))
    else:
        asyncio.run(run_inspect())
