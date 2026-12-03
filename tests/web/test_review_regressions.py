"""Off-device regressions for PR 9's first review."""

import asyncio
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
        page = await browser.new_page(viewport={"width": 390, "height": 844}, has_touch=True)
        await page.add_init_script("""
            window.testSockets=[];
            const Original=WebSocket;
            window.WebSocket=class extends Original {
                constructor(...args){super(...args);window.testSockets.push(this);}
            };
        """)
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
    await page.locator('details[data-key="advanced-look"] > summary').click()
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
        await dialog.get_by_label("Asset", exact=True).click()
        await page.get_by_role("option", name=asset.get("display_name") or asset["name"], exact=True).click()
        await saved(page)
        item = next(iter(store.get()["picture_sets"].values()))["items"][0]
        assert item["asset"] == asset["path"]
        assert item["type"] == expected


async def test_late_autosave_reads_cannot_rewind_blackout(api, phone):
    _, store = api
    page = phone
    held, release = asyncio.Event(), asyncio.Event()
    reads = []

    async def stale_read(route):
        if route.request.method == "GET":
            response = await route.fetch()
            reads.append(await response.json())
            held.set()
            await release.wait()
            await route.fulfill(response=response)
        else:
            await route.continue_()

    await page.route("**/api/state", stale_read)
    await page.get_by_label("Band", exact=True).fill("Late-read band")
    await page.get_by_label("Band", exact=True).press("Tab")
    await asyncio.wait_for(held.wait(), 5)
    assert not reads[0]["settings"]["blackout"]["enabled"]
    await page.get_by_role("button", name="Blackout", exact=True).click()
    await page.get_by_role("button", name="Restore stage", exact=True).wait_for()
    assert store.get()["settings"]["blackout"]["enabled"]
    release.set()
    await saved(page)
    await page.get_by_role("button", name="Restore stage", exact=True).click()
    await page.get_by_role("button", name="Blackout", exact=True).wait_for()
    assert not store.get()["settings"]["blackout"]["enabled"]
    assert store.get()["now_playing"]["band"] == "Late-read band"


async def test_rejected_move_cancels_dependent_row_edit_and_remote_move_guards_draft(api, phone):
    _, store = api
    page = phone
    original = store.get()["overlays"]["lower-third"]["texts"]
    await page.get_by_role("button", name="Overlays", exact=True).click()
    await page.get_by_role("button", name="Edit", exact=True).nth(1).click()
    dialog = page.get_by_role("dialog")
    held, release = asyncio.Event(), asyncio.Event()
    writes = []

    async def reject_move(route):
        if route.request.method == "PATCH":
            writes.append(route.request.post_data_json)
            held.set()
            await release.wait()
            await route.fulfill(status=400, json={"error": "Move rejected"})
        else:
            await route.continue_()

    await page.route("**/api/overlays/lower-third", reject_move)
    await dialog.get_by_role("button", name="↑", exact=True).nth(1).click()
    await asyncio.wait_for(held.wait(), 5)
    assert await dialog.get_by_label("Text", exact=True).first.input_value() == "{{song}}"
    await dialog.get_by_label("Text", exact=True).first.fill("Song in optimistic first row")
    await dialog.get_by_label("Text", exact=True).first.press("Tab")
    release.set()
    await dialog.locator("#editor-save-status").get_by_text("Save failed", exact=True).wait_for()
    assert len(writes) == 1
    assert store.get()["overlays"]["lower-third"]["texts"] == original
    await page.unroute("**/api/overlays/lower-third", reject_move)
    await dialog.get_by_label("Text", exact=True).nth(1).fill("Song after retry")
    await dialog.get_by_label("Text", exact=True).nth(1).press("Tab")
    await saved(page)
    rows = store.get()["overlays"]["lower-third"]["texts"]
    assert [row["text"] for row in rows] == ["{{band}}", "Song after retry"]

    writes.clear()

    async def record(route):
        if route.request.method == "PATCH":
            writes.append(route.request.post_data_json)
        await route.continue_()

    await page.route("**/api/overlays/lower-third", record)
    await dialog.get_by_label("Text", exact=True).nth(1).fill("Unsubmitted song draft")
    store.patch({"overlays": {"lower-third": {"texts": list(reversed(rows))}}})
    await page.wait_for_function(
        "document.querySelector('#editor-fields input[aria-label=Text]').value === 'Song after retry'"
    )
    await dialog.get_by_label("Text", exact=True).nth(1).press("Tab")
    await (
        dialog.locator("#editor-notice")
        .get_by_text(
            "The array changed while you were editing. Review the rows and try again.", exact=True
        )
        .wait_for()
    )
    assert not writes
    assert [row["text"] for row in store.get()["overlays"]["lower-third"]["texts"]] == [
        "Song after retry",
        "{{band}}",
    ]


async def test_confirmed_preview_revision_and_failed_image_reconnect(api, phone, monkeypatch):
    from visualz import overlay

    def preview(template, variables, size, *, data_dir, theme):
        colour = (
            "red"
            if template["texts"] and template["texts"][0]["text"] == "Confirmed red"
            else "blue"
        )
        return Image.new("RGB", size, colour)

    monkeypatch.setattr(overlay, "render_preview", preview)
    page = phone
    await page.reload()
    await page.get_by_text("● Connected", exact=True).wait_for()
    await page.get_by_role("button", name="Overlays", exact=True).click()
    await page.get_by_role("button", name="Edit", exact=True).nth(1).click()
    dialog = page.get_by_role("dialog")
    image = dialog.get_by_alt_text("Saved overlay preview", exact=True)

    async def pixel():
        await page.wait_for_function(
            "document.querySelector('#editor-tools img').complete && document.querySelector('#editor-tools img').naturalWidth > 0"
        )
        return await image.evaluate(
            "img => {const c=document.createElement('canvas');c.width=c.height=1;const ctx=c.getContext('2d');ctx.drawImage(img,0,0,1,1);return [...ctx.getImageData(0,0,1,1).data].slice(0,3);}"
        )

    assert await pixel() == [0, 0, 255]
    old = await image.get_attribute("src")
    held, release = asyncio.Event(), asyncio.Event()

    async def hold(route):
        if route.request.method == "PATCH":
            held.set()
            await release.wait()
        await route.continue_()

    await page.route("**/api/overlays/lower-third", hold)
    await dialog.get_by_label("Text", exact=True).first.fill("Confirmed red")
    await dialog.get_by_label("Text", exact=True).first.press("Tab")
    await asyncio.wait_for(held.wait(), 5)
    assert await image.get_attribute("src") == old
    assert await pixel() == [0, 0, 255]
    release.set()
    await saved(page)
    await page.wait_for_function(
        "old => document.querySelector('#editor-tools img').getAttribute('src') !== old", arg=old
    )
    assert await pixel() == [255, 0, 0]

    await dialog.get_by_role("button", name="Close", exact=True).click()
    failed = asyncio.Event()
    attempts = []

    async def abort_once(route):
        attempts.append(route.request.url)
        if len(attempts) == 1:
            failed.set()
            await route.abort()
        else:
            await route.continue_()

    await page.route("**/api/overlays/lower-third/preview?*", abort_once)
    await page.reload()
    await asyncio.wait_for(failed.wait(), 5)
    await page.wait_for_function(
        "document.querySelector('img[alt=\"Lower third preview\"]').complete && document.querySelector('img[alt=\"Lower third preview\"]').naturalWidth === 0"
    )
    await page.evaluate("window.testSockets[0].close()")
    await page.wait_for_function(
        "window.testSockets.length > 1 && document.querySelector('img[alt=\"Lower third preview\"]').naturalWidth > 0"
    )
    assert len(attempts) >= 2
    assert attempts[0] != attempts[-1]


async def test_editor_asset_choices_and_clean_focused_values_refresh(api, phone, upload):
    _, store = api
    page = phone
    song = page.get_by_label("Song", exact=True)
    await song.focus()
    await song.evaluate("node => window.cleanSong=node")
    store.patch({"now_playing": {"song": "Other phone song"}})
    await page.wait_for_function(
        "document.querySelector('input[aria-label=Song]').value === 'Other phone song'"
    )
    assert await song.evaluate(
        "node => node === window.cleanSong && node === document.activeElement"
    )
    await song.press("Tab")
    assert await song.input_value() == "Other phone song"

    data = BytesIO()
    Image.new("RGB", (20, 20), "yellow").save(data, "PNG")
    await upload("first.png", data.getvalue(), "image")
    await page.get_by_role("button", name="Overlays", exact=True).click()
    await page.get_by_role("button", name="Edit", exact=True).nth(1).click()
    dialog = page.get_by_role("dialog")
    await dialog.get_by_role("button", name="Add Logo", exact=True).click()
    await saved(page)
    await upload("second.png", data.getvalue(), "image")
    await dialog.get_by_label("Asset", exact=True).click()
    await page.get_by_role("option", name="second.png", exact=True).wait_for()
    assert await page.locator('.picker-popup [role="option"]').evaluate_all(
        "options => options.map(o => JSON.parse(o.dataset.key))"
    ) == [a["path"] for a in store.get()["assets"].values()]
    await page.keyboard.press("Escape")


async def hold_states(page):
    await page.evaluate("""() => {
        const socket=window.testSockets[0], deliver=socket.onmessage;
        window.delayedStates=[];window.holdStates=true;
        socket.onmessage=event=>{
            if(window.holdStates&&JSON.parse(event.data).type==='state')window.delayedStates.push(event);
            else deliver(event);
        };
        window.deliverNext=()=>deliver(window.delayedStates.shift());
        window.releaseStates=()=>{window.holdStates=false;while(window.delayedStates.length)window.deliverNext();};
    }""")


async def test_http_success_stays_projected_until_delayed_socket_confirms(api, phone, upload):
    _, store = api
    page = phone
    data = BytesIO()
    Image.new("RGB", (20, 20), "green").save(data, "PNG")
    await upload("ack-logo.png", data.getvalue(), "image")
    await page.get_by_role("button", name="Overlays", exact=True).click()
    await page.get_by_role("button", name="Edit", exact=True).nth(1).click()
    dialog = page.get_by_role("dialog")
    await hold_states(page)
    async with page.expect_response(
        lambda r: r.url.endswith("/api/overlays/lower-third") and r.request.method == "PATCH"
    ):
        await dialog.get_by_label("Text", exact=True).first.fill("After HTTP success")
        await dialog.get_by_label("Text", exact=True).first.press("Tab")
    await saved(page)
    await page.wait_for_function("window.delayedStates.length > 0")
    assert store.get()["overlays"]["lower-third"]["texts"][0]["text"] == "After HTTP success"
    assert await dialog.get_by_label("Text", exact=True).first.input_value() == "After HTTP success"

    # The next draft is authored after HTTP success, before either state broadcast arrives.
    async with page.expect_response(
        lambda r: r.url.endswith("/api/overlays/lower-third") and r.request.method == "PATCH"
    ):
        await dialog.get_by_label("Text", exact=True).nth(1).fill("Second HTTP success")
        await dialog.get_by_label("Text", exact=True).nth(1).press("Tab")
    await saved(page)
    assert [row["text"] for row in store.get()["overlays"]["lower-third"]["texts"]] == [
        "After HTTP success",
        "Second HTTP success",
    ]
    await dialog.get_by_role("button", name="Add Logo", exact=True).click()
    await saved(page)
    await dialog.get_by_label("Corner", exact=True).click()
    await page.get_by_role("option", name="top-left", exact=True).click()
    await saved(page)
    assert store.get()["overlays"]["lower-third"]["logo"]["corner"] == "top-left"
    assert await dialog.get_by_label("Corner", exact=True).get_attribute("value") == '"top-left"'
    await page.wait_for_function("window.delayedStates.length > 1")
    await page.evaluate("window.deliverNext()")
    assert (
        await dialog.get_by_label("Text", exact=True).nth(1).input_value() == "Second HTTP success"
    )
    await page.evaluate("window.releaseStates()")
    assert await dialog.get_by_label("Corner", exact=True).get_attribute("value") == '"top-left"'
    assert [
        await field.input_value() for field in await dialog.get_by_label("Text", exact=True).all()
    ] == ["After HTTP success", "Second HTTP success"]
    assert not await dialog.locator("#editor-notice").is_visible()

    # Reverting to the old baseline is not confirmation of either delayed write.
    await page.evaluate("window.holdStates=true")
    await dialog.get_by_label("Text", exact=True).first.fill("Temporary accepted value")
    await dialog.get_by_label("Text", exact=True).first.press("Tab")
    await saved(page)
    await dialog.get_by_label("Text", exact=True).first.fill("After HTTP success")
    await dialog.get_by_label("Text", exact=True).first.press("Tab")
    await saved(page)
    await page.wait_for_function("window.delayedStates.length > 1")
    await page.evaluate("window.deliverNext()")
    assert await dialog.get_by_label("Text", exact=True).first.input_value() == "After HTTP success"
    await page.evaluate("window.releaseStates()")

    # A later remote overwrite must not be hidden indefinitely by acknowledged local edits.
    await page.evaluate("window.holdStates=true")
    await dialog.get_by_label("Text", exact=True).first.fill("Locally acknowledged")
    await dialog.get_by_label("Text", exact=True).first.press("Tab")
    await saved(page)
    rows = store.get()["overlays"]["lower-third"]["texts"]
    rows[0]["text"] = "Latest remote value"
    store.patch({"overlays": {"lower-third": {"texts": rows}}})
    await page.wait_for_function(
        "window.delayedStates.some(event => JSON.parse(event.data).state.overlays['lower-third'].texts[0].text === 'Latest remote value')"
    )
    await page.evaluate("""() => {
        window.delayedStates=window.delayedStates.filter(event=>JSON.parse(event.data).state.overlays['lower-third'].texts[0].text==='Latest remote value');
        window.releaseStates();
    }""")
    await page.wait_for_function(
        "document.querySelector('#editor-fields input[aria-label=Text]').value === 'Latest remote value'"
    )
    assert (
        await dialog.get_by_label("Text", exact=True).nth(1).input_value() == "Second HTTP success"
    )


async def test_repeated_values_never_confirm_older_snapshots_or_block_next_row(api, phone):
    _, store = api
    page = phone
    await page.get_by_role("button", name="Overlays", exact=True).click()
    await page.get_by_role("button", name="Edit", exact=True).nth(1).click()
    dialog = page.get_by_role("dialog")
    await hold_states(page)
    initial = store.get()["overlays"]["lower-third"]["texts"][0]["text"]
    repeated = "Repeated value"
    # Initial A, then B/A/B: force each distinct snapshot to arrive in the held queue.
    for count, value in enumerate((repeated, initial, repeated), 1):
        async with page.expect_response(
            lambda r: r.url.endswith("/api/overlays/lower-third") and r.request.method == "PATCH"
        ):
            await dialog.get_by_label("Text", exact=True).first.fill(value)
            await dialog.get_by_label("Text", exact=True).first.press("Tab")
        await saved(page)
        await page.wait_for_function("n => window.delayedStates.length >= n", arg=count)
        assert await dialog.get_by_label("Text", exact=True).first.input_value() == value

    held_read, release_read = asyncio.Event(), asyncio.Event()
    captured = []

    async def delay_reconciliation(route):
        if route.request.method == "GET" and not captured:
            response = await route.fetch()
            captured.append(await response.json())
            held_read.set()
            await release_read.wait()
            await route.fulfill(response=response)
        else:
            await route.continue_()

    await page.route("**/api/state", delay_reconciliation)
    await page.evaluate("window.deliverNext()")  # Old B equals the latest B, but proves no order.
    assert await dialog.get_by_label("Text", exact=True).first.input_value() == repeated
    await page.evaluate("window.deliverNext()")  # Older A must not replace the authoritative B.
    assert await dialog.get_by_label("Text", exact=True).first.input_value() == repeated
    await asyncio.wait_for(held_read.wait(), 5)
    assert store.get()["overlays"]["lower-third"]["texts"][0]["text"] == repeated

    async with page.expect_response(
        lambda r: r.url.endswith("/api/overlays/lower-third") and r.request.method == "PATCH"
    ):
        await dialog.get_by_label("Text", exact=True).nth(1).fill("Valid next row")
        await dialog.get_by_label("Text", exact=True).nth(1).press("Tab")
    await saved(page)
    release_read.set()  # This produced read predates the second-row save and must be discarded.
    await page.wait_for_function("window.delayedStates.length >= 2")
    await page.evaluate("window.deliverNext()")
    assert await dialog.get_by_label("Text", exact=True).nth(1).input_value() == "Valid next row"
    await page.evaluate("window.releaseStates()")
    assert [row["text"] for row in store.get()["overlays"]["lower-third"]["texts"]] == [
        repeated,
        "Valid next row",
    ]
    assert [
        await field.input_value() for field in await dialog.get_by_label("Text", exact=True).all()
    ] == [repeated, "Valid next row"]
    assert not await dialog.locator("#editor-notice").is_visible()


async def settled_protected_editor(page):
    await page.get_by_role("button", name="Overlays", exact=True).click()
    await page.get_by_role("button", name="Edit", exact=True).nth(1).click()
    dialog = page.get_by_role("dialog")
    await page.evaluate("""() => {
        const socket=window.testSockets[0], deliver=socket.onmessage;
        window.refreshStateMessages=[];
        socket.onmessage=event=>{
            if(JSON.parse(event.data).type==='state')window.refreshStateMessages.push(JSON.parse(event.data));
            deliver(event);
        };
    }""")
    old = await dialog.get_by_alt_text("Saved overlay preview", exact=True).get_attribute("src")
    await dialog.get_by_label("Text", exact=True).first.fill("Cache protected")
    await dialog.get_by_label("Text", exact=True).first.press("Tab")
    await saved(page)
    await page.wait_for_function(
        "window.refreshStateMessages.some(message=>message.state.overlays['lower-third'].texts[0].text==='Cache protected')"
    )
    await page.wait_for_function(
        "old => document.querySelector('#editor-tools img').getAttribute('src') !== old", arg=old
    )
    await page.evaluate("window.refreshStateMessages=[]")
    return dialog


@pytest.mark.parametrize("action", ["rename", "delete"])
async def test_one_failed_refresh_recovers_without_another_broadcast(api, phone, action):
    client, store = api
    page = phone
    dialog = await settled_protected_editor(page)
    attempts = []

    async def fail_once(route):
        if route.request.method == "GET":
            attempts.append(asyncio.get_running_loop().time())
            if len(attempts) == 1:
                await route.fulfill(status=503, json={"error": "One transient refresh failure"})
                return
        await route.continue_()

    await page.route("**/api/state", fail_once)
    if action == "rename":
        store.patch({"overlays": {"lower-third": {"name": "Recovered remote title"}}})
        await page.get_by_role("dialog", name="Recovered remote title", exact=True).wait_for()
        await page.locator("#main h3", has_text="Recovered remote title").wait_for()
    else:
        assert (await client.delete("/api/overlays/lower-third")).status == 200
        await dialog.wait_for(state="hidden")
        assert await page.locator("#main h3", has_text="Lower third").count() == 0
    assert len(attempts) == 2
    assert attempts[1] - attempts[0] >= 0.2
    assert await page.evaluate("window.refreshStateMessages.length") == 1
    assert await page.locator("#connection").inner_text() == "● Connected"


async def test_refresh_backoff_caps_resets_and_cancels_on_pagehide(api, phone):
    _, store = api
    page = phone
    await settled_protected_editor(page)
    await page.evaluate("""() => {
        const schedule=window.setTimeout.bind(window),cancel=window.clearTimeout.bind(window);
        let next=-1;
        window.refreshTimers=[];window.cancelledRefreshTimers=[];
        window.setTimeout=(callback,delay,...args)=>{
            if([250,500,1000,2000,4000,5000].includes(delay)){
                const timer={id:next--,delay,fire:()=>callback(...args)};
                window.refreshTimers.push(timer);return timer.id;
            }
            return schedule(callback,delay,...args);
        };
        window.clearTimeout=id=>{window.cancelledRefreshTimers.push(id);cancel(id);};
    }""")
    allow_success = False
    attempts = 0

    async def fail_until_recovered(route):
        nonlocal attempts
        if route.request.method == "GET":
            attempts += 1
        if route.request.method == "GET" and not allow_success:
            await route.fulfill(status=503, json={"error": "Controlled refresh outage"})
        else:
            await route.continue_()

    await page.route("**/api/state", fail_until_recovered)
    store.patch({"overlays": {"lower-third": {"name": "Backoff recovery"}}})
    expected = [250, 500, 1000, 2000, 4000, 5000, 5000]
    for index, delay in enumerate(expected):
        await page.wait_for_function("n=>window.refreshTimers.length>n", arg=index)
        assert await page.evaluate("n=>window.refreshTimers[n].delay", index) == delay
        if index < len(expected) - 1:
            await page.evaluate("n=>window.refreshTimers[n].fire()", index)
    reads = attempts
    await page.evaluate(
        "window.dispatchEvent(new PageTransitionEvent('pagehide',{persisted:true}))"
    )
    assert await page.evaluate(
        "window.cancelledRefreshTimers.includes(window.refreshTimers.at(-1).id)"
    )
    await page.evaluate("window.refreshTimers.at(-1).fire()")
    assert attempts == reads
    allow_success = True
    await page.evaluate(
        "window.dispatchEvent(new PageTransitionEvent('pageshow',{persisted:true}))"
    )
    await page.get_by_role("dialog", name="Backoff recovery", exact=True).wait_for()
    assert attempts == reads + 1

    # A successful refresh resets the next outage to the first backoff interval.
    allow_success = False
    store.patch({"overlays": {"lower-third": {"name": "Second outage"}}})
    await page.wait_for_function("window.refreshTimers.length>7")
    assert await page.evaluate("window.refreshTimers[7].delay") == 250
    await page.evaluate(
        "window.dispatchEvent(new PageTransitionEvent('pagehide',{persisted:true}))"
    )


async def test_audio_channel_dropdowns_save_usb_slots_and_keep_indexes(api, phone):
    _, store = api
    page = phone
    store.patch({"settings": {"audio": {"device": "hw:Test"}}})
    store.runtime.publish_status(
        "audio", {"devices": [{"id": "hw:Test", "name": "Test mixer", "channels": 32}]}
    )
    await page.get_by_role("button", name="Audio", exact=True).click()
    left = page.get_by_label("Left channel", exact=True)
    right = page.get_by_label("Right channel", exact=True)
    await page.wait_for_function(
        "document.querySelector('select[aria-label=\"Left channel\"]').options.length === 32"
    )
    assert await left.input_value() == "0"
    assert await right.input_value() == "1"
    assert await left.locator("option").all_text_contents() == [f"USB {i}" for i in range(1, 33)]
    assert await right.locator("option").count() == 32
    assert "Mixer USB routing determines their signals" in await page.locator("body").text_content()
    gain = page.get_by_label("Gain", exact=True)
    assert await gain.get_attribute("min") == "0"
    assert await gain.get_attribute("max") == "32"
    writes = []
    page.on(
        "request",
        lambda r: (
            writes.append(r.post_data_json)
            if r.url.endswith("/api/state") and r.method == "PATCH"
            else None
        ),
    )
    for field, slot, key in ((left, 32, "left_channel"), (right, 1, "right_channel")):
        async with page.expect_response(
            lambda r: r.url.endswith("/api/state") and r.request.method == "PATCH"
        ) as response:
            await field.select_option(label=f"USB {slot}")
        assert (await response.value).request.post_data_json == {
            "settings": {"audio": {key: slot - 1}}
        }
        await saved(page)
        assert store.get()["settings"]["audio"][key] == slot - 1
    assert len(writes) == 2
    writes.clear()
    store.patch({"settings": {"audio": {"left_channel": 0, "right_channel": 31}}})
    await page.wait_for_function(
        "document.querySelector('select[aria-label=\"Left channel\"]').value === '0' && "
        "document.querySelector('select[aria-label=\"Right channel\"]').value === '31'"
    )
    store.runtime.publish_status(
        "audio", {"devices": [{"id": "hw:Test", "name": "Test mixer", "channels": 2}]}
    )
    await right.get_by_role("option", name="USB 32 (unavailable)", exact=True).wait_for(
        state="attached"
    )
    assert await right.input_value() == "31"
    assert await right.locator("option:checked").is_disabled()
    assert await left.locator("option").count() == 2
    await page.reload()
    await page.get_by_text("● Connected", exact=True).wait_for()
    await page.get_by_role("button", name="Audio", exact=True).click()
    await right.get_by_role("option", name="USB 32 (unavailable)", exact=True).wait_for(
        state="attached"
    )
    await page.evaluate("window.testSockets[0].close()")
    await page.wait_for_function(
        "window.testSockets.length > 1 && document.getElementById('connection').textContent.includes('Connected')"
    )
    assert await right.input_value() == "31"
    assert not writes
    assert store.get()["settings"]["audio"]["right_channel"] == 31
    store.runtime.publish_status(
        "audio", {"devices": [{"id": "hw:Test", "name": "Test mixer", "channels": 32}]}
    )
    await right.get_by_role("option", name="USB 32", exact=True).wait_for(state="attached")
    assert await right.input_value() == "31"
    assert not await right.locator("option:checked").is_disabled()
    assert not writes
    # Device selection saves only the device; it must not reset an unavailable slot.
    store.runtime.publish_status(
        "audio",
        {
            "devices": [
                {"id": "hw:Test", "name": "Test mixer", "channels": 2},
                {"id": "hw:Small", "name": "Small", "channels": 1},
            ]
        },
    )
    await page.get_by_role("option", name="Small · 1 channel", exact=True).wait_for(
        state="attached"
    )
    async with page.expect_response(
        lambda r: r.url.endswith("/api/state") and r.request.method == "PATCH"
    ):
        await page.get_by_label("Device", exact=True).select_option('"hw:Small"')
    await saved(page)
    assert writes == [{"settings": {"audio": {"device": "hw:Small"}}}]
    assert await right.input_value() == "31"
    assert store.get()["settings"]["audio"]["right_channel"] == 31
    store.patch({"settings": {"audio": {"right_channel": 30}}})
    await right.get_by_role("option", name="USB 31 (unavailable)", exact=True).wait_for(
        state="attached"
    )
    assert await right.input_value() == "30"
    assert writes == [{"settings": {"audio": {"device": "hw:Small"}}}]


@pytest.mark.parametrize(
    "devices,selected,count",
    [
        ([], "missing", 256),
        ([{"id": "test"}], "test", 256),
        *[([{"id": "test", "channels": n}], "test", 256) for n in (None, 0, -1, 2.5, "32", True)],
        ([{"id": "other", "channels": 2}], "test", 256),
        ([{"id": "test", "channels": 2}], None, 256),
        ([{"id": "test", "channels": 512}], "test", 256),
        ([{"id": "other", "channels": 32}, {"id": "test", "channels": 4}], "test", 4),
    ],
)
async def test_audio_dropdown_metadata_bounds_without_refresh_writes(
    api, phone, devices, selected, count
):
    _, store = api
    store.patch({"settings": {"audio": {"device": selected}}})
    store.runtime.publish_status("audio", {"devices": devices})
    writes = []
    phone.on(
        "request",
        lambda r: (
            writes.append(r) if r.url.endswith("/api/state") and r.method == "PATCH" else None
        ),
    )
    await phone.get_by_role("button", name="Audio", exact=True).click()
    left = phone.get_by_label("Left channel", exact=True)
    await phone.wait_for_function(
        "count => document.querySelector('select[aria-label=\"Left channel\"]').options.length === count",
        arg=count,
    )
    assert await left.locator("option").last.text_content() == f"USB {count}"
    assert await left.input_value() == "0"
    assert not writes


async def test_fractional_gain_keyboard_precision_and_remote_sync(api, phone):
    _, store = api
    page = phone
    await page.get_by_role("button", name="Audio", exact=True).click()
    gain = page.get_by_role("slider", name="Gain slider", exact=True)
    exact = page.get_by_label("Gain", exact=True)
    output = exact.locator("xpath=../..").locator("output")
    assert await output.text_content() == "1× (unity)"
    assert await gain.get_attribute("aria-valuemax") == "32"
    async with page.expect_response(
        lambda r: r.url.endswith("/api/state") and r.request.method == "PATCH"
    ):
        await gain.focus()
        await gain.press("ArrowRight")
    await saved(page)
    assert store.get()["settings"]["audio"]["gain"] == 1.01
    assert await exact.input_value() == "1.01"
    assert await output.text_content() == "1.01×"
    await gain.press("Tab")

    # Exact entry keeps precision that is finer than the slider step.
    await exact.fill("1.23456789")
    await exact.press("Tab")
    await saved(page)
    assert store.get()["settings"]["audio"]["gain"] == 1.23456789
    await page.reload()
    await page.get_by_role("button", name="Audio", exact=True).click()
    assert await exact.input_value() == "1.23456789"
    assert await output.text_content() == "1.23456789×"
    store.patch({"settings": {"audio": {"gain": 32}}})
    await page.wait_for_function("document.querySelector('[aria-label=Gain]').value === '32'")
    assert await gain.input_value() == "500"
    assert await output.text_content() == "32×"
    await exact.fill("1.3456789")
    store.patch({"settings": {"audio": {"gain": 0, "smoothing": 0.7}}})
    await page.wait_for_function("document.querySelector('[aria-label=Smoothing]').value === '0.7'")
    assert await exact.input_value() == "1.3456789"
    assert await output.text_content() == "1.3456789×"
    await exact.press("Tab")
    await saved(page)
    assert store.get()["settings"]["audio"]["gain"] == 1.3456789
    assert (
        await page.get_by_label("Left channel", exact=True).evaluate("node => node.tagName")
        == "SELECT"
    )
    assert await page.get_by_role("slider", name="Left channel slider").count() == 0


async def touch_slider(page, slider):
    await slider.evaluate("n => n.scrollIntoView({block: 'center'})")
    box = await slider.bounding_box()
    cdp = await page.context.new_cdp_session(page)

    async def touch(kind, fraction):
        await cdp.send("Input.dispatchTouchEvent", {
            "type": kind,
            "touchPoints": [] if kind in ("touchEnd", "touchCancel") else [{
                "x": box["x"] + 21 + (box["width"] - 42) * fraction,
                "y": box["y"] + box["height"] / 2,
            }],
        })

    return touch


async def test_fractional_touch_drag_commits_once_and_preserves_draft(api, phone):
    _, store = api
    page = phone
    await page.get_by_role("button", name="Audio", exact=True).click()
    slider = page.get_by_role("slider", name="Gain slider", exact=True)
    writes = []
    page.on("request", lambda r: writes.append(r.post_data_json)
            if r.method == "PATCH" and r.url.endswith("/api/state") else None)
    touch = await touch_slider(page, slider)
    await touch("touchStart", 0.2)
    for fraction in (0.22, 0.24, 0.26):
        await touch("touchMove", fraction)
    await page.wait_for_function("document.querySelector('[aria-label=Gain]').value !== '1'")
    draft = await page.get_by_label("Gain", exact=True).input_value()
    assert float(draft) > 1
    assert writes == []
    store.patch({"settings": {"audio": {"gain": 7, "smoothing": 0.8}}})
    await page.wait_for_function("document.querySelector('[aria-label=Smoothing]').value === '0.8'")
    assert await page.get_by_label("Gain", exact=True).input_value() == draft
    assert await slider.get_attribute("aria-valuetext") == draft + "×"
    await touch("touchEnd", 0)
    await saved(page)
    assert writes == [{"settings": {"audio": {"gain": float(draft)}}}]
    assert store.get()["settings"]["audio"]["gain"] == float(draft)
    store.patch({"settings": {"audio": {"gain": 2}}})
    await page.wait_for_function("document.querySelector('[aria-label=Gain]').value === '2'")
    assert await slider.get_attribute("aria-valuetext") == "2×"

    await touch("touchStart", 0.4)
    await touch("touchMove", 0.65)
    await page.wait_for_function("Number(document.querySelector('[aria-label=Gain]').value) > 2")
    await touch("touchCancel", 0)
    store.patch({"settings": {"audio": {"gain": 9, "smoothing": 0.9}}})
    await page.wait_for_function("document.querySelector('[aria-label=Smoothing]').value === '0.9'")
    assert await slider.get_attribute("aria-valuetext") == "9×"
    await slider.press("Tab")
    assert await slider.get_attribute("aria-valuetext") == "9×"
    assert len(writes) == 1
    assert store.get()["settings"]["audio"]["gain"] == 9
    assert await page.evaluate("document.documentElement.scrollWidth <= innerWidth")


async def test_fractional_collection_and_camera_controls(api, phone):
    _, store = api
    page = phone
    await page.get_by_role("button", name="Overlays", exact=True).click()
    await page.get_by_role("button", name="Edit", exact=True).nth(1).click()
    dialog = page.get_by_role("dialog")
    slider = dialog.get_by_role("slider", name="Duration slider", exact=True)
    duration = dialog.get_by_label("Duration", exact=True)
    await duration.fill("0.7")
    assert await slider.get_attribute("aria-valuetext") == "0.7 s"
    await duration.fill("31")
    await duration.press("Tab")
    assert await duration.input_value() == "0.4"
    assert await slider.get_attribute("aria-valuetext") == "0.4 s"
    assert store.get()["overlays"]["lower-third"]["animation"]["duration"] == 0.4
    await slider.focus()
    await slider.press("ArrowRight")
    await slider.press("Tab")
    await saved(page)
    assert store.get()["overlays"]["lower-third"]["animation"]["duration"] == 0.5
    await dialog.get_by_label("Size", exact=True).first.fill("12.345")
    await dialog.get_by_label("Size", exact=True).first.press("Tab")
    await saved(page)
    assert store.get()["overlays"]["lower-third"]["texts"][0]["size"] == 12.345
    await dialog.get_by_role("button", name="Close", exact=True).click()
    await page.get_by_role("button", name="Scenes", exact=True).click()
    page.once("dialog", lambda d: d.accept("Fractional scene"))
    await page.get_by_role("button", name="New scene from live", exact=True).click()
    builder = page.locator("#scene-builder")
    await builder.get_by_role("slider", name="Contrast slider", exact=True).focus()
    await builder.get_by_role("slider", name="Contrast slider", exact=True).press("ArrowRight")
    await builder.get_by_role("slider", name="Contrast slider", exact=True).press("Tab")
    assert not store.get()["scenes"]
    await builder.get_by_role("button", name="Save scene", exact=True).click()
    await builder.get_by_role("button", name="Update scene", exact=True).wait_for()
    assert next(iter(store.get()["scenes"].values()))["look"]["contrast"] == 1.01
    await builder.get_by_role("button", name="Close draft", exact=True).click()
    await page.get_by_role("button", name="Assets", exact=True).click()
    page.once("dialog", lambda d: d.accept("Fractional gallery"))
    await page.get_by_role("button", name="New picture set", exact=True).click()
    await dialog.get_by_role("slider", name="Amount slider", exact=True).wait_for()
    trigger = dialog.get_by_label("Trigger", exact=True)
    interval = dialog.get_by_role("slider", name="Interval slider", exact=True).first
    await trigger.select_option('"beats"')
    await saved(page)
    assert await interval.get_attribute("aria-valuetext") == "30 beats"
    ident = next(iter(store.get()["picture_sets"]))
    touch = await touch_slider(page, interval)
    await touch("touchStart", 0.3)
    await touch("touchMove", 0.65)
    assert await interval.get_attribute("aria-valuetext") != "30 beats"
    store.patch({"picture_sets": {ident: {"trigger": "manual", "interval": 45}}})
    await page.wait_for_function(
        "JSON.parse(document.querySelector('#editor-fields [aria-label=Trigger]').value) === 'manual'"
    )
    await touch("touchCancel", 0)
    await interval.press("Tab")
    assert await interval.get_attribute("aria-valuetext") == "45"
    assert store.get()["picture_sets"][ident]["interval"] == 45
    store.runtime.publish_status("camera", {"present": True, "devices": []})
    await page.locator("#camera-controls").wait_for(state="visible")
    camera = dialog.locator("#camera-controls")
    brightness = camera.get_by_role("slider", name="Brightness slider", exact=True)
    await brightness.focus()
    await brightness.press("ArrowLeft")
    await brightness.press("Tab")
    await saved(page)
    assert next(iter(store.get()["picture_sets"].values()))["camera"]["brightness"] == -0.01
    second = dict(
        store.get()["picture_sets"][ident], id="camera", name="Camera ID gallery", trigger="beats"
    )
    store.patch({"picture_sets": {"camera": second}})
    await dialog.get_by_role("button", name="Close", exact=True).click()
    await page.get_by_role("heading", name="Camera ID gallery").locator("..").get_by_role(
        "button", name="Edit", exact=True
    ).click()
    assert await interval.get_attribute("aria-valuetext") == "45 beats"
    assert await camera.get_by_role("slider", name="Interval slider").get_attribute(
        "aria-valuetext"
    ) == "30 s"


async def test_fractional_draft_reconciles_when_remote_reorder_rejects_it(api, phone):
    _, store = api
    page = phone
    await page.get_by_role("button", name="Overlays", exact=True).click()
    await page.get_by_role("button", name="Edit", exact=True).nth(1).click()
    dialog = page.get_by_role("dialog")
    exact = dialog.get_by_label("Size", exact=True).first
    slider = dialog.get_by_role("slider", name="Size slider", exact=True).first
    rows = list(reversed(store.get()["overlays"]["lower-third"]["texts"]))
    writes = []
    page.on("request", lambda r: writes.append(r.post_data_json)
            if r.method == "PATCH" and r.url.endswith("/api/overlays/lower-third") else None)

    await exact.fill("100.5")
    store.patch({"overlays": {"lower-third": {"texts": rows}}})
    await page.wait_for_function(
        "document.querySelector('#editor-fields input[aria-label=Text]').value === '{{song}}'"
    )
    assert await exact.input_value() == "100.5"
    await exact.press("Tab")
    await dialog.locator("#editor-notice").get_by_text("The array changed", exact=False).wait_for()
    assert await exact.input_value() == str(rows[0]["size"])
    assert await slider.get_attribute("aria-valuetext") == f"{rows[0]['size']} px"
    assert not writes
    assert store.get()["overlays"]["lower-third"]["texts"] == rows


@pytest.mark.parametrize("auto_cycle", [False, True], ids=["picture-set", "auto-cycle"])
async def test_fractional_interval_release_rejects_remote_unit_change(api, phone, auto_cycle):
    _, store = api
    page = phone
    if auto_cycle:
        editor = page.locator("main")
        endpoint = "/api/state"
        location = ("settings", "auto_cycle")
    else:
        await page.get_by_role("button", name="Assets", exact=True).click()
        page.once("dialog", lambda d: d.accept("Interval test"))
        await page.get_by_role("button", name="New picture set", exact=True).click()
        editor = page.get_by_role("dialog")
        await editor.get_by_role("slider", name="Interval slider", exact=True).wait_for()
        ident = next(iter(store.get()["picture_sets"]))
        endpoint = f"/api/picture_sets/{ident}"
        location = ("picture_sets", ident)

    collection, key = location
    trigger = editor.get_by_label("Trigger", exact=True)
    slider = editor.get_by_role("slider", name="Interval slider", exact=True)
    await trigger.select_option('"beats"')
    await saved(page)
    assert (await slider.get_attribute("aria-valuetext")).endswith(" beats")
    if auto_cycle:
        await hold_states(page)
    touch = await touch_slider(page, slider)
    writes = []
    page.on("request", lambda r: writes.append(r.post_data_json)
            if r.method == "PATCH" and r.url.endswith(endpoint) else None)
    await touch("touchStart", 0.3)
    await touch("touchMove", 0.65)
    store.patch({collection: {key: {"trigger": "seconds", "interval": 75}}})
    if not auto_cycle:
        await page.wait_for_function(
            "JSON.parse(document.querySelector('#editor-fields [aria-label=Trigger]').value) === 'seconds'"
        )
    assert (await slider.get_attribute("aria-valuetext")).endswith(" beats")
    await touch("touchEnd", 0)
    await page.get_by_text(
        "Interval units changed while you were editing. Try again.", exact=True
    ).and_(page.locator("#notice" if auto_cycle else "#editor-notice")).wait_for()
    if auto_cycle:
        await page.evaluate("window.releaseStates()")
    await page.wait_for_function(
        "document.querySelector('[aria-label=\"Interval slider\"]').getAttribute('aria-valuetext') === '75 s'"
    )
    assert not writes
    assert store.get()[collection][key]["interval"] == 75


@pytest.mark.parametrize("selected", [None, "dsnoop:CARD=XUSB,DEV=0", "visualz_shared", "gone"])
async def test_audio_input_picker_keeps_aliases_and_exact_metadata(api, phone, selected):
    import json

    _, store = api
    devices = [
        {"id": "sysdefault:CARD=XUSB", "channels": 2},
        {"id": "front:CARD=XUSB,DEV=0", "channels": 2},
        {"id": "hw:CARD=XUSB,DEV=0", "channels": 32},
        {"id": "plughw:CARD=XUSB,DEV=0", "channels": 8},
        {"id": "dsnoop:CARD=XUSB,DEV=0", "channels": 4},
        {"id": "hw:CARD=Tiny,DEV=0", "channels": 1},
        {"id": "hw:CARD=PCH,DEV=0", "channels": 2},
        {"id": "hw:CARD=PCH,DEV=2", "channels": 2},
        {"id": "hw:Unknown,1", "channels": None},
        {"id": "hw:Named,0", "name": "Studio interface", "channels": 6},
        {"id": "visualz_shared", "channels": 16},
    ]
    store.patch({"settings": {"audio": {"device": selected, "right_channel": 31}}})
    store.runtime.publish_status("audio", {"devices": devices})
    writes = []
    phone.on(
        "request",
        lambda r: (
            writes.append(r.post_data_json)
            if r.url.endswith("/api/state") and r.method == "PATCH"
            else None
        ),
    )
    await phone.get_by_role("button", name="Audio", exact=True).click()
    picker = phone.get_by_label("Device", exact=True)
    await phone.wait_for_function(
        "v => document.querySelector('select[aria-label=Device]').value === v",
        arg=json.dumps(selected, separators=(",", ":")),
    )
    assert await picker.locator(":scope > option").all_text_contents() == [
        "None / automatic",
        "Behringer X-USB · 32 channels",
        "OBSBOT Tiny mic · 1 channel",
        "Built-in audio · 2 channels · Input 1",
        "Built-in audio · 2 channels · Input 3",
        "Unknown",
        "Studio interface · 6 channels",
    ] + (["gone (unavailable)"] if selected == "gone" else [])
    expected_count = {None: 256, "dsnoop:CARD=XUSB,DEV=0": 4, "visualz_shared": 16, "gone": 256}[
        selected
    ]
    assert (
        await phone.get_by_label("Left channel", exact=True).locator("option").count()
        == expected_count
    )
    advanced = phone.get_by_label("Advanced inputs", exact=True)
    for enabled in (True, False, True):
        await advanced.set_checked(enabled)
        assert await picker.input_value() == json.dumps(selected, separators=(",", ":"))
        aliases = await picker.locator("optgroup option").evaluate_all(
            "nodes => nodes.map(n => JSON.parse(n.value))"
        )
        expected_aliases = [
            d["id"]
            for d in devices
            if d["id"]
            not in {
                "hw:CARD=XUSB,DEV=0",
                "hw:CARD=Tiny,DEV=0",
                "hw:CARD=PCH,DEV=0",
                "hw:CARD=PCH,DEV=2",
                "hw:Unknown,1",
                "hw:Named,0",
            }
        ]
        assert aliases == (
            expected_aliases if enabled else ([selected] if selected in expected_aliases else [])
        )
    await phone.get_by_role("button", name="Refresh devices", exact=True).click()
    store.runtime.publish_status("audio", {"devices": list(reversed(devices))})
    await (
        picker.locator("option")
        .filter(has_text="Behringer X-USB · 32 channels")
        .wait_for(state="attached")
    )
    await phone.evaluate("window.testSockets[0].close()")
    await phone.wait_for_function(
        "window.testSockets.length > 1 && document.getElementById('connection').textContent.includes('Connected')"
    )
    await phone.reload()
    await phone.get_by_text("● Connected", exact=True).wait_for()
    await phone.get_by_role("button", name="Audio", exact=True).click()
    assert await picker.input_value() == json.dumps(selected, separators=(",", ":"))
    assert not writes
    await picker.focus()
    await picker.press("s")
    await picker.press("Enter")
    await saved(phone)
    chosen = json.loads(await picker.input_value())
    assert writes == [{"settings": {"audio": {"device": chosen}}}]
    assert chosen == "hw:Named,0"
    assert store.get()["settings"]["audio"]["right_channel"] == 31
    assert await phone.get_by_label("Left channel", exact=True).locator("option").count() == 6

    await advanced.check()
    await picker.select_option(json.dumps("dsnoop:CARD=XUSB,DEV=0"))
    await saved(phone)
    assert writes[-1] == {"settings": {"audio": {"device": "dsnoop:CARD=XUSB,DEV=0"}}}
    assert await phone.get_by_label("Left channel", exact=True).locator("option").count() == 4
    await advanced.uncheck()
    assert "(Advanced)" in await picker.locator("option:checked").text_content()
    assert len(writes) == 2
