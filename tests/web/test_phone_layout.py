"""Chromium layout and interaction checks for phone Live, Look and navigation."""

import asyncio
import os
from pathlib import Path
from zipfile import ZipFile

import pytest


@pytest.fixture(params=[360, 412, 1280])
async def screen(api, request):
    playwright = pytest.importorskip("playwright.async_api")
    async with playwright.async_playwright() as p:
        browser = await p.chromium.launch()
        width, height = request.param if isinstance(request.param, tuple) else (request.param, 915)
        context = await browser.new_context(
            viewport={"width": width, "height": height}, accept_downloads=True
        )
        page = await context.new_page()
        page.set_default_timeout(5000)
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        await page.goto(str(api[0].make_url("/control")))
        await page.get_by_text("● Connected", exact=True).wait_for()
        yield page, width
        assert not errors
        await browser.close()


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
    assert await modes.count() == 8
    boxes = [await item.bounding_box() for item in await modes.all()]
    assert all(box["height"] >= 44 and box["width"] >= 44 for box in boxes)
    assert len({box["y"] for box in boxes}) == 2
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
    await page.get_by_label("Palette", exact=True).select_option('"sunset"')
    await expect(page.locator(".palette-preview span")).to_have_count(4)
    assert (
        await page.locator(".palette-preview span").nth(2).get_attribute("aria-label") == "#ff6a3d"
    )
    brightness = page.locator("main").get_by_label("Brightness", exact=True)
    await brightness.fill("1.23456")
    await brightness.press("Tab")
    await expect(page.locator("#save-status")).to_have_text("Changes saved")
    assert api[1].get()["settings"]["look"]["brightness"] == 1.23456
    page.once("dialog", lambda d: d.accept("Phone scene"))
    await page.get_by_role("button", name="Save current scene", exact=True).click()
    await page.get_by_role("dialog").get_by_role("button", name="Close", exact=True).click()
    await page.get_by_role("button", name="Off", exact=True).click()
    await expect(page.get_by_role("button", name="Off", exact=True)).to_have_attribute(
        "aria-pressed", "true"
    )
    await page.get_by_role("button", name="Phone scene", exact=True).click()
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
    assert not await advanced.evaluate("n => n.open")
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


@pytest.mark.parametrize("delay", [0, 0.7])
async def test_scene_cue_orders_dirty_input_and_later_edits(api, screen, delay):
    from playwright.async_api import expect

    page, _ = screen
    await page.get_by_role("button", name="Look", exact=True).click()
    page.once("dialog", lambda d: d.accept("Cue order"))
    await page.get_by_role("button", name="Save current scene", exact=True).click()
    await page.get_by_role("dialog").get_by_role("button", name="Close", exact=True).click()
    scene_id = next(iter(api[1].get()["scenes"]))
    endpoint = f"/api/scenes/{scene_id}/live"
    events = []

    async def state_read(route):
        if route.request.method == "GET":
            await asyncio.sleep(delay)
        await route.continue_()

    await page.route("**/api/state", state_read)
    page.on(
        "request",
        lambda r: events.append(r.method) if r.method in ["PATCH", "POST"] else None,
    )
    brightness = page.locator("main").get_by_label("Brightness", exact=True)
    await brightness.fill("1.77")
    # Click straight from the dirty exact field: pointer blur authors the save.
    async with page.expect_response(lambda r: r.url.endswith(endpoint)):
        await page.get_by_role("button", name="Cue order", exact=True).click()
    await expect(brightness).to_have_value("1")
    assert api[1].get()["settings"]["look"]["brightness"] == 1
    assert events == ["PATCH", "POST"]

    # Hold a later cue so a new edit is authored before that cue completes.
    cue_started = asyncio.Event()
    release_cue = asyncio.Event()

    async def hold_cue(route):
        cue_started.set()
        await release_cue.wait()
        await route.continue_()

    await page.route("**" + endpoint, hold_cue)
    events.clear()
    await brightness.fill("1.66")
    await page.get_by_role("button", name="Cue order", exact=True).click()
    await asyncio.wait_for(cue_started.wait(), timeout=5)
    await brightness.fill("1.23")
    await brightness.press("Tab")
    release_cue.set()
    await expect(page.locator("#save-status")).to_have_text("Changes saved")
    await expect(brightness).to_have_value("1.23")
    assert api[1].get()["settings"]["look"]["brightness"] == 1.23
    assert events == ["PATCH", "POST", "PATCH"]
    await page.unroute("**/api/state", state_read)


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


async def save_scene(page, name):
    from playwright.async_api import expect

    page.once("dialog", lambda d: d.accept(name))
    await page.get_by_role("button", name="Save current scene", exact=True).click()
    dialog = page.get_by_role("dialog")
    await expect(dialog).to_be_visible()
    await dialog.get_by_role("button", name="Close", exact=True).click()


@pytest.mark.parametrize("destination", ["Live", "Scenes", "Assets", "Gallery"])
async def test_cross_page_intent_order_and_independent_blackout(api, screen, destination):
    from io import BytesIO

    from PIL import Image
    from playwright.async_api import expect

    page, _ = screen
    await page.get_by_role("button", name="Look", exact=True).click()
    await save_scene(page, "Plasma cue")
    plasma_id = next(iter(api[1].get()["scenes"]))
    await page.get_by_role("button", name="Live", exact=True).click()
    await page.get_by_role("button", name="prism", exact=True).click()
    await expect(page.get_by_role("button", name="prism", exact=True)).to_have_attribute(
        "aria-pressed", "true"
    )
    await page.get_by_role("button", name="Look", exact=True).click()
    await save_scene(page, "Prism cue")
    prism_id = next(s["id"] for s in api[1].get()["scenes"].values() if s["name"] == "Prism cue")
    if destination in ["Assets", "Gallery"]:
        await page.get_by_role("button", name="Assets", exact=True).click()
        if destination == "Assets":
            image = BytesIO()
            Image.new("RGB", (16, 16), "red").save(image, "PNG")
            await page.get_by_label("Upload image", exact=True).set_input_files(
                {"name": "order.png", "mimeType": "image/png", "buffer": image.getvalue()}
            )
            await page.get_by_role("heading", name="order.png", exact=True).wait_for()
        else:
            page.once("dialog", lambda d: d.accept("Ordered gallery"))
            await page.get_by_role("button", name="New picture set", exact=True).click()
            await page.get_by_role("dialog").get_by_role("button", name="Close", exact=True).click()
        await page.get_by_role("button", name="Look", exact=True).click()
    entered, release = asyncio.Event(), asyncio.Event()
    recalled, selected = asyncio.Event(), asyncio.Event()
    expected = {"Live": "prism", "Scenes": "prism", "Assets": "kaleido", "Gallery": "gallery"}[
        destination
    ]

    def response_seen(response):
        request = response.request
        if request.method == "POST" and request.url.endswith(f"/api/scenes/{plasma_id}/live"):
            recalled.set()
        if destination == "Scenes":
            if request.method == "POST" and request.url.endswith(f"/api/scenes/{prism_id}/live"):
                selected.set()
        elif request.method == "PATCH" and request.url.endswith("/api/state"):
            if request.post_data_json.get("settings", {}).get("mode") == expected:
                selected.set()

    async def held_read(route):
        if route.request.method == "GET":
            entered.set()
            await release.wait()
        await route.continue_()

    page.on("response", response_seen)
    await page.route("**/api/state", held_read)
    await page.locator("main").get_by_label("Brightness", exact=True).fill("1.77")
    await page.get_by_role("button", name="Plasma cue", exact=True).click()
    await asyncio.wait_for(entered.wait(), 5)
    await page.get_by_role(
        "button", name="Assets" if destination == "Gallery" else destination, exact=True
    ).click()
    if destination == "Live":
        await page.get_by_role("button", name="prism", exact=True).click()
    elif destination == "Scenes":
        await (
            page.locator(".card")
            .filter(has=page.get_by_role("heading", name="Prism cue", exact=True))
            .get_by_role("button", name="Take live", exact=True)
            .click()
        )
    else:
        await page.get_by_role(
            "button",
            name="Use as kaleido source" if destination == "Assets" else "Use in gallery",
            exact=True,
        ).click()
    async with page.expect_response(
        lambda r: (
            r.request.method == "PATCH"
            and r.url.endswith("/api/state")
            and "blackout" in r.request.post_data_json.get("settings", {})
        )
    ):
        await page.get_by_role("button", name="Blackout", exact=True).click()
    assert api[1].get()["settings"]["blackout"]["enabled"]
    release.set()
    await asyncio.wait_for(asyncio.gather(recalled.wait(), selected.wait()), 5)
    assert api[1].get()["settings"]["mode"] == expected
    if destination == "Assets":
        assert (
            api[1].get()["settings"]["source_asset"]
            == next(iter(api[1].get()["assets"].values()))["path"]
        )
    if destination == "Gallery":
        assert api[1].get()["settings"]["picture_set"] == next(iter(api[1].get()["picture_sets"]))
    await page.unroute("**/api/state", held_read)
    await page.get_by_role("button", name="Live", exact=True).click()
    await expect(page.get_by_role("button", name=expected, exact=True)).to_have_attribute(
        "aria-pressed", "true"
    )
    assert api[1].get()["settings"]["blackout"]["enabled"]


@pytest.mark.parametrize("capture", ["Look", "Scenes", "System"])
async def test_capture_waits_for_held_recall_committed_payload(api, screen, capture, tmp_path):
    import json

    from playwright.async_api import expect

    page, _ = screen
    await page.get_by_role("button", name="Look", exact=True).click()
    await save_scene(page, "Pixel cue")
    await page.get_by_role("button", name="Off", exact=True).click()
    await expect(page.get_by_role("button", name="Off", exact=True)).to_have_attribute(
        "aria-pressed", "true"
    )
    scene_id = next(iter(api[1].get()["scenes"]))
    entered, release = asyncio.Event(), asyncio.Event()

    async def held_cue(route):
        entered.set()
        await release.wait()
        await route.continue_()

    await page.route(f"**/api/scenes/{scene_id}/live", held_cue)
    await page.get_by_role("button", name="Pixel cue", exact=True).click()
    await asyncio.wait_for(entered.wait(), 5)
    await page.get_by_role("button", name=capture, exact=True).click()
    if capture == "System":
        async with page.expect_download() as pending:
            await page.get_by_role("button", name="Download backup ZIP", exact=True).click()
            await page.get_by_role("button", name="Blackout", exact=True).click()
            await expect(
                page.get_by_role("button", name="Restore stage", exact=True)
            ).to_be_visible()
            release.set()
        download = await pending.value
        target = tmp_path / "ordered.zip"
        await download.save_as(target)
        with ZipFile(target) as archive:
            captured = json.loads(archive.read("state.json"))["settings"]
    else:
        page.once("dialog", lambda d: d.accept("Captured after cue"))
        await page.get_by_role("button", name="Save current scene", exact=True).click()
        release.set()
        await expect(page.get_by_role("dialog")).to_be_visible()
        captured = next(
            s for s in api[1].get()["scenes"].values() if s["name"] == "Captured after cue"
        )
    for key in ["mode", "modes", "look", "picture_set", "source_asset"]:
        assert captured[key] == api[1].get()["scenes"][scene_id][key]
    assert captured["look"]["style"] == "pixel"


@pytest.mark.parametrize("collection", ["scenes", "picture_sets"])
async def test_recall_precedes_later_resource_delete(api, screen, collection):
    from playwright.async_api import expect

    page, _ = screen
    if collection == "picture_sets":
        await page.get_by_role("button", name="Assets", exact=True).click()
        page.once("dialog", lambda d: d.accept("Delete after cue"))
        await page.get_by_role("button", name="New picture set", exact=True).click()
        await page.get_by_role("dialog").get_by_role("button", name="Close", exact=True).click()
        await page.get_by_role("button", name="Use in gallery", exact=True).click()
        await page.get_by_role("button", name="Live", exact=True).click()
        await expect(page.get_by_role("button", name="gallery", exact=True)).to_have_attribute(
            "aria-pressed", "true"
        )
    await page.get_by_role("button", name="Look", exact=True).click()
    await save_scene(page, "Delete after cue")
    scene_id = next(iter(api[1].get()["scenes"]))
    resource_id = next(iter(api[1].get()[collection]))
    entered, release = asyncio.Event(), asyncio.Event()
    cue_done, delete_done = asyncio.Event(), asyncio.Event()
    operations = []

    async def hold_read(route):
        if route.request.method == "GET":
            entered.set()
            await release.wait()
        await route.continue_()

    def response_seen(response):
        if response.request.method == "POST" and response.url.endswith(
            f"/api/scenes/{scene_id}/live"
        ):
            operations.append(("cue", response.status))
            cue_done.set()
        if response.request.method == "DELETE" and response.url.endswith(
            f"/api/{collection}/{resource_id}"
        ):
            operations.append(("delete", response.status))
            delete_done.set()

    page.on("response", response_seen)
    await page.route("**/api/state", hold_read)
    await page.locator("main").get_by_label("Brightness", exact=True).fill("1.77")
    await page.get_by_role("button", name="Delete after cue", exact=True).click()
    await asyncio.wait_for(entered.wait(), 5)
    await page.get_by_role(
        "button", name="Scenes" if collection == "scenes" else "Assets", exact=True
    ).click()
    page.once("dialog", lambda d: d.accept())
    await (
        page.locator(".card")
        .filter(has=page.get_by_role("heading", name="Delete after cue", exact=True))
        .get_by_role("button", name="Delete", exact=True)
        .click()
    )
    release.set()
    await asyncio.wait_for(asyncio.gather(cue_done.wait(), delete_done.wait()), 5)
    assert operations == [("cue", 200), ("delete", 200)]
    assert resource_id not in api[1].get()[collection]
    if collection == "picture_sets":
        assert api[1].get()["settings"]["picture_set"] is None
        assert api[1].get()["scenes"][scene_id]["picture_set"] is None
    await page.unroute("**/api/state", hold_read)
