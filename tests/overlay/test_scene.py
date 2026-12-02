import copy
import os
from io import BytesIO

import numpy as np
import pytest
from PIL import Image

from visualz.audio.analysis import neutral
from visualz.overlay import Overlay
from visualz.overlay.scene import Timelines, text_pose, credits_y
from visualz.render import Engine
from visualz.render.preview import render_scene
from visualz.gl import Context, api
from visualz.schema import defaults
from visualz.state import Store
from visualz.camera import Worker


def timing(enter="fade", leave="fade", playback="loop"):
    return dict(
        enter=dict(preset=enter, seconds=2),
        exit=dict(preset=leave, seconds=2),
        playback=playback,
        hold_seconds=3,
        gap_seconds=4,
    )


def text_layer(preset="fade"):
    return dict(
        id="title",
        type="text",
        visible=True,
        variables={},
        timing=timing(preset),
        texts=[
            dict(
                text="TEST",
                position="centre",
                font="Poppins",
                size=24,
                colour="#ffffff",
                background="#ff000080",
                padding=5,
            )
        ],
    )


@pytest.mark.parametrize(
    "preset,half",
    [
        ("none", (1, 0, 0, 1)),
        ("fade", (0.5, 0, 0, 1)),
        ("slide-left", (1, -0.5, 0, 1)),
        ("slide-right", (1, 0.5, 0, 1)),
        ("slide-up", (1, 0, -0.5, 1)),
        ("slide-down", (1, 0, 0.5, 1)),
        ("scale", (1, 0, 0, 0.5)),
    ],
)
def test_independent_presets(preset, half):
    t = timing(preset, preset)
    assert text_pose(t, 1) == half
    if preset != "none":
        assert text_pose(t, 6) == half
    end = 3 if preset == "none" else 7
    assert text_pose(t, end + 1) is None
    assert text_pose(t, end + 4) == text_pose(t, 0)
    t["playback"] = "once"
    assert text_pose(t, 110) is None
    t["playback"] = "stay"
    assert text_pose(t, 110) == (1, 0, 0, 1)


def test_zero_cuts_and_credits():
    t = timing("none", "none")
    assert text_pose(t, 2.99) == (1, 0, 0, 1)
    assert text_pose(t, 3) is None
    assert text_pose(t, 7) == (1, 0, 0, 1)
    t.update(hold_seconds=0, gap_seconds=0)
    assert text_pose(t, 0) is None
    layer = dict(speed=10, playback="loop", gap_seconds=3)
    assert credits_y(layer, 5, 100, 20) == 50
    assert credits_y(layer, 12, 100, 20) is None
    assert credits_y(layer, 15, 100, 20) == 100
    layer["playback"] = "once"
    assert credits_y(layer, 15, 100, 20) is None


def test_cue_visibility_and_edit_clocks():
    clocks = Timelines()
    cue = dict(generation=1, layers=[text_layer()])
    assert clocks.update(cue, 10) == {"title": 0}
    cue["layers"][0]["timing"]["hold_seconds"] = 50
    assert clocks.update(cue, 14) == {"title": 4}
    cue["layers"][0]["visible"] = False
    assert clocks.update(cue, 15) == {}
    cue["layers"][0]["visible"] = True
    assert clocks.update(cue, 100) == {"title": 0}
    cue["generation"] += 1
    assert clocks.update(cue, 104) == {"title": 0}
    cue["layers"] = []
    assert clocks.update(cue, 105) == {}
    cue["layers"] = None
    assert clocks.update(cue, 106) == {}


def state_for_scene():
    s = defaults()
    s["settings"].update(hardware_profile="low", fade_seconds=0)
    s["settings"]["stage"].update(render_width=160, render_height=96)
    s["settings"]["look"].update(style="none", colour_depth="full", dither=False)
    s["live_scene"] = dict(generation=1, background=dict(type="solid", colour="#112233"), layers=[])
    return s


def pixels(size):
    result = np.empty((size[1], size[0], 4), dtype=np.uint8)
    gl = api()
    gl.glReadPixels(0, 0, *size, gl.GL_RGBA, gl.GL_UNSIGNED_BYTE, result)
    return result[::-1].copy()


@pytest.mark.skipif(not os.environ.get("DISPLAY"), reason="requires GL display")
@pytest.mark.parametrize(
    "preset", ["none", "fade", "slide-left", "slide-right", "slide-up", "slide-down", "scale"]
)
def test_scene_pixels_clocks_resize_and_preview(tmp_path, preset):
    size = (640, 360)
    context = Context(size, window=True)
    store = Store(tmp_path)
    engine = Engine(context, store, None, Worker(store))
    overlay = Overlay(context, tmp_path)
    state = state_for_scene()
    layer = text_layer(preset)
    layer["timing"]["exit"]["preset"] = preset
    state["live_scene"]["layers"] = [layer]
    try:

        def draw(now):
            engine.draw(state, neutral(), now)
            overlay.draw(state, now)
            assert api().glGetError() == 0
            return pixels(context.size)

        draw(0)
        for now in (1, 3, 6, 8, 11):
            actual = draw(now)
            preview = np.asarray(Image.open(BytesIO(render_scene(state, tmp_path, now))))
            assert np.max(np.abs(actual.astype(int) - preview.astype(int))) <= 1
        before = draw(12)
        state["live_scene"]["generation"] += 1
        restart = draw(12)
        if preset != "none":
            assert np.any(before != restart)
            assert np.all(restart[:, :, :3] == (17, 34, 51))
        layer["visible"] = False
        draw(100)
        assert not overlay.cache
        layer["visible"] = True
        revealed = draw(110)
        if preset != "none":
            assert np.all(revealed[:, :, :3] == (17, 34, 51))
        layer["timing"]["enter"]["seconds"] = 0
        draw(111)
        texture_ids = {k: t.id for k, t in overlay.cache.items()}
        draw(112)
        assert {k: t.id for k, t in overlay.cache.items()} == texture_ids
        context.size = (320, 180)
        draw(113)
        assert overlay.compositor.size == context.size
        state["settings"]["blackout"].update(enabled=True, overlay=True, fade_seconds=0)
        assert not draw(114)[:, :, :3].any()
    finally:
        overlay.close()
        engine.close()
        store.close()
        context.close()


async def test_scene_preview_read_only_draft_errors_and_cache(api):
    client, store = api
    scene = dict(id="act", name="Act", mode="plasma", modes={}, look=defaults()["settings"]["look"])
    assert (await client.post("/api/scenes", json=scene)).status == 201
    scene["look"].update(style="none", colour_depth="full", dither=False)
    scene.update(background=dict(type="solid", colour="#112233"), layers=[text_layer()])
    before = copy.deepcopy(store.get())
    url = f"/api/scenes/{scene['id']}/preview"
    response = await client.post(url + "?elapsed=3", json={"scene": scene})
    assert response.status == 200, await response.text() if response.status != 200 else ""
    assert response.headers["Cache-Control"] == "no-store"
    image = Image.open(BytesIO(await response.read()))
    assert image.getpixel((0, 0)) == (17, 34, 51, 255)
    assert store.get() == before
    draft = {**scene, "id": "unsaved"}
    assert (
        await client.post("/api/scenes/unsaved/preview?elapsed=3", json={"scene": draft})
    ).status == 200
    assert store.get() == before
    assert (await client.get("/api/scenes/unsaved/preview")).status == 404
    assert (await client.get(url + "?elapsed=nan")).status == 400
    assert (await client.get(url + "?elapsed=-1")).status == 400
    assert (await client.get("/api/scenes/missing/preview")).status == 404
    scene["layers"].append(copy.deepcopy(scene["layers"][0]))
    assert (await client.post(url, json={"scene": scene})).status == 400
    scene["layers"] = []
    scene["background"] = dict(type="image", asset="assets/missing.png")
    assert (await client.post(url, json={"scene": scene})).status == 400


@pytest.mark.skipif(not os.environ.get("DISPLAY"), reason="requires GL display")
def test_mixed_layers_backgrounds_and_legacy(tmp_path):
    import time

    size = (160, 96)
    context = Context(size, window=True)
    store = Store(tmp_path)
    engine = Engine(context, store, None, Worker(store))
    overlay = Overlay(context, tmp_path)
    state = state_for_scene()
    assets = tmp_path / "assets"
    assets.mkdir(exist_ok=True)
    Image.new("RGBA", (20, 20), "#ff000080").save(assets / "red.png")
    Image.new("RGBA", (20, 20), "#0000ff80").save(assets / "blue.png")
    # Asymmetric source checks framebuffer and file texture orientation.
    background = Image.new("RGB", size, "#00ff00")
    background.paste("#ff0000", (0, 0, 80, 48))
    background.save(assets / "background.png")

    def image_layer(name):
        return dict(
            id=name,
            visible=True,
            type="image",
            image=dict(
                asset=f"assets/{name}.png", corner="top-left", size=20, margin=0, opacity=0.5
            ),
        )

    try:

        def draw(now):
            engine.draw(state, neutral(), now)
            overlay.draw(state, now)
            assert api().glGetError() == 0
            return pixels(size)

        state["live_scene"]["layers"] = [image_layer("red"), image_layer("blue")]
        first = draw(0)
        assert np.allclose(first[5, 5, :3], (57, 19, 93), atol=2)
        state["live_scene"]["layers"].reverse()
        assert not np.array_equal(draw(1), first)
        state["live_scene"]["layers"][0]["visible"] = False
        hidden = draw(2)
        assert hidden[5, 5, 0] > hidden[5, 5, 2]
        credits = dict(
            id="credits",
            visible=True,
            type="credits",
            text=text_layer()["texts"][0],
            speed=40,
            playback="once",
            gap_seconds=2,
        )
        state["live_scene"]["layers"].append(credits)
        draw(3)
        assert np.any(draw(5) != hidden)
        assert np.array_equal(draw(100), hidden)
        state["live_scene"]["layers"] = []
        state["live_scene"]["background"] = dict(type="image", asset="assets/background.png")
        deadline = time.monotonic() + 3
        while True:
            actual = draw(101)
            if actual[5, 5, 0] > 240:
                break
            assert time.monotonic() < deadline
            time.sleep(0.01)
        assert tuple(actual[80, 120, :3]) == (0, 255, 0)
        state["live_scene"]["background"] = dict(type="generator")
        generated = draw(102)
        assert generated[:, :, :3].std() > 5
        state["live_scene"]["background"] = None
        assert np.array_equal(draw(102), generated)
        template = state["overlays"]["title-card"]
        template["animation"].update(enter="cut", leave="cut")
        state["active_overlay"] = "title-card"
        standalone = draw(103)
        state["active_overlay"] = None
        assert np.any(draw(103) != standalone)
        # A null legacy stack and explicit empty stack both allow standalone cues.
        state["live_scene"]["layers"] = None
        state["active_overlay"] = "title-card"
        assert np.array_equal(draw(103), standalone)
        # Retain only live elements, independent of prior layer count.
        state["active_overlay"] = None
        state["live_scene"]["layers"] = [
            dict(text_layer("none"), id=f"text-{i}") for i in range(40)
        ]
        draw(104)
        assert len(overlay.cache) == 1
        state["live_scene"]["layers"] = []
        draw(105)
        assert not overlay.cache
        for i in range(4):
            overlay._texture(("budget", i), lambda: Image.new("RGBA", (2048, 2048)))
        assert sum(t.size[0] * t.size[1] * 4 for t in overlay.cache.values()) <= 32 * 1024 * 1024
    finally:
        overlay.close()
        engine.close()
        store.close()
        context.close()


async def test_preview_busy_failure_and_invalid_draft(api, monkeypatch):
    import asyncio
    from visualz.render import preview

    client, store = api
    scene = dict(id="act", name="Act", mode="plasma", modes={}, look=defaults()["settings"]["look"])
    await client.post("/api/scenes", json=scene)
    started, finish = __import__("threading").Event(), __import__("threading").Event()

    def slow(*args):
        started.set()
        finish.wait(3)
        raise RuntimeError("No EGL")

    monkeypatch.setattr(preview, "render_scene", slow)
    task = asyncio.create_task(client.get("/api/scenes/act/preview"))
    try:
        assert await asyncio.to_thread(started.wait, 3)
        busy = await client.get("/api/scenes/act/preview")
        assert busy.status == 503
        assert busy.headers["Retry-After"] == "1"
    finally:
        finish.set()
    assert (await task).status == 503
    assert (await client.get("/api/scenes/act/preview")).status == 503
    scene["look"]["brightness"] = float("nan")
    assert (await client.post("/api/scenes/act/preview", json={"scene": scene})).status == 400


def test_long_credits_raster_only_visible_rows(tmp_path):
    from visualz.overlay.scene import elements
    from visualz.overlay.layout import load_font

    block = text_layer()["texts"][0]
    block["text"] = "\n".join(f"Credit {i}" for i in range(80))
    layer = dict(
        id="credits",
        type="credits",
        visible=True,
        text=block,
        speed=40,
        playback="once",
        gap_seconds=0,
    )
    font = load_font(block, tmp_path)
    stride = sum(font.getmetrics()) + 10
    elapsed = (96 + 78 * stride) / 40
    made = []

    def cached(key, make):
        made.append(key)
        return make()

    result = list(
        elements([layer], {"credits": elapsed}, (160, 96), {}, {}, tmp_path, "low", cached)
    )
    assert 1 <= len(result) <= 4
    assert any("Credit 79" in key[1] for key in made)
    assert not list(
        elements([layer], {"credits": elapsed + 100}, (160, 96), {}, {}, tmp_path, "low", cached)
    )


async def test_preview_fixed_image_and_generator_are_repeatable(api):
    from aiohttp import FormData

    client, store = api
    source = BytesIO()
    Image.new("RGB", (32, 32), "#123456").save(source, "PNG")
    data = FormData()
    data.add_field("file", source.getvalue(), filename="background.png", content_type="image/png")
    asset = await (await client.post("/api/assets?kind=image", data=data)).json()
    scene = dict(
        id="act",
        name="Act",
        mode="plasma",
        modes={},
        look=defaults()["settings"]["look"],
        background=dict(type="image", asset=asset["path"]),
        layers=[],
    )
    scene["look"].update(style="none", colour_depth="full", dither=False)
    assert (await client.post("/api/scenes", json=scene)).status == 201
    url = "/api/scenes/act/preview?elapsed=3"
    response = await client.get(url)
    assert response.status == 200
    image = Image.open(BytesIO(await response.read()))
    assert image.getpixel((320, 180)) == (18, 52, 86, 255)
    scene["background"] = dict(type="generator")
    first = await client.post(url, json={"scene": scene})
    second = await client.post(url, json={"scene": scene})
    assert first.status == second.status == 200
    assert await first.read() == await second.read()
    assert store.get()["scenes"]["act"]["background"]["type"] == "image"


@pytest.mark.parametrize("playback", ["once", "loop"])
def test_styled_credits_tail_and_gap(tmp_path, playback):
    from visualz.overlay.scene import elements
    from visualz.overlay.layout import text_image
    from visualz.schema import defaults

    theme = defaults()["settings"]["theme"]
    block = dict(
        text="Ágj",
        position="top-left",
        font="Poppins",
        size=24,
        colour="#ffffff",
        background="#12345680",
        outline="#ff0000",
        outline_width=20,
        padding=5,
        shadow="#00ff00",
        shadow_y=12,
    )
    height = text_image(block, {}, theme, tmp_path).height
    layer = dict(
        id="credit",
        type="credits",
        visible=True,
        text=block,
        speed=10,
        playback=playback,
        gap_seconds=3,
    )

    def draw(time):
        result = Image.new("RGBA", (160, 96))
        for image, point, _, _ in elements(
            [layer],
            {"credit": time},
            result.size,
            {},
            theme,
            tmp_path,
            "low",
            lambda key, make: make(),
        ):
            result.alpha_composite(image, point)
        return result

    # The row has crossed its font stride but still has visible outlined/shadowed pixels.
    assert height > 57
    assert draw((96 + 57) / 10).getbbox() is not None
    end = (96 + height) / 10
    assert draw(end - 0.2).getbbox() is not None
    assert draw(end).getbbox() is None
    assert draw(end + 2.9).getbbox() is None
    if playback == "loop":
        assert draw(end + 3 + 1).getbbox() is not None
    else:
        assert draw(end + 3 + 1).getbbox() is None


async def test_draft_preview_reference_validation_matches_save_and_missing_head(api, monkeypatch):
    from visualz.render import preview

    client, store = api

    def unexpected(*args):
        pytest.fail("invalid references reached the renderer")

    monkeypatch.setattr(preview, "render_scene", unexpected)
    scene = dict(
        id="draft", name="Draft", mode="gallery", modes={}, look=defaults()["settings"]["look"]
    )
    before = store.get()
    for edit in ("palette", "picture_set"):
        draft = copy.deepcopy(scene)
        if edit == "palette":
            draft["look"]["palette"] = "missing"
        else:
            draft["picture_set"] = "missing"
        rendered = await client.post("/api/scenes/draft/preview", json={"scene": draft})
        saved = await client.post("/api/scenes", json=draft)
        assert rendered.status == saved.status == 400
        assert (await rendered.json())["error"] == (await saved.json())["error"]
        assert store.get() == before
    assert (await client.head("/api/scenes/missing/preview")).status == 404


async def test_preview_uses_running_output_geometry_with_letterbox_pixels(api):
    client, store = api
    scene = dict(
        id="act",
        name="Act",
        mode="plasma",
        modes={},
        look=defaults()["settings"]["look"],
        background=dict(type="solid", colour="#112233"),
        layers=[],
    )
    scene["look"].update(style="none", colour_depth="full", dither=False)
    await client.post("/api/scenes", json=scene)
    before = store.get()
    store.runtime.publish_status("stage", dict(resolution=[1024, 768]))
    response = await client.get("/api/scenes/act/preview")
    assert response.status == 200
    image = Image.open(BytesIO(await response.read()))
    assert image.size == (640, 360)
    assert image.getpixel((79, 180)) == image.getpixel((560, 180)) == (0, 0, 0, 255)
    assert image.getpixel((80, 180)) == image.getpixel((559, 180)) == (17, 34, 51, 255)
    # Pixel-anchored text uses the real 1024x768 stage before thumbnail scaling.
    scene["layers"] = [text_layer("none")]
    scene["layers"][0]["timing"]["playback"] = "stay"
    scene["layers"][0]["texts"][0].update(
        position="top-left", x=512, y=384, colour="#ffffff", background="#ff0000", padding=10
    )
    response = await client.post("/api/scenes/act/preview", json={"scene": scene})
    assert response.status == 200
    edited = Image.open(BytesIO(await response.read()))
    assert edited.getpixel((322, 182)) == (255, 0, 0, 255)
    assert edited.getpixel((256, 192)) == (17, 34, 51, 255)
    assert store.get() == before
    store.runtime.publish_status("stage", dict(resolution=None))
    response = await client.get("/api/scenes/act/preview")
    fallback = Image.open(BytesIO(await response.read()))
    assert fallback.getpixel((0, 180)) == (17, 34, 51, 255)


@pytest.mark.skipif(not os.environ.get("DISPLAY"), reason="requires GL display")
def test_standalone_logo_survives_scene_cache_pressure(tmp_path, monkeypatch):
    import json

    context = Context((128, 96), window=True)
    overlay = Overlay(context, tmp_path)
    state = defaults()
    state["settings"]["hardware_profile"] = "high"
    assets = tmp_path / "assets"
    assets.mkdir()
    colours = ["#ff0000", "#00ff00", "#0000ff"]
    for index, colour in enumerate(colours):
        Image.new("RGBA", (512, 512), colour).save(assets / f"frame{index}.png")
    (assets / "loop.json").write_text(
        json.dumps(dict(fps=1, duration=3, frames=[f"frame{i}.png" for i in range(3)]))
    )
    state["active_overlay"] = "logo-bug"
    template = state["overlays"]["logo-bug"]
    template["texts"] = []
    template["animation"].update(enter="cut", leave="cut")
    template["logo"] = dict(
        asset="assets/loop.json", size=512, corner="top-left", margin=0, opacity=1
    )
    for index in range(31):
        Image.new("RGBA", (512, 512), "#000000").save(assets / f"scene{index}.png")
    state["live_scene"]["layers"] = [
        dict(
            id=f"image-{i}",
            type="image",
            visible=True,
            image=dict(
                asset=f"assets/scene{i}.png", size=512, corner="bottom-right", margin=0, opacity=1
            ),
        )
        for i in range(31)
    ]
    returned, drawn = [], []
    real_logo, real_draw = overlay._logo, overlay._draw

    def observed_logo(*args):
        texture = real_logo(*args)
        returned.append(texture)
        return texture

    def checked_draw(texture, *args, **kwargs):
        if returned and texture is returned[-1]:
            assert api().glIsTexture(texture.id), "current logo was evicted before draw"
            real_draw(texture, *args, **kwargs)
            assert api().glIsTexture(texture.id), "current logo was evicted during draw"
            drawn.append(texture.id)
        else:
            real_draw(texture, *args, **kwargs)
        assert sum(t.size[0] * t.size[1] * 4 for t in overlay.cache.values()) <= 32 * 1024 * 1024

    monkeypatch.setattr(overlay, "_logo", observed_logo)
    monkeypatch.setattr(overlay, "_draw", checked_draw)
    try:
        for time in range(6):
            gl = api()
            gl.glBindFramebuffer(gl.GL_FRAMEBUFFER, 0)
            gl.glViewport(0, 0, *context.size)
            gl.glClearColor(0, 0, 0, 1)
            gl.glClear(gl.GL_COLOR_BUFFER_BIT)
            overlay.draw(state, time)
            actual = pixels(context.size)
            expected = Image.new("RGBA", (1, 1), colours[time % 3]).getpixel((0, 0))
            assert tuple(actual[50, 50]) == expected
            assert gl.glGetError() == 0
        assert len(drawn) == 6
    finally:
        overlay.close()
        context.close()


@pytest.mark.skipif(not os.environ.get("DISPLAY"), reason="requires GL display")
@pytest.mark.parametrize(
    "mode,explicit", [("kaleido", False), ("kaleido", True), ("gallery", False)]
)
async def test_preview_initial_source_matches_stage_and_endpoint_pixels(api, mode, explicit):
    import asyncio
    from aiohttp import FormData

    client, store = api
    image = BytesIO()
    Image.new("RGB", (32, 32), "#115533").save(image, "PNG")
    data = FormData()
    data.add_field("file", image.getvalue(), filename="source.png", content_type="image/png")
    asset = (await (await client.post("/api/assets?kind=image", data=data)).json())["path"]
    ps = dict(
        id="pictures",
        name="Pictures",
        items=[dict(asset=asset, type="picture")],
        order="sequential",
        fit="fill",
        transition="flow-warp",
        trigger="manual",
        interval=10,
        amount=0,
        camera=dict(
            enabled=False,
            device=None,
            interval=5,
            keep_count=2,
            save=False,
            mirror=False,
            rotation=0,
            brightness=0,
        ),
    )
    assert (await client.post("/api/picture_sets", json=ps)).status == 201
    look = defaults()["settings"]["look"]
    look.update(style="none", colour_depth="full", dither=False, speed=0)
    scene = dict(
        id="act",
        name="Act",
        mode=mode,
        modes={},
        look=look,
        layers=[],
        background=dict(type="generator"),
        picture_set="pictures",
        source_asset=asset if explicit else None,
    )
    assert (await client.post("/api/scenes", json=scene)).status == 201
    assert (
        await client.patch(
            "/api/state",
            json={
                "settings": dict(
                    hardware_profile="low",
                    fade_seconds=0,
                    stage=dict(width=640, height=360, render_width=160, render_height=96),
                )
            },
        )
    ).status == 200
    assert (await client.post("/api/scenes/act/live")).status == 200
    before = store.get()
    context = Context((640, 360), window=True)
    engine = Engine(context, store, None, Worker(store))
    try:
        deadline = asyncio.get_running_loop().time() + 3
        while True:
            engine.draw(before, neutral(), 0)
            if not engine.gallery_waiting:
                break
            assert asyncio.get_running_loop().time() < deadline
            await asyncio.sleep(0.01)
        expected = pixels(context.size)
        assert tuple(expected[180, 320]) == (17, 85, 51, 255)
        for _ in range(2):
            response = await client.get("/api/scenes/act/preview?elapsed=0")
            assert response.status == 200
            actual = np.asarray(Image.open(BytesIO(await response.read())))
            assert np.max(np.abs(expected.astype(int) - actual.astype(int))) <= 1
        assert store.get() == before
    finally:
        engine.close()
        context.close()
