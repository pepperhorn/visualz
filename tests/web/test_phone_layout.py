"""Chromium layout and interaction checks for phone Live, Look and navigation."""

import os
from pathlib import Path
from zipfile import ZipFile

import pytest


@pytest.fixture(params=[360, 412, 1280])
async def screen(api, request):
    playwright = pytest.importorskip("playwright.async_api")
    async with playwright.async_playwright() as p:
        browser = await p.chromium.launch()
        context = await browser.new_context(
            viewport={"width": request.param, "height": 915}, accept_downloads=True
        )
        page = await context.new_page()
        page.set_default_timeout(5000)
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        await page.goto(str(api[0].make_url("/control")))
        await page.get_by_text("● Connected", exact=True).wait_for()
        yield page, request.param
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
