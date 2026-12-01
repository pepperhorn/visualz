"""Off-device regressions for PR 9's first review."""

import asyncio
import json
import shutil
import subprocess
from io import BytesIO

import pytest
from aiohttp import FormData
from PIL import Image


@pytest.fixture
async def phone(api):
    playwright = pytest.importorskip("playwright.async_api")
    client, _ = api
    async with playwright.async_playwright() as p:
        try:
            browser = await p.chromium.launch()
        except playwright.Error:
            pytest.skip("Optional Playwright Chromium is not installed")
        page = await browser.new_page(viewport={"width": 390, "height": 844})
        page.set_default_timeout(5000)
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        await page.goto(str(client.make_url("/control")))
        await page.get_by_text("● Connected", exact=True).wait_for()
        yield page
        assert not errors
        await browser.close()


async def saved(page):
    await page.locator("#save-status").get_by_text("Changes saved", exact=True).wait_for()


async def test_overlapping_saves_focus_and_live_editor_controls(api, phone):
    _, store = api
    page = phone
    arrived, release = asyncio.Event(), asyncio.Event()
    writes = []

    async def delay_first(route):
        if route.request.method == "PATCH":
            writes.append(route.request.post_data_json)
            if len(writes) == 1:
                arrived.set()
                await release.wait()
        await route.continue_()

    await page.route("**/api/state", delay_first)
    await page.get_by_label("Band", exact=True).fill("Accepted band")
    await page.get_by_label("Band", exact=True).press("Tab")
    await asyncio.wait_for(arrived.wait(), 5)
    await page.get_by_label("Song", exact=True).fill("Accepted song")
    await page.get_by_label("Song", exact=True).press("Tab")
    assert len(writes) == 1  # The second edit is queued, not a stale full-object save.
    release.set()
    await saved(page)
    assert store.get()["now_playing"] == dict(band="Accepted band", song="Accepted song", extra="")
    assert writes == [
        {"now_playing": {"band": "Accepted band"}},
        {"now_playing": {"song": "Accepted song"}},
    ]

    band = page.get_by_label("Band", exact=True)
    await band.fill("Unsubmitted draft")
    await band.evaluate("node => window.originalBand = node")
    store.patch({"settings": {"mode": "prism"}})
    await page.wait_for_function(
        "document.querySelector('.mode-grid button[aria-pressed=true]').textContent === 'prism'"
    )
    assert await band.evaluate(
        "node => node === window.originalBand && node === document.activeElement"
    )
    assert await band.input_value() == "Unsubmitted draft"
    await band.press("Tab")
    await saved(page)

    await page.get_by_role("button", name="Look", exact=True).click()
    writes.clear()
    arrived.clear()
    release.clear()
    await page.get_by_label("Brightness", exact=True).first.fill("1.2")
    await page.get_by_label("Brightness", exact=True).first.press("Tab")
    await asyncio.wait_for(arrived.wait(), 5)
    await page.get_by_label("Contrast", exact=True).fill("1.7")
    await page.get_by_label("Contrast", exact=True).press("Tab")
    release.set()
    await saved(page)
    assert store.get()["settings"]["look"]["brightness"] == 1.2
    assert store.get()["settings"]["look"]["contrast"] == 1.7
    assert writes == [
        {"settings": {"look": {"brightness": 1.2}}},
        {"settings": {"look": {"contrast": 1.7}}},
    ]
    await page.unroute("**/api/state", delay_first)

    await page.get_by_role("button", name="Overlays", exact=True).click()
    await page.get_by_role("button", name="Edit", exact=True).nth(1).click()
    dialog = page.get_by_role("dialog", name="Lower third", exact=True)
    control_box = await dialog.get_by_role("button", name="Next overlay", exact=True).bounding_box()
    assert 0 <= control_box["y"] < control_box["y"] + control_box["height"] <= 844
    writes.clear()
    arrived.clear()
    release.clear()
    await page.route("**/api/overlays/lower-third", delay_first)
    await dialog.get_by_label("Text", exact=True).nth(0).fill("First accepted block")
    await dialog.get_by_label("Text", exact=True).nth(0).press("Tab")
    await asyncio.wait_for(arrived.wait(), 5)
    await dialog.get_by_label("Text", exact=True).nth(1).fill("Second accepted block")
    await dialog.get_by_label("Text", exact=True).nth(1).press("Tab")

    # Live controls bypass the held autosave and remain keyboard-operable inside the modal.
    async with page.expect_response("**/api/overlays/next"):
        await dialog.get_by_role("button", name="Next overlay", exact=True).focus()
        await page.keyboard.press("Enter")
    assert store.get()["active_overlay"] == "logo-bug"
    for action, label, expected in (
        ("prev", "Previous overlay", "title-card"),
        ("clear", "Clear overlay", None),
    ):
        async with page.expect_response("**/api/overlays/" + action):
            await dialog.get_by_role("button", name=label, exact=True).focus()
            await page.keyboard.press("Enter")
        assert store.get()["active_overlay"] == expected
    async with page.expect_response(
        lambda r: r.url.endswith("/api/state") and r.request.method == "PATCH"
    ):
        await dialog.get_by_role("button", name="Blackout", exact=True).focus()
        await page.keyboard.press("Enter")
    assert store.get()["settings"]["blackout"]["enabled"]
    store.patch({"overlays": {"lower-third": {"name": "Remote title"}}})
    release.set()
    await saved(page)
    value = store.get()["overlays"]["lower-third"]
    assert value["name"] == "Remote title"
    assert [v["text"] for v in value["texts"]] == ["First accepted block", "Second accepted block"]
    assert all(set(body) == {"texts"} for body in writes)
    await page.unroute("**/api/overlays/lower-third", delay_first)

    async def reject(route):
        if route.request.method == "PATCH":
            await route.fulfill(status=400, json={"error": "Rejected edit regression"})
        else:
            await route.continue_()

    await page.route("**/api/overlays/lower-third", reject)
    dialog = page.get_by_role("dialog", name="Remote title", exact=True)
    await dialog.get_by_label("Name", exact=True).fill("Rejected title")
    await dialog.get_by_label("Name", exact=True).press("Tab")
    dialog = page.get_by_role("dialog")
    await dialog.locator("#editor-notice").get_by_text("Rejected edit regression").wait_for()
    assert store.get()["overlays"]["lower-third"]["name"] == "Remote title"
    await dialog.locator("#editor-save-status").get_by_text("Save failed", exact=True).wait_for()
    await page.unroute("**/api/overlays/lower-third", reject)
    writes.clear()
    arrived.clear()
    release.clear()
    await page.route("**/api/overlays/lower-third", delay_first)
    await dialog.get_by_label("Text", exact=True).first.fill("Deleted during save")
    await dialog.get_by_label("Text", exact=True).first.press("Tab")
    await asyncio.wait_for(arrived.wait(), 5)
    assert (await api[0].delete("/api/overlays/lower-third")).status == 200
    await page.get_by_role("dialog").wait_for(state="hidden")
    release.set()
    await page.locator("#save-status").get_by_text("Save failed", exact=True).wait_for()
    assert "lower-third" not in store.get()["overlays"]


@pytest.fixture
async def upload(api):
    client, _ = api

    async def send(name, content, kind):
        form = FormData()
        form.add_field("file", content, filename=name)
        response = await client.post("/api/assets?kind=" + kind, data=form)
        assert response.status == 201, await response.text()
        return await response.json()

    return send


@pytest.fixture
def video(tmp_path):
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        pytest.skip("ffmpeg/ffprobe unavailable")
    source = tmp_path / "source.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=red:s=64x64:r=15",
            "-t",
            "0.3",
            "-c:v",
            "mpeg4",
            str(source),
        ],
        check=True,
    )
    return source.read_bytes()


async def test_logo_only_nullable_colours_and_bounded_previews(api, phone, upload, video):
    _, store = api
    page = phone
    logo = await upload("logo.mp4", video, "logo")
    assert logo["kind"] == "logo"
    await page.get_by_role("button", name="Overlays", exact=True).click()
    await page.get_by_role("button", name="Edit", exact=True).nth(1).click()
    dialog = page.get_by_role("dialog", name="Lower third", exact=True)
    await dialog.get_by_role("button", name="Add Logo", exact=True).click()
    await saved(page)
    assert store.get()["overlays"]["lower-third"]["logo"]["asset"] == logo["path"]
    for field in ("Background", "Outline", "Shadow"):
        await dialog.get_by_role("button", name="Add " + field, exact=True).first.click()
        await saved(page)
        await dialog.get_by_role("button", name="Unset " + field, exact=True).first.click()
        await saved(page)
        assert store.get()["overlays"]["lower-third"]["texts"][0][field.lower()] is None
    await dialog.get_by_label("Text", exact=True).first.fill("é" * 1600)
    await dialog.get_by_label("Text", exact=True).first.press("Tab")
    await saved(page)
    await dialog.get_by_role("button", name="Close", exact=True).click()
    await page.get_by_role("button", name="Live", exact=True).click()
    image = page.get_by_alt_text("Lower third preview", exact=True)
    first = await image.get_attribute("src")
    assert len(first) < 200
    response = await page.request.get(str(api[0].make_url(first)))
    assert response.status == 200
    store.patch({"now_playing": {"song": "New preview revision"}})
    await page.wait_for_function(
        "old => document.querySelector('img[alt=\"Lower third preview\"]').getAttribute('src') !== old",
        arg=first,
    )
    assert len(await image.get_attribute("src")) < 200


async def test_gallery_asset_type_and_font_source_actions(api, phone, upload, video):
    _, store = api
    image = BytesIO()
    Image.new("RGB", (32, 32), "red").save(image, "PNG")
    picture = await upload("picture.png", image.getvalue(), "image")
    clip = await upload("clip.mp4", video, "clip")
    # Asset metadata is enough to exercise action eligibility; no font rasterizer is involved.
    store.patch(
        {
            "assets": {
                "test-font": dict(
                    id="test-font",
                    path="assets/test-font/font.ttf",
                    original=None,
                    kind="font",
                    name="Test font",
                    warnings=[],
                )
            }
        }
    )
    page = phone
    await page.get_by_role("button", name="Assets", exact=True).click()
    font_card = (
        page.locator(".card")
        .filter(has=page.get_by_role("heading", name="Test font", exact=True))
        .last
    )
    assert (
        await font_card.get_by_role("button", name="Use as kaleido source", exact=True).count() == 0
    )
    assert await page.get_by_role("button", name="Use as kaleido source", exact=True).count() == 2
    page.once("dialog", lambda d: d.accept("Gallery regression"))
    await page.get_by_role("button", name="New picture set", exact=True).click()
    dialog = page.get_by_role("dialog", name="Gallery regression", exact=True)
    await dialog.get_by_role("button", name="Add item", exact=True).click()
    await saved(page)
    for asset, expected in ((clip, "clip"), (picture, "picture")):
        await dialog.get_by_label("Asset", exact=True).select_option(json.dumps(asset["path"]))
        await saved(page)
        item = next(iter(store.get()["picture_sets"].values()))["items"][0]
        assert item["asset"] == asset["path"]
        assert item["type"] == expected
