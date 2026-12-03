"""Chromium layout and interaction checks for phone Live, Look and navigation."""

import asyncio
import os
from pathlib import Path
from zipfile import ZipFile

import pytest


@pytest.fixture
async def chromium():
    playwright = pytest.importorskip("playwright.async_api")
    async with playwright.async_playwright() as p:
        try:
            browser = await p.chromium.launch()
        except playwright.Error:
            pytest.skip("Optional Playwright Chromium is not installed")
        yield browser
        await browser.close()


@pytest.fixture(params=[360, 412, 1280])
async def screen(api, chromium, request):
    width, height = request.param if isinstance(request.param, tuple) else (request.param, 915)
    context = await chromium.new_context(
        viewport={"width": width, "height": height}, accept_downloads=True, has_touch=width < 601
    )
    page = await context.new_page()
    page.set_default_timeout(5000)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    await page.goto(str(api[0].make_url("/control")))
    await page.get_by_text("● Connected", exact=True).wait_for()
    yield page, width
    assert not errors
    await context.close()


async def shot(page, width, name):
    if folder := os.environ.get("VISUALZ_LAYOUT_ARTIFACTS"):
        target = Path(folder)
        target.mkdir(parents=True, exist_ok=True)
        await page.evaluate("scrollTo(0, 0)")
        await page.screenshot(path=str(target / f"{name}-{width}.png"), full_page=True)


async def fits(page):
    assert await page.evaluate("document.documentElement.scrollWidth <= innerWidth")


async def test_live_order_controls_and_disclosures(api, screen):
    from playwright.async_api import expect

    page, width = screen
    modes = page.locator(".mode-grid button")
    assert await modes.count() == 13
    boxes = [await item.bounding_box() for item in await modes.all()]
    assert all(box["height"] >= 44 and box["width"] >= 44 for box in boxes)
    assert len({box["y"] for box in boxes}) == 4
    assert boxes[-1]["y"] + boxes[-1]["height"] - boxes[0]["y"] <= 280
    slides = await page.locator("#live-slides").bounding_box()
    tiles = [await tile.bounding_box() for tile in await page.locator("#live-slides .slide").all()]
    assert len({box["y"] for box in tiles}) == 1
    details = await page.locator('details[data-key="auto-cycle"]').bounding_box()
    assert slides["y"] > boxes[-1]["y"]
    assert slides["y"] + slides["height"] < details["y"]
    toolbar = page.locator("footer button")
    controls = [await item.bounding_box() for item in await toolbar.all()]
    assert len({box["y"] for box in controls}) == 1
    assert all(box["height"] >= 44 and box["x"] >= 0 for box in controls)
    await page.get_by_role("button", name="liquid", exact=True).click()
    await expect(page.get_by_role("button", name="liquid", exact=True)).to_have_attribute(
        "aria-pressed", "true"
    )
    api[1].runtime.publish_status(
        "audio", {"devices": [{"id": "test", "name": "USB"}], "levels": {"level": 0.63}}
    )
    await expect(page.get_by_role("meter", name="Audio input level")).to_have_attribute(
        "value", "0.63"
    )
    await expect(page.get_by_text("USB inputs 1 / 2", exact=True)).to_be_visible()
    api[1].patch({"settings": {"audio": {"left_channel": 16, "right_channel": 17}}})
    await expect(page.get_by_text("USB inputs 17 / 18", exact=True)).to_be_visible()
    auto = page.locator('details[data-key="auto-cycle"]')
    await auto.locator("summary").click()
    await page.get_by_label("Band", exact=True).fill("Phone show")
    await page.get_by_label("Band", exact=True).press("Tab")
    await expect(page.locator("#save-status")).to_have_text("Changes saved")
    assert not await auto.evaluate("n => n.open")
    await page.get_by_role("button", name="Blackout", exact=True).click()
    await expect(page.get_by_role("button", name="Restore stage", exact=True)).to_be_visible()
    await fits(page)
    await shot(page, width, "live")


async def test_look_exact_entry_scene_recall_and_sync(api, screen):
    from playwright.async_api import expect

    page, width = screen
    await page.get_by_role("button", name="Look", exact=True).click()
    halftone = page.get_by_role("button", name="Halftone", exact=True)
    await halftone.click()
    await expect(halftone).to_have_attribute("aria-pressed", "true")
    await page.get_by_role("button", name="Live", exact=True).click()
    await page.get_by_label("Palette", exact=True).click()
    await page.get_by_role("option", name="sunset", exact=True).click()
    await expect(page.locator(".palette-preview span")).to_have_count(4)
    assert (
        await page.locator(".palette-preview span").nth(2).get_attribute("aria-label") == "#ff6a3d"
    )
    await page.get_by_role("button", name="Look", exact=True).click()
    brightness = page.locator("main").get_by_label("Brightness", exact=True)
    await brightness.fill("1.23456")
    await brightness.press("Tab")
    await expect(page.locator("#save-status")).to_have_text("Changes saved")
    assert api[1].get()["settings"]["look"]["brightness"] == 1.23456
    await page.get_by_role("button", name="Open Scenes", exact=True).click()
    page.once("dialog", lambda d: d.accept("Phone scene"))
    await page.get_by_role("button", name="New scene from live", exact=True).click()
    await page.get_by_role("button", name="Save scene", exact=True).click()
    await page.get_by_role("button", name="Update scene", exact=True).wait_for()
    await page.get_by_role("button", name="Close draft", exact=True).click()
    await page.get_by_role("button", name="Look", exact=True).click()
    await page.get_by_role("button", name="Off", exact=True).click()
    await expect(page.get_by_role("button", name="Off", exact=True)).to_have_attribute(
        "aria-pressed", "true"
    )
    await page.get_by_role("button", name="Open Scenes", exact=True).click()
    await page.get_by_role("button", name="Recall", exact=True).click()
    await page.get_by_role("button", name="Look", exact=True).click()
    await expect(halftone).to_have_attribute("aria-pressed", "true")
    advanced = page.locator('details[data-key="advanced-look"]')
    await advanced.locator("summary").click()
    await brightness.fill("1.111")
    await brightness.focus()
    other = await page.context.new_page()
    await other.goto(str(api[0].make_url("/control")))
    await other.get_by_text("● Connected", exact=True).wait_for()
    await other.get_by_role("button", name="prism", exact=True).click()
    await expect(brightness).to_be_focused()
    await expect(brightness).to_have_value("1.111")
    assert await advanced.evaluate("n => n.open")
    await brightness.press("Tab")
    await expect(page.locator("#save-status")).to_have_text("Changes saved")
    await fits(page)
    await shot(page, width, "look")


async def test_more_keyboard_pages_and_native_backup(api, screen, tmp_path):
    from playwright.async_api import expect

    page, width = screen
    more = page.locator("#more")
    if width < 601:
        await more.locator("summary").focus()
        await page.keyboard.press("Enter")
        assert not await more.evaluate("n => n.open")
        await page.keyboard.press("Enter")
        await expect(page.get_by_role("button", name="System", exact=True)).to_be_visible()
    for name in ["Audio", "Scenes", "Assets", "System", "Overlays", "Look", "Live"]:
        await page.get_by_role("button", name=name, exact=True).click()
        await expect(page.locator("main > h2").first).to_have_text(name)
        await fits(page)
    await page.get_by_role("button", name="System", exact=True).click()
    async with page.expect_download() as pending:
        await page.get_by_role("button", name="Download backup ZIP", exact=True).click()
    download = await pending.value
    assert await download.failure() is None
    target = tmp_path / "backup.zip"
    await download.save_as(target)
    with ZipFile(target) as archive:
        assert "RESTORE.txt" in archive.namelist()
    await expect(page.get_by_role("button", name="Download backup ZIP", exact=True)).to_be_focused()
    if width < 601:
        await more.locator("summary").click()
        await page.set_viewport_size({"width": 1280, "height": 915})
        await expect(page.get_by_role("button", name="Assets", exact=True)).to_be_visible()


@pytest.mark.parametrize("screen", [(360, 568), (412, 640)], indirect=True)
async def test_short_phone_keyboard_targets_are_uncovered(screen):
    page, _ = screen
    assert await page.locator("#more").evaluate("n => n.open")
    await page.get_by_role("button", name="gallery", exact=True).focus()
    seen = []
    for _ in range(30):
        await page.keyboard.press("Tab")
        target = await page.evaluate("""() => {
            const n = document.activeElement;
            if (!n.matches('#live-slides button, details[data-key="auto-cycle"] > summary'))
                return null;
            const r = n.getBoundingClientRect();
            const hit = document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2);
            return {name: n.getAttribute('aria-label') || n.textContent,
                    uncovered: n === hit || n.contains(hit)};
        }""")
        if target:
            assert target["uncovered"], target
            seen.append(target["name"])
            if target["name"].startswith("Auto-cycle"):
                break
    assert len(seen) == 4
    assert seen[-1].startswith("Auto-cycle")


async def test_selected_mode_has_distinct_keyboard_focus(screen):
    from playwright.async_api import expect

    page, _ = screen
    mode = page.get_by_role("button", name="plasma", exact=True)
    await expect(mode).to_have_attribute("aria-pressed", "true")
    await page.get_by_role("button", name="opart", exact=True).focus()
    await page.keyboard.press("Tab")
    await expect(mode).to_be_focused()
    ring = "n => [getComputedStyle(n).outline, getComputedStyle(n).outlineOffset]"
    focused = await mode.evaluate(ring)
    assert await mode.evaluate("n => n.matches(':focus-visible')")
    await page.keyboard.press("Tab")
    assert focused != await mode.evaluate(ring)
    await expect(mode).to_have_attribute("aria-pressed", "true")


@pytest.fixture
async def contract(api, chromium):
    """Assert retained deployed behavior against the checked-out UI."""
    context = await chromium.new_context(
        viewport={"width": 412, "height": 640}, accept_downloads=True
    )
    page = await context.new_page()
    page.set_default_timeout(5000)
    await page.add_init_script("""
        window.sockets = [];
        window.messages = [];
        const Original = WebSocket;
        window.WebSocket = class extends Original {
            constructor(...args) {
                super(...args);
                window.sockets.push(this);
                this.addEventListener('message', e => window.messages.push(JSON.parse(e.data)));
            }
        };
    """)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    await page.goto(str(api[0].make_url("/control")))
    await page.get_by_text("● Connected", exact=True).wait_for()
    yield page
    assert not errors
    await context.close()


@pytest.fixture
async def held_band(contract):
    page = contract
    entered, release, done = asyncio.Event(), asyncio.Event(), asyncio.Event()

    async def hold(route):
        request = route.request
        if request.method == "PATCH" and "now_playing" in request.post_data_json:
            entered.set()
            await release.wait()
            await route.fulfill(status=503, json={"error": "Band save rejected"})
            done.set()
        else:
            await route.continue_()

    await page.route("**/api/state", hold)
    await page.get_by_label("Band", exact=True).fill("Uncommitted band")
    await page.get_by_label("Band", exact=True).press("Tab")
    await asyncio.wait_for(entered.wait(), 5)
    yield page, release
    release.set()
    await asyncio.wait_for(done.wait(), 5)
    await page.unroute("**/api/state", hold)


async def test_deployed_behavior_mode_blackout_backup_ignore_unrelated_save(
    api, held_band, tmp_path
):
    import json

    from playwright.async_api import expect

    page, release = held_band
    async with page.expect_response(
        lambda r: (
            r.request.method == "PATCH"
            and r.url.endswith("/api/state")
            and r.request.post_data_json.get("settings", {}).get("mode") == "prism"
        )
    ):
        await page.get_by_role("button", name="prism", exact=True).click()
    assert api[1].get()["settings"]["mode"] == "prism"
    await page.get_by_role("button", name="Blackout", exact=True).click()
    await expect(page.get_by_role("button", name="Restore stage", exact=True)).to_be_visible()
    assert api[1].get()["settings"]["blackout"]["enabled"]
    await page.get_by_role("button", name="System", exact=True).click()
    async with page.expect_download() as pending:
        await page.get_by_role("button", name="Download backup ZIP", exact=True).click()
    download = await pending.value
    assert await download.failure() is None
    target = tmp_path / "committed.zip"
    await download.save_as(target)
    with ZipFile(target) as archive:
        saved = json.loads(archive.read("state.json"))
    assert saved["settings"]["mode"] == "prism"
    assert saved["settings"]["blackout"]["enabled"]
    assert saved["now_playing"]["band"] != "Uncommitted band"
    assert not release.is_set()


async def test_deployed_behavior_offline_mode_does_not_replay_after_reconnect(api, held_band):
    from playwright.async_api import expect

    page, release = held_band
    modes = []
    page.on(
        "request",
        lambda r: (
            modes.append(r.post_data_json["settings"]["mode"])
            if r.method == "PATCH"
            and r.url.endswith("/api/state")
            and "mode" in r.post_data_json.get("settings", {})
            else None
        ),
    )
    await page.evaluate("window.sockets[0].close()")
    await page.get_by_text("○ Reconnecting…", exact=True).wait_for()
    await page.get_by_role("button", name="prism", exact=True).click()
    await expect(page.locator("#notice")).to_contain_text("Stage disconnected")
    await page.wait_for_function(
        "window.sockets.length > 1 && document.getElementById('connection').textContent.includes('Connected')"
    )
    release.set()
    await expect(page.locator("#notice")).to_contain_text("Band save rejected")
    await page.get_by_role("button", name="Blackout", exact=True).click()
    await expect(page.get_by_role("button", name="Restore stage", exact=True)).to_be_visible()
    assert modes == []
    assert api[1].get()["settings"]["mode"] == "plasma"


async def test_deployed_behavior_gallery_advance_and_referenced_asset_delete(api, held_band):
    from io import BytesIO

    from PIL import Image
    from playwright.async_api import expect

    page, release = held_band
    await page.get_by_role("button", name="Assets", exact=True).click()
    image = BytesIO()
    Image.new("RGB", (16, 16), "red").save(image, "PNG")
    await page.get_by_label("Upload image", exact=True).set_input_files(
        {"name": "contract.png", "mimeType": "image/png", "buffer": image.getvalue()}
    )
    await page.get_by_role("heading", name="contract.png", exact=True).wait_for()
    asset = next(iter(api[1].get()["assets"].values()))
    async with page.expect_response(
        lambda r: (
            r.request.method == "PATCH"
            and r.url.endswith("/api/state")
            and r.request.post_data_json.get("settings", {}).get("mode") == "kaleido"
        )
    ):
        await page.get_by_role("button", name="Use as kaleido source", exact=True).click()
    page.once("dialog", lambda d: d.accept())
    async with page.expect_response(lambda r: r.request.method == "DELETE") as deleted:
        await page.get_by_role("button", name="Delete asset", exact=True).click()
    assert (await deleted.value).status == 400
    assert asset["id"] in api[1].get()["assets"]
    await expect(page.locator("#notice")).to_contain_text("Asset is in use")
    sets = {}
    for key in ["old-set", "new-set"]:
        sets[key] = {
            "id": key,
            "name": key,
            "items": [{"asset": asset["path"], "type": "picture"}] * 2,
            "order": "sequential",
            "fit": "fill",
            "transition": "random",
            "trigger": "manual",
            "interval": 30,
            "amount": 0.5,
            "camera": {
                "enabled": False,
                "device": None,
                "interval": 30,
                "keep_count": 12,
                "save": False,
                "mirror": False,
                "rotation": 0,
                "brightness": 0,
            },
        }
    api[1].patch({"picture_sets": sets, "settings": {"mode": "gallery", "picture_set": "old-set"}})
    selected = page.locator(".card").filter(
        has=page.get_by_role("heading", name="new-set", exact=True)
    )
    await selected.get_by_role("button", name="Use in gallery", exact=True).wait_for()
    async with page.expect_response(
        lambda r: (
            r.request.method == "PATCH"
            and r.url.endswith("/api/state")
            and r.request.post_data_json.get("settings", {}).get("picture_set") == "new-set"
        )
    ):
        await selected.get_by_role("button", name="Use in gallery", exact=True).click()
    seen = []
    api[1].runtime.register_command(
        "gallery", "next", lambda: seen.append(api[1].get()["settings"]["picture_set"])
    )
    await page.get_by_role("button", name="Live", exact=True).click()
    await page.get_by_role("button", name="Next picture", exact=True).click()
    await page.wait_for_function("window.messages.some(m => m.type === 'command' && m.accepted)")
    api[1].runtime.drain_commands()
    assert seen == ["new-set"]
    assert len(api[1].get()["picture_sets"][seen[0]]["items"]) == 2
    assert not release.is_set()


@pytest.mark.parametrize("viewport", [(360, 568), (412, 640)])
@pytest.mark.parametrize("long_error", [False, True], ids=["short-error", "long-error"])
async def test_real_error_notice_keeps_sticky_more_touch_accessible(
    api, chromium, viewport, long_error
):
    from playwright.async_api import expect

    context = await chromium.new_context(
        viewport={"width": viewport[0], "height": viewport[1]}, has_touch=True
    )
    page = await context.new_page()
    page.set_default_timeout(5000)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    await page.goto(str(api[0].make_url("/control")))
    await page.get_by_text("● Connected", exact=True).wait_for()
    band = page.get_by_label("Band", exact=True)
    await band.fill("Focused draft")
    message = "Conversion failed: " + (
        "Media error details. " * 40 if long_error else "Unreadable clip"
    )
    api[1].runtime.publish_status("media", {"error": message})
    notice = page.locator("#notice")
    await expect(notice).to_have_text(message)
    await expect(notice).to_be_visible()
    await expect(band).to_be_focused()
    await expect(band).to_have_value("Focused draft")

    async def tap_uncovered(target):
        point = await target.evaluate("""n => {
            const r = n.getBoundingClientRect();
            const x = r.x + r.width / 2, y = r.y + r.height / 2;
            const hit = document.elementFromPoint(x, y);
            return {x, y, uncovered: n === hit || n.contains(hit)};
        }""")
        assert point["uncovered"], point
        await page.touchscreen.tap(point["x"], point["y"])

    for name in ["Audio", "Scenes", "Assets", "System"]:
        await page.get_by_role("button", name="Live", exact=True).tap()
        await page.evaluate("scrollTo(0, document.querySelector('header').offsetHeight + 100)")
        await page.wait_for_function(
            "document.querySelector('nav').getBoundingClientRect().top === 0"
        )
        more = page.locator("#more")
        assert await more.evaluate("n => n.open")
        await tap_uncovered(more.locator("summary"))
        assert not await more.evaluate("n => n.open")
        await tap_uncovered(more.locator("summary"))
        assert await more.evaluate("n => n.open")
        await tap_uncovered(page.get_by_role("button", name=name, exact=True))
        await expect(page.locator("main > h2").first).to_have_text(name)
        await expect(notice).to_be_visible()
        await expect(notice).to_have_text(message)
        await fits(page)
    assert not errors
    await context.close()


@pytest.mark.parametrize("screen", [360, 412, 1280, (360, 568), (412, 640)], indirect=True)
async def test_compact_auto_cycle_layout_and_committed_actions(api, screen):
    from playwright.async_api import expect

    page, width = screen
    auto = page.locator('details[data-key="auto-cycle"]')
    await expect(auto.locator("summary")).to_be_visible()
    assert await auto.evaluate("n => n.open")
    assert await auto.locator("fieldset fieldset").count() == 0
    assert await auto.locator("fieldset").evaluate(
        "n => getComputedStyle(n).borderTopWidth"
    ) == "0px"

    async def saved(action):
        async with page.expect_response(
            lambda r: r.request.method == "PATCH" and r.url.endswith("/api/state")
        ) as response:
            await action()
        assert (await response.value).status == 200
        await expect(page.locator("#save-status")).to_have_text("Changes saved")

    await saved(lambda: auto.get_by_label("Enabled", exact=True).check())
    assert api[1].get()["settings"]["auto_cycle"]["enabled"]
    await saved(lambda: auto.get_by_label("Trigger", exact=True).select_option('"seconds"'))
    interval = auto.get_by_label("Interval", exact=True)
    await interval.fill("7.125")
    await saved(lambda: interval.press("Tab"))
    cycle = api[1].get()["settings"]["auto_cycle"]
    assert cycle["trigger"] == "seconds" and cycle["interval"] == 7.125
    await saved(lambda: auto.get_by_label("Trigger", exact=True).select_option('"beats"'))
    await interval.fill("8")
    await saved(lambda: interval.press("Tab"))
    cycle = api[1].get()["settings"]["auto_cycle"]
    assert cycle["trigger"] == "beats" and cycle["interval"] == 8
    fade = auto.get_by_label("Fade seconds", exact=True)
    await fade.fill("1.23456")
    await saved(lambda: fade.press("Tab"))
    assert api[1].get()["settings"]["fade_seconds"] == 1.23456
    slider = auto.get_by_label("Fade seconds slider", exact=True)
    await slider.focus()
    await saved(lambda: slider.press("ArrowRight"))
    assert api[1].get()["settings"]["fade_seconds"] == float(await fade.input_value())
    assert api[1].get()["settings"]["fade_seconds"] != 1.23456

    await saved(lambda: auto.get_by_label("Shuffle", exact=True).check())
    assert api[1].get()["settings"]["auto_cycle"]["shuffle"]

    before = api[1].get()["settings"]["auto_cycle"]["modes"]
    await saved(lambda: auto.get_by_role("button", name="Remove mode 2", exact=True).click())
    assert api[1].get()["settings"]["auto_cycle"]["modes"] == before[:1] + before[2:]
    add = auto.get_by_role("button", name="Add mode", exact=True)
    await saved(add.tap if width < 601 else add.click)
    added = api[1].get()["settings"]["auto_cycle"]["modes"]
    assert added[:-1] == before[:1] + before[2:]
    assert added[-1] not in added[:-1]
    await saved(lambda: auto.get_by_role("button", name="Move mode 2 up", exact=True).click())
    assert api[1].get()["settings"]["auto_cycle"]["modes"] == [added[1], added[0]] + added[2:]
    await saved(lambda: auto.get_by_label("Mode 1", exact=True).select_option('"gallery"'))
    assert api[1].get()["settings"]["auto_cycle"]["modes"][0] == "gallery"

    for row in await auto.locator(".cycle-mode").all():
        controls = [await n.bounding_box() for n in await row.locator("select, button").all()]
        assert len({r["y"] for r in controls}) == 1
        assert all(r["height"] >= 44 and r["width"] >= 44 for r in controls)
    await fits(page)
    await shot(page, width, "compact-auto-cycle")

    # Tab through the whole disclosure and check its controls clear sticky navigation/footer.
    await auto.locator("summary").focus()
    count = await auto.locator("input, select, button").count()
    for _ in range(count):
        await page.keyboard.press("Tab")
        assert await page.evaluate("""() => {
            const n = document.activeElement, r = n.getBoundingClientRect();
            const hit = document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2);
            return n.closest('.compact-cycle') && (n === hit || n.contains(hit));
        }""")
    await saved(lambda: auto.get_by_label("Enabled", exact=True).uncheck())
    assert not api[1].get()["settings"]["auto_cycle"]["enabled"]


@pytest.mark.parametrize("screen", [360, 412], indirect=True)
async def test_live_palette_selection_persistence_and_advanced_editor(api, screen):
    from playwright.async_api import expect

    page, width = screen
    picker = page.get_by_label("Palette", exact=True)
    modes = await page.locator(".mode-grid").bounding_box()
    palette = await page.locator(".live-palette").bounding_box()
    slides = await page.locator("#live-slides").bounding_box()
    assert modes["y"] < palette["y"] < slides["y"]
    await picker.click()
    await expect(page.locator(".picker-popup").get_by_role("option")).to_have_count(15)
    await page.keyboard.press("Escape")
    assert (await picker.bounding_box())["height"] >= 44
    async with page.expect_response(
        lambda r: r.request.method == "PATCH" and r.url.endswith("/api/state")
    ) as response:
        await picker.click()
        await page.get_by_role("option", name="Northern Lights", exact=True).click()
    assert (await response.value).status == 200
    await expect(page.locator("#save-status")).to_have_text("Changes saved")
    assert api[1].get()["settings"]["look"]["palette"] == "Northern Lights"
    api[1].flush()
    await page.reload()
    await page.get_by_text("● Connected", exact=True).wait_for()
    await expect(picker).to_have_attribute("value", '"Northern Lights"')
    swatches = page.locator(".palette-preview span")
    await expect(swatches).to_have_count(4)
    assert [await s.get_attribute("aria-label") for s in await swatches.all()] == (
        api[1].get()["settings"]["palettes"]["Northern Lights"]
    )
    await fits(page)
    await shot(page, width, "live-palettes")
    await page.get_by_role("button", name="Look", exact=True).click()
    await expect(picker).to_have_count(0)
    advanced = page.locator('details[data-key="look-palettes"]')
    if not await advanced.evaluate("n => n.open"):
        await advanced.locator("summary").click()
    await expect(advanced.get_by_role("group", name="Palettes", exact=True)).to_be_visible()


@pytest.mark.parametrize(
    "screen", [360, 412, 1280, (360, 568), (412, 640), (345, 568)], indirect=True
)
async def test_compact_look_rows_disclosures_and_keyboard(api, screen):
    from playwright.async_api import expect

    page, width = screen
    await page.get_by_role("button", name="Look", exact=True).click()
    flow = page.locator(".compact-look")
    await expect(flow.locator(".card:not(details)")).to_have_count(0)
    await expect(page.get_by_label("Palette", exact=True)).to_have_count(0)
    await expect(flow.locator("output:visible")).to_have_count(0)
    for row in await flow.locator(".quick-look .fractional-control").all():
        label = await row.locator("label span").bounding_box()
        exact = await row.locator('input[type="number"]').bounding_box()
        slider = await row.locator('input[type="range"]').bounding_box()
        assert exact["y"] == slider["y"]
        assert slider["x"] < exact["x"]
        if width == 345:
            assert label["y"] + label["height"] < slider["y"]
        else:
            assert label["x"] <= slider["x"]
        assert all(r["height"] >= 44 and r["width"] >= 44 for r in [exact, slider])
        await row.locator('input[type="range"]').focus()
        assert await row.evaluate("""row => {
            const slider = row.querySelector('input[type="range"]');
            const label = document.createRange();
            label.selectNodeContents(row.querySelector("label span"));
            const style = getComputedStyle(slider);
            const inset = parseFloat(style.outlineWidth) + parseFloat(style.outlineOffset);
            const text = label.getBoundingClientRect();
            const control = slider.getBoundingClientRect();
            return text.bottom <= control.top - inset || text.right <= control.left - inset;
        }""")
    for target in await flow.locator(".style-buttons button, summary, .scenes-shortcut").all():
        box = await target.bounding_box()
        assert box["height"] >= 44 and box["width"] >= 44

    async def saved(action):
        async with page.expect_response(
            lambda r: r.request.method == "PATCH" and r.url.endswith("/api/state")
        ) as response:
            await action()
        assert (await response.value).status == 200
        await expect(page.locator("#save-status")).to_have_text("Changes saved")

    exact = flow.get_by_label("Brightness", exact=True)
    slider = flow.get_by_label("Brightness slider", exact=True)
    for value in ["1.2345678901234567", "0.30000000000000004", "0.0000012345678901234567"]:
        await exact.fill(value)
        await saved(lambda: exact.press("Tab"))
        await expect(slider).to_be_focused()
        assert api[1].get()["settings"]["look"]["brightness"] == float(value)
        await page.get_by_role("button", name="Live", exact=True).click()
        await page.get_by_role("button", name="Look", exact=True).click()
        await expect(exact).to_have_value(value)
        measurement = await exact.evaluate("""input => {
            const style = getComputedStyle(input);
            const ctx = document.createElement("canvas").getContext("2d");
            ctx.font = style.font;
            const available = input.clientWidth
              - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight);
            return { unfocused: document.activeElement !== input,
                     text: ctx.measureText(input.value).width, available };
        }""")
        assert measurement["unfocused"] and measurement["text"] + 4 <= measurement["available"], (
            value, measurement
        )
    await slider.focus()
    await saved(lambda: slider.press("ArrowRight"))
    assert api[1].get()["settings"]["look"]["brightness"] == float(await exact.input_value())
    await expect(slider).to_be_focused()
    await saved(lambda: flow.get_by_label("Dither", exact=True).uncheck())
    assert not api[1].get()["settings"]["look"]["dither"]
    await fits(page)
    await shot(page, width, "compact-look")

    for key, group in [
        ("advanced-look", "Halftone"),
        ("look-theme", "Theme"),
        ("look-palettes", "Palettes"),
        ("look-modes", "Modes"),
    ]:
        details = flow.locator(f'details[data-key="{key}"]')
        assert not await details.evaluate("n => n.open")
        await details.locator("summary").focus()
        await page.keyboard.press("Enter")
        await page.evaluate("new Promise(requestAnimationFrame)")
        await expect(details.get_by_role("group", name=group, exact=True)).to_be_visible()
        # Walk each disclosure with native Tab scrolling at short phone heights.
        count = await details.locator(
            "input:visible:enabled, select:visible:enabled, "
            "textarea:visible:enabled, button:visible:enabled"
        ).count()
        for _ in range(count):
            await page.keyboard.press("Tab")
            await page.evaluate("new Promise(requestAnimationFrame)")
            assert await page.evaluate("""() => {
                const n = document.activeElement, r = n.getBoundingClientRect();
                const hit = document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2);
                return !!n.closest('.compact-look details') && (n === hit || n.contains(hit));
            }"""), (key, await page.evaluate("document.activeElement.outerHTML"))
        if key == "advanced-look":
            contrast = details.get_by_label("Contrast", exact=True)
            await contrast.fill("1.123456")
            await saved(lambda: contrast.press("Tab"))
            assert api[1].get()["settings"]["look"]["contrast"] == 1.123456
            assert await details.evaluate("n => n.open")
        await fits(page)
        await details.locator("summary").focus()
        await page.keyboard.press("Enter")
        await page.evaluate("new Promise(requestAnimationFrame)")
        assert not await details.evaluate("n => n.open")

    await flow.get_by_role("button", name="Pixel", exact=True).focus()
    for _ in range(await flow.locator(".style-buttons button, .scenes-shortcut, .quick-look input, summary").count() - 1):
        await page.keyboard.press("Tab")
        await page.evaluate("new Promise(requestAnimationFrame)")
        assert await page.evaluate("""() => {
            const n = document.activeElement, r = n.getBoundingClientRect();
            const hit = document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2);
            return n.closest('.compact-look') && (n === hit || n.contains(hit));
        }""")


@pytest.mark.parametrize("screen", [320, 360, 412], indirect=True)
async def test_thirteen_mode_tiles_cycle_and_scene_cue(api, screen):
    from playwright.async_api import expect

    page, width = screen
    original_cycle = api[1].get()["settings"]["auto_cycle"]
    buttons = page.locator(".mode-grid button")
    assert await buttons.count() == 13
    backgrounds = []
    for tile in await buttons.all():
        mode = await tile.get_attribute("data-mode")
        async with page.expect_response(
            lambda r: r.request.method == "PATCH" and r.url.endswith("/api/state")
        ):
            await tile.click()
        await expect(tile).to_have_attribute("aria-pressed", "true")
        assert api[1].get()["settings"]["mode"] == mode
        assert await tile.evaluate("n => n.scrollWidth <= n.clientWidth")
        backgrounds.append(await tile.evaluate("n => getComputedStyle(n).backgroundImage"))
    assert len(set(backgrounds)) == 13
    assert api[1].get()["settings"]["auto_cycle"] == original_cycle
    await fits(page)
    await page.reload()
    await page.get_by_text("● Connected", exact=True).wait_for()
    await expect(page.locator('[data-mode="beat-mosaic"]')).to_have_attribute("aria-pressed", "true")
    await page.get_by_role("button", name="Scenes", exact=True).click()
    page.once("dialog", lambda d: d.accept("Mosaic cue"))
    await page.get_by_role("button", name="New scene from live", exact=True).click()
    await page.get_by_role("button", name="Save scene", exact=True).click()
    await page.get_by_role("button", name="Update scene", exact=True).wait_for()
    await page.get_by_role("button", name="Close draft", exact=True).click()
    await page.get_by_role("button", name="Live", exact=True).click()
    await page.get_by_role("button", name="plasma", exact=True).click()
    await page.get_by_role("button", name="Scenes", exact=True).click()
    await page.get_by_role("button", name="Recall", exact=True).click()
    await page.get_by_role("button", name="Live", exact=True).click()
    await expect(page.locator('[data-mode="beat-mosaic"]')).to_have_attribute("aria-pressed", "true")
    auto = page.locator('details[data-key="auto-cycle"]')
    if not await auto.evaluate("n => n.open"):
        await auto.locator("summary").click()
    first = auto.get_by_label("Mode 1", exact=True)
    assert await first.locator("option").count() == 13
    for mode in ("spectrum-grid", "oscilloscope", "star-tunnel", "ribbons", "beat-mosaic"):
        async with page.expect_response(
            lambda r: r.request.method == "PATCH" and r.url.endswith("/api/state")
        ):
            await first.select_option(f'"{mode}"')
        assert api[1].get()["settings"]["auto_cycle"]["modes"] == [mode, "kaleido"]
        assert api[1].get()["settings"]["mode"] == "beat-mosaic"
    await fits(page)
    await shot(page, width, "thirteen-modes")
