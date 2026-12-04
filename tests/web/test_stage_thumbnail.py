"""Demand-driven On Air polling and coexistence with the Scenes preview."""

import asyncio
import time
from io import BytesIO
from itertools import count

import pytest
from PIL import Image

from visualz.schema import defaults
from test_scene_sticky_preview import RECORD_PAGE_SCROLLS


@pytest.fixture
async def stage_page(api, request):
    playwright = pytest.importorskip("playwright.async_api")
    async def publish_frames():
        sequence = 0
        while True:
            sequence += 1
            api[1].runtime.publish_image("stage-mirror", frame(), metadata={
                "seq": sequence, "captured_at": time.time(),
                "captured_monotonic": time.monotonic(), "width": 480, "height": 270,
            })
            await asyncio.sleep(0.25)

    publisher = asyncio.create_task(publish_frames()) if getattr(request, "param", True) else None
    async with playwright.async_playwright() as p:
        browser = await p.chromium.launch()
        page = await browser.new_page()
        await page.add_init_script(RECORD_PAGE_SCROLLS)
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        await page.add_init_script("""
          const NativeSocket = WebSocket;
          window.WebSocket = class extends NativeSocket {
            constructor(...args) {
              super(...args);
              window.controlSocket = this;
              this.addEventListener('message', event => {
                const data = JSON.parse(event.data);
                if (data.type === 'telemetry')
                  window.lastStageCapture = data.images?.['stage-mirror']?.seq;
              });
            }
          };
        """)
        yield page
        assert await page.evaluate("window.__pageScrolls") == []
        await browser.close()
        assert not errors
    if publisher:
        publisher.cancel()
        await asyncio.gather(publisher, return_exceptions=True)


frame_sequence = count(1)


def frame_headers():
    return {"X-Frame-Seq": str(next(frame_sequence)), "X-Frame-Age-Ms": "0"}


def frame(color="navy"):
    output = BytesIO()
    Image.new("RGB", (480, 270), color).save(output, "JPEG")
    return output.getvalue()


async def open_control(api, page):
    await page.goto(str(api[0].make_url("/control")))
    await page.get_by_text("● Connected", exact=True).wait_for()


async def test_default_persistence_rate_and_initial_404(api, stage_page):
    from playwright.async_api import expect

    page = stage_page
    requests = []

    async def image(route):
        requests.append(route.request.url)
        await route.fulfill(status=404 if len(requests) == 1 else 200,
                            content_type="image/jpeg", headers=frame_headers(), body=frame())

    await page.route("**/api/stage/image/stage-mirror?*", image)
    await open_control(api, page)
    toggle = page.locator("#stage-toggle")
    await expect(toggle).to_have_attribute("aria-expanded", "false")
    await expect(toggle).to_have_text("Show stage")
    await page.wait_for_timeout(700)
    assert not requests
    await toggle.click()
    await expect(page.get_by_alt_text("Stage output")).to_be_visible()
    before = len(requests)
    await page.wait_for_timeout(1600)
    assert 2 <= len(requests) - before <= 4
    assert len(set(requests)) == len(requests)
    await page.reload()
    await expect(toggle).to_have_attribute("aria-expanded", "true")
    await expect(page.get_by_alt_text("Stage output")).to_be_visible()
    await toggle.click()
    before = len(requests)
    await page.wait_for_timeout(800)
    assert len(requests) == before
    await page.reload()
    await expect(toggle).to_have_attribute("aria-expanded", "false")


async def test_slow_request_visibility_reconnect_and_decode(api, stage_page):
    from playwright.async_api import expect

    page = stage_page
    entered, release = asyncio.Event(), asyncio.Event()
    requests = []

    async def image(route):
        requests.append(route.request.url)
        if len(requests) == 1:
            entered.set()
            await release.wait()
        await route.fulfill(content_type="image/jpeg", headers=frame_headers(), body=frame())

    await page.route("**/api/stage/image/stage-mirror?*", image)
    await open_control(api, page)
    await page.locator("#stage-toggle").click()
    await asyncio.wait_for(entered.wait(), 5)
    await page.wait_for_timeout(1200)
    assert len(requests) == 1
    await page.evaluate("""() => {
      Object.defineProperty(document, 'hidden', {configurable:true, value:true});
      document.dispatchEvent(new Event('visibilitychange'));
    }""")
    release.set()
    await page.wait_for_timeout(800)
    assert len(requests) == 1
    await page.evaluate("""() => {
      Object.defineProperty(document, 'hidden', {configurable:true, value:false});
      document.dispatchEvent(new Event('visibilitychange'));
    }""")
    await expect(page.get_by_alt_text("Stage output")).to_be_visible()
    await page.evaluate("""() => {
      window.savedMessage = controlSocket.onmessage;
      controlSocket.onmessage = () => {};
      controlSocket.onclose();
    }""")
    before = len(requests)
    await expect(page.locator("#stage-message")).to_have_text("Reconnecting to stage…")
    await page.wait_for_timeout(250)
    assert len(requests) == before
    await page.get_by_text("● Connected", exact=True).wait_for()
    await expect(page.get_by_alt_text("Stage output")).to_be_visible()


async def test_corrupt_jpeg_preserves_decoded_frame(api, stage_page):
    from playwright.async_api import expect

    page = stage_page
    corrupt_entered, release_corrupt = asyncio.Event(), asyncio.Event()
    requests = []

    async def image(route):
        requests.append(route.request.url)
        corrupt = len(requests) >= 3
        if len(requests) == 3:
            corrupt_entered.set()
            await release_corrupt.wait()
        await route.fulfill(content_type="image/jpeg", headers=frame_headers(),
                            body=b"broken" if corrupt else frame())

    await page.route("**/api/stage/image/stage-mirror?*", image)
    await open_control(api, page)
    await page.locator("#stage-toggle").click()
    await expect(page.get_by_alt_text("Stage output")).to_be_visible()
    await asyncio.wait_for(corrupt_entered.wait(), 5)
    src = await page.locator("#stage-image").get_attribute("src")
    # The fourth request starts only after the third response's decode failed.
    async with page.expect_request(lambda req: "stage-mirror?" in req.url
                                   and req.url != requests[2]):
        release_corrupt.set()
    assert await page.locator("#stage-image").get_attribute("src") == src
    await expect(page.get_by_alt_text("Stage output")).to_be_visible()


async def test_unavailable_backoff_and_mirror_error(api, stage_page):
    from playwright.async_api import expect

    page = stage_page
    requests = []

    async def missing(route):
        requests.append(route.request.url)
        await route.fulfill(status=404)

    await page.route("**/api/stage/image/stage-mirror?*", missing)
    await open_control(api, page)
    await page.locator("#stage-toggle").click()
    await expect(page.locator("#stage-message")).to_have_text(
        "Stage preview unavailable on this device", timeout=8000)
    before = len(requests)
    await page.wait_for_timeout(1500)
    assert len(requests) == before
    await page.wait_for_timeout(4000)
    assert len(requests) == before + 1
    await page.evaluate("""() => {
      window.injectStatus = controlSocket.onmessage;
      controlSocket.onmessage = () => {};
      injectStatus({data:JSON.stringify({
        type:'telemetry', stage:{mirror_error:'Mirror capture failed'}
      })});
    }""")
    await expect(page.locator("#stage-message")).to_have_text("Mirror capture failed")
    await page.locator("#stage-toggle").click()
    await page.locator("#stage-toggle").click()
    await expect(page.locator("#stage-message")).to_have_text("Mirror capture failed")
    await page.unroute("**/api/stage/image/stage-mirror?*")
    await page.route("**/api/stage/image/stage-mirror?*", lambda route: route.fulfill(
        content_type="image/jpeg", headers=frame_headers(), body=frame()))
    await page.evaluate("""() => injectStatus({data:JSON.stringify({
        type:'telemetry', stage:{}
    })})""")
    await expect(page.get_by_alt_text("Stage output")).to_be_visible()


async def test_storage_denied(api, stage_page):
    from playwright.async_api import expect

    page = stage_page
    await page.add_init_script("""Object.defineProperty(window, 'localStorage', {
      get() { throw new DOMException('Denied', 'SecurityError'); }
    });""")
    await page.route("**/api/stage/image/stage-mirror?*", lambda route: route.fulfill(
        content_type="image/jpeg", headers=frame_headers(), body=frame()))
    await open_control(api, page)
    await page.locator("#stage-toggle").click()
    await expect(page.get_by_alt_text("Stage output")).to_be_visible()
    await page.locator("#stage-toggle").click()
    await expect(page.locator("#stage-panel")).to_be_hidden()


@pytest.mark.parametrize("width,height", [(375, 667), (667, 375), (1280, 900)])
async def test_pages_and_scenes_focus_coexistence(api, stage_page, width, height):
    from playwright.async_api import expect

    page = stage_page
    scene = dict(id="onair", name="On Air coexistence", mode="plasma", modes={},
                 look=defaults()["settings"]["look"], layers=[])
    assert (await api[0].post("/api/scenes", json=scene)).status == 201
    await page.set_viewport_size(dict(width=width, height=height))
    requests = []

    async def image(route):
        requests.append(route.request.url)
        await route.fulfill(content_type="image/jpeg", headers=frame_headers(), body=frame())

    await page.route("**/api/stage/image/stage-mirror?*", image)
    await page.route("**/api/scenes/*/preview?*", lambda route: route.fulfill(
        content_type="image/jpeg", headers=frame_headers(), body=frame()))
    await open_control(api, page)
    await page.locator("#stage-toggle").click()
    await expect(page.get_by_alt_text("Stage output")).to_be_visible()
    assert await page.locator("#stage-panel").evaluate(
        "p => getComputedStyle(p).position") == "static"
    box = await page.locator("#stage-frame").bounding_box()
    assert abs(box["width"] / box["height"] - 16 / 9) < 0.02
    assert await page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    for name in ["Look", "Overlays", "Audio", "Scenes", "Assets", "System", "Live"]:
        await page.get_by_role("button", name=name, exact=True).click()
        await expect(page.locator("#stage-toggle")).to_have_attribute("aria-expanded", "true")
    async def tab_overlaps():
        await page.get_by_role("button", name="Scenes", exact=True).click()
        await page.get_by_role("button", name="Edit", exact=True).click()
        await expect(page.get_by_alt_text("Unsaved scene composite preview")).to_be_visible()
        await page.get_by_role("button", name="Add text layer", exact=True).click()
        await page.locator("#scene-preview-toggle").focus()
        overlaps = []
        for _ in range(45):
            await page.keyboard.press("Tab")
            await page.wait_for_timeout(50)
            bounds = await page.evaluate("""() => {
              const e=document.activeElement, r=e.getBoundingClientRect();
              const nav=document.querySelector('#nav').getBoundingClientRect();
              const footer=document.querySelector('footer').getBoundingClientRect();
              const preview=document.querySelector('#scene-preview');
              const top=preview.classList.contains('is-sticky')
                ? Math.max(nav.bottom, preview.getBoundingClientRect().bottom) : nav.bottom;
              return {scene:!!e.closest('.scene-controls'), top:r.top, bottom:r.bottom,
                clearTop:top, clearBottom:footer.top, label:e.getAttribute('aria-label')};
            }""")
            if bounds["scene"]:
                overlaps.append(max(0, bounds["clearTop"] - bounds["top"],
                                    bounds["bottom"] - bounds["clearBottom"]))
            if bounds["label"] == "Text":
                return overlaps
        pytest.fail("Tab did not reach the Text field")

    open_overlaps = await tab_overlaps()
    await page.wait_for_timeout(700)
    before = len(requests)
    await page.wait_for_timeout(700)
    assert len(requests) == before  # Stage scrolled away; Scenes stays active.
    await page.evaluate("scrollTo(0, 0)")
    await expect(page.get_by_alt_text("Stage output")).to_be_in_viewport()
    await page.wait_for_timeout(700)
    assert len(requests) > before
    await page.locator("#stage-toggle").click()
    await page.reload()
    await page.get_by_text("● Connected", exact=True).wait_for()
    closed_overlaps = await tab_overlaps()
    # Main accepts partial Text overlap with native browser focus scrolling.
    assert len(open_overlaps) == len(closed_overlaps)
    assert all(opened <= closed + 1 for opened, closed in zip(open_overlaps, closed_overlaps))


async def test_decode_serialization_and_hide_during_decode(api, stage_page):
    from playwright.async_api import expect

    page = stage_page
    await page.add_init_script("""
      const decode = Image.prototype.decode;
      Image.prototype.decode = async function() {
        await decode.call(this);
        if (!window.decodeEntered) {
          window.decodeEntered = true;
          await new Promise(resolve => window.releaseDecode = resolve);
        }
      };
    """)
    requests = []

    async def image(route):
        requests.append(route.request.url)
        await route.fulfill(content_type="image/jpeg", headers=frame_headers(), body=frame())

    await page.route("**/api/stage/image/stage-mirror?*", image)
    await open_control(api, page)
    await page.locator("#stage-toggle").click()
    await page.wait_for_function("window.decodeEntered")
    await expect(page.locator("#stage-image")).to_be_hidden()
    await page.wait_for_timeout(1200)
    assert len(requests) == 1
    await page.locator("#stage-toggle").click()
    await page.locator("#stage-toggle").click()
    await page.wait_for_timeout(700)
    assert len(requests) == 1
    await page.evaluate("releaseDecode()")
    await expect(page.get_by_alt_text("Stage output")).to_be_visible()
    assert len(requests) == 3


@pytest.mark.parametrize("width,height", [(375, 667), (667, 375), (1280, 900)])
@pytest.mark.parametrize("scenario", [
    "test_tabbed_scene_controls_clear_sticky_preview",
    "test_late_image_show_hide_and_resize_keep_focus",
    "test_notice_does_not_clip_preview_controls",
])
async def test_scene_regressions_with_stage_open(api, stage_page, width, height, scenario):
    import test_scene_sticky_preview as scenes

    page = stage_page
    await page.add_init_script("localStorage.setItem('stage-preview-shown', 'true')")
    await page.route("**/api/stage/image/stage-mirror?*", lambda route: route.fulfill(
        content_type="image/jpeg", headers=frame_headers(), body=frame()))
    scene = dict(id="sticky", name="Sticky", mode="plasma", modes={},
                 look=defaults()["settings"]["look"], layers=[])
    assert (await api[0].post("/api/scenes", json=scene)).status == 201
    await getattr(scenes, scenario)(api, page, width, height)
    from playwright.async_api import expect

    await expect(page.locator("#stage-toggle")).to_have_attribute("aria-expanded", "true")


@pytest.mark.parametrize("stage_page", [False], indirect=True)
async def test_real_route_stale_capture_and_recovery(api, stage_page):
    from playwright.async_api import expect

    page = stage_page
    runtime = api[1].runtime
    runtime.publish_image("stage-mirror", frame(), metadata={
        "seq": 1, "captured_at": time.time() - 60, "captured_monotonic": time.monotonic() - 60,
    })
    requests = []
    page.on("request", lambda req: requests.append(req.url)
            if "/api/stage/image/stage-mirror?" in req.url else None)
    await open_control(api, page)
    await page.locator("#stage-toggle").click()
    unavailable = page.locator("#stage-message")
    await expect(unavailable).to_have_text("Stage preview unavailable on this device")
    await expect(page.locator("#stage-image")).to_be_hidden()
    # This is the real route: even the stale JPEG returns HTTP 200.
    response = await api[0].get("/api/stage/image/stage-mirror")
    assert response.status == 200
    assert await response.read() == frame()
    before = len(requests)
    await page.wait_for_timeout(1200)
    assert len(requests) == before
    sequences = count(2)

    async def capture():
        for seq in sequences:
            runtime.publish_image("stage-mirror", frame(), metadata={
                "seq": seq, "captured_at": time.time(), "captured_monotonic": time.monotonic(),
            })
            await asyncio.sleep(0.25)

    producer = asyncio.create_task(capture())
    try:
        await expect(page.get_by_alt_text("Stage output")).to_be_visible(timeout=8000)
    finally:
        producer.cancel()
        await asyncio.gather(producer, return_exceptions=True)
    # Repeated successful responses cannot keep a stopped capture looking live.
    await expect(unavailable).to_be_visible(timeout=8000)
    await expect(page.locator("#stage-image")).to_be_hidden()
    producer = asyncio.create_task(capture())
    try:
        await expect(page.get_by_alt_text("Stage output")).to_be_visible(timeout=8000)
        await page.locator("#stage-toggle").click()
        before = len(requests)
        await page.wait_for_timeout(700)
        assert len(requests) == before
    finally:
        producer.cancel()
        await asyncio.gather(producer, return_exceptions=True)


@pytest.mark.parametrize("offset", [-10000, 10000])
async def test_clock_skew_with_real_advancing_frames(api, stage_page, offset):
    from playwright.async_api import expect

    page = stage_page
    await page.add_init_script(f"const now = Date.now; Date.now = () => now() + ({offset});")
    await open_control(api, page)
    await page.locator("#stage-toggle").click()
    image = page.get_by_alt_text("Stage output")
    await expect(image).to_be_visible()
    await page.wait_for_timeout(5500)
    await expect(image).to_be_visible()
    await expect(page.locator("#stage-message")).to_be_hidden()


@pytest.mark.parametrize("stage_page", [False], indirect=True)
async def test_delayed_old_response_cannot_borrow_fresh_telemetry(api, stage_page):
    from playwright.async_api import expect

    page = stage_page
    runtime = api[1].runtime
    runtime.publish_image("stage-mirror", frame("red"), metadata={
        "seq": 1, "captured_at": time.time() - 60, "captured_monotonic": time.monotonic() - 60,
    })
    entered, release = asyncio.Event(), asyncio.Event()
    held = None

    async def delay_old(route):
        nonlocal held
        if held is None:
            held = await route.fetch()
            entered.set()
            await asyncio.wait_for(release.wait(), 15)
            await route.fulfill(response=held)
        else:
            await route.continue_()

    await page.route("**/api/stage/image/stage-mirror?*", delay_old)
    await open_control(api, page)
    await page.locator("#stage-toggle").click()
    await asyncio.wait_for(entered.wait(), 5)
    runtime.publish_image("stage-mirror", frame("green"), metadata={
        "seq": 2, "captured_at": time.time(), "captured_monotonic": time.monotonic(),
    })
    await page.wait_for_function("window.lastStageCapture === 2")
    assert await held.body() == frame("red")
    release.set()
    await expect(page.locator("#stage-message")).to_have_text("Stage preview unavailable on this device")
    await expect(page.locator("#stage-image")).to_be_hidden()
    assert held.headers["x-frame-seq"] == "1"
    assert float(held.headers["x-frame-age-ms"]) >= 60000

    async def green_frames():
        for seq in count(3):
            runtime.publish_image("stage-mirror", frame("green"), metadata={
                "seq": seq, "captured_at": time.time(), "captured_monotonic": time.monotonic(),
            })
            await asyncio.sleep(0.25)

    producer = asyncio.create_task(green_frames())
    try:
        image = page.get_by_alt_text("Stage output")
        await expect(image).to_be_visible(timeout=8000)
        pixel = await image.evaluate("""img => {
            const canvas = document.createElement('canvas');
            canvas.width = canvas.height = 1;
            const context = canvas.getContext('2d');
            context.drawImage(img, 0, 0, 1, 1);
            return [...context.getImageData(0, 0, 1, 1).data];
        }""")
        assert pixel[1] > pixel[0] + 80
    finally:
        producer.cancel()
        await asyncio.gather(producer, return_exceptions=True)


@pytest.mark.parametrize("width,height", [(568, 320), (667, 375), (375, 667)])
@pytest.mark.parametrize("more_open", [False, True])
async def test_landscape_nav_reachable_before_scroll(api, stage_page, width, height, more_open):
    from playwright.async_api import expect

    page = stage_page
    await page.set_viewport_size({"width": width, "height": height})
    requests = []

    async def image(route):
        requests.append(route.request.url)
        await route.fulfill(content_type="image/jpeg", headers=frame_headers(), body=frame())

    await page.route("**/api/stage/image/stage-mirror?*", image)
    await open_control(api, page)
    await page.locator("#more").evaluate("(e, open) => e.open = open", more_open)
    await page.locator("#stage-toggle").click()

    async def assert_nav():
        assert await page.evaluate("scrollY") == 0
        positions = await page.evaluate("""() => {
            const footer = document.querySelector('footer').getBoundingClientRect();
            return [...document.querySelectorAll('#nav button, #more summary')]
                .filter(e => e.checkVisibility()).map(e => {
                const r = e.getBoundingClientRect();
                const hit = document.elementFromPoint(r.x + r.width / 2, r.bottom - 2);
                return {bottom:r.bottom, footerTop:footer.top,
                    reachable:r.left < 0 || r.right > innerWidth || e.contains(hit)};
            });
        }""")
        assert all(p["bottom"] < p["footerTop"] and p["reachable"] for p in positions), positions

    await assert_nav()
    hidden = await page.locator("#stage-panel").evaluate("p => p.hidden")
    if hidden:
        await expect(page.locator("#stage-toggle")).to_have_text("Stage paused")
        await expect(page.locator("#stage-toggle")).to_have_attribute("aria-expanded", "false")
        await page.wait_for_timeout(1100)
        assert not requests
        await page.set_viewport_size({"width": width, "height": 667})
    await expect(page.get_by_alt_text("Stage output")).to_be_visible()
    box = await page.locator("#stage-frame").bounding_box()
    assert box["width"] > 0 and box["height"] >= 48
    await assert_nav()
    if hidden:
        await page.set_viewport_size({"width": width, "height": height})
        await expect(page.locator("#stage-panel")).to_be_hidden()
        before = len(requests)
        await page.wait_for_timeout(1100)
        assert len(requests) == before
        await assert_nav()


async def test_small_viewport_sweep(api, stage_page):
    from playwright.async_api import expect

    page = stage_page
    requests = []

    async def image(route):
        requests.append(route.request.url)
        await route.fulfill(content_type="image/jpeg", headers=frame_headers(), body=frame())

    await page.route("**/api/stage/image/stage-mirror?*", image)
    await open_control(api, page)
    await page.locator("#stage-toggle").click()
    await page.evaluate("""() => {
        window.panelChanges = 0;
        new MutationObserver(records => window.panelChanges += records.length)
          .observe(document.querySelector('#stage-panel'),
                   {attributes:true, attributeFilter:['hidden']});
    }""")
    for width in [320, 350, 375, 400, 568, 600, 601, 667, 700]:
        for height in [280, 300, 312, 320, 360, 375, 381, 400, 413, 440, 480]:
            for more_open in [False, True]:
                case = (width, height, more_open)
                await page.set_viewport_size(dict(width=width, height=height))
                await page.locator("#more").evaluate("(e, open) => e.open = open", more_open)
                await page.wait_for_timeout(150)
                before = len(requests)
                layout = await page.evaluate("""() => {
                    window.panelChanges = 0;
                    const panel = document.querySelector('#stage-panel');
                    const toggle = document.querySelector('#stage-toggle');
                    const footer = document.querySelector('footer').getBoundingClientRect();
                    return {hidden:panel.hidden, expanded:toggle.getAttribute('aria-expanded'),
                      nav:[...document.querySelectorAll('#nav button, #more summary')]
                        .filter(e => e.checkVisibility()).map(e => {
                          const r = e.getBoundingClientRect();
                          const x = r.x + r.width / 2;
                          return {bottom:r.bottom, footer:footer.top,
                            hit:x < 0 || x > innerWidth || e.contains(
                              document.elementFromPoint(x, r.bottom - 2))};
                        })};
                }""")
                assert await page.evaluate("scrollY") == 0, case
                assert all(n["bottom"] < n["footer"] and n["hit"] for n in layout["nav"]), (case, layout)
                assert layout["expanded"] == str(not layout["hidden"]).lower(), (case, layout)
                await page.wait_for_timeout(1100)
                assert await page.evaluate("panelChanges") == 0, case
                assert len(requests) - before <= (0 if layout["hidden"] else 3), case
                if not layout["hidden"]:
                    box = await page.locator("#stage-frame").bounding_box()
                    assert box["width"] > 0 and box["height"] >= 48, (case, box)
    await expect(page.locator("#stage-toggle")).to_have_attribute("aria-pressed", "true")


async def test_threshold_viewport_request_rate(api, stage_page):
    from playwright.async_api import expect

    page = stage_page
    requests = []

    async def image(route):
        requests.append(route.request.url)
        await route.fulfill(content_type="image/jpeg", headers=frame_headers(), body=frame())

    await page.route("**/api/stage/image/stage-mirror?*", image)
    await page.set_viewport_size(dict(width=350, height=413))
    await open_control(api, page)
    header = await page.locator("header").bounding_box()
    await page.locator("#stage-toggle").click()
    await page.wait_for_timeout(1100)
    assert len(requests) <= 3
    assert await page.locator("header").bounding_box() == header
    expanded = await page.locator("#stage-toggle").get_attribute("aria-expanded")
    if expanded == "true":
        await expect(page.get_by_alt_text("Stage output")).to_be_visible()
    else:
        await expect(page.locator("#stage-panel")).to_be_hidden()
        assert not requests
