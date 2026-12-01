import random
import subprocess
import time
from PIL import Image
from visualz.render.control import Cycle, successor
from visualz.render.sources import Sources, clip_position, fit_image
from visualz.state import Store


def test_cycle_uses_onsets_and_resets_on_configuration_change():
    clock = Cycle()
    config = dict(enabled=True, trigger="beats", interval=2)
    assert not clock.tick(config, 0, True)
    assert not clock.tick(config, 1, True)
    assert not clock.tick(config, 2, False)
    assert clock.tick(config, 3, True)
    assert not clock.tick(config, 4, True)
    config.update(trigger="seconds", interval=10)
    assert not clock.tick(config, 5, False)
    assert clock.tick(config, 15, False)
    assert successor(["a", "b"], "a") == "b"
    assert successor(["a", "b"], "a", True) == "b"
    assert successor(["a", "b"], "a", step=-1) == "b"


def test_clip_positions_and_image_fit():
    assert clip_position(3, 2, "loop") == 1
    assert clip_position(3, 2, "ping-pong") == 1
    assert clip_position(4, 2, "ping-pong") == 0
    assert 0 <= clip_position(4, 2, "beat-jump", True, rng=random.Random(1)) <= 2
    assert clip_position(4, 2, "beat-jump", False, previous=1) == 1
    image = Image.new("RGB", (100, 50), "red")
    assert fit_image(image, (50, 50), "fill").size == (50, 50)
    assert fit_image(image, (50, 50), "blurred-fill").size == (50, 50)


def test_source_worker_prepares_images_and_real_clip(tmp_path, monkeypatch):
    store = Store(tmp_path)
    directory = tmp_path / "assets" / "test"
    directory.mkdir(parents=True)
    for name in ("red", "blue"):
        Image.new("RGB", (64, 48), name).save(directory / (name + ".png"))
    clip = directory / "clip.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=size=64x48:rate=15",
            "-t",
            "1",
            "-threads",
            "1",
            "-c:v",
            "mpeg4",
            str(clip),
        ],
        check=True,
    )
    sources = Sources(store, None)
    try:
        items = [
            dict(asset="assets/test/red.png", type="picture"),
            dict(asset="assets/test/clip.mp4", type="clip"),
        ]
        sources.request(items, (32, 24), "fill", {})
        deadline = time.monotonic() + 5
        while len(sources.ready) != 2 and time.monotonic() < deadline:
            time.sleep(0.01)
        assert len(sources.ready) == 2
        assert sources.durations[items[1]["asset"]] == 1
        first = sources.ready[items[1]["asset"]][1].tobytes()
        sources.request(items, (32, 24), "fill", {items[1]["asset"]: 0.5})
        deadline = time.monotonic() + 3
        while (
            sources.ready[items[1]["asset"]][1].tobytes() == first and time.monotonic() < deadline
        ):
            time.sleep(0.01)
        assert sources.ready[items[1]["asset"]][1].tobytes() != first
        from threading import Event

        decoder = sources._decoder
        released = Event()
        close_decoder = sources._close_decoder

        def close_and_signal():
            close_decoder()
            released.set()

        monkeypatch.setattr(sources, "_close_decoder", close_and_signal)
        sources.request([items[0]], (32, 24), "fill", {})
        assert released.wait(2)
        assert decoder.poll() is not None
        assert sources._decoder is None
        assert sources._thread.is_alive()
    finally:
        sources.close()
        store.close()
    assert sources._decoder is None
    assert not sources._thread.is_alive()
