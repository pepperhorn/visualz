"""Phone interactions against the pinned T1 same-origin HTTP/WS contract."""

import asyncio
from copy import deepcopy
from pathlib import Path
from uuid import uuid4

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer


ROOT = Path(__file__).resolve().parents[3] / "web" / "recorder"


class RecorderFake:
    def __init__(self):
        self.state = dict(
            state="idle",
            error=None,
            take=None,
            take_id=None,
            rate=44100,
            channel_count=32,
            channels=list(range(1, 33)),
            bit_depth=24,
            frames=0,
            elapsed=0,
            written_frames=0,
            bytes_written=0,
            dropouts=0,
            meters=[dict(channel=i, peak=0.5, clip=i == 3) for i in range(1, 33)],
        )
        self.sequence = 0
        self.sockets = set()
        self.requests = []
        self.failure = None
        self.arrived = asyncio.Event()
        self.release = asyncio.Event()
        self.release.set()

    def snapshot(self):
        self.sequence += 1
        return dict(deepcopy(self.state), sequence=self.sequence)

    async def publish(self, **changes):
        self.state.update(changes)
        for socket in list(self.sockets):
            await socket.send_json(dict(self.snapshot(), type="status"))

    async def status(self, request):
        return web.json_response(self.snapshot())

    async def ws(self, request):
        socket = web.WebSocketResponse()
        await socket.prepare(request)
        self.sockets.add(socket)
        try:
            while not socket.closed:
                await socket.send_json(dict(self.snapshot(), type="status"))
                try:
                    message = await asyncio.wait_for(socket.receive(), 0.1)
                    if message.type in (web.WSMsgType.CLOSE, web.WSMsgType.CLOSED):
                        break
                except asyncio.TimeoutError:
                    pass
        finally:
            self.sockets.discard(socket)
        return socket

    async def command(self, request):
        action = request.match_info["action"]
        payload = await request.json()
        self.requests.append((action, payload))
        self.arrived.set()
        await self.release.wait()
        if self.failure:
            return web.json_response(dict(error=self.failure), status=400)
        if "expected_take" in payload and payload["expected_take"] != self.state["take_id"]:
            return web.json_response(
                dict(error="Take changed; refresh before retrying"), status=409
            )
        allowed = dict(
            record=("idle", "error"),
            pause=("recording",),
            resume=("paused",),
            stop=("recording", "paused", "error"),
        )
        if self.state["state"] not in allowed[action]:
            return web.json_response(dict(error="Invalid transition"), status=400)
        if action == "record":
            await self.publish(
                **payload,
                state="recording",
                take="<b>Gig</b>-timestamp",
                take_id=str(uuid4()),
                elapsed=0,
                dropouts=0,
                error=None,
            )
        else:
            await self.publish(state=dict(pause="paused", resume="recording", stop="idle")[action])
        return web.json_response(self.snapshot())


@pytest.fixture
async def recorder():
    fake = RecorderFake()
    app = web.Application()

    async def index(request):
        return web.FileResponse(ROOT / "index.html")

    app.router.add_get("/", index)
    app.router.add_static("/recorder/", ROOT)
    app.router.add_get("/api/status", fake.status)
    app.router.add_get("/ws", fake.ws)
    app.router.add_post("/api/{action}", fake.command)
    async with TestClient(TestServer(app)) as client:
        yield client, fake


@pytest.fixture
async def phones(recorder):
    playwright = pytest.importorskip("playwright.async_api")
    client, fake = recorder
    async with playwright.async_playwright() as p:
        try:
            browser = await p.chromium.launch()
        except playwright.Error:
            pytest.skip("Optional Playwright Chromium is not installed")
        context = await browser.new_context(
            viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True
        )
        await context.add_init_script("""
            window.sockets=[];
            const Original=WebSocket;
            window.WebSocket=class extends Original {
                constructor(...args){super(...args);window.sockets.push(this);}
            };
        """)
        pages = [await context.new_page(), await context.new_page()]
        errors = []
        for page in pages:
            page.set_default_timeout(5000)
            page.on("pageerror", lambda error: errors.append(str(error)))
            await page.goto(str(client.make_url("/")))
            await page.get_by_text("Connected", exact=True).wait_for()
        yield *pages, fake
        assert not errors
        await browser.close()


async def state(page, value):
    await page.locator("#state").get_by_text(value, exact=True).wait_for()


async def test_phone_sparse_take_pause_and_two_clients(phones):
    page, other, fake = phones
    assert await page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    assert await page.get_by_role("checkbox").count() == 32
    assert await page.locator("input[type=checkbox]:checked").count() == 32
    await page.get_by_role("button", name="None", exact=True).click()
    await page.get_by_role("button", name="All", exact=True).click()
    assert await page.locator("input[type=checkbox]:checked").count() == 32
    await page.get_by_role("checkbox", name="USB 32", exact=True).wait_for()
    await page.get_by_role("button", name="None", exact=True).click()
    assert await page.get_by_role("button", name="Record", exact=True).is_disabled()
    for channel in (1, 3, 32):
        await page.get_by_role("checkbox", name=f"USB {channel}", exact=True).check()
    await page.get_by_label("WAV bit depth").select_option("16")
    await page.get_by_label("Gig name (optional)").fill("<b>Gig</b>")
    # Meter packets must preserve the checkbox node, keyboard focus and draft settings.
    checkbox = page.get_by_role("checkbox", name="USB 3", exact=True)
    await checkbox.focus()
    await checkbox.evaluate("node => window.originalCheckbox = node")
    await fake.publish(dropouts=2)
    await page.wait_for_function("document.querySelector('#dropouts').textContent === '2'")
    assert await checkbox.evaluate(
        "node => node === window.originalCheckbox && node === document.activeElement"
    )
    assert await page.get_by_label("WAV bit depth").input_value() == "16"
    assert await page.get_by_role("meter", name="USB 3 level").get_attribute("value") == "0.5"
    assert await page.get_by_label("USB 3 clipping", exact=True).inner_text() == "CLIP"
    await page.get_by_role("button", name="Record", exact=True).click()
    await state(page, "Recording")
    await state(other, "Recording")
    assert fake.requests[-1] == (
        "record",
        dict(channels=[1, 3, 32], bit_depth=16, gig_name="<b>Gig</b>"),
    )
    assert await other.get_by_role("checkbox", name="USB 2", exact=True).is_checked() is False
    assert await other.get_by_label("WAV bit depth").is_disabled()
    assert await other.locator("#take b").count() == 0
    assert "<b>Gig</b>" in await other.locator("#take").inner_text()
    await fake.publish(elapsed=65.9, frames=2906190)
    await other.wait_for_function("document.querySelector('#elapsed').textContent === '00:01:05'")
    await other.get_by_role("button", name="Pause", exact=True).click()
    await state(page, "Paused")
    assert fake.requests[-1] == ("pause", dict(expected_take=fake.state["take_id"]))
    await page.wait_for_timeout(1100)
    assert await page.locator("#elapsed").inner_text() == "00:01:05"
    await page.get_by_role("button", name="Resume", exact=True).click()
    await state(other, "Recording")
    assert fake.requests[-1] == ("resume", dict(expected_take=fake.state["take_id"]))
    await fake.publish(elapsed=66)
    await page.get_by_role("checkbox", name="USB 32", exact=True).scroll_into_view_if_needed()
    box = await page.get_by_role("button", name="Stop", exact=True).bounding_box()
    assert 0 <= box["y"] < box["y"] + box["height"] <= 844
    await page.get_by_role("button", name="Stop", exact=True).click()
    await page.get_by_role("button", name="Cancel", exact=True).click()
    assert fake.state["state"] == "recording"
    await page.get_by_role("button", name="Stop", exact=True).click()
    await page.get_by_role("button", name="Stop take", exact=True).click()
    await state(other, "Ready")
    assert fake.requests[-1] == ("stop", dict(expected_take=fake.state["take_id"]))
    assert await other.get_by_label("WAV bit depth").is_enabled()
    assert await page.locator("#elapsed").inner_text() == "00:01:06"


async def test_errors_pending_disconnect_and_reconnect(phones):
    page, other, fake = phones
    fake.failure = "USB drive unavailable <img src=x onerror=alert(1)>"
    await page.get_by_role("button", name="Record", exact=True).click()
    await page.locator("#request-error").get_by_text(fake.failure, exact=False).wait_for()
    assert await page.locator("#request-error img").count() == 0
    assert await page.get_by_role("button", name="Record", exact=True).is_enabled()
    fake.failure = None
    fake.arrived.clear()
    fake.release.clear()
    await page.get_by_role("button", name="Record", exact=True).click()
    await asyncio.wait_for(fake.arrived.wait(), 5)
    assert await page.get_by_role("button", name="Record", exact=True).is_disabled()
    assert await page.get_by_label("Gig name (optional)").is_disabled()
    await fake.publish(
        state="recording", take="Other take", take_id=str(uuid4()), channels=[2, 4], bit_depth=24
    )
    await state(other, "Recording")
    fake.release.set()  # Another client won; the pending request now returns a conflict.
    await page.locator("#request-error").get_by_text("Invalid transition", exact=False).wait_for()
    assert await page.get_by_role("button", name="Record", exact=True).is_disabled()
    await page.evaluate("window.sockets.at(-1).close()")
    await page.get_by_text("Disconnected · reconnecting…", exact=True).wait_for()
    assert await page.get_by_role("button", name="Pause", exact=True).is_disabled()
    await fake.publish(state="paused", elapsed=9, dropouts=7)
    await page.get_by_text("Connected", exact=True).wait_for()
    await state(page, "Paused")
    assert await page.locator("#elapsed").inner_text() == "00:00:09"
    assert await page.locator("#dropouts").inner_text() == "7"
    await fake.publish(state="stopping")
    await state(page, "Stopping…")
    assert await page.get_by_role("button", name="Stop", exact=True).is_disabled()
    await fake.publish(state="error", error="USB removed; restore configured mount")
    await page.locator("#backend-error").get_by_text(fake.state["error"], exact=True).wait_for()


async def test_late_http_snapshot_does_not_rewind_shared_state(phones):
    page, other, fake = phones
    arrived, release = asyncio.Event(), asyncio.Event()

    async def hold_response(route):
        response = await route.fetch()
        old_snapshot = await response.json()
        arrived.set()
        await release.wait()
        await route.fulfill(response=response, json=old_snapshot)

    await page.route("**/api/record", hold_response)
    await page.get_by_role("button", name="Record", exact=True).click()
    await asyncio.wait_for(arrived.wait(), 5)
    await other.get_by_role("button", name="Pause", exact=True).click()
    await state(page, "Paused")
    release.set()
    await page.get_by_text("Connected", exact=True).wait_for()
    assert await page.get_by_role("button", name="Resume", exact=True).is_enabled()
    assert await page.locator("#state").inner_text() == "Paused"


async def test_stop_confirmation_tracks_take_and_connection(phones):
    page, other, fake = phones
    await page.get_by_role("button", name="Record", exact=True).click()
    await state(other, "Recording")
    take_a = fake.state["take_id"]
    display_name = fake.state["take"]
    await page.get_by_role("button", name="Stop", exact=True).click()
    dialog = page.get_by_role("dialog", name="Stop this take?")
    await dialog.wait_for()
    await other.get_by_role("button", name="Stop", exact=True).click()
    await other.get_by_role("button", name="Stop take", exact=True).click()
    await state(other, "Ready")
    await other.get_by_role("button", name="Record", exact=True).click()
    await state(page, "Recording")
    await dialog.wait_for(state="hidden")
    assert fake.state["take_id"] != take_a
    assert fake.state["take"] == display_name
    assert [action for action, _ in fake.requests] == ["record", "stop", "record"]
    assert fake.requests[1][1] == dict(expected_take=take_a)
    await page.get_by_role("button", name="Stop", exact=True).click()
    await dialog.wait_for()
    await page.evaluate("window.sockets.at(-1).close()")
    await dialog.wait_for(state="hidden")
    await page.get_by_text("Connected", exact=True).wait_for()
    await page.get_by_role("button", name="Pause", exact=True).click()
    await state(other, "Paused")
    assert fake.requests[-1][1] == dict(expected_take=fake.state["take_id"])
    await page.get_by_role("button", name="Stop", exact=True).click()
    await dialog.wait_for()
    await page.evaluate("window.sockets.at(-1).onmessage = () => {}")
    await dialog.wait_for(state="hidden", timeout=6500)
    assert fake.requests[-1][0] == "pause"


async def test_final_stop_request_race_is_rejected(phones):
    page, other, fake = phones
    await page.get_by_role("button", name="Record", exact=True).click()
    await state(other, "Recording")
    take_a = fake.state["take_id"]
    display_name = fake.state["take"]
    await page.get_by_role("button", name="Stop", exact=True).click()
    arrived, release = asyncio.Event(), asyncio.Event()

    async def delay_stop(route):
        arrived.set()
        await release.wait()
        await route.continue_()

    await page.route("**/api/stop", delay_stop)
    await page.get_by_role("button", name="Stop take", exact=True).click()
    await asyncio.wait_for(arrived.wait(), 5)
    await other.get_by_role("button", name="Stop", exact=True).click()
    await other.get_by_role("button", name="Stop take", exact=True).click()
    await state(other, "Ready")
    await other.get_by_role("button", name="Record", exact=True).click()
    await state(other, "Recording")
    release.set()
    await page.locator("#request-error").get_by_text("Take changed", exact=False).wait_for()
    assert fake.requests[-1] == ("stop", dict(expected_take=take_a))
    assert fake.state["state"] == "recording"
    assert fake.state["take_id"] != take_a
    assert fake.state["take"] == display_name


async def test_old_idle_ws_does_not_veto_or_overwrite_record(phones):
    page, other, fake = phones
    arrived, release = asyncio.Event(), asyncio.Event()

    async def hold_record(route):
        arrived.set()
        await release.wait()
        await route.continue_()

    await page.route("**/api/record", hold_record)
    await page.get_by_role("button", name="Record", exact=True).click()
    await asyncio.wait_for(arrived.wait(), 5)
    await fake.publish()  # A valid idle tick after the request began.
    await page.wait_for_function("value => sequence >= value", arg=fake.sequence)
    old_idle = dict(fake.snapshot(), type="status")
    await page.evaluate("""() => {
        window.originalHandler = window.sockets.at(-1).onmessage;
        window.sockets.at(-1).onmessage = () => {};
    }""")
    release.set()
    await state(page, "Recording")  # Only HTTP can deliver this transition to A.
    assert await page.get_by_role("button", name="Record", exact=True).is_disabled()
    await page.evaluate("data => window.originalHandler({data: JSON.stringify(data)})", old_idle)
    assert await page.locator("#state").inner_text() == "Recording"
    assert await page.get_by_role("button", name="Stop", exact=True).is_enabled()
    await page.evaluate("window.sockets.at(-1).onmessage = window.originalHandler")
    # A restarted service's lower sequence must be accepted on the next generation.
    fake.sequence = 10000
    await fake.publish(elapsed=11)
    await page.wait_for_function("document.querySelector('#elapsed').textContent === '00:00:11'")
    fake.sequence = 0
    await page.evaluate("window.sockets.at(-1).close()")
    await page.get_by_text("Disconnected · reconnecting…", exact=True).wait_for()
    await page.get_by_text("Connected", exact=True).wait_for()
    await state(page, "Recording")


async def test_sticky_error_and_unchanged_announcements(phones):
    page, _, fake = phones
    await page.get_by_role("checkbox", name="USB 32", exact=True).scroll_into_view_if_needed()
    await fake.publish(state="error", error="USB drive removed. Restore the configured mount.")
    alert = page.locator("#backend-error")
    await alert.get_by_text(fake.state["error"], exact=True).wait_for()
    box = await alert.bounding_box()
    assert 0 <= box["y"] < box["y"] + box["height"] <= 844
    await page.evaluate("""() => {
        window.announcements = [];
        const observer = new MutationObserver(records => window.announcements.push(...records.map(r => r.target.id)));
        for (const id of ['state', 'connection', 'request-error', 'backend-error']) {
            observer.observe(document.getElementById(id), {childList: true, characterData: true, attributes: true, subtree: true});
        }
    }""")
    for elapsed in (1, 2, 3):
        await fake.publish(elapsed=elapsed, dropouts=elapsed)
    await page.wait_for_function("document.querySelector('#dropouts').textContent === '3'")
    assert await page.evaluate("window.announcements") == []
    assert await page.locator("#elapsed").get_attribute("aria-live") == "off"
    assert await page.locator("#dropouts").get_attribute("aria-live") == "off"


async def test_same_basename_new_id_cancels_open_confirmation(phones):
    page, other, fake = phones
    await page.get_by_role("button", name="Record", exact=True).click()
    await state(other, "Recording")
    original_id = fake.state["take_id"]
    original_name = fake.state["take"]
    await page.get_by_role("button", name="Stop", exact=True).click()
    dialog = page.get_by_role("dialog", name="Stop this take?")
    await dialog.wait_for()
    assert await dialog.locator("#stop-take").inner_text() == original_name
    replacement_id = str(uuid4())
    await fake.publish(take_id=replacement_id)
    await dialog.wait_for(state="hidden")
    assert fake.state["take"] == original_name
    assert replacement_id != original_id
    assert [action for action, _ in fake.requests] == ["record"]
    await page.get_by_role("button", name="Pause", exact=True).click()
    await state(other, "Paused")
    assert fake.requests[-1] == ("pause", dict(expected_take=replacement_id))


async def test_missing_or_invalid_id_never_sends_guarded_action(phones):
    page, _, fake = phones
    await page.get_by_role("button", name="Record", exact=True).click()
    await state(page, "Recording")
    requests = list(fake.requests)
    await page.get_by_role("button", name="Stop", exact=True).click()
    await page.get_by_role("dialog", name="Stop this take?").wait_for()
    invalid_ids = [None, "", "   ", 42, False, [], {}]
    for value in invalid_ids:
        for transport_state in ("recording", "paused", "error"):
            await fake.publish(take_id=value, state=transport_state)
            await page.wait_for_function(
                "expected => snapshot.state === expected.state && JSON.stringify(snapshot.take_id) === JSON.stringify(expected.id)",
                arg=dict(id=value, state=transport_state),
            )
            assert await page.get_by_role("button", name="Stop", exact=True).is_disabled()
            assert await page.locator("#pause").is_disabled()
            # Exercise handlers as well as disabled controls: neither can emit an unguarded POST.
            await page.evaluate("document.querySelector('#pause').onclick()")
            await page.evaluate("document.querySelector('#stop').onclick()")
            assert await page.get_by_role("dialog").count() == 0
            assert fake.requests == requests
    del fake.state["take_id"]
    await fake.publish(state="recording")
    await page.wait_for_function("snapshot.take_id === undefined")
    assert await page.locator("#pause").is_disabled()
    assert await page.locator("#stop").is_disabled()
    await page.evaluate("document.querySelector('#pause').onclick()")
    await page.evaluate("document.querySelector('#stop').onclick()")
    assert fake.requests == requests
