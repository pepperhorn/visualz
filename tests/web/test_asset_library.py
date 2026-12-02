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
        await page.wait_for_function(
            "document.querySelector('img.asset-thumbnail').naturalWidth > 0"
        )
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


@pytest.fixture
async def asset_phone(api):
    playwright = pytest.importorskip("playwright.async_api")
    async with playwright.async_playwright() as p:
        browser = await p.chromium.launch()
        page = await browser.new_page(viewport={"width": 360, "height": 640}, has_touch=True)
        page.set_default_timeout(5000)
        await page.goto(str(api[0].make_url("/control")))
        await page.get_by_text("● Connected", exact=True).wait_for()
        await page.get_by_role("button", name="Assets", exact=True).click()
        yield page
        await browser.close()


async def test_delayed_thumbnail_error_preserves_draft(api, asset_phone):
    import asyncio
    from playwright.async_api import expect

    page = asset_phone
    store = api[1]
    arrived, release = asyncio.Event(), asyncio.Event()

    async def missing(route):
        arrived.set()
        await release.wait()
        await route.fulfill(status=404, body="Missing image")

    await page.route("**/assets/**/image.png", missing)
    image = BytesIO()
    Image.new("RGB", (32, 24), "red").save(image, "PNG")
    await page.get_by_label("Upload image", exact=True).set_input_files(
        {"name": "delayed.png", "mimeType": "image/png", "buffer": image.getvalue()}
    )
    row = page.locator(".asset-entry")
    await row.scroll_into_view_if_needed()
    await asyncio.wait_for(arrived.wait(), 5)
    asset = next(iter(store.get()["assets"].values()))
    requests = []
    page.on("request", lambda r: requests.append(r) if r.method == "PATCH" else None)
    name = row.get_by_label("Display name", exact=True)
    await name.fill("Unfinished name")
    await name.evaluate("n => window.assetNameField = n")
    release.set()
    await expect(row.get_by_text("Preview unavailable", exact=True)).to_be_visible()
    assert await name.evaluate("n => n === window.assetNameField && n === document.activeElement")
    await expect(name).to_have_value("Unfinished name")
    await page.wait_for_timeout(200)
    assert not requests
    assert store.get()["assets"][asset["id"]] == asset

    async with page.expect_response(
        lambda r: r.url.endswith("/api/assets/" + asset["id"]) and r.request.method == "PATCH"
    ) as response:
        await name.press("Tab")
    assert (await response.value).status == 200
    assert store.get()["assets"][asset["id"]] == {**asset, "display_name": "Unfinished name"}


async def test_still_logo_names_are_plain_text_and_loops_stay_unpreviewed(api, asset_phone):
    from playwright.async_api import expect

    page = asset_phone
    store = api[1]
    image = BytesIO()
    Image.new("RGB", (32, 24), "blue").save(image, "PNG")
    await page.get_by_label("Upload logo", exact=True).set_input_files(
        {"name": "still-logo.png", "mimeType": "image/png", "buffer": image.getvalue()}
    )
    await page.get_by_role("heading", name="still-logo.png", exact=True).wait_for()
    asset = next(iter(store.get()["assets"].values()))
    assert asset["kind"] == "logo"
    row = page.locator(f'.asset-entry[data-key="{asset["id"]}"]')
    await row.scroll_into_view_if_needed()
    await expect(row.get_by_role("img")).to_have_attribute("src", "/" + asset["path"])
    await page.wait_for_function("document.querySelector('img.asset-thumbnail').naturalWidth > 0")
    name = row.get_by_label("Display name", exact=True)
    await expect(name).to_have_attribute("type", "text")
    for value in ("#11aacc", "#11aaccff"):
        async with page.expect_response(
            lambda r: r.url.endswith("/api/assets/" + asset["id"]) and r.request.method == "PATCH"
        ):
            await name.fill(value)
            await name.press("Tab")
        await expect(row.get_by_role("heading", name=value, exact=True)).to_be_visible()
        assert await row.locator('input[type="color"]').count() == 0
        assert store.get()["assets"][asset["id"]] == {**asset, "display_name": value}
    await page.reload()
    await page.get_by_text("● Connected", exact=True).wait_for()
    await page.get_by_role("button", name="Assets", exact=True).click()
    await expect(page.get_by_label("Display name", exact=True)).to_have_value("#11aaccff")
    assert await page.get_by_label("Display name colour picker", exact=True).count() == 0

    for key, kind, path in (
        ("loop", "logo", "assets/loop/manifest.json"),
        ("clip", "clip", "assets/clip/clip.mp4"),
    ):
        store.patch(
            {
                "assets": {
                    key: dict(id=key, kind=kind, path=path, original=None, name=key, warnings=[])
                }
            }
        )
        excluded = page.locator(".asset-entry").filter(
            has=page.get_by_role("heading", name=key, exact=True)
        )
        await expect(excluded).to_be_visible()
        assert await excluded.get_by_role("img").count() == 0
        assert await excluded.get_by_label("Display name", exact=True).count() == 0

    await page.get_by_role("button", name="Overlays", exact=True).click()
    await page.get_by_role("button", name="Edit", exact=True).nth(1).click()
    dialog = page.get_by_role("dialog")
    await dialog.get_by_role("button", name="Add Logo", exact=True).click()
    await expect(dialog.get_by_label("Asset", exact=True).locator("option:checked")).to_have_text(
        "#11aaccff"
    )
    assert store.get()["overlays"]["lower-third"]["logo"]["asset"] == asset["path"]


async def test_two_client_asset_deletion_keeps_surviving_draft_focused(api, asset_phone):
    from playwright.async_api import expect

    page = asset_phone
    store = api[1]
    image = BytesIO()
    Image.new("RGB", (32, 24), "red").save(image, "PNG")
    for filename in ("preceding.png", "surviving.png"):
        await page.get_by_label("Upload image", exact=True).set_input_files(
            {"name": filename, "mimeType": "image/png", "buffer": image.getvalue()}
        )
        await page.get_by_role("heading", name=filename, exact=True).wait_for()
    preceding, surviving = store.get()["assets"].values()
    other_context = await page.context.browser.new_context(
        viewport={"width": 360, "height": 640}, has_touch=True
    )
    other = await other_context.new_page()
    await other.goto(str(api[0].make_url("/control")))
    await other.get_by_text("● Connected", exact=True).wait_for()
    await other.get_by_role("button", name="Assets", exact=True).click()
    row = page.locator(f'.asset-entry[data-key="{surviving["id"]}"]')
    name = row.get_by_label("Display name", exact=True)
    await name.fill("Still typing")
    await name.evaluate("n => window.survivingName = n")
    requests = []
    page.on("request", lambda r: requests.append(r) if r.method == "PATCH" else None)

    await other.get_by_label("Upload image", exact=True).set_input_files(
        {"name": "following.png", "mimeType": "image/png", "buffer": image.getvalue()}
    )
    await expect(page.locator(".asset-entry")).to_have_count(3)
    assert await name.evaluate("n => n === window.survivingName && n === document.activeElement")

    for asset in (
        preceding,
        next(a for a in store.get()["assets"].values() if a["name"] == "following.png"),
    ):
        other.once("dialog", lambda d: d.accept())
        async with other.expect_response(
            lambda r: r.url.endswith("/api/assets/" + asset["id"]) and r.request.method == "DELETE"
        ) as response:
            await (
                other.locator(f'.asset-entry[data-key="{asset["id"]}"]')
                .get_by_role("button", name="Delete asset", exact=True)
                .click()
            )
        assert (await response.value).status == 200
        await expect(page.locator(f'.asset-entry[data-key="{asset["id"]}"]')).to_have_count(0)
        assert await name.evaluate(
            "n => n === window.survivingName && n === document.activeElement"
        )
        await expect(name).to_have_value("Still typing")
        await page.wait_for_timeout(200)
        assert not requests
        assert store.get()["assets"][surviving["id"]] == surviving

    async with page.expect_response(
        lambda r: r.url.endswith("/api/assets/" + surviving["id"]) and r.request.method == "PATCH"
    ) as response:
        await name.press("Tab")
    assert (await response.value).status == 200
    assert len(requests) == 1
    await expect(other.get_by_label("Display name", exact=True)).to_have_value("Still typing")
    assert store.get()["assets"][surviving["id"]] == {**surviving, "display_name": "Still typing"}
    await other_context.close()
