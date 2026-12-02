"""Scene drafts, two-operator cues and preview publication in Chromium."""

import asyncio
from copy import deepcopy

import pytest

from visualz.schema import defaults


@pytest.fixture
async def scene_pages(api):
    playwright = pytest.importorskip("playwright.async_api")
    async with playwright.async_playwright() as p:
        browser = await p.chromium.launch()
        context = await browser.new_context(viewport={"width": 390, "height": 844})
        await context.add_init_script("""
            window.sockets = [];
            const Socket = WebSocket;
            window.WebSocket = class extends Socket {
                constructor(...args) { super(...args); window.sockets.push(this); }
            };
        """)
        pages = [await context.new_page(), await context.new_page()]
        errors = []
        for page in pages:
            page.on("pageerror", lambda error: errors.append(str(error)))
            await page.goto(str(api[0].make_url("/control")))
            await page.get_by_text("● Connected", exact=True).wait_for()
        yield pages
        assert not errors
        await browser.close()


async def new_draft(page):
    await page.get_by_role("button", name="Scenes", exact=True).click()
    page.once("dialog", lambda d: d.accept("Act"))
    await page.get_by_role("button", name="New scene from live", exact=True).click()
    return page.locator("#scene-builder")


async def test_draft_layers_templates_preview_save_and_recall(api, scene_pages):
    from playwright.async_api import expect

    client, store = api
    first, second = scene_pages
    library = deepcopy(store.get()["overlays"])
    c = await new_draft(first)
    assert not store.get()["scenes"]
    await c.get_by_label("Scene background", exact=True).select_option("solid")
    await c.get_by_label("Colour", exact=True).fill("#135724")
    await c.get_by_label("Colour", exact=True).press("Tab")
    await c.get_by_role("button", name="Add text layer", exact=True).click()
    layer = c.locator(".scene-layer").first
    await layer.get_by_label("Text", exact=True).fill("Scene only\nSecond line")
    await layer.get_by_label("Text", exact=True).press("Tab")
    timing = layer.get_by_role("group", name="Timing", exact=True)
    await timing.get_by_role("group", name="Enter", exact=True).get_by_label("Preset", exact=True).select_option('"slide-up"')
    await timing.get_by_role("group", name="Exit", exact=True).get_by_label("Preset", exact=True).select_option('"scale"')
    await timing.get_by_label("Playback", exact=True).select_option('"loop"')
    await timing.get_by_label("Hold seconds", exact=True).fill("2.5")
    await timing.get_by_label("Hold seconds", exact=True).press("Tab")
    await c.get_by_role("button", name="Add credits layer", exact=True).click()
    credits = c.locator(".scene-layer").nth(1)
    await credits.get_by_label("Text", exact=True).fill("Credits\nThe band")
    await credits.get_by_label("Text", exact=True).press("Tab")
    await credits.get_by_label("Speed", exact=True).fill("90")
    await credits.get_by_label("Speed", exact=True).press("Tab")
    await credits.get_by_label("Playback", exact=True).select_option('"loop"')
    await credits.get_by_label("Visible", exact=True).uncheck()
    await credits.get_by_role("button", name="Move layer back", exact=True).click()
    await c.get_by_label("Reusable template", exact=True).select_option("lower-third")
    await c.get_by_role("button", name="Copy template into draft", exact=True).click()
    assert not store.get()["scenes"]
    assert store.get()["overlays"] == library
    await expect(c.get_by_alt_text("Unsaved scene composite preview")).to_be_visible(timeout=30000)
    assert await first.evaluate("document.documentElement.scrollWidth <= innerWidth")
    await c.get_by_role("button", name="Save scene", exact=True).click()
    await c.get_by_role("button", name="Update scene", exact=True).wait_for()
    saved = next(iter(store.get()["scenes"].values()))
    assert saved["background"] == {"type": "solid", "colour": "#135724"}
    assert saved["layers"][0]["type"] == "credits"
    assert saved["layers"][0]["speed"] == 90
    assert not saved["layers"][0]["visible"]
    assert saved["layers"][1]["texts"][0]["text"] == "Scene only\nSecond line"
    assert saved["layers"][1]["timing"]["enter"]["preset"] == "slide-up"
    await second.get_by_label("Live scene", exact=True).select_option(saved["id"])
    await expect(first.get_by_text("Saved scene recalled", exact=True)).to_have_count(0)
    await second.get_by_role("button", name="Recall scene", exact=True).click()
    await expect(second.get_by_text("Saved scene recalled", exact=True)).to_be_visible()
    await second.get_by_role("button", name="Recall scene", exact=True).click()
    assert store.get()["live_scene"]["generation"] == 2
    await second.get_by_role("button", name="liquid", exact=True).click()
    await expect(second.get_by_text("Live overrides · saved scene unchanged", exact=True)).to_be_visible()
    assert store.get()["scenes"][saved["id"]] == saved
    await first.set_viewport_size({"width": 1280, "height": 900})
    assert await first.evaluate("document.documentElement.scrollWidth <= innerWidth")
    backup = await client.get("/control/backup.zip")
    assert backup.status == 200


async def test_delayed_live_write_rejected_after_other_client_recall(api, scene_pages):
    from playwright.async_api import expect

    client, store = api
    first, second = scene_pages
    scene = dict(id="act", name="Act", mode="plasma", modes={}, look=defaults()["settings"]["look"], layers=[])
    await client.post("/api/scenes", json=scene)
    await expect(second.get_by_label("Live scene").locator('option[value="act"]')).to_have_count(1)
    entered, release = asyncio.Event(), asyncio.Event()

    async def hold(route):
        entered.set()
        await release.wait()
        await route.continue_()

    await first.route("**/api/state", lambda route: hold(route) if route.request.method == "PATCH" else route.continue_())
    await first.get_by_role("button", name="liquid", exact=True).click()
    await entered.wait()
    await second.get_by_label("Live scene").select_option("act")
    await second.get_by_role("button", name="Recall scene", exact=True).click()
    await expect(second.get_by_text("Saved scene recalled", exact=True)).to_be_visible()
    release.set()
    await expect(first.locator("#notice")).to_contain_text("Scene changed")
    assert store.get()["settings"]["mode"] == "plasma"
    assert store.get()["scenes"]["act"] == scene
    await first.unroute("**/api/state")
    # Typed-but-uncommitted Look input is bound to the cue where it began.
    await first.get_by_role("button", name="Look", exact=True).click()
    value = first.get_by_label("Brightness", exact=True)
    await value.fill("0.4")
    await second.get_by_role("button", name="Recall scene", exact=True).click()
    await expect(second.get_by_text("Saved scene recalled", exact=True)).to_be_visible()
    await value.press("Tab")
    await expect(first.locator("#notice")).to_contain_text("Scene or connection changed")
    assert store.get()["settings"]["look"]["brightness"] == scene["look"]["brightness"]


async def test_preview_latest_draft_and_reconnect_do_not_save_or_recall(api, scene_pages):
    from playwright.async_api import expect

    page = scene_pages[0]
    entered, release = asyncio.Event(), asyncio.Event()
    bodies = []

    async def preview(route):
        bodies.append(route.request.post_data_json)
        if len(bodies) == 1:
            entered.set()
            await release.wait()
        # Each draft gets a distinct blob; no GL dependency in this race test.
        await route.fulfill(status=200, content_type="image/png", body=b"test-preview")

    await page.route("**/api/scenes/*/preview?*", preview)
    await page.add_init_script("window.created = []")
    await page.evaluate("""() => {
        window.created = [];
        const original = URL.createObjectURL;
        URL.createObjectURL = blob => { const url = original(blob); window.created.push(url); return url; };
    }""")
    c = await new_draft(page)
    await entered.wait()
    await c.get_by_label("Name", exact=True).fill("Newest draft")
    await c.get_by_label("Name", exact=True).press("Tab")
    release.set()
    await page.wait_for_function("created.length === 1")
    assert bodies[-1]["scene"]["name"] == "Newest draft"
    assert len(bodies) == 2
    assert not api[1].get()["scenes"]
    await page.evaluate("sockets.at(-1).close()")
    await page.get_by_text("● Connected", exact=True).wait_for()
    await expect(c.get_by_label("Name", exact=True)).to_have_value("Newest draft")
    assert not api[1].get()["scenes"]
    assert api[1].get()["live_scene"]["generation"] == 0


async def test_legacy_empty_image_and_explicit_update(api, scene_pages):
    from io import BytesIO

    from PIL import Image
    from playwright.async_api import expect

    client, store = api
    image = BytesIO()
    Image.new("RGB", (20, 20), "red").save(image, "PNG")
    from aiohttp import FormData
    form = FormData()
    form.add_field("file", image.getvalue(), filename="still.png", content_type="image/png")
    assert (await client.post("/api/assets?kind=image", data=form)).status == 201
    page = scene_pages[0]
    c = await new_draft(page)
    await c.get_by_role("button", name="Add image layer", exact=True).click()
    await c.get_by_label("Scene background", exact=True).select_option("image")
    await c.get_by_role("button", name="Save scene", exact=True).click()
    await c.get_by_role("button", name="Update scene", exact=True).wait_for()
    saved = next(iter(store.get()["scenes"].values()))
    assert saved["background"]["type"] == "image"
    assert saved["layers"][0]["type"] == "image"
    await c.get_by_role("button", name="Remove layer", exact=True).click()
    assert store.get()["scenes"][saved["id"]] == saved
    await c.get_by_role("button", name="Update scene", exact=True).click()
    await expect(c.get_by_text("Draft unchanged", exact=True)).to_be_visible()
    assert store.get()["scenes"][saved["id"]]["layers"] == []
    await c.get_by_role("button", name="Keep live overlays (legacy)", exact=True).click()
    await c.get_by_label("Scene background", exact=True).select_option("legacy")
    await c.get_by_role("button", name="Update scene", exact=True).click()
    await expect(c.get_by_text("Draft unchanged", exact=True)).to_be_visible()
    assert "layers" not in store.get()["scenes"][saved["id"]]
    assert "background" not in store.get()["scenes"][saved["id"]]


async def test_reconnected_pending_look_edit_is_not_dispatched_and_transport_stays_free(api, scene_pages):
    from playwright.async_api import expect

    page, other = scene_pages
    entered, release = asyncio.Event(), asyncio.Event()
    held = False
    patches = []

    async def hold_read(route):
        nonlocal held
        if route.request.method == "PATCH":
            patches.append(route.request.post_data_json)
        if route.request.method == "GET" and not held:
            held = True
            entered.set()
            await release.wait()
        await route.continue_()

    await page.get_by_role("button", name="Look", exact=True).click()
    await page.route("**/api/state", hold_read)
    brightness = page.get_by_label("Brightness", exact=True)
    await brightness.fill("0.3")
    await brightness.press("Tab")
    await entered.wait()
    # A queued look save must not gate Blackout or the independent slide transport.
    await page.locator("footer").get_by_role("button", name="Blackout", exact=True).click()
    await expect(other.get_by_role("button", name="Restore stage", exact=True)).to_be_visible()
    await page.locator("footer").get_by_role("button", name="Next overlay", exact=True).click()
    first_overlay = min(api[1].get()["overlays"].values(), key=lambda v: (v["order"], v["id"]))
    await expect(other.get_by_role("button", name=first_overlay["name"], exact=True)).to_have_attribute("aria-pressed", "true")
    await page.evaluate("sockets.at(-1).close()")
    await page.get_by_text("○ Reconnecting…", exact=True).wait_for()
    await page.get_by_text("● Connected", exact=True).wait_for()
    release.set()
    await expect(page.locator("#notice")).to_contain_text("Scene or connection changed")
    assert not any("look" in patch.get("settings", {}) for patch in patches)
    assert api[1].get()["settings"]["look"]["brightness"] == 1
