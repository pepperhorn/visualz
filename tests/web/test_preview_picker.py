"""Preview selection, cancellation, keyboard access and broadcast reconciliation."""

from io import BytesIO
from pathlib import Path

import pytest
from PIL import Image


@pytest.fixture
async def picker_page(api):
    playwright = pytest.importorskip("playwright.async_api")
    async with playwright.async_playwright() as p:
        browser = await p.chromium.launch()
        page = await browser.new_page(viewport={"width": 360, "height": 800})
        page.set_default_timeout(5000)
        await page.goto(str(api[0].make_url("/control")))
        await page.get_by_text("● Connected", exact=True).wait_for()
        yield page
        await browser.close()


@pytest.mark.parametrize("width", [360, 412, 1280])
async def test_palette_keyboard_cancel_broadcast_and_layout(api, picker_page, width):
    from playwright.async_api import expect

    page, store = picker_page, api[1]
    await page.set_viewport_size({"width": width, "height": 800})
    trigger = page.get_by_label("Palette", exact=True)
    before = "Electric Blue"
    store.patch({"settings": {"look": {"palette": before}}})
    await expect(trigger).to_have_attribute("value", '"' + before + '"')
    await expect(trigger).to_have_attribute("aria-haspopup", "listbox")
    await trigger.press("Enter")
    popup = page.locator(".picker-popup")
    await expect(trigger).to_have_attribute("aria-expanded", "true")
    await expect(page.get_by_role("listbox")).to_be_visible()
    assert await page.locator(".picker-option .picker-swatch").count() > 0
    box = await popup.bounding_box()
    assert box["x"] >= 0 and box["x"] + box["width"] <= width
    assert box["y"] >= 0 and box["y"] + box["height"] <= 801
    selected = await page.locator('.picker-popup [aria-selected="true"]').bounding_box()
    assert selected["y"] >= box["y"]
    assert selected["y"] + selected["height"] <= box["y"] + box["height"]
    if width <= 600:
        assert box["y"] + box["height"] == 800
    await page.keyboard.press("ArrowDown")
    await page.keyboard.press("End")
    await page.keyboard.press("Home")
    await expect(page.locator(".picker-popup").get_by_role("option").first).to_be_focused()
    await page.keyboard.press("ArrowDown")
    await expect(page.locator(".picker-popup").get_by_role("option").nth(1)).to_be_focused()
    await page.keyboard.press("ArrowUp")
    await expect(page.locator(".picker-popup").get_by_role("option").first).to_be_focused()
    await page.keyboard.press("Escape")
    await expect(trigger).to_be_focused()
    assert store.get()["settings"]["look"]["palette"] == before

    await trigger.click()
    store.patch({"settings": {"look": {"palette": "sunset"}}})
    await expect(
        page.locator(".picker-popup").get_by_role("option", name="sunset", exact=True)
    ).to_have_attribute("aria-selected", "true")
    await page.keyboard.press("ArrowDown")
    await page.keyboard.press("Home")
    async with page.expect_response(
        lambda r: r.url.endswith("/api/state") and r.request.method == "PATCH"
    ):
        await page.keyboard.press("Space")
    await expect(popup).to_have_count(0)
    chosen = store.get()["settings"]["look"]["palette"]
    await page.reload()
    await page.get_by_text("● Connected", exact=True).wait_for()
    await expect(trigger).to_have_attribute("value", '"' + chosen + '"')
    assert await page.evaluate("document.documentElement.scrollWidth <= innerWidth")


async def test_fonts_assets_filter_and_screenshots(api, picker_page):
    from playwright.async_api import expect

    page, store = picker_page, api[1]
    external = []
    page.on(
        "request",
        lambda r: (
            external.append(r.url) if not r.url.startswith(str(api[0].make_url("/"))) else None
        ),
    )
    # Upload a real still and font so both routes are exercised by FontFace and images.
    await page.get_by_role("button", name="Assets", exact=True).click()
    image = BytesIO()
    Image.new("RGB", (48, 32), "coral").save(image, "PNG")
    await page.get_by_label("Upload image", exact=True).set_input_files(
        {"name": "Stage-art.png", "mimeType": "image/png", "buffer": image.getvalue()}
    )
    await page.get_by_role("heading", name="Stage-art.png", exact=True).wait_for()
    font = Path(__file__).resolve().parents[2] / "visualz/fonts/poppins/Poppins-Regular.ttf"
    await page.get_by_label("Upload font", exact=True).set_input_files(str(font))
    await page.get_by_role("heading", name="Poppins-Regular.ttf", exact=True).wait_for()
    screenshots = Path("/tmp/0014-screenshots")
    screenshots.mkdir(exist_ok=True)
    for width in (360, 1280):
        await page.set_viewport_size({"width": width, "height": 900})
        await page.get_by_role("button", name="Live", exact=True).click()
        await page.get_by_label("Palette", exact=True).click()
        await page.screenshot(path=str(screenshots / f"palette-{width}.png"))
        await page.keyboard.press("Escape")
        await page.get_by_role("button", name="Look", exact=True).click()
        details = page.locator('details[data-key="look-modes"]')
        if await details.get_attribute("open") is None:
            await details.locator("summary").click()
        await page.get_by_label("Source asset", exact=True).click()
        await expect(
            page.locator(".picker-popup").get_by_role("option", name="None / automatic", exact=True)
        ).to_be_visible()
        preview = (
            page.locator(".picker-popup")
            .get_by_role("option", name="Stage-art.png", exact=True)
            .locator("img")
        )
        await expect(preview).to_have_attribute("loading", "lazy")
        await page.wait_for_function(
            "document.querySelector('.picker-option img').naturalWidth > 0"
        )
        await page.screenshot(path=str(screenshots / f"asset-{width}.png"))
        async with page.expect_response(
            lambda r: r.url.endswith("/api/state") and r.request.method == "PATCH"
        ):
            await (
                page.locator(".picker-popup")
                .get_by_role("option", name="Stage-art.png", exact=True)
                .click()
            )
        assert store.get()["settings"]["source_asset"] == next(
            a["path"] for a in store.get()["assets"].values() if a["kind"] == "image"
        )
        await page.get_by_role("button", name="Overlays", exact=True).click()
        await page.get_by_role("button", name="Edit", exact=True).nth(1).click()
        dialog = page.locator("#editor")
        await page.wait_for_function(
            "[...document.querySelectorAll('#editor [data-picker-font]')].every(n => n.style.fontFamily && document.fonts.check('18px ' + n.style.fontFamily))"
        )
        await dialog.get_by_label("Font", exact=True).first.click()
        filter_box = page.get_by_role("searchbox", name="Filter choices")
        await filter_box.fill("Space")
        await expect(page.locator(".picker-popup").get_by_role("option")).to_have_count(2)
        store.patch(
            {
                "overlays": {
                    "lower-third": {
                        "texts": [
                            {**t, "font": "Space Mono"} if i == 0 else t
                            for i, t in enumerate(store.get()["overlays"]["lower-third"]["texts"])
                        ]
                    }
                }
            }
        )
        await expect(
            page.locator(".picker-popup").get_by_role("option", name="Space Mono", exact=True)
        ).to_have_attribute("aria-selected", "true")
        await expect(filter_box).to_have_value("Space")
        await expect(filter_box).to_be_focused()
        await filter_box.fill("")
        await page.wait_for_function(
            "[...document.querySelectorAll('.picker-option .picker-font')].every(n => n.style.fontFamily && document.fonts.check('18px ' + n.style.fontFamily))"
        )
        await page.screenshot(path=str(screenshots / f"font-{width}.png"))
        await page.locator(".picker-popup").get_by_role("option", name="VT323", exact=True).click()
        if await dialog.get_by_role("button", name="Add Font asset", exact=True).count():
            await dialog.get_by_role("button", name="Add Font asset", exact=True).first.click()
        await dialog.get_by_label("Font asset", exact=True).first.click()
        await page.wait_for_function(
            "[...document.querySelectorAll('.picker-option [data-picker-font]')].some(n => n.style.fontFamily && document.fonts.check('18px ' + n.style.fontFamily))"
        )
        await (
            page.locator(".picker-popup")
            .get_by_role("option", name="Poppins-Regular.ttf", exact=True)
            .click()
        )
        await dialog.get_by_label("Position", exact=True).first.click()
        assert await page.locator(".picker-popup .picker-screen i").count() == 6
        await page.locator(".picker-popup").get_by_role("option", name="centre", exact=True).click()
        await dialog.get_by_role("button", name="Close", exact=True).click()
    assert not external


async def test_unavailable_value_and_dismissal_save_nothing(api, picker_page):
    from playwright.async_api import expect

    page, store = picker_page, api[1]
    assert not await page.evaluate(
        "performance.getEntriesByType('resource').some(r => r.name.includes('/fonts/'))"
    )
    texts = store.get()["overlays"]["lower-third"]["texts"]
    texts[0]["font"] = "Missing family"
    store.patch({"overlays": {"lower-third": {"texts": texts}}})
    await page.get_by_role("button", name="Overlays", exact=True).click()
    await page.get_by_role("button", name="Edit", exact=True).nth(1).click()
    trigger = page.locator("#editor").get_by_label("Font", exact=True).first
    await expect(trigger).to_contain_text("(unavailable)")
    requests = []
    page.on("request", lambda r: requests.append(r) if r.method == "PATCH" else None)
    await trigger.click()
    missing = page.locator(".picker-popup").get_by_role(
        "option", name="Missing family (unavailable)", exact=True
    )
    await expect(missing).to_be_disabled()
    await page.get_by_role("button", name="Close choices", exact=True).click()
    await expect(trigger).to_be_focused()
    await trigger.click()
    await page.mouse.click(5, 5)
    await expect(page.locator(".picker-popup")).to_have_count(0)
    await expect(trigger).to_be_focused()
    assert not requests
    assert store.get()["overlays"]["lower-third"]["texts"][0]["font"] == "Missing family"


async def test_failed_font_preview_is_labelled(api, picker_page):
    from playwright.async_api import expect

    page = picker_page
    await page.route("**/fonts/**", lambda route: route.abort())
    await page.get_by_role("button", name="Overlays", exact=True).click()
    await page.get_by_role("button", name="Edit", exact=True).nth(1).click()
    sample = page.locator("#editor .picker-font").first
    await expect(sample).to_have_text("Font unavailable")
    assert not await sample.evaluate("node => node.style.fontFamily")
    await page.locator("#editor").get_by_label("Font", exact=True).first.click()
    await expect(
        page.get_by_role("option", name="Poppins", exact=True).locator(".picker-font")
    ).to_have_text("Font unavailable")
    await page.keyboard.press("Escape")
