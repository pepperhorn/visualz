import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image, ImageChops

from visualz.overlay import Overlay, animation, render_preview
from visualz.overlay.layout import (
    FONTS,
    THEME,
    asset_path,
    font_file,
    load_font,
    position,
    text_image,
)
from visualz.schema import defaults, validate


def template(**block):
    result = defaults()["overlays"]["title-card"]
    result["texts"] = [
        dict(
            text="{{band}}", position="top-left", font="Poppins", size=24, colour="#ff0000", **block
        )
    ]
    return result


def test_preview_variables_theme_and_background():
    t = template(background="#12345680", padding=10)
    a = render_preview(t, {"band": "A"}, (400, 240))
    b = render_preview(t, {"band": "LONGER"}, (400, 240))
    assert a.mode == "RGBA" and a.size == (400, 240)
    assert a.getpixel((0, 0)) == (18, 52, 86, 128)
    assert b.getbbox()[2] > a.getbbox()[2]
    t["texts"][0]["colour"] = "@primary"
    c = render_preview(t, {"band": "A"}, (400, 240), theme={**THEME, "primary": "#00ff00"})
    assert any(c.getpixel((x, y))[:2] == (0, 255) for x in range(c.width) for y in range(c.height))


def test_text_features_and_alignment():
    block = template()["texts"][0]
    plain = text_image(block, {"band": "band"}, THEME, ".")
    upper = text_image({**block, "uppercase": True}, {"band": "band"}, THEME, ".")
    tracked = text_image({**block, "letter_spacing": 8}, {"band": "band"}, THEME, ".")
    assert ImageChops.difference(plain.resize(upper.size), upper).getbbox()
    assert tracked.width > plain.width
    decorated = text_image(
        {
            **block,
            "outline": "#00ff00",
            "outline_width": 3,
            "shadow": "#0000ff",
            "shadow_x": -8,
            "shadow_y": 8,
        },
        {"band": "band"},
        THEME,
        ".",
    )
    assert decorated.width > plain.width and decorated.height > plain.height
    for align in ("left", "centre", "right"):
        image = text_image({**block, "text": "LONG LINE\nx", "align": align}, {}, THEME, ".")
        assert image.getbbox()


@pytest.mark.parametrize(
    "anchor,expected",
    [
        ("top-left", (10, 10)),
        ("top-right", (170, 10)),
        ("bottom-left", (10, 80)),
        ("bottom-right", (170, 80)),
        ("centre", (90, 45)),
        ("lower-third", (10, 67)),
    ],
)
def test_positions(anchor, expected):
    assert position(anchor, (20, 10), (200, 100), margin=10) == expected


def test_fonts_and_uploaded_font(tmp_path):
    for directory in FONTS.iterdir():
        if directory.is_dir() and directory.name != "__pycache__":
            assert (directory / "OFL.txt").exists()
    for family in (
        "Poppins",
        "Press Start 2P",
        "VT323",
        "Anton",
        "Archivo Black",
        "Inter",
        "Space Grotesk",
        "Pixelify Sans",
    ):
        assert load_font({"font": family, "size": 24, "weight": 700}, tmp_path)
    assert font_file("Poppins", 400) != font_file("Poppins", 800)
    path = tmp_path / "assets" / "custom.ttf"
    path.parent.mkdir()
    path.write_bytes(font_file("VT323").read_bytes())
    assert (
        load_font(
            {"font": "Poppins", "size": 24, "font_asset": "assets/custom.ttf"}, tmp_path
        ).getname()[0]
        == "VT323"
    )
    with pytest.raises(ValueError):
        asset_path(tmp_path, "../outside.ttf")


def test_logo_preview(tmp_path):
    (tmp_path / "assets").mkdir()
    Image.new("RGBA", (40, 20), "#ff0000").save(tmp_path / "assets/logo.png")
    t = template()
    t["texts"] = []
    t["logo"] = dict(asset="assets/logo.png", size=20, corner="bottom-right", margin=4, opacity=0.5)
    image = render_preview(t, {}, (100, 60), data_dir=tmp_path)
    assert image.getbbox() == (76, 46, 96, 56)
    assert image.getpixel((80, 50)) == (255, 0, 0, 128)
    (tmp_path / "assets/loop.json").write_text(
        json.dumps(dict(fps=1, duration=1, frames=["logo.png"]))
    )
    t["logo"]["asset"] = "assets/loop.json"
    assert render_preview(t, {}, (100, 60), data_dir=tmp_path).tobytes() == image.tobytes()


def test_animation():
    t = template()
    t["animation"].update(enter="fade", leave="slide", duration=2)
    assert animation(t, 1) == (0.5, 0)
    assert animation(t, 1, True) == (1, -0.5)
    assert animation(t, 3) == (1, 0)
    t["animation"].update(enter="mtv", show_seconds=4, repeat_minutes=1)
    assert animation(t, 3)[0] == 1
    assert animation(t, 5)[0] == 0
    assert animation(t, 62)[0] == 1
    t["animation"]["repeat_minutes"] = 0
    assert animation(t, 600)[0] == 0
    t["animation"].update(enter="fade", duration=0)
    assert animation(t, 0) == (1, 0)


@pytest.fixture
def fake_gl(monkeypatch):
    from visualz import gl

    textures, draws = [], []

    class Texture:
        def __init__(self, size, image):
            self.size, self.image, self.closed = size, image, False
            textures.append(self)

        def close(self):
            self.closed = True

    class Surface:
        def __init__(self, image):
            self.texture = Texture(image.size, image)

        def close(self):
            self.texture.close()

    class Compositor:
        def __init__(self, size):
            self.size = size

        def draw(self, texture, point, opacity, shift=0, size=None, **kwargs):
            width, height = self.size
            w, h = size or texture.size
            x, y = point
            uniforms = dict(
                origin=(2 * (x + w / 2) / width - 1 + 2 * shift, 1 - 2 * (y + h / 2) / height),
                extent=(w / width, h / height),
            )
            draws.append((texture, opacity, uniforms))

        def freeze(self, draw):
            previous = draws[:]
            draws.clear()
            draw()
            surface = Surface(composite_draws(draws, self.size))
            draws[:] = previous
            return surface

        def render(self, draw, opacity):
            start = len(draws)
            draw()
            draws[start:] = [(t, a * opacity, u) for t, a, u in draws[start:]]

        def close(self):
            pass

    from visualz import overlay

    monkeypatch.setattr(gl, "Texture", Texture)
    monkeypatch.setattr(overlay, "Compositor", Compositor)
    return textures, draws


def test_stage_cache_variables_clear_and_boot(fake_gl, tmp_path):
    textures, draws = fake_gl
    runtime = SimpleNamespace(status=lambda: {"stage": {"control_urls": ["http://pi.local:5213"]}})
    overlay = Overlay(SimpleNamespace(size=(1280, 720)), tmp_path, runtime=runtime)
    state = defaults()
    state["overlays"]["title-card"]["texts"][0]["text"] = "{{band}}"
    state["active_overlay"] = "title-card"
    overlay.draw(state, 0)
    overlay.draw(state, 1)
    count = len(textures)
    overlay.draw(state, 2)
    assert len(textures) == count
    assert draws[-1][0].image.getbbox()  # boot address
    state["now_playing"]["song"] = "unreferenced"
    overlay.draw(state, 3)
    assert len(textures) == count
    state["now_playing"]["band"] = "new band"
    overlay.draw(state, 4)
    assert len(textures) == count + 1
    state["settings"]["theme"]["text"] = "#00ff00"
    overlay.draw(state, 5)
    assert len(textures) == count + 2
    state["active_overlay"] = None
    overlay.draw(state, 21)
    overlay.draw(state, 22)
    assert not overlay.cache and all(t.closed for t in textures)
    overlay.close()


def test_loop_is_bounded_and_uses_profile(fake_gl, tmp_path):
    textures, _ = fake_gl
    (tmp_path / "assets").mkdir()
    for index in range(10):
        Image.new("RGBA", (512, 512), (index, 0, 0)).save(tmp_path / f"assets/f{index}.png")
    (tmp_path / "assets/loop.json").write_text(
        json.dumps(dict(fps=10, duration=1, frames=[f"f{i}.png" for i in range(10)]))
    )
    state = defaults()
    state["active_overlay"] = "logo-bug"
    state["overlays"]["logo-bug"]["logo"] = dict(
        asset="assets/loop.json", size=512, corner="bottom-right", margin=10, opacity=1
    )
    state["overlays"]["logo-bug"]["animation"]["enter"] = "cut"
    overlay = Overlay(SimpleNamespace(size=(1280, 720)), tmp_path)
    for index in range(30):
        overlay.draw(state, index / 10)
        assert len(overlay.cache) <= 2
        assert all(t.size == (192, 192) for t in overlay.cache.values())
    assert sum(not t.closed for t in textures) == 2
    overlay.close()
    assert all(t.closed for t in textures)


def test_examples_validate():
    paths = list((Path(__file__).parents[2] / "visualz/overlay/examples").glob("*.json"))
    assert len(paths) == 3
    for path in paths:
        validate("overlay", json.loads(path.read_text()))


@pytest.mark.parametrize("foreground", ["#ff0000", "#ff000080"])
def test_gl_matches_preview(tmp_path, foreground):
    import os
    import numpy as np
    from visualz.gl import Context, api

    if not os.environ.get("DISPLAY"):
        pytest.skip("No desktop display")
    try:
        context = Context((320, 180), window=True)
    except RuntimeError as exc:
        pytest.skip(str(exc))
    overlay = None
    try:
        overlay = Overlay(context, tmp_path)
        state = defaults()
        t = template(background="#112233", padding=8)
        t["texts"][0]["colour"] = foreground
        t["animation"]["enter"] = "cut"
        state["overlays"][t["id"]] = t
        state["active_overlay"] = t["id"]
        gl = api()
        gl.glClearColor(0, 0, 0, 1)
        gl.glClear(gl.GL_COLOR_BUFFER_BIT)
        overlay.draw(state, 0)
        pixels = np.empty((180, 320, 4), dtype=np.uint8)
        gl.glReadPixels(0, 0, 320, 180, gl.GL_RGBA, gl.GL_UNSIGNED_BYTE, pixels)
        actual = Image.fromarray(pixels[::-1]).convert("RGB")
        expected = Image.new("RGBA", context.size, "black")
        expected.alpha_composite(render_preview(t, state["now_playing"], context.size))
        delta = np.abs(
            np.asarray(actual).astype(int) - np.asarray(expected.convert("RGB")).astype(int)
        )
        assert delta.max() <= 2
    finally:
        if overlay:
            overlay.close()
        context.close()


def test_clear_hidden_mtv_does_not_flash(fake_gl, tmp_path):
    _, draws = fake_gl
    state = defaults()
    state["active_overlay"] = "title-card"
    state["overlays"]["title-card"]["animation"].update(enter="mtv", show_seconds=1)
    overlay = Overlay(SimpleNamespace(size=(1280, 720)), tmp_path)
    overlay.draw(state, 0)
    overlay.draw(state, 2)
    draws.clear()
    state["active_overlay"] = None
    overlay.draw(state, 3)
    assert not draws
    overlay.close()


@pytest.mark.parametrize("reference", ["@text\n", "#ff000080\n"])
def test_store_accepted_colours_draw(reference, fake_gl, tmp_path):
    from visualz.state import Store

    with_store = Store(tmp_path)
    overlay = Overlay(SimpleNamespace(size=(1280, 720)), tmp_path)
    try:
        t = template()
        t["texts"][0].update(
            colour=reference, background="@background\n", outline="@accent\n", shadow="@primary\n"
        )
        t["animation"]["enter"] = "cut"
        with_store.patch(
            {
                "overlays": {t["id"]: t},
                "active_overlay": t["id"],
                "now_playing": {"band": "MM"},
                "settings": {"theme": {"text": "#00ff00\n"}},
            }
        )
        overlay.draw(with_store.snapshot(), 0)
        assert overlay.cache
    finally:
        overlay.close()
        with_store.close()


@pytest.mark.parametrize("substitute", [False, True])
@pytest.mark.parametrize("tracking", [0, -20, 8])
def test_long_titles_bound_font_work(substitute, tracking, monkeypatch):
    from PIL import ImageFont

    calls, advances = [], []
    bbox, length = ImageFont.FreeTypeFont.getbbox, ImageFont.FreeTypeFont.getlength

    def measured_bbox(self, text, *args, **kwargs):
        calls.append(len(text))
        return bbox(self, text, *args, **kwargs)

    def measured_length(self, text, *args, **kwargs):
        advances.append(len(text))
        return length(self, text, *args, **kwargs)

    monkeypatch.setattr(ImageFont.FreeTypeFont, "getbbox", measured_bbox)
    monkeypatch.setattr(ImageFont.FreeTypeFont, "getlength", measured_length)
    outputs = []
    for count in (1000, 5000, 50000):
        calls.clear()
        advances.clear()
        block = dict(
            font="Poppins",
            size=40,
            colour="#ffffff",
            letter_spacing=tracking,
            text="{{song}}" if substitute else "M" * count,
        )
        image = text_image(block, {"song": "M" * count}, THEME, ".")
        outputs.append(image.tobytes())
        assert image.width <= 2048 and image.height <= 2048
        assert max(calls) <= 128
        assert sum(calls) < 1500
        assert len(advances) <= 128
    assert outputs[0] == outputs[1] == outputs[2]


def test_translucent_glyph_composites_over_box():
    block = dict(text="MM", font="Poppins", size=40, colour="#ff000080")
    glyph = text_image(block, {}, THEME, ".")
    box = text_image({**block, "background": "#0000ff"}, {}, THEME, ".")
    interiors = [
        (x, y)
        for y in range(glyph.height)
        for x in range(glyph.width)
        if glyph.getpixel((x, y)) == (255, 0, 0, 128)
    ]
    assert interiors
    assert all(box.getpixel(point) == (128, 0, 127, 255) for point in interiors)


@pytest.mark.parametrize("lines", ["MM", "MM\n\nM"])
def test_outlined_alignment_preserves_ink(lines):
    import numpy as np

    block = dict(
        text=lines,
        font="Poppins",
        size=40,
        colour="#ffffff",
        outline="#00ff00",
        outline_width=20,
        padding=3,
    )
    images = [
        text_image({**block, "align": align}, {}, THEME, ".")
        for align in ("left", "centre", "right")
    ]
    for image in images:
        bounds = image.getbbox()
        assert bounds[0] >= 3 and bounds[2] <= image.width - 3
        assert bounds[1] >= 3 and bounds[3] <= image.height - 3
    if lines == "MM":
        assert images[0].tobytes() == images[1].tobytes() == images[2].tobytes()
    else:
        # Moving the shorter line must preserve its complete stroke coverage.
        ink = [np.asarray(image.getchannel("A")).sum() for image in images]
        assert max(ink) == min(ink)


@pytest.mark.parametrize("leave", ["fade", "slide"])
def test_interrupted_slide_preserves_pose(leave, fake_gl, tmp_path):
    _, draws = fake_gl
    overlay = Overlay(SimpleNamespace(size=(1280, 720)), tmp_path)
    state = defaults()
    t = state["overlays"]["title-card"]
    t["animation"].update(enter="slide", leave=leave, duration=2)
    state["active_overlay"] = t["id"]
    overlay.draw(state, 0)
    overlay.draw(state, 0.5)
    pose = draws[-1][2]["origin"]
    state["active_overlay"] = None
    overlay.draw(state, 0.5)
    assert draws[-1][2]["origin"] == pose
    assert draws[-1][1] == 1
    overlay.draw(state, 1)
    if leave == "fade":
        assert draws[-1][2]["origin"] == pose
        assert draws[-1][1] == 0.75
    else:
        assert draws[-1][2]["origin"][0] < pose[0]
    state["active_overlay"] = t["id"]
    overlay.draw(state, 3)
    overlay.close()


@pytest.mark.parametrize("substitute", [False, True])
def test_narrow_title_has_cumulative_shaping_budget(substitute, monkeypatch):
    from PIL import ImageFont

    work = []
    for method in ("getbbox", "getmask2"):
        original = getattr(ImageFont.FreeTypeFont, method)

        def measured(self, text, *args, _original=original, **kwargs):
            work.append(len(text))
            return _original(self, text, *args, **kwargs)

        monkeypatch.setattr(ImageFont.FreeTypeFont, method, measured)
    outputs = []
    for count in (256, 4096, 50000):
        work.clear()
        block = dict(
            text="{{song}}" if substitute else "i" * count, font="Poppins", size=8, colour="#ffffff"
        )
        image = text_image(block, {"song": "i" * count}, THEME, ".")
        assert sum(work) <= 1500
        assert max(work) <= 256
        outputs.append(image.tobytes())
    assert outputs[0] == outputs[1] == outputs[2]


@pytest.mark.parametrize("alpha", [255, 128])
def test_stroke_fill_has_no_alpha_seam(alpha):
    import numpy as np
    from PIL import ImageDraw

    block = dict(
        text="MM",
        font="Poppins",
        size=40,
        colour=f"#ffffff{alpha:02x}",
        outline=f"#ffffff{alpha:02x}",
        outline_width=5,
    )
    actual = text_image(block, {}, THEME, ".")
    font = load_font(block, ".")
    bounds = font.getbbox("MM", stroke_width=5)
    reference = Image.new("L", actual.size)
    ImageDraw.Draw(reference).text(
        (-bounds[0], -bounds[1]), "MM", font=font, fill=255, stroke_width=5, stroke_fill=255
    )
    expected = reference.point(lambda coverage: round(coverage * alpha / 255))
    assert np.array_equal(np.asarray(actual.getchannel("A")), np.asarray(expected))
    opaque = np.asarray(reference) == 255
    assert np.all(np.asarray(actual)[:, :, 3][opaque] == alpha)


def composite_draws(draws, size):
    result = Image.new("RGBA", size)
    for texture, opacity, uniforms in draws:
        w = round(uniforms["extent"][0] * size[0])
        h = round(uniforms["extent"][1] * size[1])
        x = round((uniforms["origin"][0] + 1) * size[0] / 2 - w / 2)
        y = round((1 - uniforms["origin"][1]) * size[1] / 2 - h / 2)
        image = texture.image.resize((w, h), Image.Resampling.LANCZOS)
        image.putalpha(image.getchannel("A").point(lambda a: round(a * opacity)))
        result.alpha_composite(image, (x, y))
    return result


def transition_state():
    from copy import deepcopy

    state = defaults()
    for name, colour in [("A", "#ff0000"), ("B", "#00ff00"), ("C", "#0000ff")]:
        t = deepcopy(state["overlays"]["title-card"])
        t["id"] = name
        t["texts"][0].update(text="MM", size=40, background=colour)
        t["animation"].update(enter="fade", leave="fade", duration=2)
        state["overlays"][name] = t
    return state


@pytest.mark.parametrize("enter", ["fade", "slide"])
def test_rapid_selections_preserve_composite_and_bound_resources(enter, fake_gl, tmp_path):
    import numpy as np

    textures, draws = fake_gl
    size = (320, 180)
    state = transition_state()
    state["overlays"]["B"]["animation"]["enter"] = enter
    overlay = Overlay(SimpleNamespace(size=size), tmp_path)

    def frame(now):
        draws.clear()
        overlay.draw(state, now)
        return composite_draws(draws, size)

    state["active_overlay"] = "A"
    frame(0)
    frame(3)
    state["active_overlay"] = "B"
    frame(3)
    before = frame(3.25)
    state["active_overlay"] = "C"
    after = frame(3.25)
    assert np.array_equal(np.asarray(before), np.asarray(after))
    # Each further tap preserves the visible mixture, even while a frozen leave is active.
    for index in range(20):
        now = 3.5 + index / 4
        before = frame(now)
        state["active_overlay"] = "A" if index % 2 == 0 else "B"
        after = frame(now)
        assert np.array_equal(np.asarray(before), np.asarray(after))
        assert sum(key[0] == "transition" for key in overlay.cache) <= 1
        assert sum(not texture.closed for texture in textures) <= 2
        assert overlay.frozen is not None
    state["active_overlay"] = None
    frame(10)
    frame(13)
    assert not overlay.cache and overlay.frozen is None
    overlay.close()


@pytest.mark.parametrize("enter", ["fade", "slide"])
def test_rapid_selections_gl_pixels(enter, tmp_path):
    import os
    import numpy as np
    from visualz.gl import Context, api

    if not os.environ.get("DISPLAY"):
        pytest.skip("No desktop display")
    try:
        context = Context((320, 180), window=True)
    except RuntimeError as exc:
        pytest.skip(str(exc))
    overlay = None
    try:
        overlay = Overlay(context, tmp_path)
        state = transition_state()
        state["overlays"]["B"]["animation"]["enter"] = enter

        def frame(now):
            gl = api()
            gl.glClearColor(0.1, 0.2, 0.3, 1)
            gl.glClear(gl.GL_COLOR_BUFFER_BIT)
            overlay.draw(state, now)
            pixels = np.empty((180, 320, 4), dtype=np.uint8)
            gl.glReadPixels(0, 0, 320, 180, gl.GL_RGBA, gl.GL_UNSIGNED_BYTE, pixels)
            return pixels[:, :, :3].astype(int)

        state["active_overlay"] = "A"
        frame(0)
        frame(3)
        state["active_overlay"] = "B"
        frame(3)
        before = frame(3.25)
        state["active_overlay"] = "C"
        after = frame(3.25)
        assert np.max(np.abs(before - after)) <= 2
    finally:
        if overlay:
            overlay.close()
        context.close()


def test_cut_preserves_earlier_leave_clock(fake_gl, tmp_path):
    _, draws = fake_gl
    state = transition_state()
    state["overlays"]["B"]["animation"]["leave"] = "cut"
    overlay = Overlay(SimpleNamespace(size=(320, 180)), tmp_path)
    state["active_overlay"] = "A"
    overlay.draw(state, 0)
    overlay.draw(state, 3)
    state["active_overlay"] = "B"
    overlay.draw(state, 3)
    overlay.draw(state, 3.25)
    state["active_overlay"] = "C"
    draws.clear()
    overlay.draw(state, 3.25)
    assert len(draws) == 1 and draws[0][1] == 0.875
    assert overlay.frozen is None
    draws.clear()
    overlay.draw(state, 3.75)
    assert [opacity for _, opacity, _ in draws] == [0.625, 0.25]
    overlay.close()


@pytest.mark.parametrize("enter", ["fade", "slide"])
@pytest.mark.parametrize("logo", [False, True])
@pytest.mark.parametrize("blackout", [False, True])
def test_frozen_gl_sampling_and_blackout_parity(enter, logo, blackout, tmp_path):
    import os
    import numpy as np
    from visualz.gl import Context, api

    if not os.environ.get("DISPLAY"):
        pytest.skip("No desktop display")
    try:
        context = Context((320, 180), window=True)
    except RuntimeError as exc:
        pytest.skip(str(exc))
    overlay = None
    try:
        overlay = Overlay(context, tmp_path)
        state = transition_state()
        state["overlays"]["B"]["animation"].update(enter=enter, leave=enter)
        if logo:
            (tmp_path / "assets").mkdir()
            yy, xx = np.indices((512, 512))
            checker = np.where(
                ((xx // 5 + yy // 5) % 2)[:, :, None], [255, 0, 0, 255], [0, 255, 255, 255]
            ).astype("uint8")
            Image.fromarray(checker).save(tmp_path / "assets/checker.png")
            state["overlays"]["A"]["texts"] = []
            state["overlays"]["A"]["logo"] = dict(
                asset="assets/checker.png", size=310, corner="top-left", margin=3, opacity=0.9
            )

        def frame(now):
            gl = api()
            gl.glClearColor(0.1, 0.2, 0.3, 1)
            gl.glClear(gl.GL_COLOR_BUFFER_BIT)
            overlay.draw(state, now)
            pixels = np.empty((180, 320, 4), dtype=np.uint8)
            gl.glReadPixels(0, 0, 320, 180, gl.GL_RGBA, gl.GL_UNSIGNED_BYTE, pixels)
            assert int(gl.glGetIntegerv(gl.GL_FRAMEBUFFER_BINDING)) == 0
            return pixels[:, :, :3].astype(int)

        state["active_overlay"] = "A"
        frame(0)
        frame(3)
        state["active_overlay"] = "B"
        frame(3)
        if blackout:
            state["settings"]["blackout"].update(enabled=True, overlay=True, fade_seconds=2.014)
            frame(3)
        before = frame(4.007)
        if blackout:
            assert overlay.blackout == pytest.approx(0.5)
        state["active_overlay"] = "C"
        after = frame(4.007)
        assert np.max(np.abs(before - after)) <= 2
        # A further interruption samples an existing GL snapshot, with the same placement.
        before = frame(4.117)
        state["active_overlay"] = "B"
        after = frame(4.117)
        assert np.max(np.abs(before - after)) <= 2
    finally:
        if overlay:
            overlay.close()
        context.close()


@pytest.mark.parametrize("already_frozen", [False, True])
def test_mixed_cut_gl_preserves_prior_fade(tmp_path, already_frozen):
    import os
    import numpy as np
    from visualz.gl import Context, api

    if not os.environ.get("DISPLAY"):
        pytest.skip("No desktop display")
    try:
        context = Context((320, 180), window=True)
    except RuntimeError as exc:
        pytest.skip(str(exc))
    actual = reference = None
    try:
        actual, reference = Overlay(context, tmp_path), Overlay(context, tmp_path)
        states = [transition_state(), transition_state()]
        cut_id = "C" if already_frozen else "B"
        states[0]["overlays"][cut_id]["animation"]["leave"] = "cut"

        def frame(overlay, state, now):
            gl = api()
            gl.glClearColor(0.1, 0.2, 0.3, 1)
            gl.glClear(gl.GL_COLOR_BUFFER_BIT)
            overlay.draw(state, now)
            pixels = np.empty((180, 320, 4), dtype=np.uint8)
            gl.glReadPixels(0, 0, 320, 180, gl.GL_RGBA, gl.GL_UNSIGNED_BYTE, pixels)
            return pixels[:, :, :3]

        for overlay, state in zip((actual, reference), states):
            state["active_overlay"] = "A"
            frame(overlay, state, 0)
            frame(overlay, state, 3)
            state["active_overlay"] = "B" if already_frozen or overlay is actual else None
            frame(overlay, state, 3)
            frame(overlay, state, 3.25)
            if already_frozen:
                state["active_overlay"] = "C" if overlay is actual else None
                frame(overlay, state, 3.25)
                frame(overlay, state, 3.5)
            state["active_overlay"] = "A" if already_frozen else "C"
        for now in (3.5, 3.75) if already_frozen else (3.25, 3.75):
            observed = frame(actual, states[0], now)
            expected = frame(reference, states[1], now)
            assert np.array_equal(observed, expected)
    finally:
        for overlay in (actual, reference):
            if overlay:
                overlay.close()
        context.close()


def test_gpu_transition_surface_budget_and_target_restore(tmp_path, monkeypatch):
    import os
    from visualz.gl import Context, Framebuffer, api
    from visualz.overlay import composite

    if not os.environ.get("DISPLAY"):
        pytest.skip("No desktop display")
    try:
        context = Context((128, 128), window=True)
    except RuntimeError as exc:
        pytest.skip(str(exc))
    surfaces, peak = set(), [0]

    class TrackedFramebuffer(Framebuffer):
        def __init__(self, size):
            super().__init__(size)
            surfaces.add(self.id)
            peak[0] = max(peak[0], len(surfaces))

        def close(self):
            surfaces.remove(self.id)
            super().close()

    monkeypatch.setattr(composite, "Framebuffer", TrackedFramebuffer)
    output = overlay = None
    try:
        output = Framebuffer(context.size)
        output.bind()
        api().glViewport(1, 2, 120, 119)
        overlay = Overlay(context, tmp_path)
        state = transition_state()

        def frame(now):
            overlay.draw(state, now)
            assert int(api().glGetIntegerv(api().GL_FRAMEBUFFER_BINDING)) == output.id
            assert tuple(api().glGetIntegerv(api().GL_VIEWPORT)) == (1, 2, 120, 119)
            assert len(surfaces) <= 2

        assert len(surfaces) == 1
        state["active_overlay"] = "A"
        frame(0)
        frame(3)
        for index in range(20):
            state["active_overlay"] = ("B", "C", "A")[index % 3]
            frame(3 + index / 4)
        assert peak[0] <= 3
        state["active_overlay"] = None
        frame(8)
        frame(11)
        assert len(surfaces) == 1  # reusable live surface only
        overlay.close()
        overlay = None
        assert not surfaces
    finally:
        if overlay:
            overlay.close()
        if output:
            output.close()
        context.close()
