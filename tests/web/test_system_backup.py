"""Native System backup downloads and failure recovery on handset Chromium."""

import asyncio
import json
import re
from threading import Event
from zipfile import ZipFile

import pytest

from visualz.server import backup


@pytest.fixture
async def phone(api):
    playwright = pytest.importorskip("playwright.async_api")
    async with playwright.async_playwright() as p:
        try:
            browser = await p.chromium.launch()
        except playwright.Error:
            pytest.skip("Optional Playwright Chromium is not installed")
        context = await browser.new_context(
            viewport={"width": 390, "height": 844}, accept_downloads=True
        )
        page = await context.new_page()
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        await context.add_init_script("""
            const fetcher = window.fetch;
            window.fetch = (...args) => {
                if (String(args[0]).includes('/control/backup.zip'))
                    throw Error('Backup fetched into JS');
                return fetcher(...args);
            };
        """)
        await page.goto(str(api[0].make_url("/control")))
        await page.get_by_text("● Connected", exact=True).wait_for()
        await page.get_by_role("button", name="System", exact=True).click()
        yield page
        assert not errors
        await browser.close()


async def download_zip(page, tmp_path):
    from playwright.async_api import expect

    control = page.get_by_role("button", name="Download backup ZIP", exact=True)
    async with page.expect_download() as pending:
        await control.click()
    download = await pending.value
    assert re.fullmatch(r"visualz-backup-\d{8}T\d{12}Z.zip", download.suggested_filename)
    assert await download.failure() is None
    target = tmp_path / download.suggested_filename
    await download.save_as(target)
    await expect(control).to_be_focused()
    await expect(control).to_be_enabled()
    assert "Download requested" in await page.locator("#backup-status").inner_text()
    with ZipFile(target) as archive:
        assert archive.testzip() is None
        assert "RESTORE.txt" in archive.namelist()
        return json.loads(archive.read("state.json"))


async def retained_controls(page, store):
    from playwright.async_api import expect

    await page.get_by_role("button", name="Blackout", exact=True).click()
    await expect(page.get_by_role("button", name="Restore stage", exact=True)).to_be_visible()
    assert store.get()["settings"]["blackout"]["enabled"]
    await page.get_by_role("button", name="Live", exact=True).click()
    await page.get_by_role("button", name="Title card", exact=True).click()
    await expect(page.get_by_role("button", name="Title card", exact=True)).to_have_attribute(
        "aria-pressed", "true"
    )
    assert store.get()["active_overlay"] == "title-card"
    await page.get_by_label("Band", exact=True).fill("After backup")
    async with page.expect_response(
        lambda r: r.url.endswith("/api/state") and r.request.method == "PATCH"
    ):
        await page.get_by_label("Band", exact=True).press("Tab")
    assert store.get()["now_playing"]["band"] == "After backup"
    await page.get_by_role("button", name="Overlays", exact=True).click()
    await page.get_by_role("button", name="Edit", exact=True).nth(1).click()
    dialog = page.get_by_role("dialog")
    await dialog.get_by_label("Text", exact=True).first.fill("After backup {{band}}")
    async with page.expect_response(
        lambda r: r.url.endswith("/api/overlays/lower-third") and r.request.method == "PATCH"
    ):
        await dialog.get_by_label("Text", exact=True).first.press("Tab")
    assert store.get()["overlays"]["lower-third"]["texts"][0]["text"] == "After backup {{band}}"
    await dialog.get_by_role("button", name="Close", exact=True).click()


async def test_native_backup_keeps_live_controls(api, phone, tmp_path):
    page = phone
    requests = []
    page.on(
        "request", lambda request: requests.append(request) if "backup.zip" in request.url else None
    )
    url = page.url
    state = await download_zip(page, tmp_path)
    assert state == api[1].get()
    assert len(requests) == 1
    assert requests[0].method == "GET"
    assert requests[0].resource_type == "document"
    assert page.url == url
    assert await page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    await retained_controls(page, api[1])
    await page.get_by_role("button", name="System", exact=True).click()
    await download_zip(page, tmp_path)
    assert len(requests) == 2


@pytest.mark.parametrize("status", [409, 500, 507])
async def test_backup_errors_are_visible_safe_and_retryable(api, phone, tmp_path, status):
    from playwright.async_api import expect

    page = phone
    messages = {
        409: "A backup download is already in progress",
        500: "Backup failed: media is missing, unsafe, unreadable, or temporary storage is unavailable",
        507: "Backup needs more free data storage (64 MiB reserve required)",
    }
    message = messages[status] + ' <img src=x onerror="window.injected=true">'
    calls = []
    downloads = []
    page.on("download", lambda download: downloads.append(download))

    async def fail(route):
        calls.append(route.request)
        await route.fulfill(status=status, json={"error": message})

    await page.route("**/control/backup.zip", fail)
    url = page.url
    await page.get_by_role("button", name="Download backup ZIP", exact=True).click()
    await expect(page.locator("#backup-status")).to_have_text(message)
    assert len(calls) == 1
    assert not downloads
    assert page.url == url
    assert await page.evaluate("window.injected === undefined")
    assert await page.locator("#backup-status img").count() == 0
    await retained_controls(page, api[1])
    await page.get_by_role("button", name="System", exact=True).click()
    await expect(page.locator("#backup-status")).to_have_text(message)
    await page.unroute("**/control/backup.zip", fail)
    await download_zip(page, tmp_path)


@pytest.mark.parametrize("newer_warning", [False, True])
async def test_retry_clears_only_backup_notice(api, phone, tmp_path, newer_warning):
    from playwright.async_api import expect

    page = phone
    entered, release = asyncio.Event(), asyncio.Event()
    message = "Backup failed: storage unavailable"

    async def fail(route):
        entered.set()
        await release.wait()
        await route.fulfill(status=500, json={"error": message})

    await page.route("**/control/backup.zip", fail)
    try:
        await page.get_by_role("button", name="Download backup ZIP", exact=True).click()
        await asyncio.wait_for(entered.wait(), timeout=5)
        await page.get_by_role("button", name="Live", exact=True).click()
    finally:
        release.set()
    notice = page.locator("#notice")
    await expect(notice).to_be_visible()
    await expect(notice).to_have_text(message)
    if newer_warning:
        api[1].runtime.publish_status("media", {"error": "Conversion failed"})
        await expect(notice).to_have_text("Conversion failed")
    await page.get_by_role("button", name="System", exact=True).click()
    await page.unroute("**/control/backup.zip", fail)
    await download_zip(page, tmp_path)
    if newer_warning:
        await expect(notice).to_be_visible()
        await expect(notice).to_have_text("Conversion failed")
    else:
        await expect(notice).to_be_hidden(timeout=1000)


async def test_controls_work_while_backup_builds(api, phone, tmp_path, monkeypatch):
    from playwright.async_api import expect

    entered, release = Event(), Event()
    original = backup.build_archive

    def held(*args, **kwargs):
        entered.set()
        assert release.wait(10)
        return original(*args, **kwargs)

    monkeypatch.setattr(backup, "build_archive", held)
    try:
        async with phone.expect_download() as pending:
            await phone.get_by_role("button", name="Download backup ZIP", exact=True).click()
            assert await asyncio.to_thread(entered.wait, 5)
            await retained_controls(phone, api[1])
            release.set()
        download = await pending.value
        assert await download.failure() is None
        target = tmp_path / "held.zip"
        await download.save_as(target)
        with ZipFile(target) as archive:
            assert archive.testzip() is None
        await expect(phone.get_by_role("button", name="Overlays", exact=True)).to_be_visible()
    finally:
        release.set()
