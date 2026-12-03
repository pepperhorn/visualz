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
                constructor(...args) {
                    super(...args);
                    window.sockets.push(this);
                    this.addEventListener("message", event => {
                        if (window.holdStateMessages && JSON.parse(event.data).type === "state")
                            event.stopImmediatePropagation();
                    });
                }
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
    await c.get_by_role("button", name="Use number inputs", exact=True).click()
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
    async with second.expect_response(lambda r: r.request.method == "POST" and r.url.endswith(f"/api/scenes/{saved['id']}/live")) as repeated:
        await second.get_by_role("button", name="Recall scene", exact=True).click()
    repeated_response = await repeated.value
    assert repeated_response.status == 200
    assert (await repeated_response.json())["live_scene"]["generation"] == 2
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
        await asyncio.wait_for(release.wait(), 30)
        await route.continue_()

    await first.route("**/api/state", lambda route: hold(route) if route.request.method == "PATCH" else route.continue_())
    await first.get_by_role("button", name="liquid", exact=True).click()
    await asyncio.wait_for(entered.wait(), 10)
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
            await asyncio.wait_for(release.wait(), 30)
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
    await asyncio.wait_for(entered.wait(), 10)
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
            await asyncio.wait_for(release.wait(), 30)
        await route.continue_()

    await page.get_by_role("button", name="Look", exact=True).click()
    await page.route("**/api/state", hold_read)
    brightness = page.get_by_label("Brightness", exact=True)
    await brightness.fill("0.3")
    await brightness.press("Tab")
    await asyncio.wait_for(entered.wait(), 10)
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


async def seed_cues(api, pages):
    from playwright.async_api import expect

    for identity, mode in (("current", "plasma"), ("intended", "plasma"), ("remote", "liquid")):
        scene = dict(id=identity, name=identity.title(), mode=mode, modes={},
                     look=defaults()["settings"]["look"])
        assert (await api[0].post("/api/scenes", json=scene)).status == 201
    for page in pages:
        await expect(page.get_by_label("Live scene").locator('option[value="remote"]')).to_have_count(1)


async def take(page, identity):
    await page.get_by_label("Live scene").select_option(identity)
    await page.get_by_role("button", name="Recall scene", exact=True).click()


async def browser_turn(page):
    # Drain fetch continuations after a held response completes, before assertions.
    await page.evaluate("new Promise(resolve => setTimeout(resolve, 0))")


async def test_pending_scene_target_survives_remote_recall(api, scene_pages):
    from playwright.async_api import expect

    first, second = scene_pages
    await seed_cues(api, scene_pages)
    await take(second, "current")
    await expect(first.get_by_text("On air: Current", exact=True)).to_be_visible()
    await first.get_by_label("Live scene").select_option("intended")
    await take(second, "remote")
    await expect(first.get_by_text("On air: Remote", exact=True)).to_be_visible()
    await expect(first.get_by_label("Live scene")).to_have_value("intended")
    await first.get_by_role("button", name="Recall scene", exact=True).click()
    await expect(second.get_by_text("On air: Intended", exact=True)).to_be_visible()
    assert api[1].get()["active_scene"] == "intended"
    assert api[1].get()["live_scene"]["generation"] == 3


@pytest.mark.parametrize("reconnect", [False, True])
async def test_late_recall_response_cannot_replace_socket_state(api, scene_pages, reconnect):
    from playwright.async_api import expect

    first, second = scene_pages
    await seed_cues(api, scene_pages)
    entered, release = asyncio.Event(), asyncio.Event()

    async def delayed_response(route):
        response = await route.fetch()
        assert response.status == 200
        entered.set()
        await asyncio.wait_for(release.wait(), 30)
        await route.fulfill(response=response)

    await first.route("**/api/scenes/current/live", delayed_response)
    await take(first, "current")
    await asyncio.wait_for(entered.wait(), 10)
    await expect(first.get_by_text("On air: Current", exact=True)).to_be_visible()
    await take(second, "remote")
    await expect(first.get_by_text("On air: Remote", exact=True)).to_be_visible()
    if reconnect:
        await first.evaluate("sockets.at(-1).close()")
        await first.get_by_text("○ Reconnecting…", exact=True).wait_for()
        await first.get_by_text("● Connected", exact=True).wait_for()
        # Messages queued on a replaced socket cannot become the authority again.
        stale = deepcopy(api[1].get())
        stale["active_scene"] = "current"
        stale["live_scene"]["generation"] = 1
        stale["settings"]["mode"] = "plasma"
        await first.evaluate("value => sockets[0].dispatchEvent(new MessageEvent('message', {data: JSON.stringify({type:'state', state:value})}))", stale)
    async with first.expect_response("**/api/scenes/current/live") as completed:
        release.set()
    await (await completed.value).finished()
    await browser_turn(first)
    await expect(first.get_by_text("On air: Remote", exact=True)).to_be_visible()
    await expect(first.locator('[data-mode="liquid"]')).to_have_attribute("aria-pressed", "true")
    # The pending target is still Current and the next explicit recall uses generation 2.
    await first.get_by_role("button", name="Recall scene", exact=True).click()
    await expect(second.get_by_text("On air: Current", exact=True)).to_be_visible()
    assert api[1].get()["live_scene"]["generation"] == 3


@pytest.mark.parametrize("reconnect", [False, True])
async def test_late_save_post_cannot_publish_over_new_cue(api, scene_pages, reconnect):
    from playwright.async_api import expect

    first, second = scene_pages
    await seed_cues(api, scene_pages)
    c = await new_draft(first)
    entered, release = asyncio.Event(), asyncio.Event()

    async def delayed_save(route):
        response = await route.fetch()
        assert response.status == 201
        entered.set()
        await asyncio.wait_for(release.wait(), 30)
        await route.fulfill(response=response)

    await first.route("**/api/scenes", delayed_save)
    await c.get_by_role("button", name="Save scene", exact=True).click()
    await asyncio.wait_for(entered.wait(), 10)
    await expect(c.get_by_role("button", name="Save scene", exact=True)).to_be_disabled()
    await take(second, "remote")
    await first.get_by_role("button", name="Live", exact=True).click()
    await expect(first.get_by_text("On air: Remote", exact=True)).to_be_visible()
    if reconnect:
        await first.evaluate("sockets.at(-1).close()")
        await first.get_by_text("○ Reconnecting…", exact=True).wait_for()
        await first.get_by_text("● Connected", exact=True).wait_for()
    async with first.expect_response(lambda r: r.url.endswith("/api/scenes") and r.request.method == "POST") as saved:
        release.set()
    await (await saved.value).finished()
    await browser_turn(first)
    await first.get_by_role("button", name="Scenes", exact=True).click()
    await c.get_by_role("button", name="Update scene", exact=True).wait_for()
    await first.get_by_role("button", name="Live", exact=True).click()
    await expect(first.get_by_text("On air: Remote", exact=True)).to_be_visible()
    await expect(first.locator('[data-mode="liquid"]')).to_have_attribute("aria-pressed", "true")
    async with first.expect_response(lambda r: r.url.endswith("/api/scenes/remote/live") and r.request.method == "POST") as recalled:
        await first.get_by_role("button", name="Recall scene", exact=True).click()
    response = await recalled.value
    assert response.status == 200
    assert response.request.headers["if-scene-generation"] == "1"
    assert (await response.json())["live_scene"]["generation"] == 2
    assert api[1].get()["live_scene"]["generation"] == 2


async def test_stale_draft_conflict_keeps_edits_and_reload_is_explicit(api, scene_pages):
    from playwright.async_api import expect

    first, second = scene_pages
    await seed_cues(api, scene_pages)
    builders = []
    for page in scene_pages:
        await page.get_by_role("button", name="Scenes", exact=True).click()
        await page.locator("main > .list .card").filter(has=page.get_by_role("heading", name="Current", exact=True)).get_by_role("button", name="Edit", exact=True).click()
        builders.append(page.locator("#scene-builder"))
    a, b = builders
    await a.get_by_role("button", name="Add text layer", exact=True).click()
    await a.get_by_role("button", name="Update scene", exact=True).click()
    await expect(a.get_by_text("Draft unchanged", exact=True)).to_be_visible()
    saved = deepcopy(api[1].get()["scenes"]["current"])
    await b.get_by_label("Name", exact=True).fill("My retained draft")
    await b.get_by_label("Name", exact=True).press("Tab")
    async with second.expect_response(lambda r: r.url.endswith("/api/scenes/current") and r.request.method == "PUT") as result:
        await b.get_by_role("button", name="Update scene", exact=True).click()
    assert (await result.value).status == 409
    await expect(b.get_by_role("alert")).to_contain_text("Your draft was kept")
    await expect(b.get_by_label("Name", exact=True)).to_have_value("My retained draft")
    assert api[1].get()["scenes"]["current"] == saved
    await second.locator("footer").get_by_role("button", name="Blackout", exact=True).click()
    await expect(second.locator("footer").get_by_role("button", name="Restore stage", exact=True)).to_be_visible()
    assert api[1].get()["settings"]["blackout"]["enabled"]
    async with second.expect_event("dialog") as confirmation:
        clicking = asyncio.create_task(b.get_by_role("button", name="Reload saved scene", exact=True).click())
    await (await confirmation.value).dismiss()
    await clicking
    await browser_turn(second)
    await expect(b.get_by_label("Name", exact=True)).to_have_value("My retained draft")
    async with second.expect_event("dialog") as confirmation:
        clicking = asyncio.create_task(b.get_by_role("button", name="Reload saved scene", exact=True).click())
    await (await confirmation.value).accept()
    await clicking
    await expect(b.get_by_label("Name", exact=True)).to_have_value("Current")
    await expect(b.locator(".scene-layer")).to_have_count(1)
    await b.get_by_label("Name", exact=True).fill("Reloaded then edited")
    await b.get_by_label("Name", exact=True).press("Tab")
    await b.get_by_role("button", name="Update scene", exact=True).click()
    await expect(b.get_by_text("Draft unchanged", exact=True)).to_be_visible()
    assert api[1].get()["scenes"]["current"]["layers"] == saved["layers"]
    assert api[1].get()["scenes"]["current"]["name"] == "Reloaded then edited"


@pytest.mark.parametrize("capture", ["new", "existing"])
async def test_capture_uses_new_cue_when_committed_patch_response_is_held(api, scene_pages, capture):
    from playwright.async_api import expect

    client, store = api
    first, second = scene_pages
    await seed_cues(api, scene_pages)
    await client.patch("/api/scenes/remote", json={"background": {"type": "solid", "colour": "#125634"}, "layers": []})
    entered, release = asyncio.Event(), asyncio.Event()

    async def held_patch(route):
        if route.request.method != "PATCH" or "look" not in (route.request.post_data_json or {}).get("settings", {}):
            await route.continue_()
            return
        response = await route.fetch()
        assert response.status == 200
        assert (await response.json())["settings"]["look"]["brightness"] == 0.4
        entered.set()
        await asyncio.wait_for(release.wait(), 30)
        await route.fulfill(response=response)

    await first.route("**/api/state", held_patch)
    await first.get_by_role("button", name="Look", exact=True).click()
    brightness = first.get_by_label("Brightness", exact=True)
    await brightness.fill("0.4")
    await brightness.press("Tab")
    await asyncio.wait_for(entered.wait(), 10)
    await first.get_by_role("button", name="Live", exact=True).click()
    # This non-cue edit is queued behind the held response; it must stay projected.
    band = first.get_by_label("Band", exact=True)
    await band.fill("Pending unrelated band")
    await band.press("Tab")
    await take(second, "remote")
    await expect(first.get_by_text("On air: Remote", exact=True)).to_be_visible()
    await expect(first.get_by_text("Saved scene recalled", exact=True)).to_be_visible()
    await expect(band).to_have_value("Pending unrelated band")
    live = store.get()
    assert live["settings"]["look"]["brightness"] == 1
    if capture == "new":
        c = await new_draft(first)
        await c.get_by_role("button", name="Save scene", exact=True).click()
        await c.get_by_role("button", name="Update scene", exact=True).wait_for()
        saved = next(v for k, v in store.get()["scenes"].items() if k not in {"current", "intended", "remote"})
    else:
        await first.get_by_role("button", name="Scenes", exact=True).click()
        await first.locator("main > .list .card").filter(has=first.get_by_role("heading", name="Current", exact=True)).get_by_role("button", name="Edit", exact=True).click()
        c = first.locator("#scene-builder")
        await c.get_by_role("button", name="Use current live values", exact=True).click()
        await c.get_by_role("button", name="Update scene", exact=True).click()
        await expect(c.get_by_text("Draft unchanged", exact=True)).to_be_visible()
        saved = store.get()["scenes"]["current"]
    for key in ("mode", "modes", "look", "source_asset", "picture_set"):
        assert saved[key] == live["settings"][key]
    for key in ("background", "layers"):
        assert saved[key] == live["live_scene"][key]
    async with first.expect_response(lambda r: r.request.method == "PATCH" and "look" in (r.request.post_data_json or {}).get("settings", {})) as completed:
        release.set()
    await (await completed.value).finished()
    await first.unroute("**/api/state")
    await expect(second.get_by_label("Band", exact=True)).to_have_value("Pending unrelated band")
    await first.get_by_role("button", name="Live", exact=True).click()
    await expect(first.get_by_text("Saved scene recalled", exact=True)).to_be_visible()
    await first.get_by_role("button", name="Look", exact=True).click()
    await expect(first.get_by_label("Brightness", exact=True)).to_have_value("1")


async def reload_confirmation(page, builder, accept):
    async with page.expect_event("dialog") as confirmation:
        clicking = asyncio.create_task(builder.get_by_role("button", name="Reload saved scene", exact=True).click())
    dialog = await confirmation.value
    assert dialog.message == "Discard unsaved scene edits?"
    if accept:
        await dialog.accept()
    else:
        await dialog.dismiss()
    await clicking
    await browser_turn(page)


async def test_reload_keeps_unblurred_text_typed_during_get(api, scene_pages):
    from playwright.async_api import expect

    client, store = api
    first, second = scene_pages
    await seed_cues(api, scene_pages)
    # Persist a text layer, then open an unchanged copy in the first editor.
    await client.post("/api/scenes/current/layers/from-template", json={"template_id": "title-card"})
    await first.get_by_role("button", name="Scenes", exact=True).click()
    await first.locator("main > .list .card").filter(has=first.get_by_role("heading", name="Current", exact=True)).get_by_role("button", name="Edit", exact=True).click()
    c = first.locator("#scene-builder")
    await expect(c.locator(".scene-layer")).to_have_count(1)
    await client.patch("/api/scenes/current", json={"layers": []})
    async with first.expect_response(lambda r: r.request.method == "PUT" and r.url.endswith("/api/scenes/current")) as conflict:
        await c.get_by_role("button", name="Update scene", exact=True).click()
    assert (await conflict.value).status == 409
    entered, release = asyncio.Event(), asyncio.Event()

    async def held_load(route):
        response = await route.fetch()
        assert response.status == 200
        assert (await response.json())["layers"] == []
        entered.set()
        await asyncio.wait_for(release.wait(), 30)
        await route.fulfill(response=response)

    await first.route("**/api/scenes/current", held_load)
    await c.get_by_role("button", name="Reload saved scene", exact=True).click()
    await asyncio.wait_for(entered.wait(), 10)
    text = c.get_by_label("Text", exact=True)
    await text.fill("Buffered during reload, still focused")
    async with first.expect_response("**/api/scenes/current") as loaded:
        release.set()
    await (await loaded.value).finished()
    await expect(first.locator("#notice")).to_contain_text("Draft changed while loading")
    await expect(text).to_have_value("Buffered during reload, still focused")
    await expect(text).to_be_focused()
    await expect(c.locator(".scene-layer")).to_have_count(1)
    assert store.get()["scenes"]["current"]["layers"] == []
    await first.unroute("**/api/scenes/current")
    # Clicking again blurs/commits the local text; either decision is now explicit.
    await reload_confirmation(first, c, False)
    await expect(text).to_have_value("Buffered during reload, still focused")
    await expect(c.locator(".scene-layer")).to_have_count(1)
    await reload_confirmation(first, c, True)
    await expect(c.locator(".scene-layer")).to_have_count(0)
    await expect(c.get_by_text("Draft unchanged", exact=True)).to_be_visible()
    # Both operators retain enabled show transport throughout the conflict/load.
    await expect(second.locator("footer").get_by_role("button", name="Blackout", exact=True)).to_be_enabled()


@pytest.mark.parametrize("deleted", [False, True])
async def test_pending_template_survives_broadcast_or_requires_reselection(api, scene_pages, deleted):
    from playwright.async_api import expect

    client, store = api
    first, second = scene_pages
    c = await new_draft(first)
    picker = c.get_by_label("Reusable template", exact=True)
    await picker.select_option("title-card")
    template = deepcopy(store.get()["overlays"]["title-card"])
    if deleted:
        assert (await client.delete("/api/overlays/title-card")).status == 200
        await expect(picker.locator("option:checked")).to_have_text("Selected template removed — choose another")
        await expect(c.get_by_role("button", name="Copy template into draft", exact=True)).to_be_disabled()
        await expect(c.locator(".scene-layer")).to_have_count(0)
        # Reusing the ID must not silently make the old selection valid again.
        assert (await client.post("/api/overlays", json=template)).status == 201
        await expect(picker.locator('option[value="title-card"]')).to_have_count(1)
        await expect(c.get_by_role("button", name="Copy template into draft", exact=True)).to_be_disabled()
    await second.locator("footer").get_by_role("button", name="Blackout", exact=True).click()
    await expect(first.locator("footer").get_by_role("button", name="Restore stage", exact=True)).to_be_visible()
    await expect(picker).to_have_value("" if deleted else "title-card")
    if deleted:
        await expect(c.get_by_role("button", name="Copy template into draft", exact=True)).to_be_disabled()
        await picker.select_option("lower-third")
        template = deepcopy(store.get()["overlays"]["lower-third"])
    await c.get_by_role("button", name="Copy template into draft", exact=True).click()
    await expect(c.locator(".scene-layer")).to_have_count(1)
    await expect(c.locator(".scene-layer").get_by_label("Text", exact=True).first).to_have_value(template["texts"][0]["text"])
    await expect(c.locator(".scene-layer").get_by_label("Text", exact=True)).to_have_count(len(template["texts"]))
    assert not store.get()["scenes"]


async def test_reordered_document_keys_preserve_recall_and_template_selection(api, scene_pages):
    from playwright.async_api import expect

    _, store = api
    first, second = scene_pages
    await seed_cues(api, scene_pages)
    scene_picker = first.get_by_label("Live scene")
    await scene_picker.select_option("intended")
    draft = await new_draft(second)
    template_picker = draft.get_by_label("Reusable template", exact=True)
    await template_picker.select_option("title-card")

    def reorder(value):
        if isinstance(value, dict):
            return {key: reorder(value[key]) for key in reversed(value)}
        if isinstance(value, list):
            return [reorder(item) for item in value]
        return value

    def publish(state):
        state["scenes"]["intended"] = reorder(state["scenes"]["intended"])
        state["overlays"]["title-card"] = reorder(state["overlays"]["title-card"])
        state["settings"]["blackout"]["enabled"] = True

    store.transaction(publish)
    await expect(first.locator("footer").get_by_role("button", name="Restore stage", exact=True)).to_be_visible()
    await expect(second.locator("footer").get_by_role("button", name="Restore stage", exact=True)).to_be_visible()
    await expect(scene_picker).to_have_value("intended")
    await expect(template_picker).to_have_value("title-card")

    async def reorder_scene_response(route):
        response = await route.fetch()
        await route.fulfill(response=response, json=reorder(await response.json()))

    await first.route("**/api/scenes/intended", reorder_scene_response)
    async with first.expect_response("**/api/scenes/intended/live") as recalled:
        await first.get_by_role("button", name="Recall scene", exact=True).click()
    assert (await recalled.value).status == 200
    assert store.get()["active_scene"] == "intended"
    await expect(first.get_by_text("Saved scene recalled", exact=True)).to_be_visible()

    def reorder_active_scene(state):
        state["scenes"]["intended"] = reorder(state["scenes"]["intended"])
        state["settings"]["blackout"]["enabled"] = False

    store.transaction(reorder_active_scene)
    await expect(first.locator("footer").get_by_role("button", name="Blackout", exact=True)).to_be_visible()
    await expect(first.get_by_text("Saved scene recalled", exact=True)).to_be_visible()
    await draft.get_by_role("button", name="Copy template into draft", exact=True).click()
    await expect(draft.locator(".scene-layer")).to_have_count(1)


@pytest.mark.parametrize("observed", [False, True])
async def test_recall_selection_invalidates_replaced_scene(api, scene_pages, observed):
    from playwright.async_api import expect

    client, store = api
    first, second = scene_pages
    await seed_cues(api, scene_pages)
    await first.get_by_label("Live scene").select_option("intended")
    selected = deepcopy(store.get()["scenes"]["intended"])
    replacement = {**selected, "name": "Replacement", "mode": "liquid"}
    if observed:
        assert (await client.delete("/api/scenes/intended")).status == 200
        await expect(first.get_by_label("Live scene").locator('option[value="intended"]')).to_have_count(0)
        await expect(first.get_by_role("button", name="Recall scene", exact=True)).to_be_disabled()
        assert (await client.post("/api/scenes", json=replacement)).status == 201
    else:
        # One publication contains only the final replacement, as in a coalesced broadcast.
        store.transaction(lambda state: state["scenes"].update(intended=replacement))
    await expect(first.get_by_label("Live scene").locator('option[value="intended"]')).to_have_text("Replacement")
    await expect(first.get_by_label("Live scene")).to_have_value("")
    await expect(first.get_by_label("Live scene").locator("option:checked")).to_have_text("Scene changed — choose again")
    await expect(first.get_by_role("button", name="Recall scene", exact=True)).to_be_disabled()
    await expect(first.locator("footer").get_by_role("button", name="Blackout", exact=True)).to_be_enabled()
    assert store.get()["live_scene"]["generation"] == 0
    await first.get_by_label("Live scene").select_option("intended")
    async with first.expect_response(lambda r: r.url.endswith("/api/scenes/intended/live") and r.request.method == "POST") as recalled:
        await first.get_by_role("button", name="Recall scene", exact=True).click()
    assert (await recalled.value).status == 200
    assert store.get()["active_scene"] == "intended"
    assert store.get()["settings"]["mode"] == "liquid"
    await expect(second.get_by_text("On air: Replacement", exact=True)).to_be_visible()


async def test_recall_replacement_racing_commit_is_rejected_without_deletion_snapshot(api, scene_pages):
    from playwright.async_api import expect

    client, store = api
    first, _ = scene_pages
    await seed_cues(api, scene_pages)
    await first.get_by_label("Live scene").select_option("intended")
    original = deepcopy(store.get()["scenes"]["intended"])
    entered, release = asyncio.Event(), asyncio.Event()

    async def hold_recall(route):
        # The browser has fetched its selection token, but this POST has not committed.
        assert route.request.headers.get("if-scene-revision")
        entered.set()
        await asyncio.wait_for(release.wait(), 30)
        await route.continue_()

    await first.route("**/api/scenes/intended/live", hold_recall)
    await first.get_by_role("button", name="Recall scene", exact=True).click()
    await asyncio.wait_for(entered.wait(), 10)
    await first.evaluate("holdStateMessages = true")
    assert (await client.delete("/api/scenes/intended")).status == 200
    assert (await client.post("/api/scenes", json={**original, "name": "Replacement", "mode": "liquid"})).status == 201
    async with first.expect_response("**/api/scenes/intended/live") as recalled:
        release.set()
    assert (await recalled.value).status == 409
    assert store.get()["live_scene"]["generation"] == 0
    assert store.get()["active_scene"] is None
    await expect(first.get_by_role("button", name="Recall scene", exact=True)).to_be_disabled()


@pytest.mark.parametrize("reconnect", [False, True])
async def test_template_replacement_without_absent_snapshot_requires_new_choice(api, scene_pages, reconnect):
    from playwright.async_api import expect

    client, store = api
    first, second = scene_pages
    c = await new_draft(first)
    picker = c.get_by_label("Reusable template", exact=True)
    await picker.select_option("title-card")
    replacement = deepcopy(store.get()["overlays"]["title-card"])
    replacement["texts"][0]["text"] = "Replacement that was never selected"
    if reconnect:
        # Stop the client until the replacement is complete, then connect to the final snapshot.
        await first.evaluate("holdStateMessages = true; sockets.at(-1).close()")
        await first.get_by_text("○ Reconnecting…", exact=True).wait_for()
        assert (await client.delete("/api/overlays/title-card")).status == 200
        assert (await client.post("/api/overlays", json=replacement)).status == 201
        await first.evaluate("holdStateMessages = false; sockets.at(-1).close()")
        await first.get_by_text("● Connected", exact=True).wait_for()
    else:
        store.transaction(lambda state: state["overlays"].update({"title-card": replacement}))
    await expect(picker).to_have_value("")
    await expect(picker.locator("option:checked")).to_have_text("Selected template changed — choose another")
    await expect(c.get_by_role("button", name="Copy template into draft", exact=True)).to_be_disabled()
    await expect(c.locator(".scene-layer")).to_have_count(0)
    await second.locator("footer").get_by_role("button", name="Blackout", exact=True).click()
    await expect(first.locator("footer").get_by_role("button", name="Restore stage", exact=True)).to_be_visible()
    await picker.select_option("title-card")
    await c.get_by_role("button", name="Copy template into draft", exact=True).click()
    await expect(c.get_by_label("Text", exact=True)).to_have_value("Replacement that was never selected")


@pytest.mark.parametrize("latest_first", [False, True])
@pytest.mark.parametrize("reload_first", [False, True])
async def test_latest_edit_request_wins_in_either_response_order(api, scene_pages, latest_first, reload_first):
    from playwright.async_api import expect

    first = scene_pages[0]
    await seed_cues(api, scene_pages)
    await first.get_by_role("button", name="Scenes", exact=True).click()
    if reload_first:
        await first.locator("main > .list .card").filter(has=first.get_by_role("heading", name="Current", exact=True)).get_by_role("button", name="Edit", exact=True).click()
        await api[0].patch("/api/scenes/current", json={"layers": []})
        async with first.expect_response(lambda r: r.request.method == "PUT" and r.url.endswith("/api/scenes/current")) as failed:
            await first.locator("#scene-builder").get_by_role("button", name="Update scene", exact=True).click()
        assert (await failed.value).status == 409
    entered = {key: asyncio.Event() for key in ("current", "remote")}
    release = {key: asyncio.Event() for key in entered}

    async def hold_load(route):
        identity = route.request.url.rsplit("/", 1)[-1]
        response = await route.fetch()
        entered[identity].set()
        await asyncio.wait_for(release[identity].wait(), 30)
        await route.fulfill(response=response)

    for identity in entered:
        await first.route(f"**/api/scenes/{identity}", hold_load)
    for identity in ("current", "remote"):
        if reload_first and identity == "current":
            await first.locator("#scene-builder").get_by_role("button", name="Reload saved scene", exact=True).click()
        else:
            await first.locator("main > .list .card").filter(has=first.get_by_role("heading", name=identity.title(), exact=True)).get_by_role("button", name="Edit", exact=True).click()
        await asyncio.wait_for(entered[identity].wait(), 10)
    order = ("remote", "current") if latest_first else ("current", "remote")
    for identity in order:
        async with first.expect_response(f"**/api/scenes/{identity}") as loaded:
            release[identity].set()
        await (await loaded.value).finished()
        await browser_turn(first)
        if identity == "current" and not latest_first:
            if reload_first:
                await expect(first.locator("#scene-builder").get_by_label("Name", exact=True)).to_have_value("Current")
            else:
                await expect(first.locator("#scene-builder")).to_have_count(0)
    c = first.locator("#scene-builder")
    await expect(c.get_by_label("Name", exact=True)).to_have_value("Remote")
    await expect(c.get_by_label("Mode", exact=True)).to_have_value('"liquid"')
    await expect(first.locator("#notice")).not_to_contain_text("Draft changed while loading")


async def picker_images(api):
    from io import BytesIO

    from aiohttp import FormData
    from PIL import Image

    assets = []
    for name, colour in (("picker-first.png", "red"), ("picker-second.png", "blue")):
        image = BytesIO()
        Image.new("RGB", (32, 24), colour).save(image, "PNG")
        form = FormData()
        form.add_field("file", image.getvalue(), filename=name, content_type="image/png")
        response = await api[0].post("/api/assets?kind=image", data=form)
        assert response.status == 201
        assets.append(await response.json())
    return assets


@pytest.mark.parametrize("field", ["palette", "source_asset"])
@pytest.mark.parametrize("transition", ["none", "cue", "reconnect"])
async def test_live_picker_intent_is_bound_at_open(api, scene_pages, field, transition):
    from playwright.async_api import expect

    client, store = api
    first, second = scene_pages
    images = await picker_images(api)
    scene = dict(id="picker-cue", name="Picker cue", mode="liquid", modes={},
                 look=defaults()["settings"]["look"], source_asset=images[1]["path"])
    assert (await client.post("/api/scenes", json=scene)).status == 201
    await expect(second.get_by_label("Live scene").locator('option[value="picker-cue"]')).to_have_count(1)
    if field == "source_asset":
        await first.get_by_role("button", name="Look", exact=True).click()
        await first.locator('details[data-key="look-modes"] > summary').click()
    label = "Palette" if field == "palette" else "Source asset"
    trigger = first.get_by_label(label, exact=True)
    await trigger.click()
    if transition == "cue":
        await take(second, "picker-cue")
        await expect(second.get_by_text("On air: Picker cue", exact=True)).to_be_visible()
        # The initiating tab must observe that cue before the held choice is made.
        if field == "palette":
            await expect(first.get_by_text("On air: Picker cue", exact=True)).to_be_visible()
        else:
            await expect(trigger).to_have_accessible_description(images[1]["name"])
    elif transition == "reconnect":
        await first.evaluate("sockets.at(-1).close()")
        await first.get_by_text("○ Reconnecting…", exact=True).wait_for()
        await first.get_by_text("● Connected", exact=True).wait_for()
    before = store.get()["settings"]
    patches = []
    first.on("request", lambda request: patches.append(request) if request.method == "PATCH" else None)
    option_name = "sunset" if field == "palette" else images[0]["name"]
    selected_value = "sunset" if field == "palette" else images[0]["path"]
    if transition == "none":
        async with first.expect_response(lambda r: r.url.endswith("/api/state") and r.request.method == "PATCH") as selected:
            await first.locator(".picker-popup").get_by_role("option", name=option_name, exact=True).click()
        assert (await selected.value).status == 200
        assert (await selected.value).request.headers["if-scene-generation"] == "0"
    else:
        await first.locator(".picker-popup").get_by_role("option", name=option_name, exact=True).click()
        await expect(first.locator("#notice")).to_contain_text("Scene or connection changed while editing")
        assert not patches
        assert store.get()["settings"] == before
        # A fresh picker is a new intent and can still save after the rejected choice.
        await trigger.click()
        async with first.expect_response(lambda r: r.url.endswith("/api/state") and r.request.method == "PATCH") as selected:
            await first.locator(".picker-popup").get_by_role("option", name=option_name, exact=True).click()
        assert (await selected.value).status == 200
    settings = store.get()["settings"]
    assert (settings["look"]["palette"] if field == "palette" else settings["source_asset"]) == selected_value
    await expect(trigger).to_be_focused()


async def test_live_palette_picker_retains_atomic_cue_fence(api, scene_pages):
    from playwright.async_api import expect

    first, second = scene_pages
    await seed_cues(api, scene_pages)
    entered, release = asyncio.Event(), asyncio.Event()

    async def hold_write(route):
        if route.request.method != "PATCH":
            await route.continue_()
            return
        assert route.request.headers["if-scene-generation"] == "0"
        entered.set()
        await asyncio.wait_for(release.wait(), 30)
        await route.continue_()

    await first.route("**/api/state", hold_write)
    await first.get_by_label("Palette", exact=True).click()
    await first.get_by_role("option", name="sunset", exact=True).click()
    await asyncio.wait_for(entered.wait(), 10)
    await take(second, "remote")
    await expect(second.get_by_text("On air: Remote", exact=True)).to_be_visible()
    async with first.expect_response(lambda r: r.url.endswith("/api/state") and r.request.method == "PATCH") as stale:
        release.set()
    assert (await stale.value).status == 400
    assert api[1].get()["settings"]["look"]["palette"] == "neon"
    await expect(first.get_by_text("Saved scene recalled", exact=True)).to_be_visible()
    await expect(first.locator("footer").get_by_role("button", name="Blackout", exact=True)).to_be_enabled()


async def two_picker_scenes(api, page):
    from playwright.async_api import expect

    images = await picker_images(api)
    for identity, name, image in zip(("picker-a", "picker-b"), ("Picker A", "Picker B"), images):
        scene = dict(id=identity, name=name, mode="plasma", modes={}, look=defaults()["settings"]["look"],
                     background={"type": "image", "asset": image["path"]})
        assert (await api[0].post("/api/scenes", json=scene)).status == 201
        assert (await api[0].post(f"/api/scenes/{identity}/layers/from-template", json={"template_id": "title-card"})).status == 200
    await page.get_by_role("button", name="Scenes", exact=True).click()
    await expect(page.get_by_role("heading", name="Picker A", exact=True)).to_be_visible()
    await page.locator("main > .list .card").filter(has=page.get_by_role("heading", name="Picker A", exact=True)).get_by_role("button", name="Edit", exact=True).click()
    await expect(page.locator("#scene-builder").get_by_label("Name", exact=True)).to_have_value("Picker A")
    return images


@pytest.mark.parametrize("field", ["Asset", "Font"])
@pytest.mark.parametrize("reload", [False, True])
async def test_scene_picker_cannot_cross_an_edit_or_reload_instance(api, scene_pages, field, reload):
    from playwright.async_api import expect

    client, store = api
    first = scene_pages[0]
    images = await two_picker_scenes(api, first)
    c = first.locator("#scene-builder")
    target = "picker-a" if reload else "picker-b"
    if reload:
        assert (await client.patch("/api/scenes/picker-a", json={"background": {"type": "image", "asset": images[1]["path"]}})).status == 200
        async with first.expect_response(lambda r: r.url.endswith("/api/scenes/picker-a") and r.request.method == "PUT") as conflict:
            await c.get_by_role("button", name="Update scene", exact=True).click()
        assert (await conflict.value).status == 409
    before = store.get()["scenes"]
    entered, release = asyncio.Event(), asyncio.Event()

    async def hold_edit(route):
        response = await route.fetch()
        assert response.status == 200
        entered.set()
        await asyncio.wait_for(release.wait(), 30)
        await route.fulfill(response=response)

    await first.route(f"**/api/scenes/{target}", hold_edit)
    if reload:
        await c.get_by_role("button", name="Reload saved scene", exact=True).click()
    else:
        await first.locator("main > .list .card").filter(has=first.get_by_role("heading", name="Picker B", exact=True)).get_by_role("button", name="Edit", exact=True).click()
    await asyncio.wait_for(entered.wait(), 10)
    trigger = c.get_by_label(field, exact=True)
    await trigger.click()
    await expect(first.locator(".picker-popup")).to_be_visible()
    async with first.expect_response(f"**/api/scenes/{target}") as loaded:
        release.set()
    await (await loaded.value).finished()
    await expect(c.get_by_label("Name", exact=True)).to_have_value("Picker A" if reload else "Picker B")
    await expect(first.locator(".picker-popup")).to_have_count(0)
    await expect(first.get_by_role("button", name="Scenes", exact=True)).to_be_focused()
    await expect(c.get_by_label("Asset", exact=True)).to_have_accessible_description(images[1]["name"])
    assert store.get()["scenes"] == before
    await first.unroute(f"**/api/scenes/{target}")
    # A new choice belongs to the replacement draft, previews it, and waits for Update.
    await c.get_by_label(field, exact=True).click()
    chosen = images[0]["name"] if field == "Asset" else "VT323"

    def changed_preview(response):
        if response.status != 200 or not response.url.split("?")[0].endswith(f"/api/scenes/{target}/preview"):
            return False
        scene = response.request.post_data_json["scene"]
        return scene["background"]["asset"] == images[0]["path"] if field == "Asset" else scene["layers"][0]["texts"][0]["font"] == "VT323"

    async with first.expect_response(changed_preview, timeout=30000) as preview:
        await first.locator(".picker-popup").get_by_role("option", name=chosen, exact=True).click()
    assert (await preview.value).headers["content-type"].startswith("image/png")
    await expect(c.get_by_alt_text("Unsaved scene composite preview")).to_be_visible()
    assert store.get()["scenes"] == before
    async with first.expect_response(lambda r: r.url.endswith(f"/api/scenes/{target}") and r.request.method == "PUT") as updated:
        await c.get_by_role("button", name="Update scene", exact=True).click()
    assert (await updated.value).status == 200
    saved = store.get()["scenes"][target]
    if field == "Asset":
        assert saved["background"]["asset"] == images[0]["path"]
    else:
        assert saved["layers"][0]["texts"][0]["font"] == "VT323"
    other = "picker-b" if reload else "picker-a"
    assert store.get()["scenes"][other] == before[other]
    assert store.get()["live_scene"]["generation"] == 0


async def test_inline_picker_trigger_disappears_with_collapsed_navigation(api, scene_pages):
    from playwright.async_api import expect

    first = scene_pages[0]
    await two_picker_scenes(api, first)
    assert (await api[0].patch("/api/scenes/picker-b", json={"background": {"type": "generator"}})).status == 200
    entered, release = asyncio.Event(), asyncio.Event()

    async def hold_edit(route):
        response = await route.fetch()
        entered.set()
        await asyncio.wait_for(release.wait(), 30)
        await route.fulfill(response=response)

    await first.route("**/api/scenes/picker-b", hold_edit)
    await first.locator("main > .list .card").filter(has=first.get_by_role("heading", name="Picker B", exact=True)).get_by_role("button", name="Edit", exact=True).click()
    await asyncio.wait_for(entered.wait(), 10)
    await first.locator("#more > summary").click()
    await first.locator("#scene-builder").get_by_label("Asset", exact=True).click()
    async with first.expect_response("**/api/scenes/picker-b") as loaded:
        release.set()
    await (await loaded.value).finished()
    await expect(first.locator("#scene-builder").get_by_label("Name", exact=True)).to_have_value("Picker B")
    await expect(first.locator("#scene-builder").get_by_label("Asset", exact=True)).to_have_count(0)
    await expect(first.locator(".picker-popup")).to_have_count(0)
    await expect(first.locator("#more > summary")).to_be_focused()
    await first.keyboard.press("Enter")
    await expect(first.get_by_role("button", name="Scenes", exact=True)).to_be_visible()
