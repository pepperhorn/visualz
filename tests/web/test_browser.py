"""Optional Chromium interaction coverage: pip install playwright; playwright install chromium."""

from io import BytesIO

from PIL import Image

import pytest


async def test_phone_editors_sync_camera_and_reconnect(api):
    playwright = pytest.importorskip("playwright.async_api")
    client, store = api
    async with playwright.async_playwright() as p:
        try:
            browser = await p.chromium.launch()
        except playwright.Error:
            pytest.skip("Optional Playwright Chromium is not installed")
        context = await browser.new_context(viewport={"width": 390, "height": 844})
        await context.add_init_script("""
            window.testSockets = [];
            const OriginalSocket = window.WebSocket;
            window.WebSocket = class extends OriginalSocket {
                constructor(...args) {super(...args); window.testSockets.push(this);}
            };
        """)
        page = await context.new_page()
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        await page.goto(str(client.make_url("/control")))
        await page.get_by_text("● Connected", exact=True).wait_for()
        assert await page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        await page.get_by_role("button", name="liquid", exact=True).click()
        await page.wait_for_function(
            "document.querySelector('.mode-grid button[aria-pressed=true]').textContent === 'liquid'"
        )
        assert store.get()["settings"]["mode"] == "liquid"
        await page.get_by_role("button", name="Blackout", exact=True).click()
        await page.get_by_role("button", name="Restore stage", exact=True).wait_for()
        assert store.get()["settings"]["blackout"]["enabled"]
        await page.get_by_label("Band", exact=True).fill("Browser band")
        await page.get_by_label("Band", exact=True).press("Tab")
        await page.wait_for_function(
            "document.querySelector('main input').value === 'Browser band'"
        )
        await page.get_by_role("button", name="Look", exact=True).click()
        await page.get_by_label("Colour depth", exact=True).fill("full")
        async with page.expect_response(
            lambda r: r.url.endswith("/api/state") and r.request.method == "PATCH"
        ):
            await page.get_by_label("Colour depth", exact=True).press("Tab")
        assert store.get()["settings"]["look"]["colour_depth"] == "full"
        await page.locator('details[data-key="look-palettes"] > summary').click()
        page.once("dialog", lambda dialog: dialog.accept("Custom"))
        await (
            page.get_by_role("group", name="Palettes", exact=True)
            .get_by_role("button", name="Add named entry", exact=True)
            .click()
        )
        await page.get_by_role("group", name="Custom", exact=True).wait_for()
        await page.get_by_role("button", name="Live", exact=True).click()
        async with page.expect_response(
            lambda r: r.url.endswith("/api/state") and r.request.method == "PATCH"
        ):
            await page.get_by_label("Palette", exact=True).click()
            await page.get_by_role("option", name="Custom", exact=True).click()
        assert store.get()["settings"]["look"]["palette"] == "Custom"
        await page.get_by_role("button", name="Overlays", exact=True).click()
        await page.get_by_role("button", name="Edit", exact=True).nth(1).click()
        dialog = page.get_by_role("dialog")
        await dialog.get_by_label("Text", exact=True).first.fill("{{song}} live")
        async with page.expect_response(
            lambda r: r.url.endswith("/api/overlays/lower-third") and r.request.method == "PATCH"
        ):
            await dialog.get_by_label("Text", exact=True).first.press("Tab")
        assert store.get()["overlays"]["lower-third"]["texts"][0]["text"] == "{{song}} live"
        await dialog.get_by_role("button", name="Close", exact=True).click()
        await page.get_by_role("button", name="Scenes", exact=True).click()
        page.once("dialog", lambda dialog: dialog.accept("My scene"))
        await page.get_by_role("button", name="New scene from live", exact=True).click()
        await page.locator("#scene-builder").get_by_role("button", name="Save scene", exact=True).click()
        await page.locator("#scene-builder").get_by_role("button", name="Update scene", exact=True).wait_for()
        assert next(iter(store.get()["scenes"].values()))["mode"] == "liquid"
        await page.get_by_role("button", name="Close draft", exact=True).click()
        await page.get_by_role("button", name="Assets", exact=True).click()
        image = BytesIO()
        Image.new("RGB", (32, 32), "red").save(image, "PNG")
        await page.get_by_label("Upload image", exact=True).set_input_files(
            {"name": "band.png", "mimeType": "image/png", "buffer": image.getvalue()}
        )
        await page.get_by_role("heading", name="band.png", exact=True).wait_for()
        page.once("dialog", lambda dialog: dialog.accept("Crowd"))
        await page.get_by_role("button", name="New picture set", exact=True).click()
        await dialog.get_by_role("heading", name="Crowd", exact=True).wait_for()
        async with page.expect_response(
            lambda r: "/api/picture_sets/" in r.url and r.request.method == "PATCH"
        ):
            await dialog.get_by_role("button", name="Add item", exact=True).click()
        picture_set = next(iter(store.get()["picture_sets"].values()))
        assert (
            picture_set["items"][0]["asset"] == next(iter(store.get()["assets"].values()))["path"]
        )
        assert not await page.locator("#camera-controls").is_visible()
        store.runtime.publish_status(
            "camera", {"present": True, "devices": [{"id": "/dev/video0", "name": "Test camera"}]}
        )
        await page.locator("#camera-controls").wait_for(state="visible")
        await dialog.get_by_role("button", name="Close", exact=True).click()
        # A second control sees the first control's blackout and a later state update.
        other = await context.new_page()
        await other.goto(str(client.make_url("/control")))
        await other.get_by_role("button", name="Restore stage", exact=True).wait_for()
        await other.get_by_role("button", name="prism", exact=True).click()
        await page.get_by_role("button", name="Live", exact=True).click()
        await page.wait_for_function(
            "document.querySelector('.mode-grid button[aria-pressed=true]').textContent === 'prism'"
        )
        await page.evaluate("window.testSockets[0].close()")
        await page.wait_for_function(
            "window.testSockets.length > 1 && document.getElementById('connection').textContent.includes('Connected')"
        )
        assert not errors
        await browser.close()
