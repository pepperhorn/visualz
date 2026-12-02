"""Image library identity, focus, picker labels and short-phone behavior."""

import json
from io import BytesIO

from PIL import Image
import pytest


@pytest.mark.parametrize("width,height", [(360, 640), (390, 664), (1280, 800)])
async def test_asset_thumbnails_names_and_sync(api, width, height):
    playwright = pytest.importorskip("playwright.async_api")
    from playwright.async_api import expect

    client, store = api
    async with playwright.async_playwright() as p:
        browser = await p.chromium.launch()
        context = await browser.new_context(
            viewport={"width": width, "height": height}, has_touch=width < 600
        )
        page = await context.new_page()
        page.set_default_timeout(5000)
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        await page.goto(str(client.make_url("/control")))
        await page.get_by_text("● Connected", exact=True).wait_for()
        await page.get_by_role("button", name="Assets", exact=True).click()
        image = BytesIO()
        Image.new("RGB", (32, 24), "red").save(image, "PNG")
        await page.get_by_label("Upload image", exact=True).set_input_files(
            {"name": "original.png", "mimeType": "image/png", "buffer": image.getvalue()}
        )
        await page.get_by_role("heading", name="original.png", exact=True).wait_for()
        asset = next(iter(store.get()["assets"].values()))
        row = page.locator(".asset-entry").first
        preview = row.get_by_role("img")
        await preview.scroll_into_view_if_needed()
        await expect(preview).to_have_attribute("loading", "lazy")
        await page.wait_for_function("document.querySelector('.asset-thumbnail').naturalWidth > 0")
        assert await preview.get_attribute("src") == "/" + asset["path"]

        other = await context.new_page()
        await other.goto(str(client.make_url("/control")))
        await other.get_by_text("● Connected", exact=True).wait_for()
        await other.get_by_role("button", name="Assets", exact=True).click()
        name = row.get_by_label("Display name", exact=True)
        await name.fill("Draft <red> 🎸")
        store.patch({"assets": {asset["id"]: {"display_name": "Concurrent rename"}}})
        await expect(other.get_by_label("Display name", exact=True)).to_have_value(
            "Concurrent rename"
        )
        await expect(name).to_have_value("Draft <red> 🎸")
        assert await name.evaluate("n => n === document.activeElement")
        async with page.expect_response(
            lambda r: r.url.endswith("/api/assets/" + asset["id"]) and r.request.method == "PATCH"
        ) as response:
            await name.press("Tab")
        assert (await response.value).status == 200
        await expect(other.get_by_label("Display name", exact=True)).to_have_value("Draft <red> 🎸")
        assert store.get()["assets"][asset["id"]] == {**asset, "display_name": "Draft <red> 🎸"}

        # A later edit from the second client refreshes the first client.
        await other.get_by_label("Display name", exact=True).fill("Other phone")
        await other.get_by_label("Display name", exact=True).press("Tab")
        await expect(name).to_have_value("Other phone")
        await page.reload()
        await page.get_by_text("● Connected", exact=True).wait_for()
        await page.get_by_role("button", name="Assets", exact=True).click()
        await expect(name).to_have_value("Other phone")

        await row.get_by_role("button", name="Use as kaleido source", exact=True).click()
        await page.get_by_role("button", name="Look", exact=True).click()
        await expect(page.get_by_label("Source asset", exact=True)).to_have_value(
            json.dumps(asset["path"])
        )
        await expect(
            page.get_by_label("Source asset", exact=True).locator("option:checked")
        ).to_have_text("Other phone")
        await page.get_by_role("button", name="Assets", exact=True).click()
        page.once("dialog", lambda d: d.accept("Pictures"))
        await page.get_by_role("button", name="New picture set", exact=True).click()
        dialog = page.get_by_role("dialog")
        await dialog.get_by_role("button", name="Add item", exact=True).click()
        await expect(
            dialog.get_by_label("Asset", exact=True).locator("option:checked")
        ).to_have_text("Other phone")
        await dialog.get_by_role("button", name="Close", exact=True).click()
        await page.get_by_role("button", name="Overlays", exact=True).click()
        await page.get_by_role("button", name="Edit", exact=True).nth(1).click()
        await dialog.get_by_role("button", name="Add Logo", exact=True).click()
        await expect(
            dialog.get_by_label("Asset", exact=True).locator("option:checked")
        ).to_have_text("Other phone")
        await dialog.get_by_role("button", name="Close", exact=True).click()
        await page.get_by_role("button", name="Assets", exact=True).click()
        await name.fill("Still referenced")
        await name.press("Tab")
        await expect(other.get_by_label("Display name", exact=True)).to_have_value(
            "Still referenced"
        )
        assert (
            next(iter(store.get()["picture_sets"].values()))["items"][0]["asset"] == asset["path"]
        )
        assert store.get()["settings"]["source_asset"] == asset["path"]
        assert store.get()["overlays"]["lower-third"]["logo"]["asset"] == asset["path"]

        # A fresh browser load sees a failed processed image as an accessible fallback.
        (store.data_dir / asset["path"]).unlink()
        await page.reload()
        await page.get_by_text("● Connected", exact=True).wait_for()
        await page.get_by_role("button", name="Assets", exact=True).click()
        await row.scroll_into_view_if_needed()
        await expect(
            row.get_by_role("img", name="Preview unavailable for Still referenced")
        ).to_be_visible()
        assert await page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        for button in await row.get_by_role("button").all():
            box = await button.bounding_box()
            assert box["height"] >= 44
        assert not errors
        await browser.close()
