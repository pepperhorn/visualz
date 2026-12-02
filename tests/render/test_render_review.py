import os
from threading import Event
import numpy as np
from PIL import Image
import pytest
from visualz.audio.analysis import neutral
from visualz.camera import Worker
from visualz.gl import Context, api
from visualz.render import Engine
from visualz.render.sources import Sources
from visualz.state import Store


def picture_set(items):
    return dict(
        id="test",
        name="Test",
        items=items,
        order="shuffle",
        fit="fill",
        transition="flow-warp",
        trigger="seconds",
        interval=1,
        amount=0.0,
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


class ReadySources:
    def __init__(self):
        self.ready, self.durations, self.requests = {}, {}, []
        self.failed = (-1, {})
        self.generation = 1
        self.wanted = None

    def ready_for(self, items, size, fit):
        return self.ready

    def request(self, items, size, fit, positions):
        self.requests.append((items, positions))
        wanted = Sources.request_key(items, size, fit)
        if self.wanted is not None and wanted != self.wanted:
            self.generation += 1
        self.wanted = wanted
        return self.generation

    def request_failed(self, generation, items, size, fit):
        failed_generation, failures = self.failed
        return (
            generation == self.generation == failed_generation
            and self.wanted == Sources.request_key(items, size, fit)
            and items[0]["asset"] in failures
        )

    def close(self):
        pass


@pytest.fixture
def stage(tmp_path):
    if not os.environ.get("DISPLAY"):
        pytest.skip("requires GL display")
    context = Context((96, 64), window=True)
    store = Store(tmp_path)
    engine = Engine(context, store, None, Worker(store))
    engine.media.close()
    engine.media = ReadySources()
    state = store.get()
    state["settings"].update(mode="gallery", picture_set="test", fade_seconds=1.0)
    state["settings"]["stage"].update(render_width=96, render_height=64)
    state["settings"]["look"].update(style="none", colour_depth="full")
    try:
        yield engine, state, store
    finally:
        engine.close()
        store.close()
        context.close()


def pixels(engine, state, now, audio=None):
    engine.draw(state, audio or neutral(), now)
    data = np.empty((64, 96, 4), dtype=np.uint8)
    api().glReadPixels(0, 0, 96, 64, api().GL_RGBA, api().GL_UNSIGNED_BYTE, data)
    return data


def test_store_valid_repeated_assets_shuffle_by_slot(stage):
    engine, state, store = stage
    path = "assets/test/image.png"
    ps = picture_set([dict(asset=path, type="picture")] * 2)
    store.patch({"picture_sets": {"test": ps}})
    state["picture_sets"]["test"] = store.get()["picture_sets"]["test"]
    engine.media.ready[path] = (1.0, Image.new("RGBA", (96, 64), "red"))
    pixels(engine, state, 0.0)
    pixels(engine, state, 0.1)
    pixels(engine, state, 1.2)
    assert engine.gallery_index == 1
    pixels(engine, state, 1.3)
    pixels(engine, state, 2.4)
    assert engine.gallery_index == 0


def test_delayed_second_clip_freezes_output_then_starts_full_fade(stage):
    engine, state, _ = stage
    a, b = "assets/test/a.mp4", "assets/test/b.mp4"
    ps = picture_set([dict(asset=a, type="clip"), dict(asset=b, type="clip")])
    ps.update(trigger="manual", order="sequential")
    state["picture_sets"]["test"] = ps
    engine.media.ready[a] = (1.0, Image.new("RGBA", (96, 64), "red"))
    pixels(engine, state, 0.0)
    outgoing = pixels(engine, state, 1.1)
    assert outgoing[:, :, 0].mean() > 240
    engine.next()
    for now in (1.2, 2.5, 5.0):
        np.testing.assert_array_equal(pixels(engine, state, now), outgoing)
        assert engine.gallery_waiting
    engine.media.ready = {b: (2.0, Image.new("RGBA", (96, 64), "blue"))}
    arrived = pixels(engine, state, 6.0)
    assert not engine.gallery_waiting
    assert engine.gallery_changed == 6.0
    np.testing.assert_array_equal(arrived, outgoing)
    halfway = pixels(engine, state, 6.5)
    assert halfway[:, :, 0].mean() > 100 and halfway[:, :, 2].mean() > 100
    final = pixels(engine, state, 7.1)
    assert final[:, :, 2].mean() > 240


def test_sources_only_serviced_while_active_or_fading_and_clear_on_removal(stage):
    engine, state, _ = stage
    path = "assets/test/a.mp4"
    ps = picture_set([dict(asset=path, type="clip")])
    ps.update(trigger="manual")
    state["picture_sets"]["test"] = ps
    engine.media.ready[path] = (1.0, Image.new("RGBA", (96, 64), "red"))
    pixels(engine, state, 0.0)
    assert engine.media.requests[-1][0]
    state["settings"]["mode"] = "plasma"
    pixels(engine, state, 0.1)
    assert engine.media.requests[-1][0]  # The outgoing mode still consumes the source.
    pixels(engine, state, 1.2)
    assert engine.media.requests[-1][0] == []
    assert not engine.textures
    state["settings"]["mode"] = "gallery"
    pixels(engine, state, 2.0)
    state["picture_sets"].clear()
    pixels(engine, state, 2.1)
    assert engine.media.requests[-1][0] == []
    assert not engine.textures


def test_durable_onsets_drive_mode_gallery_and_clip_jump(stage, monkeypatch):
    engine, state, _ = stage
    path = "assets/test/a.mp4"
    ps = picture_set(
        [
            dict(asset=path, type="clip", playback="beat-jump"),
            dict(asset=path, type="clip", playback="beat-jump"),
        ]
    )
    ps.update(trigger="beats", order="sequential")
    state["picture_sets"]["test"] = ps
    state["settings"]["auto_cycle"].update(
        enabled=True, trigger="beats", interval=1, modes=["gallery", "plasma"]
    )
    engine.media.ready[path] = (1.0, Image.new("RGBA", (96, 64), "red"))
    patches = []
    monkeypatch.setattr(engine.store, "submit", patches.append)
    jumps = []
    monkeypatch.setattr(engine.rng, "uniform", lambda lo, hi: jumps.append(True) or 5.0)
    pixels(engine, state, 0.0, neutral())
    pixels(engine, state, 0.02, neutral())  # Establish gallery's baseline after source readiness.
    pixels(engine, state, 0.066, neutral(1))  # Boolean false; the onset fell between frames.
    assert patches == [{"settings": {"mode": "plasma"}}]
    assert engine.gallery_index == 1
    assert jumps
    count = len(jumps)
    pixels(engine, state, 0.1, neutral(1))
    assert len(jumps) == count
    assert len(patches) == 1


def test_unchanged_camera_photo_is_fitted_once(tmp_path, monkeypatch):
    store = Store(tmp_path)
    sources = Sources(store, None)
    try:
        item = dict(asset="photo-id", type="camera", image=Image.new("RGB", (64, 48), "red"))
        first = sources._load(item, (32, 24), "fill", 0.0)

        def unexpected(*args, **kwargs):
            pytest.fail("unchanged camera photo fitted again")

        monkeypatch.setattr("visualz.render.sources.fit_image", unexpected)
        assert sources._load(item, (32, 24), "fill", 0.0) is first
    finally:
        sources.close()
        store.close()


def test_worker_releases_decoder_for_still_empty_and_superseded_requests(tmp_path, monkeypatch):
    store = Store(tmp_path)
    sources = Sources(store, None)
    completed, released, loading, proceed = Event(), Event(), Event(), Event()
    image = Image.new("RGBA", (32, 24), "red")

    class Decoder:
        def kill(self):
            pass

        def communicate(self):
            released.set()

    def load(item, *args):
        if item["type"] == "clip":
            sources._decoder = Decoder()
            sources._decode_key = (item["asset"], (32, 24), "fill")
            loading.set()
            assert proceed.wait(2)
        else:
            completed.set()
        return image

    monkeypatch.setattr(sources, "_load", load)
    try:
        sources.request([dict(asset="clip", type="clip")], (32, 24), "fill", {})
        assert loading.wait(2)
        sources.request([dict(asset="still", type="picture")], (32, 24), "fill", {})
        proceed.set()
        assert completed.wait(2)
        assert released.wait(2)
        assert sources._decoder is None
        assert "clip" not in sources.ready
        # An empty request must release a previously idle decoder as well.
        released.clear()
        with sources._condition:
            sources._decoder = Decoder()
            sources._decode_key = ("old", (32, 24), "fill")
        sources.request([], (32, 24), "fill", {})
        assert released.wait(2)
    finally:
        proceed.set()
        sources.close()
        store.close()


@pytest.mark.parametrize("trigger", ["seconds", "beats"])
def test_real_corrupt_clip_is_skipped_by_automatic_gallery(stage, tmp_path, trigger):
    engine, state, store = stage
    directory = tmp_path / "assets" / "test"
    directory.mkdir(parents=True)
    Image.new("RGB", (32, 24), "red").save(directory / "red.png")
    Image.new("RGB", (32, 24), "green").save(directory / "green.png")
    (directory / "broken.mp4").write_bytes(b"not a video")
    red, bad, green = ("assets/test/" + name for name in ("red.png", "broken.mp4", "green.png"))
    ps = picture_set(
        [
            dict(asset=red, type="picture"),
            dict(asset=bad, type="clip"),
            dict(asset=green, type="picture"),
        ]
    )
    ps.update(trigger=trigger, order="sequential")
    state["settings"]["fade_seconds"] = 0.2
    store.patch({"settings": state["settings"], "picture_sets": {"test": ps}})
    state = store.get()
    engine.media = Sources(store, None)

    def wait_for(predicate):
        with engine.media._condition:
            assert engine.media._condition.wait_for(predicate, timeout=3)

    pixels(engine, state, 0.0)
    wait_for(lambda: red in engine.media.ready)
    pixels(engine, state, 0.1)
    held = pixels(engine, state, 0.5)
    assert held[:, :, 0].mean() > 240
    pixels(engine, state, 1.2, neutral(1))
    assert engine.gallery_index == 1
    wait_for(lambda: bad in engine.media.failed[1] and green in engine.media.ready)
    np.testing.assert_array_equal(pixels(engine, state, 1.3, neutral(1)), held)
    pixels(engine, state, 1.4, neutral(1))
    assert engine.gallery_index == 2
    assert not engine.gallery_waiting
    visible = pixels(engine, state, 1.7, neutral(1))
    assert visible[:, :, 1].mean() > 120
    assert visible[:, :, 0].mean() < 5
    assert engine.media._thread.is_alive()


def test_stale_failure_generation_does_not_skip_waiting_source(stage):
    engine, state, _ = stage
    path = "assets/test/slow.mp4"
    state["picture_sets"]["test"] = picture_set([dict(asset=path, type="clip")])
    engine.media.generation = 2
    engine.media.failed = (1, {path: "previous request failed"})
    pixels(engine, state, 0.0)
    pixels(engine, state, 5.0)
    assert engine.gallery_waiting
    assert engine.manual == 0


def test_queued_skip_keeps_clip_if_same_decode_request_recovers(stage):
    engine, state, _ = stage
    clip, following = "assets/test/retry.mp4", "assets/test/next.png"
    state["picture_sets"]["test"] = picture_set(
        [dict(asset=clip, type="clip"), dict(asset=following, type="picture")]
    )
    engine.media.failed = (1, {clip: "first decode failed"})
    pixels(engine, state, 0.0)
    assert engine.recovery is not None

    engine.media.ready[clip] = (1.0, Image.new("RGBA", (96, 64), "red"))
    engine.media.failed = (1, {})
    pixels(engine, state, 0.1)
    assert engine.gallery_index == 0
    assert not engine.gallery_waiting
    assert engine.recovery is None


def test_duplicate_clip_uses_current_slot_settings_in_both_directions(stage, monkeypatch):
    engine, state, store = stage
    path = "assets/test/shared.mp4"
    ps = picture_set(
        [
            dict(asset=path, type="clip", playback="loop", audio_speed=False),
            dict(asset=path, type="clip", playback="beat-jump", audio_speed=True),
        ]
    )
    ps.update(trigger="manual", order="sequential")
    store.patch({"picture_sets": {"test": ps}})
    state["picture_sets"]["test"] = store.get()["picture_sets"]["test"]
    state["settings"]["fade_seconds"] = 0
    engine.media.ready[path] = (1.0, Image.new("RGBA", (96, 64), "red"))
    engine.media.durations[path] = 60.0
    jumps = []
    monkeypatch.setattr(engine.rng, "uniform", lambda *args: jumps.append(True) or 38.37)
    pixels(engine, state, 0.0)
    pixels(engine, state, 0.1, dict(neutral(1), level=1.0))
    items, positions = engine.media.requests[-1]
    assert items[0]["playback"] == "loop"
    assert positions[path] == pytest.approx(0.1)
    assert not jumps
    engine.next()
    pixels(engine, state, 0.2, dict(neutral(2), level=1.0))
    assert engine.gallery_index == 1
    items, positions = engine.media.requests[-1]
    assert items[0]["playback"] == "beat-jump"
    assert positions[path] == pytest.approx(38.37)
    assert len(jumps) == 1
    pixels(engine, state, 0.3, dict(neutral(2), level=1.0))
    assert engine.media.requests[-1][1][path] == pytest.approx(38.52)
    engine.prev()
    pixels(engine, state, 0.4, dict(neutral(3), level=1.0))
    assert engine.gallery_index == 0
    assert engine.media.requests[-1][1][path] == 0.0
    assert len(jumps) == 1


def test_queued_corrupt_skip_cannot_advance_new_manual_gallery(stage, tmp_path):
    engine, state, store = stage
    directory = tmp_path / "assets" / "test"
    directory.mkdir(parents=True)
    for colour in ("red", "green", "blue", "yellow"):
        Image.new("RGB", (32, 24), colour).save(directory / (colour + ".png"))
    (directory / "broken.mp4").write_bytes(b"corrupt clip")
    paths = {name: "assets/test/" + name + ".png" for name in ("red", "green", "blue", "yellow")}
    bad = "assets/test/broken.mp4"
    automatic = picture_set(
        [
            dict(asset=paths["red"], type="picture"),
            dict(asset=bad, type="clip"),
            dict(asset=paths["green"], type="picture"),
        ]
    )
    automatic.update(order="sequential")
    manual = picture_set([dict(asset=paths[name], type="picture") for name in ("blue", "yellow")])
    manual.update(id="manual", trigger="manual", order="sequential")
    state["settings"]["fade_seconds"] = 0.2
    store.patch(
        {"settings": state["settings"], "picture_sets": {"test": automatic, "manual": manual}}
    )
    state = store.get()
    engine.media = Sources(store, None)

    def wait_for(predicate):
        with engine.media._condition:
            assert engine.media._condition.wait_for(predicate, timeout=3)

    pixels(engine, state, 0.0)
    wait_for(lambda: paths["red"] in engine.media.ready)
    pixels(engine, state, 0.1)
    pixels(engine, state, 0.5)
    pixels(engine, state, 1.2)
    assert engine.gallery_index == 1
    wait_for(lambda: bad in engine.media.failed[1] and paths["green"] in engine.media.ready)
    pixels(engine, state, 1.3)
    assert engine.recovery is not None
    assert engine.manual == 0
    store.patch({"settings": {"picture_set": "manual"}})
    state = store.get()
    pixels(engine, state, 1.4)
    assert engine.gallery_index == 0
    assert engine.recovery is None
    wait_for(lambda: paths["blue"] in engine.media.ready)
    pixels(engine, state, 1.5)
    visible = pixels(engine, state, 1.8)
    assert engine.gallery_index == 0
    assert visible[:, :, 2].mean() > 240
    assert visible[:, :, :2].mean() < 5


@pytest.mark.parametrize("change", ["trigger", "fit", "slot"])
def test_pending_recovery_is_revalidated_before_advance(stage, change):
    engine, state, _ = stage
    bad = "assets/test/broken.mp4"
    ps = picture_set(
        [dict(asset=bad, type="clip"), dict(asset="assets/test/next.png", type="picture")]
    )
    ps["order"] = "sequential"
    state["picture_sets"]["test"] = ps
    engine.media.failed = (1, {bad: "corrupt"})
    pixels(engine, state, 0.0)
    assert engine.recovery is not None
    if change == "trigger":
        ps["trigger"] = "manual"
    elif change == "fit":
        ps["fit"] = "blurred-fill"
    else:
        ps["items"][0] = dict(asset="assets/test/replacement.png", type="picture")
    pixels(engine, state, 0.1)
    assert engine.gallery_index == 0
    assert engine.manual == 0
    assert engine.recovery is None


@pytest.mark.parametrize("playback", ["loop", "ping-pong"])
def test_audio_speed_integrates_frame_delta_after_long_hold(stage, playback):
    engine, state, store = stage
    path = "assets/test/shared.mp4"
    ps = picture_set(
        [
            dict(asset=path, type="clip", playback=playback, audio_speed=True),
            dict(asset=path, type="clip", playback="beat-jump", audio_speed=False),
        ]
    )
    ps.update(trigger="manual", order="sequential")
    store.patch({"picture_sets": {"test": ps}})
    state["picture_sets"]["test"] = store.get()["picture_sets"]["test"]
    engine.media.durations[path] = 60.0
    engine.media.ready[path] = (1.0, Image.new("RGBA", (96, 64), "red"))
    pixels(engine, state, 0.0, dict(neutral(), level=0.0))
    pixels(engine, state, 20.0, dict(neutral(), level=0.0))
    before = engine.media.requests[-1][1][path]
    assert before == pytest.approx(10.0)
    pixels(engine, state, 20.0 + 1 / 30, dict(neutral(), level=1.0))
    after = engine.media.requests[-1][1][path]
    assert after - before == pytest.approx(0.05)
    assert after == pytest.approx(10.05)


def test_audio_speed_retains_ping_pong_reverse_direction(stage):
    engine, state, _ = stage
    path = "assets/test/ping.mp4"
    ps = picture_set([dict(asset=path, type="clip", playback="ping-pong", audio_speed=True)])
    ps.update(trigger="manual")
    state["picture_sets"]["test"] = ps
    engine.media.durations[path] = 60.0
    engine.media.ready[path] = (1.0, Image.new("RGBA", (96, 64), "red"))
    pixels(engine, state, 0.0, dict(neutral(), level=0.0))
    pixels(engine, state, 140.0, dict(neutral(), level=0.0))
    before = engine.media.requests[-1][1][path]
    assert before == pytest.approx(50.0)
    pixels(engine, state, 140.0 + 1 / 30, dict(neutral(), level=1.0))
    after = engine.media.requests[-1][1][path]
    assert after == pytest.approx(49.95)
    assert before - after == pytest.approx(0.05)
