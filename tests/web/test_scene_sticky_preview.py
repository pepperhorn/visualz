"""Sticky scene preview layout and device visibility preference in Chromium."""

import asyncio
from io import BytesIO

import pytest
from PIL import Image

from visualz.schema import defaults


@pytest.fixture
async def preview_page(api, request):
    playwright = pytest.importorskip("playwright.async_api")
    scene = dict(id="sticky", name="Sticky", mode="plasma", modes={},
                 look=defaults()["settings"]["look"], layers=[])
    assert (await api[0].post("/api/scenes", json=scene)).status == 201
    async with playwright.async_playwright() as p:
        browser = await p.chromium.launch(ignore_default_args=getattr(request, "param", []))
        page = await browser.new_page()
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        yield page
        assert not errors
        await browser.close()


async def edit_scene(api, page):
    await page.goto(str(api[0].make_url("/control")))
    await page.get_by_text("● Connected", exact=True).wait_for()
    await page.get_by_role("button", name="Scenes", exact=True).click()
    await page.get_by_role("button", name="Edit", exact=True).click()
    return page.locator("#scene-builder")


def preview_png():
    output = BytesIO()
    Image.new("RGB", (640, 360), "navy").save(output, "PNG")
    return output.getvalue()


@pytest.mark.parametrize("width,height", [(375, 812), (1280, 900)])
async def test_sticky_order_toggle_requests_and_reload(api, preview_page, width, height):
    from playwright.async_api import expect

    page = preview_page
    await page.set_viewport_size({"width": width, "height": height})
    requests = []

    async def preview(route):
        requests.append(route.request.post_data_json)
        await route.fulfill(content_type="image/png", body=preview_png())

    await page.route("**/api/scenes/*/preview?*", preview)
    c = await edit_scene(api, page)
    image = c.get_by_alt_text("Unsaved scene composite preview")
    await expect(image).to_be_visible()
    assert await c.evaluate("c => c.firstElementChild.id === 'scene-preview'")
    preview = page.locator("#scene-preview")
    assert await preview.evaluate("p => getComputedStyle(p).position") == "sticky"
    cap = 0.4 if width == 375 else 0.55
    assert (await preview.bounding_box())["height"] <= height * cap + 2
    assert await page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    await c.get_by_role("button", name="Add text layer", exact=True).click()
    await c.get_by_label("Text", exact=True).fill("Long scene controls")
    await c.get_by_label("Text", exact=True).press("Tab")
    await page.wait_for_timeout(1100)
    await page.evaluate("window.scrollBy(0, 700)")
    box = await preview.bounding_box()
    nav = await page.locator("#nav").bounding_box()
    assert box["y"] >= nav["y"] + nav["height"]
    assert box["y"] + box["height"] < height
    toggle = page.locator("#scene-preview-toggle")
    await toggle.focus()
    await page.keyboard.press("Enter")
    await expect(toggle).to_have_attribute("aria-expanded", "false")
    await expect(toggle).to_be_focused()
    await expect(page.locator("#scene-preview-body")).to_be_hidden()
    assert (await preview.bounding_box())["height"] < 90
    paused = len(requests)
    await c.get_by_label("Name", exact=True).fill("Edited while hidden")
    await c.get_by_label("Name", exact=True).press("Tab")
    await page.wait_for_timeout(1100)
    assert len(requests) == paused
    await toggle.focus()
    await page.keyboard.press("Space")
    await expect(toggle).to_have_attribute("aria-expanded", "true")
    await page.wait_for_timeout(1100)
    assert len(requests) == paused + 1
    assert requests[-1]["scene"]["name"] == "Edited while hidden"
    await toggle.click()
    await page.reload()
    await page.get_by_text("● Connected", exact=True).wait_for()
    await page.get_by_role("button", name="Scenes", exact=True).click()
    await page.get_by_role("button", name="Edit", exact=True).click()
    await expect(toggle).to_have_attribute("aria-expanded", "false")
    await page.wait_for_timeout(1100)
    assert len(requests) == paused + 1
    await toggle.click()
    await page.wait_for_timeout(1100)
    assert len(requests) == paused + 2
    # Showing is persisted too, rather than only keeping a hidden preference.
    await edit_scene(api, page)
    await expect(toggle).to_have_attribute("aria-expanded", "true")
    await expect(image).to_be_visible()
    assert not api[1].get()["scenes"]["sticky"]["layers"]
    assert api[1].get()["live_scene"]["generation"] == 0


async def test_hidden_inflight_retry_waits_until_shown(api, preview_page):
    from playwright.async_api import expect

    page = preview_page
    entered, release = asyncio.Event(), asyncio.Event()
    requests = []

    async def preview(route):
        requests.append(route.request)
        if len(requests) == 1:
            entered.set()
            await asyncio.wait_for(release.wait(), 15)
            await route.fulfill(status=503)
        else:
            await route.fulfill(content_type="image/png", body=preview_png())

    await page.route("**/api/scenes/*/preview?*", preview)
    await edit_scene(api, page)
    await asyncio.wait_for(entered.wait(), 10)
    toggle = page.locator("#scene-preview-toggle")
    await toggle.click()
    release.set()
    await page.wait_for_timeout(1500)
    assert len(requests) == 1
    await toggle.click()
    await expect(page.get_by_alt_text("Unsaved scene composite preview")).to_be_visible()
    await page.wait_for_timeout(1100)
    assert len(requests) == 2


async def test_storage_denied_still_allows_toggle(api, preview_page):
    from playwright.async_api import expect

    page = preview_page
    await page.add_init_script("""
        Object.defineProperty(window, 'localStorage', {
            get() { throw new DOMException('Denied', 'SecurityError'); }
        });
    """)
    await page.route("**/api/scenes/*/preview?*", lambda route: route.fulfill(
        content_type="image/png", body=preview_png()))
    await edit_scene(api, page)
    toggle = page.locator("#scene-preview-toggle")
    await expect(toggle).to_have_attribute("aria-expanded", "true")
    await toggle.click()
    await expect(toggle).to_have_attribute("aria-expanded", "false")
    await toggle.click()
    await expect(page.get_by_alt_text("Unsaved scene composite preview")).to_be_visible()


@pytest.mark.parametrize("width,columns", [(375, 1), (1280, 2)])
async def test_scene_controls_use_one_input_and_desktop_columns(api, preview_page, width, columns):
    from playwright.async_api import expect

    page = preview_page
    await page.set_viewport_size({"width": width, "height": 900})
    await page.route("**/api/scenes/*/preview?*", lambda route: route.fulfill(
        content_type="image/png", body=preview_png()))
    c = await edit_scene(api, page)
    brightness = c.get_by_label("Brightness slider", exact=True)
    number = c.get_by_label("Brightness", exact=True)
    await expect(brightness).to_be_visible()
    await expect(number).to_be_hidden()
    await brightness.focus()
    await page.keyboard.press("ArrowLeft")
    await expect(number).to_have_value("0.99")
    group = brightness.locator("xpath=ancestor::fieldset[1]")
    first = await brightness.bounding_box()
    second = await c.get_by_label("Contrast slider", exact=True).bounding_box()
    assert (abs(first["x"] - second["x"]) < 1) == (columns == 1)
    assert await group.evaluate("e => getComputedStyle(e).backgroundColor") == "rgba(0, 0, 0, 0)"
    await c.get_by_role("button", name="Use number inputs", exact=True).click()
    await expect(brightness).to_be_hidden()
    await expect(number).to_be_visible()
    await number.fill("0.42")
    await number.press("Tab")
    await c.get_by_role("button", name="Use sliders", exact=True).click()
    await expect(brightness).to_have_value("0.42")
    await expect(number).to_be_hidden()
    assert await page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    assert api[1].get()["scenes"]["sticky"]["look"]["brightness"] == 1


@pytest.mark.parametrize("width,height", [(375, 667), (1280, 900), (667, 375)])
async def test_tabbed_scene_controls_clear_sticky_preview(api, preview_page, width, height):
    from playwright.async_api import expect

    page = preview_page
    await page.set_viewport_size({"width": width, "height": height})
    await page.route("**/api/scenes/*/preview?*", lambda route: route.fulfill(
        content_type="image/png", body=preview_png()))
    c = await edit_scene(api, page)
    await expect(c.get_by_alt_text("Unsaved scene composite preview")).to_be_visible()
    toggle = page.locator("#scene-preview-toggle")
    for index, shown in enumerate((True, False, True)):
        if shown:
            await c.get_by_role("button", name="Refresh scene preview", exact=True).focus()
        else:
            await toggle.focus()
        await page.keyboard.press("Tab")
        await expect(c.get_by_role("button", name="Update scene", exact=True)).to_be_focused()
        for _ in range(12):
            await assert_scene_focus_visible(page)
            await page.keyboard.press("Tab")
        if index < 2:
            await toggle.click()


async def assert_scene_focus_visible(page):
    await page.evaluate("() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))")
    position = await page.evaluate("""() => {
        const focused = document.activeElement;
        const rect = focused.getBoundingClientRect();
        const preview = document.querySelector('#scene-preview').getBoundingClientRect();
        const footer = document.querySelector('footer').getBoundingClientRect();
        const sticky = getComputedStyle(document.querySelector('#scene-preview')).position === 'sticky';
        const top = sticky ? preview.bottom + 6 :
            parseFloat(getComputedStyle(document.documentElement).scrollPaddingTop);
        return {inControls: !!focused.closest('.scene-controls'),
            top: rect.top, bottom: rect.bottom,
            boundary: top, footerTop: footer.top};
    }""")
    assert position["inControls"]
    assert position["top"] >= position["boundary"] - 1
    assert position["bottom"] <= position["footerTop"]


@pytest.mark.parametrize("width,height", [(375, 667), (1280, 900), (667, 375)])
async def test_late_preview_and_resize_preserve_focused_control(api, preview_page, width, height):
    from playwright.async_api import expect

    page = preview_page
    await page.set_viewport_size({"width": width, "height": height})
    entered, release = asyncio.Event(), asyncio.Event()

    async def preview(route):
        entered.set()
        await asyncio.wait_for(release.wait(), 20)
        await route.fulfill(content_type="image/png", body=preview_png())

    await page.route("**/api/scenes/*/preview?*", preview)
    c = await edit_scene(api, page)
    await asyncio.wait_for(entered.wait(), 10)
    await c.get_by_role("button", name="Refresh scene preview", exact=True).focus()
    await page.keyboard.press("Tab")
    update = c.get_by_role("button", name="Update scene", exact=True)
    await expect(update).to_be_focused()
    await assert_scene_focus_visible(page)
    before = await page.locator("#scene-preview").bounding_box()
    release.set()
    image = c.get_by_alt_text("Unsaved scene composite preview")
    await expect(image).to_be_visible()
    await image.evaluate("img => img.decode()")
    await assert_scene_focus_visible(page)
    after = await page.locator("#scene-preview").bounding_box()
    assert abs(before["height"] - after["height"]) < 1
    await expect(update).to_be_focused()
    # Keep focus in the draft while its sticky obstruction changes size.
    toggle = page.locator("#scene-preview-toggle")
    for _ in range(2):
        await toggle.evaluate("button => button.click()")
        await expect(update).to_be_focused()
        await assert_scene_focus_visible(page)
    for viewport in ({"width": 667, "height": 375}, {"width": width, "height": height}):
        await page.set_viewport_size(viewport)
        await expect(update).to_be_focused()
        await assert_scene_focus_visible(page)



@pytest.mark.parametrize("width,height", [(600, 375), (667, 375), (568, 320), (375, 667), (1280, 900)])
async def test_notice_does_not_clip_preview_controls(api, preview_page, width, height):
    from playwright.async_api import expect

    page = preview_page
    await page.set_viewport_size({"width": width, "height": height})
    await page.route("**/api/scenes/*/preview?*", lambda route: route.fulfill(
        content_type="image/png", body=preview_png()))
    c = await edit_scene(api, page)
    image = c.get_by_alt_text("Unsaved scene composite preview")
    await expect(image).to_be_visible()
    preview = page.locator("#scene-preview")
    before = await preview.bounding_box()
    if height <= 500:
        assert await preview.evaluate("e => getComputedStyle(e).position") == "static"
    await c.get_by_role("button", name="Update scene", exact=True).click()
    await expect(page.locator("#notice")).to_have_text("Scene saved")
    await expect(page.locator("#notice")).to_be_visible()
    assert abs(before["height"] - (await preview.bounding_box())["height"]) < 1
    toggle = page.locator("#scene-preview-toggle")
    for index, shown in enumerate((True, False, True)):
        if shown:
            body = await page.locator("#scene-preview-body").bounding_box()
            assert body["height"] >= 130
            assert (await image.bounding_box())["height"] >= 90
            for control in (c.get_by_label("Preview elapsed seconds", exact=True),
                            c.get_by_role("button", name="Refresh scene preview", exact=True)):
                await control.focus()
                await page.evaluate("() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))")
                rect = await control.bounding_box()
                top = await page.evaluate("parseFloat(getComputedStyle(document.documentElement).scrollPaddingTop)")
                footer = await page.locator("footer").bounding_box()
                assert rect["y"] >= top - 1
                assert rect["y"] + rect["height"] <= footer["y"]
        else:
            await expect(page.locator("#scene-preview-body")).to_be_hidden()
            await toggle.focus()
        await page.keyboard.press("Tab")
        await expect(c.get_by_role("button", name="Update scene", exact=True)).to_be_focused()
        await assert_scene_focus_visible(page)
        if index < 2:
            await toggle.click()


@pytest.mark.parametrize("width,height", [(375, 667), (1280, 900), (600, 375)])
async def test_late_image_does_not_undo_deliberate_scroll(api, preview_page, width, height):
    from playwright.async_api import expect

    page = preview_page
    await page.set_viewport_size({"width": width, "height": height})
    entered, release = asyncio.Event(), asyncio.Event()

    async def preview(route):
        entered.set()
        await asyncio.wait_for(release.wait(), 20)
        await route.fulfill(content_type="image/png", body=preview_png())

    await page.route("**/api/scenes/*/preview?*", preview)
    c = await edit_scene(api, page)
    await asyncio.wait_for(entered.wait(), 10)
    await c.get_by_role("button", name="Refresh scene preview", exact=True).focus()
    await page.keyboard.press("Tab")
    update = c.get_by_role("button", name="Update scene", exact=True)
    await expect(update).to_be_focused()
    await assert_scene_focus_visible(page)
    start = await page.evaluate("scrollY")
    footer = await page.locator("footer").bounding_box()
    await page.mouse.move(width - 20, footer["y"] - 20)
    await page.mouse.wheel(0, 700)
    await page.wait_for_function("start => scrollY > start + 650", arg=start)
    before = await page.evaluate("scrollY")
    preview_height = (await page.locator("#scene-preview").bounding_box())["height"]
    release.set()
    image = c.get_by_alt_text("Unsaved scene composite preview")
    await expect(image).to_be_visible()
    await image.evaluate("img => img.decode()")
    await page.wait_for_timeout(150)
    assert abs(await page.evaluate("scrollY") - before) < 1
    assert abs((await page.locator("#scene-preview").bounding_box())["height"] - preview_height) < 1
    await expect(update).to_be_focused()



async def text_layer_for_room_test(api, page):
    from playwright.async_api import expect

    await page.route("**/api/scenes/*/preview?*", lambda route: route.fulfill(
        content_type="image/png", body=preview_png()))
    c = await edit_scene(api, page)
    await page.locator("#more").evaluate("node => { node.open = true; }")
    await c.get_by_role("button", name="Add text layer", exact=True).click()
    await expect(c.get_by_alt_text("Unsaved scene composite preview")).to_be_visible()
    return c


async def tab_to_scene_text(page, c):
    from playwright.async_api import expect

    text = c.get_by_label("Text", exact=True)
    await text.focus()
    await page.keyboard.press("Shift+Tab")
    await page.keyboard.press("Tab")
    await expect(text).to_be_focused()
    await assert_scene_focus_visible(page)
    return text


@pytest.mark.parametrize("width", [667, 320])
async def test_measured_room_above_old_cutoff(api, preview_page, width):
    from playwright.async_api import expect

    page = preview_page
    await page.set_viewport_size({"width": width, "height": 501})
    c = await text_layer_for_room_test(api, page)
    await expect(page.locator("#more")).to_have_attribute("open", "")
    await c.get_by_role("button", name="Refresh scene preview", exact=True).focus()
    await page.keyboard.press("Tab")
    await expect(c.get_by_role("button", name="Update scene", exact=True)).to_be_focused()
    await assert_scene_focus_visible(page)
    await tab_to_scene_text(page, c)
    assert await page.locator("#scene-preview").evaluate("e => getComputedStyle(e).position") == "static"
    # A native textarea resize also changes the room needed by the tallest control.
    await c.get_by_label("Text", exact=True).evaluate("node => { node.style.height = '150px'; }")
    await assert_scene_focus_visible(page)


@pytest.mark.parametrize("width", [320, 1280])
async def test_room_height_sweep_and_hysteresis(api, preview_page, width):
    from playwright.async_api import expect

    page = preview_page
    await page.set_viewport_size({"width": width, "height": 480})
    c = await text_layer_for_room_test(api, page)
    text = await tab_to_scene_text(page, c)
    preview = page.locator("#scene-preview")
    for height in [*range(480, 561), *range(559, 479, -1)]:
        await page.set_viewport_size({"width": width, "height": height})
        await expect(text).to_be_focused()
        await assert_scene_focus_visible(page)
    await page.set_viewport_size({"width": width, "height": 900})
    await assert_scene_focus_visible(page)
    assert await preview.evaluate("e => getComputedStyle(e).position") == "sticky"
    # Find the measured exit threshold, then jitter inside its hysteresis band.
    for height in range(896, 399, -4):
        await page.set_viewport_size({"width": width, "height": height})
        await assert_scene_focus_visible(page)
        if await preview.evaluate("e => getComputedStyle(e).position") == "static":
            break
    else:
        pytest.fail("preview did not switch to normal flow as space ran out")
    for delta in (2, -2, 1, -1, 2, 0):
        await page.set_viewport_size({"width": width, "height": height + delta})
        await assert_scene_focus_visible(page)
        assert await preview.evaluate("e => getComputedStyle(e).position") == "static"
    await page.set_viewport_size({"width": width, "height": 900})
    await assert_scene_focus_visible(page)
    assert await preview.evaluate("e => getComputedStyle(e).position") == "sticky"
    if width == 320:
        await page.set_viewport_size({"width": width, "height": height - 8})
        for opened in (False, True, False):
            await page.locator("#more").evaluate("(node, opened) => { node.open = opened; }", opened)
            await assert_scene_focus_visible(page)
            expected = "static" if opened else "sticky"
            assert await preview.evaluate("e => getComputedStyle(e).position") == expected, await page.evaluate("""() => ({
                height: innerHeight, nav: document.querySelector('#nav').scrollHeight,
                top: getComputedStyle(document.documentElement).scrollPaddingTop,
                bottom: getComputedStyle(document.documentElement).scrollPaddingBottom,
                preview: document.querySelector('#scene-preview').offsetHeight
            })""")
        await c.get_by_role("button", name="Update scene", exact=True).click()
        await expect(page.locator("#notice")).to_have_text("Scene saved")
        await text.focus()
        await assert_scene_focus_visible(page)
        await expect(page.locator("#notice")).to_be_hidden(timeout=6000)
        await assert_scene_focus_visible(page)
        assert await preview.evaluate("e => getComputedStyle(e).position") == "sticky"


@pytest.mark.parametrize("width,height", [(375, 667), (1280, 900)])
async def test_resized_text_and_late_image_preserve_user_scroll(api, preview_page, width, height):
    from playwright.async_api import expect

    page = preview_page
    c, release = await held_resizable_scene(api, page, width, height)
    text = await resize_scene_text(page, c)
    start = await page.evaluate("scrollY")
    footer = await page.locator("footer").bounding_box()
    await page.mouse.move(width - 20, footer["y"] - 20)
    await page.mouse.wheel(0, -700)
    await page.wait_for_function("start => scrollY < start - 650", arg=start)
    before = await page.evaluate("scrollY")
    preview_height = (await page.locator("#scene-preview").bounding_box())["height"]
    release.set()
    image = c.get_by_alt_text("Unsaved scene composite preview")
    await expect(image).to_be_visible()
    await image.evaluate("node => node.decode()")
    await page.wait_for_timeout(150)
    await expect(text).to_be_focused()
    assert abs(await page.evaluate("scrollY") - before) < 1
    assert abs((await page.locator("#scene-preview").bounding_box())["height"] - preview_height) < 1


async def held_resizable_scene(api, page, width, height):
    assert (await api[0].post("/api/scenes/sticky/layers/from-template",
                            json={"template_id": "title-card"})).status == 200
    await page.set_viewport_size({"width": width, "height": height})
    entered, release = asyncio.Event(), asyncio.Event()

    async def preview(route):
        entered.set()
        await asyncio.wait_for(release.wait(), 20)
        await route.fulfill(content_type="image/png", body=preview_png())

    await page.route("**/api/scenes/*/preview?*", preview)
    c = await edit_scene(api, page)
    await page.locator("#more").evaluate("node => { node.open = false; }")
    await asyncio.wait_for(entered.wait(), 10)
    return c, release


async def resize_scene_text(page, c):
    from playwright.async_api import expect

    text = await tab_to_scene_text(page, c)
    rect = await text.bounding_box()
    await page.mouse.move(rect["x"] + rect["width"] - 3, rect["y"] + rect["height"] - 3)
    await page.mouse.down()
    await page.mouse.move(rect["x"] + rect["width"] - 3, rect["y"] + rect["height"] + 47, steps=5)
    await page.mouse.up()
    assert (await text.bounding_box())["height"] >= 145
    await page.evaluate("() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))")
    await expect(text).to_be_focused()
    return text


@pytest.mark.parametrize("source,preview_page", [
    ("wheel", []), ("keyboard", []), ("touch", []),
    ("scrollbar", ["--hide-scrollbars"]), ("programmatic", []),
], indirect=["preview_page"], ids=["wheel", "keyboard", "touch", "scrollbar", "programmatic"])
async def test_user_scroll_vetoes_actual_preview_overlap(api, preview_page, source):
    from playwright.async_api import expect

    page = preview_page
    c, release = await held_resizable_scene(api, page, 1280, 900)
    if source == "scrollbar":
        await page.add_style_tag(content="html::-webkit-scrollbar { width: 16px; }")
    await resize_scene_text(page, c)
    update = c.get_by_role("button", name="Update scene", exact=True)
    # Start with Update under the preview so focusing it lands at the preview edge.
    await update.evaluate("""node => scrollBy(0, node.getBoundingClientRect().top -
        document.querySelector('#scene-preview').getBoundingClientRect().top)""")
    await update.focus()
    await assert_scene_focus_visible(page)
    start = await page.evaluate("scrollY")
    footer = await page.locator("footer").bounding_box()
    await page.mouse.move(1260, footer["y"] - 30)
    if source == "wheel":
        await page.mouse.wheel(0, 40)
    elif source == "keyboard":
        await page.keyboard.press("ArrowDown")
    elif source == "touch":
        session = await page.context.new_cdp_session(page)
        await session.send("Emulation.setTouchEmulationEnabled", {"enabled": True})
        y = footer["y"] - 30
        await session.send("Input.dispatchTouchEvent", {
            "type": "touchStart", "touchPoints": [{"x": 20, "y": y, "id": 1}],
        })
        for step in range(1, 11):
            await session.send("Input.dispatchTouchEvent", {
                "type": "touchMove", "touchPoints": [{"x": 20, "y": y - step * 10, "id": 1}],
            })
            await page.wait_for_timeout(10)
        await page.wait_for_timeout(100)
        await session.send("Input.dispatchTouchEvent", {
            "type": "touchMove", "touchPoints": [{"x": 20, "y": y - 100, "id": 1}],
        })
        await session.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
    elif source == "scrollbar":
        geometry = await page.evaluate("""() => ({
            width: innerWidth, client: document.documentElement.clientWidth,
            thumb: innerHeight * innerHeight / document.documentElement.scrollHeight,
            top: scrollY * innerHeight / document.documentElement.scrollHeight,
            delta: 40 * innerHeight / document.documentElement.scrollHeight
        })""")
        assert geometry["width"] > geometry["client"]
        y = geometry["top"] + geometry["thumb"] / 2
        await page.mouse.move(1272, y)
        await page.mouse.down()
        await page.mouse.move(1272, y + geometry["delta"], steps=5)
        await page.mouse.up()
    else:
        await page.evaluate("scrollBy(0, 40)")
    await page.wait_for_function("start => scrollY > start + 20", arg=start, timeout=3000)
    await page.wait_for_timeout(250)
    before = await page.evaluate("scrollY")
    await expect(update).to_be_focused()
    covered = await update.evaluate("""node => {
        const rect = node.getBoundingClientRect();
        const preview = document.querySelector('#scene-preview').getBoundingClientRect();
        return rect.top < preview.bottom && rect.bottom > preview.top;
    }""")
    assert covered
    release.set()
    image = c.get_by_alt_text("Unsaved scene composite preview")
    await expect(image).to_be_visible()
    await image.evaluate("node => node.decode()")
    await page.wait_for_timeout(150)
    await expect(update).to_be_focused()
    # A one-pixel viewport change rechecks overlap without moving the layout.
    await page.set_viewport_size({"width": 1279, "height": 900})
    await page.evaluate("() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(() => requestAnimationFrame(resolve))))")
    if source == "programmatic":
        await assert_scene_focus_visible(page)
        assert await page.evaluate("scrollY") < before - 20
    else:
        assert abs(await page.evaluate("scrollY") - before) < 1


async def scene_with_text(api, page, width, height):
    from playwright.async_api import expect

    assert (await api[0].post("/api/scenes/sticky/layers/from-template",
                            json={"template_id": "title-card"})).status == 200
    await page.set_viewport_size({"width": width, "height": height})
    await page.route("**/api/scenes/*/preview?*", lambda route: route.fulfill(
        content_type="image/png", body=preview_png()))
    c = await edit_scene(api, page)
    await expect(c.get_by_alt_text("Unsaved scene composite preview")).to_be_visible()
    return c


@pytest.mark.parametrize("width,height,shown", [
    (375, 667, True), (375, 667, False), (667, 501, True), (667, 501, False),
])
async def test_forward_tab_to_text_clears_footer(api, preview_page, width, height, shown):
    from playwright.async_api import expect

    page = preview_page
    c = await scene_with_text(api, page, width, height)
    toggle = page.locator("#scene-preview-toggle")
    if shown:
        await c.get_by_role("button", name="Refresh scene preview", exact=True).focus()
    else:
        await toggle.click()
        await expect(page.locator("#scene-preview-body")).to_be_hidden()
        await toggle.focus()
    text = c.get_by_label("Text", exact=True)
    for _ in range(80):
        await page.keyboard.press("Tab")
        await assert_scene_focus_visible(page)
        if await text.evaluate("node => node === document.activeElement"):
            break
    else:
        pytest.fail("Tab never reached the Text field")


async def test_text_inner_scroll_keeps_resize_correction(api, preview_page):
    page = preview_page
    c = await scene_with_text(api, page, 1280, 900)
    text = c.get_by_label("Text", exact=True)
    await text.fill("\n".join(f"Line {n}" for n in range(30)))
    await tab_to_scene_text(page, c)
    start = await page.evaluate("scrollY")
    rect = await text.bounding_box()
    await page.mouse.move(rect["x"] + rect["width"] / 2, rect["y"] + rect["height"] / 2)
    await page.mouse.wheel(0, 60)
    await text.evaluate("""node => new Promise(resolve => {
        const check = () => node.scrollTop >= 60 ? resolve() : requestAnimationFrame(check);
        check();
    })""")
    assert abs(await page.evaluate("scrollY") - start) < 1
    await page.set_viewport_size({"width": 1280, "height": 660})
    await page.evaluate("() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(() => requestAnimationFrame(resolve))))")
    await assert_scene_focus_visible(page)
