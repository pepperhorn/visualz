"""Fixed-image cues reject obsolete gallery crops and resized source textures."""

import os
import time
from threading import Event

import numpy as np
import pytest
from PIL import Image

from visualz.audio.analysis import neutral
from visualz.camera import Worker
from visualz.gl import Context, api
from visualz.render import Engine
from visualz.render.sources import fit_image
from visualz.state import Store


@pytest.mark.skipif(not os.environ.get("DISPLAY"), reason="requires GL display")
@pytest.mark.parametrize("gallery_fit", ["fill", "blurred-fill"])
def test_fixed_cue_and_resize_wait_for_matching_decode(tmp_path, monkeypatch, gallery_fit):
    size = (160, 96)
    context = Context(size, window=True)
    store = Store(tmp_path)
    engine = Engine(context, store, None, Worker(store))
    released, blocked = Event(), Event()
    released.set()
    load = engine.media._load

    def held_load(item, requested_size, fit, position):
        if not released.is_set():
            blocked.set()
            assert released.wait(5)
        return load(item, requested_size, fit, position)

    monkeypatch.setattr(engine.media, "_load", held_load)
    asset = "assets/wide.png"
    (tmp_path / "assets").mkdir(exist_ok=True)
    source = Image.new("RGB", (320, 80), "#00ff00")
    source.paste("#ff0000", (0, 0, 80, 80))
    source.paste("#0000ff", (240, 0, 320, 80))
    source.save(tmp_path / asset)
    blue = "assets/blue.png"
    Image.new("RGB", source.size, "#0000ff").save(tmp_path / blue)
    state = store.get()
    state["settings"].update(
        mode="gallery", picture_set="photos", hardware_profile="low", fade_seconds=0
    )
    state["settings"]["stage"].update(render_width=160, render_height=96)
    state["settings"]["look"].update(style="none", colour_depth="full", dither=False)
    state["picture_sets"]["photos"] = dict(
        id="photos",
        fit=gallery_fit,
        items=[dict(asset=asset, type="picture"), dict(asset=blue, type="picture")],
        trigger="manual",
        interval=10,
        order="sequential",
        transition="flow-warp",
        amount=0,
    )

    def draw(now=0):
        engine.draw(state, neutral(), now)
        result = np.empty((96, 160, 4), dtype=np.uint8)
        gl = api()
        gl.glReadPixels(0, 0, 160, 96, gl.GL_RGBA, gl.GL_UNSIGNED_BYTE, result)
        assert gl.glGetError() == 0
        return result[::-1].copy()

    def wait_until(test):
        deadline = time.monotonic() + 4
        while not test():
            assert time.monotonic() < deadline
            time.sleep(0.01)

    try:
        draw()
        wait_until(lambda: asset in engine.media.ready)
        gallery = draw()
        assert gallery[:, :, :3].any()
        old_texture = engine.textures[asset][1].id
        released.clear()
        state["live_scene"]["background"] = dict(type="image", asset=asset)
        assert not draw(1)[:, :, :3].any()
        assert blocked.wait(3)
        assert not draw(1)[:, :, :3].any()
        assert not api().glIsTexture(old_texture)
        assert engine.media.ready_for([dict(asset=asset, type="picture")], size, "fill") == {}
        released.set()
        wait_until(
            lambda: bool(engine.media.ready_for([dict(asset=asset, type="picture")], size, "fill"))
        )
        fixed = draw(2)
        if gallery_fit != "fill":
            assert not np.array_equal(fixed, gallery)
        assert (
            np.max(
                np.abs(fixed.astype(int) - np.asarray(fit_image(source, size, "fill")).astype(int))
            )
            <= 1
        )
        for width, height in ((80, 64), (96, 64), (128, 80), (160, 96)):
            blocked.clear()
            released.clear()
            old_texture = engine.textures[asset][1].id
            state["settings"]["stage"].update(render_width=width, render_height=height)
            assert not draw(3)[:, :, :3].any()
            assert blocked.wait(3)
            assert not engine.media._cache
            assert not api().glIsTexture(old_texture)
            assert not engine.textures
            assert not draw(3)[:, :, :3].any()
            released.set()
            requested = (width, height)
            wait_until(
                lambda: bool(
                    engine.media.ready_for([dict(asset=asset, type="picture")], requested, "fill")
                )
            )
            assert draw(4)[:, :, :3].any()
            assert engine.textures[asset][1].size == requested
            assert set(engine.media._cache) == {(asset, requested, "fill")}
        # Returning to the same gallery image re-decodes its original fit and preserves playback.
        state["live_scene"]["background"] = None
        draw(5)
        items = [dict(asset=asset, type="picture"), dict(asset=blue, type="picture")]
        wait_until(lambda: bool(engine.media.ready_for(items, size, gallery_fit)))
        assert np.array_equal(draw(6), gallery)
        assert set(engine.media._cache) == {(path, size, gallery_fit) for path in (asset, blue)}
        engine.next()
        draw(7)
        assert engine.gallery_index == 1
        wait_until(lambda: bool(engine.media.ready_for(items[::-1], size, gallery_fit)))
        draw(8)
        released.clear()
        blocked.clear()
        state["settings"]["stage"].update(render_width=80, render_height=64)
        draw(9)
        assert blocked.wait(3)
        assert engine.gallery_index == 1
        assert not engine.textures
        released.set()
        wait_until(lambda: bool(engine.media.ready_for(items[::-1], (80, 64), gallery_fit)))
        blue_frame = draw(10)
        assert engine.gallery_index == 1
        assert np.all(blue_frame[:, :, :3] == (0, 0, 255))
        assert set(engine.media._cache) == {(path, (80, 64), gallery_fit) for path in (asset, blue)}
    finally:
        released.set()
        engine.close()
        store.close()
        context.close()
