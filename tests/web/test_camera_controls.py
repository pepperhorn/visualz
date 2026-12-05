"""Phone camera controls, WebSocket holds and serialized preview polling."""

import asyncio
import time

import pytest

from test_scene_sticky_preview import RECORD_PAGE_SCROLLS
from test_stage_thumbnail import frame


@pytest.fixture
async def camera_page(api):
    playwright = pytest.importorskip("playwright.async_api")

    api[1].runtime.publish_status("camera_control", {
        "ptz": True, "controls": {name: {"minimum": -100, "maximum": 100}
                                  for name in ["pan_speed", "tilt_speed", "zoom_continuous"]}})
    async with playwright.async_playwright() as p:
        try:
            browser = await p.chromium.launch()
        except playwright.Error as error:
            if "Executable doesn't exist" not in str(error):
                raise
            pytest.skip("Optional Playwright Chromium is not installed")
        page = await browser.new_page(has_touch=True)
        await page.add_init_script(RECORD_PAGE_SCROLLS)
        await page.add_init_script("""(() => {
          const send = WebSocket.prototype.send;
          window.cameraCommands = [];
          WebSocket.prototype.send = function(raw) {
            const msg = JSON.parse(raw);
            if (msg.target === 'camera') {
              window.cameraSocket = this;
              cameraCommands.push({...msg, at: performance.now()});
              return;
            }
            return send.call(this, raw);
          };
        })()""")
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        await page.goto(str(api[0].make_url("/control")))
        await page.get_by_text("● Connected", exact=True).wait_for()
        yield page
        assert not errors
        assert await page.evaluate("window.__pageScrolls") == []
        await browser.close()


async def open_camera(page):
    await page.get_by_role("button", name="Camera", exact=True).click()


async def test_holds_release_cancel_visibility_blur_and_navigation(api, camera_page):
    page = camera_page
    await open_camera(page)
    button = page.get_by_role("button", name="Pan right", exact=True)
    await page.evaluate("cameraCommands.length = 0")
    box = await button.bounding_box()
    await page.mouse.move(box["x"] + 10, box["y"] + 10)
    await page.mouse.down()
    await page.wait_for_timeout(670)
    await page.mouse.up()
    commands = await page.evaluate("cameraCommands")
    holds = [command for command in commands if command["name"] == "hold"]
    assert len(holds) >= 3
    assert all(100 <= b["at"] - a["at"] < 400 for a, b in zip(holds, holds[1:]))
    assert commands[-1]["name"] == "stop_motion"
    assert all(command["args"] == {"pan": 50} for command in holds)
    for event in ["pointercancel", "lostpointercapture", "visibilitychange", "blur", "navigation"]:
        await button.hover()
        await page.mouse.down()
        if event == "visibilitychange":
            await page.evaluate("Object.defineProperty(document, 'hidden', {configurable:true, value:true}); document.dispatchEvent(new Event('visibilitychange'))")
        elif event == "navigation":
            await page.get_by_role("button", name="Live", exact=True).evaluate("b => b.click()")
        elif event == "blur":
            await page.evaluate("window.dispatchEvent(new Event('blur'))")
        else:
            await button.dispatch_event(event, {"pointerId": 1})
        assert (await page.evaluate("cameraCommands.at(-1).name")) == "stop_motion"
        before = len(await page.evaluate("cameraCommands"))
        await page.wait_for_timeout(550)
        assert len(await page.evaluate("cameraCommands")) == before
        await page.mouse.up()
        await page.evaluate("Object.defineProperty(document, 'hidden', {configurable:true, value:false})")


async def test_zoom_positions_and_non_ptz(api, camera_page):
    page = camera_page
    await open_camera(page)
    for name, direction in [("Zoom in", 50), ("Zoom out", -50)]:
        await page.get_by_role("button", name=name, exact=True).hover()
        await page.mouse.down()
        assert (await page.evaluate("cameraCommands.at(-1).args")) == {"zoom": direction}
        await page.mouse.up()
    touch = await page.get_by_role("button", name="Tilt down", exact=True).bounding_box()
    await page.touchscreen.tap(touch["x"] + 10, touch["y"] + 10)
    assert (await page.evaluate("cameraCommands.slice(-2).map(c => c.name)")) == ["hold", "stop_motion"]
    positions = api[1].get()["settings"]["camera"]["positions"]
    for slot, position in enumerate(positions):
        await page.get_by_role("button", name=position["name"], exact=True).click()
        assert (await page.evaluate("cameraCommands.at(-1).args")) == {"slot": slot}
    await page.get_by_role("button", name="Save", exact=True).nth(2).click()
    assert (await page.evaluate("cameraCommands.at(-1)"))["name"] == "save_position"
    page.once("dialog", lambda dialog: dialog.accept("Drummer"))
    await page.get_by_role("button", name="Rename", exact=True).nth(2).click()
    assert (await page.evaluate("cameraCommands.at(-1).args")) == {"slot": 2, "name": "Drummer"}
    positions[2]["name"] = "Drummer"
    api[1].patch({"settings": {"camera": {"positions": positions}}})
    from playwright.async_api import expect
    await expect(page.get_by_role("button", name="Drummer", exact=True)).to_be_visible()
    await page.route("**/api/stage/image/camera-preview?*", lambda route: route.fulfill(
        content_type="image/jpeg", headers={"X-Frame-Age-Ms": "0"}, body=frame()))
    api[1].runtime.publish_status("camera_control", {"ptz": False})
    await expect(page.locator("#camera-ptz")).to_be_hidden()
    await expect(page.locator("#camera-panel")).to_be_visible()
    await expect(page.get_by_alt_text("Live camera preview", exact=True)).to_be_visible()


@pytest.mark.parametrize("size", [(375, 667), (667, 375), (568, 320), (1280, 900)])
async def test_preview_visibility_rate_layout_and_no_overlap(api, camera_page, size):
    from playwright.async_api import expect

    page = camera_page
    await page.set_viewport_size(dict(zip(["width", "height"], size)))
    requests = []
    active = 0

    async def image(route):
        nonlocal active
        assert active == 0
        active += 1
        requests.append(time.monotonic())
        await route.fulfill(content_type="image/jpeg", headers={"X-Frame-Age-Ms": "0"}, body=frame())
        active -= 1

    await page.route("**/api/stage/image/camera-preview?*", image)
    await open_camera(page)
    nav = await page.evaluate("""() => {
      const footer = document.querySelector('footer').getBoundingClientRect();
      return [...document.querySelectorAll('#nav button, #more summary')]
        .filter(e => e.checkVisibility()).map(e => {
          const r = e.getBoundingClientRect();
          return {bottom:r.bottom, footer:footer.top,
            hit:e.contains(document.elementFromPoint(r.x + r.width / 2, r.bottom - 2))};
        });
    }""")
    assert all(n["bottom"] < n["footer"] and n["hit"] for n in nav)
    # The panel is in normal flow; the browser/user may scroll in short viewports.
    await page.locator("#camera-panel").scroll_into_view_if_needed()
    await expect(page.get_by_alt_text("Live camera preview", exact=True)).to_be_visible()
    before = len(requests)
    await page.wait_for_timeout(1150)
    assert 2 <= len(requests) - before <= 4
    assert await page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    await page.locator("#camera-panel summary").click()
    before = len(requests)
    await page.wait_for_timeout(700)
    assert len(requests) == before
    await page.locator("#camera-panel summary").click()
    await expect(page.get_by_alt_text("Live camera preview", exact=True)).to_be_visible()
    await page.evaluate("Object.defineProperty(document, 'hidden', {value:true}); document.dispatchEvent(new Event('visibilitychange'))")
    before = len(requests)
    await page.wait_for_timeout(700)
    assert len(requests) == before


async def test_preview_decode_serialization_and_unavailable(api, camera_page):
    from playwright.async_api import expect

    page = camera_page
    await page.evaluate("""() => {
      const decode = Image.prototype.decode;
      Image.prototype.decode = async function() {
        await decode.call(this);
        if (!window.cameraDecodeEntered) {
          window.cameraDecodeEntered = true;
          await new Promise(resolve => window.releaseCameraDecode = resolve);
        }
      };
    }""")
    requests = []

    async def image(route):
        requests.append(route.request.url)
        await route.fulfill(content_type="image/jpeg", headers={"X-Frame-Age-Ms": "0"}, body=frame())

    await page.route("**/api/stage/image/camera-preview?*", image)
    await open_camera(page)
    await page.wait_for_function("window.cameraDecodeEntered")
    await page.wait_for_timeout(900)
    assert len(requests) == 1
    await expect(page.locator("#camera-preview")).to_be_hidden()
    await page.locator("#camera-panel summary").click()
    await page.locator("#camera-panel summary").click()
    await page.wait_for_timeout(700)
    assert len(requests) == 1
    await page.evaluate("releaseCameraDecode()")
    await expect(page.locator("#camera-preview")).to_be_visible()
    await page.route("**/api/stage/image/camera-preview?*", lambda route: route.fulfill(status=404))
    await expect(page.locator("#camera-message")).to_have_text("Live camera preview unavailable")
    await expect(page.locator("#camera-preview")).to_be_hidden()
    await page.get_by_role("button", name="Live", exact=True).click()
    before = len(requests)
    await page.wait_for_timeout(700)
    assert len(requests) == before


async def test_socket_loss_cancels_hold_refresh(camera_page):
    page = camera_page
    await open_camera(page)
    await page.get_by_role("button", name="Tilt up", exact=True).hover()
    await page.mouse.down()
    await page.wait_for_timeout(250)
    await page.evaluate("cameraSocket.close()")
    await page.get_by_text("○ Reconnecting…", exact=True).wait_for()
    before = len(await page.evaluate("cameraCommands"))
    await page.wait_for_timeout(600)
    assert len(await page.evaluate("cameraCommands")) == before
    await page.mouse.up()


async def test_mouse_chord_stops_when_initiating_button_released(camera_page):
    page = camera_page
    await open_camera(page)
    await page.get_by_role("button", name="Pan right", exact=True).hover()
    await page.mouse.down(button="left")
    await page.mouse.down(button="right")
    await page.wait_for_timeout(250)
    await page.mouse.up(button="left")
    assert await page.evaluate("cameraCommands.at(-1).name") == "stop_motion"
    before = len(await page.evaluate("cameraCommands"))
    await page.wait_for_timeout(850)
    assert len(await page.evaluate("cameraCommands")) == before
    await page.mouse.up(button="right")


@pytest.mark.parametrize("release_owner_first", [False, True])
async def test_touch_hold_has_one_owner(camera_page, release_owner_first):
    page = camera_page
    await open_camera(page)
    left = await page.get_by_role("button", name="Pan left", exact=True).bounding_box()
    right = await page.get_by_role("button", name="Pan right", exact=True).bounding_box()
    fingers = [dict(x=left["x"] + 10, y=left["y"] + 10, id=1),
               dict(x=right["x"] + 10, y=right["y"] + 10, id=2)]
    cdp = await page.context.new_cdp_session(page)
    await cdp.send("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": fingers[:1]})
    await cdp.send("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": fingers})
    await page.wait_for_timeout(450)
    commands = await page.evaluate("cameraCommands")
    assert len(commands) >= 3
    assert all(c["name"] == "hold" and c["args"] == {"pan": -50} for c in commands)
    assert all(100 <= b["at"] - a["at"] < 400 for a, b in zip(commands, commands[1:]))
    ended = fingers[:1] if release_owner_first else fingers[1:]
    await cdp.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": ended})
    before = len(await page.evaluate("cameraCommands"))
    if release_owner_first:
        assert await page.evaluate("cameraCommands.at(-1).name") == "stop_motion"
        await page.wait_for_timeout(650)
        assert len(await page.evaluate("cameraCommands")) == before
    else:
        assert await page.evaluate("cameraCommands.at(-1).name") == "hold"
        await page.wait_for_timeout(450)
        assert len(await page.evaluate("cameraCommands")) > before
    await cdp.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
    assert await page.evaluate("cameraCommands.at(-1).name") == "stop_motion"
    before = len(await page.evaluate("cameraCommands"))
    await page.wait_for_timeout(650)
    assert len(await page.evaluate("cameraCommands")) == before
    await cdp.detach()


async def test_preview_keeps_cadence_during_state_bursts(api, camera_page):
    from playwright.async_api import expect

    page = camera_page
    requests = []
    active = 0

    async def image(route):
        nonlocal active
        assert active == 0
        active += 1
        requests.append(time.monotonic())
        try:
            await asyncio.sleep(0.04)
            await route.fulfill(content_type="image/jpeg", headers={"X-Frame-Age-Ms": "0"}, body=frame())
        finally:
            active -= 1

    await page.route("**/api/stage/image/camera-preview?*", image)
    await open_camera(page)
    await expect(page.locator("#camera-preview")).to_be_visible()
    before = len(requests)
    for index in range(22):
        api[1].patch({"settings": {"blackout": {"enabled": bool(index % 2)}}})
        await asyncio.sleep(0.125)
    during = requests[before:]
    assert 5 <= len(during) <= 11
    assert all(0.25 <= b - a < 0.65 for a, b in zip(during, during[1:]))
    await expect(page.locator("#camera-preview")).to_be_visible()


@pytest.mark.parametrize("size", [(568, 320), (667, 375)])
async def test_preview_pauses_behind_fixed_chrome_and_resumes(api, camera_page, size):
    from playwright.async_api import expect

    page = camera_page
    await page.set_viewport_size(dict(zip(["width", "height"], size)))
    await page.route("**/api/stage/image/stage-mirror?*", lambda route: route.fulfill(
        content_type="image/jpeg", headers={"X-Frame-Seq": "1", "X-Frame-Age-Ms": "0"}, body=frame()))
    requests = []

    async def image(route):
        requests.append(route.request.url)
        await route.fulfill(content_type="image/jpeg", headers={"X-Frame-Age-Ms": "0"}, body=frame())

    await page.route("**/api/stage/image/camera-preview?*", image)
    await page.locator("#stage-toggle").click()
    await expect(page.locator("#stage-panel")).to_be_visible()
    await open_camera(page)
    assert await page.evaluate("scrollY") == 0
    covered = await page.locator("#camera-panel").evaluate("""frame => {
      const rect = frame.getBoundingClientRect();
      const footer = document.querySelector('footer').getBoundingClientRect();
      return rect.top >= footer.top;
    }""")
    assert covered
    await page.wait_for_timeout(1250)
    assert not requests

    # Real user scrolling uncovers the image without changing its section state.
    await page.mouse.move(size[0] / 2, size[1] / 2)
    await page.mouse.wheel(0, 120)
    await expect(page.locator("#camera-preview")).to_be_visible()
    assert requests
    assert await page.locator("#camera-frame").evaluate("""frame => {
      const rect = frame.getBoundingClientRect();
      const top = Math.max(0, document.querySelector('#nav').getBoundingClientRect().bottom, rect.top);
      const bottom = Math.min(innerHeight, document.querySelector('footer').getBoundingClientRect().top, rect.bottom);
      const hit = document.elementFromPoint(rect.x + rect.width / 2, (top + bottom) / 2);
      return bottom > top && frame.contains(hit);
    }""")
    await page.mouse.wheel(0, -120)
    await page.wait_for_function("scrollY === 0")
    await page.wait_for_timeout(350)
    before = len(requests)
    await page.wait_for_timeout(900)
    assert len(requests) == before
    await page.set_viewport_size({"width": size[0], "height": 900})
    await expect(page.locator("#camera-preview")).to_be_visible()
    assert len(requests) > before


@pytest.mark.parametrize("scroll_during_hold", [False, True])
@pytest.mark.parametrize("size", [(568, 320), (667, 375)])
async def test_hold_survives_clipped_preview_and_state_updates(api, camera_page, size, scroll_during_hold):
    from playwright.async_api import expect

    page = camera_page
    await page.set_viewport_size(dict(zip(["width", "height"], size)))
    await page.route("**/api/stage/image/stage-mirror?*", lambda route: route.fulfill(
        content_type="image/jpeg", headers={"X-Frame-Seq": "1", "X-Frame-Age-Ms": "0"}, body=frame()))
    requests = []

    async def image(route):
        requests.append(route.request.url)
        await route.fulfill(content_type="image/jpeg", headers={"X-Frame-Age-Ms": "0"}, body=frame())

    await page.route("**/api/stage/image/camera-preview?*", image)
    await page.locator("#stage-toggle").click()
    await expect(page.locator("#stage-panel")).to_be_visible()
    await open_camera(page)
    if size[0] <= 600:
        await page.locator("#more summary").click()
    await page.wait_for_function("document.getElementById('fps').textContent !== 'Meter offline'")
    # Put the pad below the sticky nav, with the preview just above it or visible.
    delta = await page.locator("#camera-frame").evaluate("""frame =>
      frame.getBoundingClientRect().bottom - document.querySelector('#nav').offsetHeight + 8""")
    await page.mouse.move(size[0] / 2, size[1] / 2)
    await page.mouse.wheel(0, delta - (90 if scroll_during_hold else 0))
    await page.wait_for_timeout(150)
    button = page.get_by_role("button", name="Pan right", exact=True)
    await button.hover()
    await button.evaluate("b => window.heldCameraButton = b")
    await page.mouse.down()
    await page.wait_for_timeout(250)
    if scroll_during_hold:
        await page.mouse.wheel(0, 90)
    await page.wait_for_timeout(150)
    assert await page.locator("#camera-frame").evaluate("""frame =>
      frame.getBoundingClientRect().bottom <= document.querySelector('#nav').getBoundingClientRect().bottom""")
    before = len(await page.evaluate("cameraCommands"))
    for index in range(6):
        api[1].patch({"settings": {"blackout": {"enabled": bool(index % 2)}}})
        await asyncio.sleep(0.125)
    assert await button.evaluate("b => b === window.heldCameraButton && b.hasPointerCapture(1)")
    commands = await page.evaluate("cameraCommands")
    assert len(commands) >= before + 3
    assert all(c["name"] == "hold" and c["args"] == {"pan": 50} for c in commands)
    assert all(100 <= b["at"] - a["at"] < 400 for a, b in zip(commands, commands[1:]))
    preview_requests = len(requests)
    await page.set_viewport_size({"width": size[0] + 1, "height": size[1]})
    await page.wait_for_timeout(450)
    assert all(c["name"] == "hold" for c in await page.evaluate("cameraCommands"))
    assert len(requests) == preview_requests
    await page.mouse.up()
    assert await page.evaluate("cameraCommands.at(-1).name") == "stop_motion"
    before = len(await page.evaluate("cameraCommands"))
    await page.wait_for_timeout(550)
    assert len(await page.evaluate("cameraCommands")) == before


@pytest.mark.parametrize("remove", ["capability", "section"])
async def test_controls_becoming_unavailable_stop_an_active_hold(api, camera_page, remove):
    from playwright.async_api import expect

    page = camera_page
    await open_camera(page)
    await page.get_by_role("button", name="Pan right", exact=True).hover()
    await page.mouse.down()
    await page.wait_for_timeout(250)
    if remove == "capability":
        api[1].runtime.publish_status("camera_control", {"ptz": False})
        await expect(page.locator("#camera-ptz")).to_be_hidden()
    else:
        await page.locator("#camera-panel").evaluate("panel => panel.open = false")
    await page.wait_for_function("cameraCommands.at(-1).name === 'stop_motion'")
    before = len(await page.evaluate("cameraCommands"))
    await page.wait_for_timeout(550)
    assert len(await page.evaluate("cameraCommands")) == before
    await page.mouse.up()
