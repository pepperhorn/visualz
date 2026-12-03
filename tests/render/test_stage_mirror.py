"""Mirror scheduling, worker pressure, and final back-buffer readback."""

from io import BytesIO
import os
from threading import Event, get_ident
import time
from types import SimpleNamespace

from PIL import Image
import pytest

from visualz.render.mirror import NAME, SIZE, StageMirror, supported
from visualz.state.runtime import Runtime


class FakeReadback:
    def __init__(self):
        self.calls = 0
        self.closed = False

    def capture(self, size):
        self.calls += 1
        return b"\0\0\0\xff" * (SIZE[0] * SIZE[1])

    def close(self):
        self.closed = True


@pytest.fixture
def mirror(monkeypatch):
    now = [100.0]
    monkeypatch.setattr("visualz.state.runtime.time.monotonic", lambda: now[0])
    context = SimpleNamespace(size=(1920, 1080), swap=lambda: None)
    runtime = Runtime()
    reader = FakeReadback()
    mirror = StageMirror(context, runtime, readback=reader, clock=lambda: now[0])
    yield mirror, runtime, reader, now
    mirror.close()


def wait_for(predicate):
    deadline = time.perf_counter() + 2
    while not predicate():
        assert time.perf_counter() < deadline
        time.sleep(0.001)


def test_demand_rate_limit_expiry_and_resume(mirror):
    mirror, runtime, reader, now = mirror
    mirror.capture()
    assert reader.calls == 0
    assert runtime.image(NAME) is None  # Initial 404 must also start demand.
    mirror.capture()
    mirror.capture()
    assert reader.calls == 1
    now[0] += 0.49
    mirror.capture()
    assert reader.calls == 1
    now[0] += 0.01
    mirror.capture()
    assert reader.calls == 2
    now[0] += 10
    mirror.capture()
    assert reader.calls == 2
    runtime.image(NAME)
    mirror.capture()
    assert reader.calls == 3
    assert runtime._image_requests.keys() == {NAME}
    runtime.image("unknown")
    assert runtime._image_requests.keys() == {NAME}


def test_blackout_jpeg_metadata_and_worker_thread(mirror, monkeypatch):
    mirror, runtime, reader, now = mirror
    import visualz.render.mirror as module

    encode = module.jpeg
    threads = []

    def record(*args):
        threads.append(get_ident())
        return encode(*args)

    monkeypatch.setattr(module, "jpeg", record)
    runtime.image(NAME)
    mirror.capture()
    wait_for(lambda: runtime.status().get("images", {}).get(NAME, {}).get("seq") == 1)
    content, kind = runtime.image(NAME)
    image = Image.open(BytesIO(content))
    assert kind == "image/jpeg"
    assert image.size == SIZE
    assert max(hi for lo, hi in image.convert("RGB").getextrema()) <= 2
    metadata = runtime.status()["images"][NAME]
    assert (metadata["width"], metadata["height"]) == SIZE
    assert metadata["captured_at"] > 0
    assert metadata["capture_ms"] >= 0
    assert threads == [mirror.worker.ident]
    assert threads[0] != get_ident()
    now[0] += 0.5
    mirror.capture()
    wait_for(lambda: runtime.status()["images"][NAME]["seq"] == 2)


def test_stale_frame_is_replaced_without_waiting(mirror, monkeypatch):
    mirror, runtime, reader, now = mirror
    entered, release = Event(), Event()
    import visualz.render.mirror as module

    encode = module.jpeg

    def blocked(*args):
        entered.set()
        assert release.wait(2)
        return encode(*args)

    monkeypatch.setattr(module, "jpeg", blocked)
    runtime.image(NAME)
    try:
        mirror.capture()
        assert entered.wait(2)
        now[0] += 0.5
        mirror.capture()
        now[0] += 0.5
        mirror.capture()
        assert mirror.pending.qsize() == 1
        assert mirror.pending.queue[0][1]["seq"] == 3
    finally:
        release.set()
    wait_for(lambda: runtime.status().get("images", {}).get(NAME, {}).get("seq") == 3)


def test_fps_cap_swap_order_and_close(mirror):
    mirror, runtime, reader, now = mirror
    mirror.close()
    events = []
    context = SimpleNamespace(size=(1920, 1080), swap=lambda: events.append("swap"))
    reader.capture = lambda size: events.append("capture") or b"\0" * (SIZE[0] * SIZE[1] * 4)
    mirror = StageMirror(context, runtime, fps=100, readback=reader, clock=lambda: now[0])
    original = mirror.original_swap
    assert mirror.interval == 0.2
    runtime.image(NAME)
    context.swap()
    assert events == ["capture", "swap"]
    mirror.close()
    assert context.swap is original
    assert reader.closed
    assert runtime.image(NAME) is None


def test_failure_disables_capture_but_still_swaps(mirror):
    mirror, runtime, reader, now = mirror

    def fail(size):
        raise RuntimeError("readback unavailable")

    reader.capture = fail
    swaps = []
    mirror.original_swap = lambda: swaps.append(True)
    runtime.image(NAME)
    mirror.swap()
    assert swaps == [True]
    assert mirror.closed


def test_low_profile_is_disabled():
    assert not supported("low")


@pytest.mark.skipif(not os.environ.get("DISPLAY"), reason="requires GL display")
def test_real_final_output_and_capture_benchmark(capsys):
    """Exercise the actual 1080p back buffer; no full-size CPU readback."""
    from visualz.gl import Context, api

    context = Context((1920, 1080), window=True)
    mirror = None
    try:
        if not supported("high"):
            pytest.skip("GLES 3 blit unavailable")
        runtime = Runtime()
        mirror = StageMirror(context, runtime)
        gl = api()
        costs = []
        for index in range(12):
            # Base visual plus a top-half overlay, then full blackout.
            gl.glClearColor(1, 0, 0, 1)
            gl.glClear(gl.GL_COLOR_BUFFER_BIT)
            gl.glEnable(gl.GL_SCISSOR_TEST)
            gl.glScissor(0, 540, 1920, 540)
            gl.glClearColor(0, 1, 0, 1)
            gl.glClear(gl.GL_COLOR_BUFFER_BIT)
            gl.glDisable(gl.GL_SCISSOR_TEST)
            if index == 11:
                gl.glClearColor(0, 0, 0, 1)
                gl.glClear(gl.GL_COLOR_BUFFER_BIT)
            runtime.image(NAME)
            mirror.next_capture = 0
            context.swap()
            wait_for(lambda: runtime.status().get("images", {}).get(NAME, {}).get("seq") == index + 1)
            metadata = runtime.status()["images"][NAME]
            costs.append(metadata["capture_ms"])
            image = Image.open(BytesIO(runtime.image(NAME)[0])).convert("RGB")
            if index == 11:
                assert max(hi for lo, hi in image.getextrema()) <= 2
            else:
                assert image.getpixel((240, 30))[1] > 240
                assert image.getpixel((240, 240))[0] > 240
        import ctypes

        renderer = ctypes.cast(gl.glGetString(gl.GL_RENDERER), ctypes.c_char_p).value.decode()
        with capsys.disabled():
            print(f"\n1080p mirror capture_ms: first={costs[0]:.3f}, "
                  f"warm_mean={sum(costs[1:]) / 11:.3f}, warm_max={max(costs[1:]):.3f}; "
                  f"renderer={renderer}")
    finally:
        if mirror:
            mirror.close()
        context.close()
