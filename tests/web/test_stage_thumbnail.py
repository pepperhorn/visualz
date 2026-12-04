"""Demand-driven On Air polling and coexistence with the Scenes preview."""

import asyncio
from io import BytesIO

import pytest
from PIL import Image

from visualz.schema import defaults


@pytest.fixture
async def stage_page(api):
    playwright = pytest.importorskip("playwright.async_api")
    async with playwright.async_playwright() as p:
        browser = await p.chromium.launch()
        page = await browser.new_page()
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        await page.add_init_script("""
          const NativeSocket = WebSocket;
          window.WebSocket = class extends NativeSocket {
            constructor(...args) { super(...args); window.controlSocket = this; }
          };
        """)
        yield page
        await browser.close()
        assert not errors


def frame():
    output = BytesIO()
    Image.new("RGB", (480, 270), "navy").save(output, "JPEG")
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
                            content_type="image/jpeg", body=frame())

    await page.route("**/api/stage/image/stage-mirror?*", image)
    await open_control(api, page)
    toggle = page.locator("#stage-toggle")
    await expect(toggle).to_have_attribute("aria-expanded", "false")
    await page.wait_for_timeout(700)
    assert not requests
    await toggle.click()
    await expect(page.get_by_alt_text("On Air stage output")).to_be_visible()
    before = len(requests)
    await page.wait_for_timeout(1600)
    assert 2 <= len(requests) - before <= 4
    assert len(set(requests)) == len(requests)
    await page.reload()
    await expect(toggle).to_have_attribute("aria-expanded", "true")
    await expect(page.get_by_alt_text("On Air stage output")).to_be_visible()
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
        await route.fulfill(content_type="image/jpeg", body=frame())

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
    await expect(page.get_by_alt_text("On Air stage output")).to_be_visible()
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
    await expect(page.get_by_alt_text("On Air stage output")).to_be_visible()
    # A corrupt JPEG must not replace the decoded frame.
    await page.unroute("**/api/stage/image/stage-mirror?*")
    await page.route("**/api/stage/image/stage-mirror?*", lambda route: route.fulfill(
        content_type="image/jpeg", body=b"broken"))
    src = await page.locator("#stage-image").get_attribute("src")
    await page.wait_for_timeout(1000)
    assert await page.locator("#stage-image").get_attribute("src") == src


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
        content_type="image/jpeg", body=frame()))
    await page.evaluate("""() => injectStatus({data:JSON.stringify({
        type:'telemetry', stage:{}
    })})""")
    await expect(page.get_by_alt_text("On Air stage output")).to_be_visible()


async def test_storage_denied(api, stage_page):
    from playwright.async_api import expect

    page = stage_page
    await page.add_init_script("""Object.defineProperty(window, 'localStorage', {
      get() { throw new DOMException('Denied', 'SecurityError'); }
    });""")
    await page.route("**/api/stage/image/stage-mirror?*", lambda route: route.fulfill(
        content_type="image/jpeg", body=frame()))
    await open_control(api, page)
    await page.locator("#stage-toggle").click()
    await expect(page.get_by_alt_text("On Air stage output")).to_be_visible()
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
        await route.fulfill(content_type="image/jpeg", body=frame())

    await page.route("**/api/stage/image/stage-mirror?*", image)
    await page.route("**/api/scenes/*/preview?*", lambda route: route.fulfill(
        content_type="image/jpeg", body=frame()))
    await open_control(api, page)
    await page.locator("#stage-toggle").click()
    await expect(page.get_by_alt_text("On Air stage output")).to_be_visible()
    assert await page.locator("#stage-panel").evaluate(
        "p => getComputedStyle(p).position") == "static"
    box = await page.locator("#stage-frame").bounding_box()
    assert abs(box["width"] / box["height"] - 16 / 9) < 0.02
    assert await page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    for name in ["Look", "Scenes", "Live"]:
        await page.get_by_role("button", name=name, exact=True).click()
        await expect(page.locator("#stage-toggle")).to_have_attribute("aria-expanded", "true")
    await page.get_by_role("button", name="Scenes", exact=True).click()
    await page.get_by_role("button", name="Edit", exact=True).click()
    await expect(page.get_by_alt_text("Unsaved scene composite preview")).to_be_visible()
    await page.get_by_role("button", name="Add text layer", exact=True).click()
    await page.locator("#scene-preview-toggle").focus()
    found_text = False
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
            assert bounds["top"] >= bounds["clearTop"] - 1
            assert bounds["bottom"] <= bounds["clearBottom"] + 1
        if bounds["label"] == "Text":
            found_text = True
            break
    assert found_text
    await page.wait_for_timeout(700)
    before = len(requests)
    await page.wait_for_timeout(700)
    assert len(requests) == before  # On Air scrolled away; Scenes stays active.
    await page.evaluate("scrollTo(0, 0)")
    await expect(page.get_by_alt_text("On Air stage output")).to_be_in_viewport()
    await page.wait_for_timeout(700)
    assert len(requests) > before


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
        await route.fulfill(content_type="image/jpeg", body=frame())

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
    await expect(page.get_by_alt_text("On Air stage output")).to_be_visible()
    assert len(requests) == 2
