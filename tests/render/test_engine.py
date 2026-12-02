import os
import numpy as np
import pytest
from visualz.audio.analysis import neutral
from visualz.camera import Worker
from visualz.gl import Context, api
from visualz.render import Engine
from visualz.schema import defaults
from visualz.state import Store


@pytest.mark.skipif(not os.environ.get("DISPLAY"), reason="requires GL display")
def test_modes_and_looks(tmp_path):
    context = Context((160, 96), window=True)
    store = Store(tmp_path)
    engine = Engine(context, store, None, Worker(store))
    try:
        state = defaults()
        state["settings"]["stage"].update(render_width=80, render_height=64)
        state["settings"]["look"].update(style="none", colour_depth="full")
        state["settings"]["fade_seconds"] = 0
        images = []
        for index, name in enumerate(engine.programs):
            state["settings"]["mode"] = name
            engine.draw(state, neutral(), index * 2.0)
            gl = api()
            pixels = np.empty((96, 160, 4), dtype=np.uint8)
            gl.glReadPixels(0, 0, 160, 96, gl.GL_RGBA, gl.GL_UNSIGNED_BYTE, pixels)
            assert pixels[:, :, :3].std() > 2, name
            images.append(pixels.copy())
            engine.draw(state, neutral(), index * 2.0 + 0.5)
            gl.glReadPixels(0, 0, 160, 96, gl.GL_RGBA, gl.GL_UNSIGNED_BYTE, pixels)
            assert np.any(pixels != images[-1]), name
            reactive = dict(
                neutral(),
                level=0.8,
                bass=0.8,
                mid=0.8,
                treble=0.8,
                beat=True,
                beat_sequence=index + 1,
                waveform_left=tuple(np.sin(np.linspace(0, 6.28, 256))),
                waveform_right=tuple(np.cos(np.linspace(0, 12.56, 256))),
            )
            before = pixels.copy()
            engine.draw(state, reactive, index * 2.0 + 0.5)
            gl.glReadPixels(0, 0, 160, 96, gl.GL_RGBA, gl.GL_UNSIGNED_BYTE, pixels)
            assert np.any(pixels != before), name
        original_modes = {
            "plasma",
            "pixel-eye",
            "kaleido",
            "prism",
            "liquid",
            "opart",
            "chromascope",
            "gallery",
        }
        added_modes = {"spectrum-grid", "oscilloscope", "star-tunnel", "ribbons", "beat-mosaic"}
        assert set(engine.programs) == original_modes | added_modes
        assert len({image.tobytes() for image in images[:8]}) == 8
        assert len({image.tobytes() for image in images}) == 13
        for style in ("pixel", "none", "halftone"):
            for ink in ("mono", "duotone", "cmyk"):
                for shape in ("dot", "line", "diamond"):
                    state["settings"]["look"]["style"] = style
                    state["settings"]["look"]["halftone"].update(style=ink, shape=shape)
                    engine.draw(state, neutral(), 30.0)
                    assert api().glGetError() == 0
    finally:
        engine.close()
        store.close()
        context.close()


@pytest.mark.skipif(not os.environ.get("DISPLAY"), reason="requires GL display")
def test_gallery_prefetch_transitions_looks_and_blackout(tmp_path):
    import time
    from PIL import Image

    context = Context((160, 96), window=True)
    store = Store(tmp_path)
    engine = Engine(context, store, None, Worker(store))
    state = defaults()
    directory = tmp_path / "assets" / "set"
    directory.mkdir(parents=True)
    for name in ("red", "blue", "green"):
        Image.new("RGB", (32, 32), name).save(directory / (name + ".png"))
    state["settings"].update(mode="gallery", picture_set="photos", fade_seconds=1.0)
    state["settings"]["stage"].update(render_width=80, render_height=64)
    state["settings"]["look"].update(style="none", colour_depth="full")
    state["picture_sets"]["photos"] = dict(
        id="photos",
        name="Photos",
        items=[
            dict(asset=f"assets/set/{name}.png", type="picture")
            for name in ("red", "blue", "green")
        ],
        order="sequential",
        fit="fill",
        transition="flow-warp",
        trigger="manual",
        interval=10,
        amount=0.0,
        camera=dict(enabled=False),
    )

    def draw(now):
        engine.draw(state, neutral(), now)
        pixels = np.empty((96, 160, 4), dtype=np.uint8)
        api().glReadPixels(0, 0, 160, 96, api().GL_RGBA, api().GL_UNSIGNED_BYTE, pixels)
        return pixels

    try:
        draw(0.0)
        deadline = time.monotonic() + 3
        while len(engine.media.ready) < 2 and time.monotonic() < deadline:
            time.sleep(0.01)
        draw(2.0)
        clean = draw(3.1)
        assert clean[:, :, 0].mean() > 240
        assert clean[:, :, 1:3].mean() < 5
        assert len(engine.textures) == 2
        engine.next()
        mixed = draw(3.2)
        assert engine.gallery_index == 1
        final = draw(4.3)
        assert final[:, :, 2].mean() > 240
        assert not np.array_equal(mixed, final)
        state["settings"]["look"].update(style="halftone")
        half = draw(5.0)
        assert not np.array_equal(half, final)
        state["settings"]["blackout"].update(enabled=True, fade_seconds=0.0)
        assert draw(6.0)[:, :, :3].max() == 0
    finally:
        engine.close()
        store.close()
        context.close()
