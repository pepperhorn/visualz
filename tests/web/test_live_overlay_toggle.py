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
