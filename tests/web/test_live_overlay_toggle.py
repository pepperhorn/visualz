"""Chromium coverage for shared Live toggles and existing template animations."""

import os

import pytest


@pytest.fixture
async def operators(api):
    playwright = pytest.importorskip("playwright.async_api")
    async with playwright.async_playwright() as p:
        try:
            browser = await p.chromium.launch()
        except playwright.Error:
            pytest.skip("Optional Playwright Chromium is not installed")
        context = await browser.new_context(viewport={"width": 390, "height": 844})
        await context.add_init_script("""
            window.testSockets = [];
            window.heldStates = [];
            const Original = WebSocket;
            window.WebSocket = class extends Original {
                constructor(...args) {
                    super(...args);
                    window.testSockets.push(this);
                    this.addEventListener("message", event => {
                        if (window.holdStates && !window.replayingState &&
                            JSON.parse(event.data).type === "state") {
                            event.stopImmediatePropagation();
                            window.heldStates.push([this, event.data]);
                        }
                    });
                }
            };
            window.replayState = () => {
                const [socket, data] = window.heldStates.shift();
                window.replayingState = true;
                try { socket.dispatchEvent(new MessageEvent("message", {data})); }
                finally { window.replayingState = false; }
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


@pytest.mark.skipif(not os.environ.get("DISPLAY"), reason="Needs an ES 2 display")
async def test_shared_toggles_keyboard_footer_and_stage(api, operators):
    import numpy as np
    from playwright.async_api import expect

    from visualz.gl import Context, api as gl_api
    from visualz.overlay import Overlay

    _, store = api
    first, second = operators
    context = Context((320, 180), window=True)
    stage = Overlay(context, store.data_dir)
    now = 0

    async def active(expected):
        nonlocal now
        for page in operators:
            for identity, template in store.get()["overlays"].items():
                toggle = page.locator(".slide button").get_by_text(template["name"], exact=False)
                await expect(toggle).to_have_text(
                    f"{template['name']} · {'On' if identity == expected else 'Off'}"
                )
                await expect(
                    page.get_by_role("button", name=template["name"], exact=True)
                ).to_have_attribute("aria-pressed", str(identity == expected).lower())
        assert store.get()["active_overlay"] == expected
        gl = gl_api()
        for _ in range(2):
            now += 31
            gl.glClearColor(0, 0, 0, 0)
            gl.glClear(gl.GL_COLOR_BUFFER_BIT)
            stage.draw(store.get(), now)
        assert (stage.active["id"] if stage.active else None) == expected
        pixels = np.empty((180, 320, 4), dtype=np.uint8)
        gl.glReadPixels(0, 0, 320, 180, gl.GL_RGBA, gl.GL_UNSIGNED_BYTE, pixels)
        assert gl.glGetError() == 0
        if expected is None or expected == "logo-bug":
            assert pixels[:, :, :3].max() == 0
        else:
            assert pixels[:, :, :3].max() > 0

    try:
        await active(None)
        # The image itself is part of the native toggle button.
        await first.get_by_role("button", name="Title card", exact=True).get_by_role("img").click()
        await active("title-card")
        await second.get_by_role("button", name="Title card", exact=True).click()
        await active(None)
        title = first.get_by_role("button", name="Title card", exact=True)
        await title.focus()
        await title.press("Enter")
        await active("title-card")
        await title.press("Space")
        await active(None)
        await second.get_by_role("button", name="Lower third", exact=True).click()
        await active("lower-third")
        await first.get_by_role("button", name="Title card", exact=True).click()
        await active("title-card")
        footer = first.locator("footer")
        for label, expected in (
            ("Next overlay", "logo-bug"),
            ("Previous overlay", "title-card"),
            ("Clear overlay", None),
        ):
            await footer.get_by_role("button", name=label, exact=True).click()
            await active(expected)
        await first.get_by_role("button", name="Title card", exact=True).click()
        await active("title-card")
        await footer.get_by_role("button", name="Blackout", exact=True).click()
        await second.get_by_role("button", name="Restore stage", exact=True).wait_for()
        assert store.get()["settings"]["blackout"]["enabled"]
        await footer.get_by_role("button", name="Restore stage", exact=True).click()
        await second.get_by_role("button", name="Blackout", exact=True).wait_for()
        await active("title-card")
        await first.get_by_role("button", name="prism", exact=True).click()
        await expect(second.get_by_role("button", name="prism", exact=True)).to_have_attribute(
            "aria-pressed", "true"
        )
        await first.get_by_label("Band", exact=True).fill("Toggle test")
        await first.get_by_label("Band", exact=True).press("Tab")
        await expect(second.get_by_label("Band", exact=True)).to_have_value("Toggle test")
        assert store.get()["settings"]["mode"] == "prism"
        await active("title-card")
    finally:
        stage.close()
        context.close()


async def test_existing_fade_fields_save_and_preserve_other_choices(api, operators):
    from playwright.async_api import expect

    client, store = api
    first, second = operators
    original = store.get()["overlays"]["title-card"]["animation"]
    for page in operators:
        await page.get_by_role("button", name="Overlays", exact=True).click()
        await (
            page.locator(".card")
            .filter(has=page.get_by_role("heading", name="Title card", exact=True))
            .get_by_role("button", name="Edit", exact=True)
            .click()
        )
    dialog = first.get_by_role("dialog")
    for field, fade in (("Enter", "Fade in"), ("Leave", "Fade out")):
        select = dialog.get_by_label(field, exact=True)
        assert await select.input_value() == '"' + original[field.lower()] + '"'
        assert await select.locator("option").all_text_contents() == ["cut", fade, "slide", "mtv"]
        for choice in ("cut", "slide", "mtv", fade):
            async with first.expect_response(
                lambda r: r.url.endswith("/api/overlays/title-card") and r.request.method == "PATCH"
            ):
                await select.select_option(label=choice)
        await expect(second.get_by_role("dialog").get_by_label(field, exact=True)).to_have_value(
            '"fade"'
        )
    await expect(dialog.get_by_text("Duration in seconds", exact=False)).to_be_visible()
    async with first.expect_response(
        lambda r: r.url.endswith("/api/overlays/title-card") and r.request.method == "PATCH"
    ):
        await dialog.get_by_label("Duration", exact=True).fill("1.25")
        await dialog.get_by_label("Duration", exact=True).press("Tab")
    await expect(second.get_by_role("dialog").get_by_label("Duration", exact=True)).to_have_value(
        "1.25"
    )
    assert store.get()["overlays"]["title-card"]["animation"] == {
        **original,
        "enter": "fade",
        "leave": "fade",
        "duration": 1.25,
    }
    response = await client.get("/api/state")
    persisted = (await response.json())["overlays"]["title-card"]["animation"]
    assert persisted == store.get()["overlays"]["title-card"]["animation"]
    await dialog.get_by_role("button", name="Close", exact=True).click()
    await first.reload()
    await first.get_by_text("● Connected", exact=True).wait_for()
    await first.get_by_role("button", name="Overlays", exact=True).click()
    await (
        first.locator(".card")
        .filter(has=first.get_by_role("heading", name="Title card", exact=True))
        .get_by_role("button", name="Edit", exact=True)
        .click()
    )
    dialog = first.get_by_role("dialog")
    await expect(dialog.get_by_label("Enter", exact=True)).to_have_value('"fade"')
    await expect(dialog.get_by_label("Leave", exact=True)).to_have_value('"fade"')
    await expect(dialog.get_by_label("Duration", exact=True)).to_have_value("1.25")


@pytest.mark.skipif(not os.environ.get("DISPLAY"), reason="Needs an ES 2 display")
async def test_delayed_off_preserves_other_operator_and_outgoing_fade(api, operators):
    import asyncio

    import numpy as np
    from playwright.async_api import expect

    from visualz.gl import Context, api as gl_api
    from visualz.overlay import Overlay

    _, store = api
    first, second = operators
    store.patch(
        {
            "overlays": {
                "title-card": {"animation": {"duration": 1.25}},
                "lower-third": {"animation": {"enter": "cut", "duration": 0}},
            }
        }
    )
    title = first.get_by_role("button", name="Title card", exact=True)
    lower = second.get_by_role("button", name="Lower third", exact=True)
    await title.click()
    await expect(title).to_have_attribute("aria-disabled", "false")
    context = Context((320, 180), window=True)
    stage = Overlay(context, store.data_dir)
    arrived, release = asyncio.Event(), asyncio.Event()

    async def hold_clear(route):
        assert route.request.post_data_json == {"expected_overlay": "title-card"}
        arrived.set()
        await release.wait()
        await route.continue_()

    await first.route("**/api/overlays/clear", hold_clear)
    try:
        stage.draw(store.get(), 0)
        stage.draw(store.get(), 2)
        await title.click()
        await asyncio.wait_for(arrived.wait(), 5)
        await lower.click()
        await expect(lower).to_have_attribute("aria-disabled", "false")
        await expect(first.get_by_role("button", name="Lower third", exact=True)).to_have_attribute(
            "aria-pressed", "true"
        )
        stage.draw(store.get(), 3)
        assert stage.active["id"] == "lower-third"
        assert stage.outgoing[0]["id"] == "title-card"
        assert stage.outgoing[0]["animation"]["duration"] == 1.25
        release.set()
        await expect(title).to_have_attribute("aria-disabled", "false")
        assert store.get()["active_overlay"] == "lower-third"
        gl = gl_api()
        gl.glClearColor(0, 0, 0, 0)
        gl.glClear(gl.GL_COLOR_BUFFER_BIT)
        stage.draw(store.get(), 5)
        assert stage.active["id"] == "lower-third"
        pixels = np.empty((180, 320, 4), dtype=np.uint8)
        gl.glReadPixels(0, 0, 320, 180, gl.GL_RGBA, gl.GL_UNSIGNED_BYTE, pixels)
        assert pixels[:, :, :3].max() > 0
        assert stage.outgoing is None
        await expect(title).to_be_focused()
        await first.unroute("**/api/overlays/clear", hold_clear)
        await title.click()
        await expect(title).to_have_attribute("aria-disabled", "false")
        stage.draw(store.get(), 6)
        stage.draw(store.get(), 8)
        await (
            first.locator("footer").get_by_role("button", name="Clear overlay", exact=True).click()
        )
        await expect(title).to_have_attribute("aria-pressed", "false")
        fade_pixels = []
        for now in (9, 9.625, 10.25):
            gl.glClear(gl.GL_COLOR_BUFFER_BIT)
            stage.draw(store.get(), now)
            gl.glReadPixels(0, 0, 320, 180, gl.GL_RGBA, gl.GL_UNSIGNED_BYTE, pixels)
            fade_pixels.append(int(pixels[:, :, :3].sum()))
        assert fade_pixels[0] > fade_pixels[1] > fade_pixels[2] == 0
        assert gl.glGetError() == 0
    finally:
        release.set()
        stage.close()
        context.close()


async def test_pending_tiles_gate_rapid_taps_and_wait_for_current_state(api, operators):
    import asyncio

    from playwright.async_api import expect

    _, store = api
    first, second = operators
    title = first.get_by_role("button", name="Title card", exact=True)
    lower = first.get_by_role("button", name="Lower third", exact=True)
    arrived, release = asyncio.Event(), asyncio.Event()
    refreshing, refresh_release = asyncio.Event(), asyncio.Event()
    posts = []

    async def hold_live(route):
        posts.append(route.request.url)
        arrived.set()
        await release.wait()
        await route.continue_()

    async def hold_snapshot(route):
        response = await route.fetch()
        refreshing.set()
        await refresh_release.wait()
        await route.fulfill(response=response)

    await first.route("**/api/overlays/*/live", hold_live)
    await first.route("**/api/state", hold_snapshot)
    try:
        await title.focus()
        await title.press("Enter")
        await asyncio.wait_for(arrived.wait(), 5)
        await expect(title).to_have_text("Title card · Off · Updating…")
        await expect(title).to_have_attribute("aria-busy", "true")
        await title.press("Space")
        await title.press("Enter")
        await title.click(force=True)
        await title.click(force=True)
        await lower.click(force=True)
        assert len(posts) == 1
        assert store.get()["active_overlay"] is None
        await title.focus()
        release.set()
        await asyncio.wait_for(refreshing.wait(), 5)
        await expect(title).to_have_attribute("aria-disabled", "true")
        # A broadcast newer than the held GET must not be overwritten by its old snapshot.
        await second.get_by_role("button", name="Lower third", exact=True).click()
        await expect(
            second.get_by_role("button", name="Lower third", exact=True)
        ).to_have_attribute("aria-disabled", "false")
        refresh_release.set()
        await expect(title).to_have_attribute("aria-disabled", "false")
        await expect(title).to_be_focused()
        await expect(lower).to_have_attribute("aria-pressed", "true")
        await first.unroute("**/api/overlays/*/live", hold_live)
        await first.unroute("**/api/state", hold_snapshot)
        await title.press("Enter")
        await expect(title).to_have_attribute("aria-disabled", "false")
        await expect(title).to_have_attribute("aria-pressed", "true")
        await title.press("Space")
        await expect(title).to_have_attribute("aria-disabled", "false")
        await expect(title).to_have_attribute("aria-pressed", "false")
        await lower.click()
        await expect(lower).to_have_attribute("aria-disabled", "false")
        await expect(lower).to_have_attribute("aria-pressed", "true")
        await (
            first.locator("footer").get_by_role("button", name="Clear overlay", exact=True).click()
        )
        await expect(lower).to_have_attribute("aria-pressed", "false")
        assert store.get()["active_overlay"] is None
    finally:
        release.set()
        refresh_release.set()


async def test_ordered_old_websocket_frame_cannot_replace_http_selection(api, operators):
    import asyncio

    from playwright.async_api import expect

    _, store = api
    first, second = operators
    title = first.get_by_role("button", name="Title card", exact=True)
    await expect(title).to_have_attribute("aria-disabled", "false")
    await first.evaluate("window.holdStates = true")
    await second.get_by_role("button", name="Lower third", exact=True).click()
    await first.wait_for_function("window.heldStates.length >= 1")
    posts = []
    first.on("request", lambda request: posts.append(request) if request.method == "POST" else None)
    await title.focus()
    await title.press("Enter")
    await expect(title).to_have_attribute("aria-disabled", "false")
    await expect(title).to_have_attribute("aria-pressed", "true")
    await first.wait_for_function("window.heldStates.length >= 2")
    assert store.get()["active_overlay"] == "title-card"
    refreshing, release = asyncio.Event(), asyncio.Event()

    async def hold_read(route):
        response = await route.fetch()
        refreshing.set()
        await release.wait()
        await route.fulfill(response=response)

    await first.route("**/api/state", hold_read)
    try:
        assert (
            await first.evaluate("JSON.parse(window.heldStates[0][1]).state.active_overlay")
            == "lower-third"
        )
        await first.evaluate("window.replayState()")
        await asyncio.wait_for(refreshing.wait(), 5)
        await expect(title).to_have_attribute("aria-pressed", "true")
        await expect(title).to_have_attribute("aria-disabled", "true")
        await title.press("Enter")
        assert len(posts) == 1
        release.set()
        await expect(title).to_have_attribute("aria-disabled", "false")
        await expect(title).to_be_focused()
        await title.press("Enter")
        await expect(title).to_have_attribute("aria-disabled", "false")
        await expect(title).to_have_attribute("aria-pressed", "false")
        assert [request.url.rsplit("/", 1)[-1] for request in posts] == ["live", "clear"]
        assert posts[-1].post_data_json == {"expected_overlay": "title-card"}
        assert store.get()["active_overlay"] is None
        # Replay the later Title card and Clear frames in their original stream order.
        while await first.evaluate("window.heldStates.length"):
            await first.evaluate("window.replayState()")
            await expect(title).to_have_attribute("aria-disabled", "false")
            await expect(title).to_have_attribute("aria-pressed", "false")
    finally:
        release.set()


async def test_failed_post_commit_read_stays_gated_until_automatic_recovery(api, operators):
    import asyncio

    from playwright.async_api import expect

    _, store = api
    first, _ = operators
    title = first.get_by_role("button", name="Title card", exact=True)
    await expect(title).to_have_attribute("aria-disabled", "false")
    band = await first.get_by_label("Band", exact=True).input_value()
    await first.evaluate("window.holdStates = true")
    retry, release = asyncio.Event(), asyncio.Event()
    reads, posts = [], []
    first.on("request", lambda request: posts.append(request) if request.method == "POST" else None)

    async def fail_then_hold(route):
        reads.append(route.request)
        if len(reads) == 1:
            await route.fulfill(status=503, json={"error": "selection read unavailable"})
        else:
            retry.set()
            await release.wait()
            await route.continue_()

    await first.route("**/api/state", fail_then_hold)
    try:
        await title.focus()
        await title.press("Enter")
        await expect(first.locator("#notice")).to_contain_text("State refresh failed")
        assert store.get()["active_overlay"] == "title-card"
        await expect(title).to_have_text("Title card · Off · Updating…")
        await title.press("Space")
        await title.click(force=True)
        assert len(posts) == 1
        await asyncio.wait_for(retry.wait(), 5)
        await expect(title).to_have_attribute("aria-disabled", "true")
        store.patch({"now_playing": {"band": "WS-owned field"}})
        await title.focus()
        release.set()
        await expect(title).to_have_attribute("aria-disabled", "false")
        await expect(title).to_have_attribute("aria-pressed", "true")
        await expect(title).to_be_focused()
        assert await first.get_by_label("Band", exact=True).input_value() == band
        await title.press("Space")
        await expect(title).to_have_attribute("aria-disabled", "false")
        await expect(title).to_have_attribute("aria-pressed", "false")
        assert [request.url.rsplit("/", 1)[-1] for request in posts] == ["live", "clear"]
        assert posts[-1].post_data_json == {"expected_overlay": "title-card"}
        assert store.get()["active_overlay"] is None
    finally:
        release.set()


@pytest.mark.parametrize("lifecycle", ["reconnect", "visibility"])
async def test_lifecycle_discards_held_selection_read_and_recovers(api, operators, lifecycle):
    import asyncio

    from playwright.async_api import expect

    _, store = api
    first, second = operators
    title = first.get_by_role("button", name="Title card", exact=True)
    lower = first.get_by_role("button", name="Lower third", exact=True)
    await expect(title).to_have_attribute("aria-disabled", "false")
    arrived, release = asyncio.Event(), asyncio.Event()
    reads = []

    async def hold_first_read(route):
        reads.append(route.request)
        if len(reads) == 1:
            response = await route.fetch()
            arrived.set()
            await release.wait()
            await route.fulfill(response=response)
        else:
            await route.continue_()

    await first.route("**/api/state", hold_first_read)
    block_reconnect = True

    async def route_socket(ws):
        if block_reconnect:
            await ws.close()
        else:
            await ws.connect_to_server()

    try:
        await title.click()
        await asyncio.wait_for(arrived.wait(), 5)
        if lifecycle == "reconnect":
            # Prevent reconnect until this test has changed the stage.
            await first.route_web_socket("**/ws", route_socket)
            await first.evaluate("window.testSockets.at(-1).close()")
            await first.get_by_text("○ Reconnecting…", exact=True).wait_for()
        else:
            await first.evaluate("""
                Object.defineProperty(document, "hidden", {configurable: true, get: () => true});
                document.dispatchEvent(new Event("visibilitychange"));
            """)
        await expect(title).to_have_attribute("aria-disabled", "true")
        await second.get_by_role("button", name="Lower third", exact=True).click()
        await expect(
            second.get_by_role("button", name="Lower third", exact=True)
        ).to_have_attribute("aria-disabled", "false")
        if lifecycle == "reconnect":
            block_reconnect = False
        else:
            await first.evaluate("""
                delete document.hidden;
                document.dispatchEvent(new Event("visibilitychange"));
            """)
        await expect(title).to_have_attribute("aria-disabled", "false")
        release.set()
        await expect(lower).to_have_attribute("aria-pressed", "true")
        await expect(title).to_have_attribute("aria-pressed", "false")
        assert store.get()["active_overlay"] == "lower-third"
    finally:
        release.set()


@pytest.mark.parametrize("width", [390, 1280])
async def test_live_tile_green_over_opaque_preview(api, operators, width):
    from io import BytesIO

    from PIL import Image, ImageDraw
    from playwright.async_api import expect

    page = operators[0]
    await page.set_viewport_size({"width": width, "height": 844})
    preview = Image.new("RGB", (160, 90), "black")
    ImageDraw.Draw(preview).rectangle((60, 30, 100, 60), fill="white")
    png = BytesIO()
    preview.save(png, "PNG")
    await page.route(
        "**/api/overlays/*/preview?*",
        lambda route: route.fulfill(content_type="image/png", body=png.getvalue()),
    )
    await page.reload()
    await page.get_by_text("● Connected", exact=True).wait_for()
    title = page.get_by_role("button", name="Title card", exact=True)
    lower = page.get_by_role("button", name="Lower third", exact=True)

    async def pixels():
        image = title.locator("img")
        await expect(image).to_be_visible()
        await expect(image).to_have_js_property("naturalWidth", 160)
        shot = Image.open(BytesIO(await image.screenshot())).convert("RGB")
        return shot.getpixel((shot.width // 4, shot.height // 4)), shot.getpixel(
            (shot.width // 2, shot.height // 2)
        )

    neutral, detail = await pixels()
    assert neutral == (0, 0, 0) and detail == (255, 255, 255)
    await title.hover()
    await title.focus()
    assert (await pixels())[0] == neutral
    await title.press("Enter")
    await expect(title).to_have_attribute("aria-pressed", "true")
    await expect(title).to_have_text("Title card · On")
    dark, light = await pixels()
    assert dark[1] > 50 and dark[1] > 1.8 * max(dark[0], dark[2])
    assert min(light) > max(dark)  # Preview detail survives the green tint.
    await expect(title).to_have_css("background-color", "rgb(25, 115, 59)")
    await expect(title).to_have_css("color", "rgb(255, 255, 255)")
    await title.focus()
    await expect(title).to_have_css("outline-color", "rgb(255, 255, 255)")
    await expect(title).to_have_css("outline-width", "3px")
    await title.press("Space")
    await expect(title).to_have_attribute("aria-pressed", "false")
    assert (await pixels())[0] == neutral
    await title.click()
    await expect(title).to_have_attribute("aria-pressed", "true")
    await lower.click()
    await expect(lower).to_have_attribute("aria-pressed", "true")
    await expect(title).to_have_attribute("aria-pressed", "false")
    await expect(title).to_have_text("Title card · Off")
    assert (await pixels())[0] == neutral
    await expect(lower).to_have_css("background-color", "rgb(25, 115, 59)")
