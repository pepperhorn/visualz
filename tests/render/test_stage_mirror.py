"""Mirror scheduling, worker pressure, and final back-buffer readback."""

from io import BytesIO
import logging
import os
from threading import Event, Thread, get_ident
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

    def downscale(self, size):
        self.calls += 1

    def read(self):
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
    mirror.worker.join(timeout=2)
    assert not mirror.worker.is_alive()


def wait_for(predicate):
    deadline = time.perf_counter() + 2
    while not predicate():
        assert time.perf_counter() < deadline
        time.sleep(0.001)


def test_demand_rate_limit_expiry_and_resume(mirror):
    mirror, runtime, reader, now = mirror
    mirror.swap()
    assert reader.calls == 0
    assert runtime.image(NAME) is None  # Initial 404 must also start demand.
    mirror.swap()
    mirror.swap()
    assert reader.calls == 1
    now[0] += 0.49
    mirror.swap()
    assert reader.calls == 1
    now[0] += 0.01
    mirror.swap()
    assert reader.calls == 2
    now[0] += 10
    mirror.swap()
    assert reader.calls == 2
    runtime.image(NAME)
    mirror.swap()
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
    mirror.swap()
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
    mirror.swap()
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
        mirror.swap()
        assert entered.wait(2)
        now[0] += 0.5
        mirror.swap()
        now[0] += 0.5
        mirror.swap()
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
    reader.downscale = lambda size: events.append("downscale")
    reader.read = lambda: events.append("read") or b"\0" * (SIZE[0] * SIZE[1] * 4)
    mirror = StageMirror(context, runtime, fps=100, readback=reader, clock=lambda: now[0])
    original = mirror.original_swap
    assert mirror.interval == 0.2
    runtime.image(NAME)
    context.swap()
    assert events == ["downscale", "swap", "read"]
    mirror.close()
    assert context.swap is original
    assert reader.closed
    mirror.worker.join(timeout=2)
    assert runtime.image(NAME) is None


@pytest.mark.parametrize("phase", ["downscale", "read"])
def test_failure_never_joins_or_retries(mirror, monkeypatch, caplog, phase):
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
        mirror.swap()
        assert entered.wait(2)

        def fail(*args):
            raise RuntimeError("readback unavailable")

        monkeypatch.setattr(reader, phase, fail)
        monkeypatch.setattr(mirror.worker, "join", lambda **kw: pytest.fail("render-thread join"))
        swaps = []
        mirror.original_swap = lambda: swaps.append(True)
        now[0] += 0.5
        started = time.perf_counter()
        mirror.context.swap()
        assert time.perf_counter() - started < 0.1
        assert swaps == [True]
        assert mirror.closed
        mirror.context.swap()
        assert swaps == [True, True]
    finally:
        release.set()
        monkeypatch.undo()
    wait_for(lambda: not mirror.worker.is_alive())
    assert caplog.text.count("Stage mirror disabled after capture failure") == 1
    assert runtime.image(NAME) is None


def test_blocked_publisher_cannot_resurrect_image_after_close(mirror, monkeypatch):
    mirror, runtime, reader, now = mirror
    entered, release = Event(), Event()
    publish = runtime.publish_image
    visible_after_publication = []

    def blocked(name, content, *args, **kwargs):
        if content is not None:
            entered.set()
            assert release.wait(2)
        publish(name, content, *args, **kwargs)
        if content is not None:
            visible_after_publication.append(runtime.image(NAME))

    monkeypatch.setattr(runtime, "publish_image", blocked)
    runtime.image(NAME)
    try:
        mirror.swap()
        assert entered.wait(2)  # Worker already passed its closed check.
        started = time.perf_counter()
        mirror.close()
        assert time.perf_counter() - started < 0.1
        assert runtime.image(NAME) is None
        release.set()
        wait_for(lambda: not mirror.worker.is_alive())
        assert runtime.image(NAME) is None
        assert NAME not in runtime.status().get("images", {})
        assert visible_after_publication == [None]
    finally:
        release.set()


@pytest.mark.parametrize("teardown", ["close", "failure"])
def test_retirement_after_in_lock_guard_hides_image_and_metadata(mirror, monkeypatch, teardown):
    mirror, runtime, reader, now = mirror
    guarded, resume, committed, finish, closed = (Event() for _ in range(5))

    class PausingMetadata(dict):
        def copy(self):
            # Runtime calls this inside its lock, immediately after the generation guard.
            guarded.set()
            assert resume.wait(2)
            return super().copy()

    runtime._status["images"] = PausingMetadata()
    publish = runtime.publish_image

    def paused_after_commit(name, content, *args, **kwargs):
        publish(name, content, *args, **kwargs)
        if content is not None:
            committed.set()
            assert finish.wait(2)  # Keep final worker cleanup from masking a late write.

    monkeypatch.setattr(runtime, "publish_image", paused_after_commit)
    runtime.image(NAME)
    closer = None
    try:
        mirror.swap()
        assert guarded.wait(2)
        if teardown == "close":
            def close():
                mirror.close()
                closed.set()

            closer = Thread(target=close)
            closer.start()
            wait_for(lambda: mirror.closed)
            assert not closed.is_set()  # Close serializes with the in-flight publication.
        else:
            def fail(size):
                raise RuntimeError("downscale failed")

            reader.downscale = fail
            now[0] += 0.5
            started = time.perf_counter()
            mirror.swap()
            assert time.perf_counter() - started < 0.1
            assert mirror.closed
        resume.set()
        assert committed.wait(2)
        if closer:
            assert closed.wait(2)
        else:
            assert runtime._images.get(NAME) is not None  # Late bytes really were assigned.
        assert runtime.image(NAME) is None
        assert NAME not in runtime.status().get("images", {})
    finally:
        resume.set()
        finish.set()
        if closer:
            closer.join(timeout=2)


@pytest.mark.parametrize("phase", ["downscale", "read"])
def test_blocked_logging_handler_cannot_delay_presentation(mirror, phase):
    mirror, runtime, reader, now = mirror
    entered, release, presented = Event(), Event(), Event()
    logging_threads = []

    class BlockingHandler(logging.Handler):
        def emit(self, record):
            logging_threads.append(get_ident())
            assert presented.is_set()
            entered.set()
            assert release.wait(2)

    def fail(*args):
        raise RuntimeError("GPU capture failed")

    handler = BlockingHandler()
    logging.getLogger().addHandler(handler)
    setattr(reader, phase, fail)
    mirror.original_swap = presented.set
    runtime.image(NAME)
    try:
        started = time.perf_counter()
        mirror.swap()
        assert time.perf_counter() - started < 0.1
        assert presented.is_set()
        assert entered.wait(2)
        assert logging_threads == [mirror.worker.ident]
        mirror.context.swap()
        assert logging_threads == [mirror.worker.ident]
    finally:
        release.set()
        mirror.worker.join(timeout=2)
        logging.getLogger().removeHandler(handler)


def test_offscreen_context_skips_all_mirror_setup(monkeypatch):
    import visualz.render.mirror as module

    def unexpected(*args, **kwargs):
        pytest.fail("Offscreen preview must not probe GL or allocate mirror resources")

    monkeypatch.setattr(module, "supported", unexpected)
    monkeypatch.setattr(module, "Readback", unexpected)
    assert module.attach(SimpleNamespace(size=SIZE), Runtime(), "high") is None
    with pytest.raises(AttributeError):
        module.StageMirror(SimpleNamespace(size=SIZE), Runtime())


def test_worker_start_failure_leaves_swap_and_releases_readback(monkeypatch):
    import visualz.render.mirror as module

    swaps = []
    context = SimpleNamespace(size=SIZE, swap=lambda: swaps.append(True))
    original_swap = context.swap
    runtime = Runtime()
    reader = FakeReadback()
    monkeypatch.setattr(module, "supported", lambda profile: True)
    monkeypatch.setattr(module, "Readback", lambda *args: reader)

    def fail_start(worker):
        assert context.swap is original_swap
        raise RuntimeError("cannot start thread")

    monkeypatch.setattr(module.Thread, "start", fail_start)
    assert module.attach(context, runtime, "high") is None
    assert context.swap is original_swap
    assert reader.closed
    demand = runtime._image_requests[NAME]
    assert demand.closed and demand.retiring
    assert "cannot start thread" in runtime.status()["stage"]["mirror_error"]
    assert runtime.image(NAME) is None
    assert NAME not in runtime.status().get("images", {})
    context.swap()
    assert swaps == [True]
    assert reader.calls == 0


def test_idle_swap_does_not_take_runtime_lock(mirror):
    mirror, runtime, reader, now = mirror
    entered, release, presented = Event(), Event(), Event()
    runtime.image(NAME)
    now[0] += 11  # Demand has expired before contention starts.

    def hold_runtime_lock():
        with runtime._lock:
            entered.set()
            assert release.wait(2)

    holder = Thread(target=hold_runtime_lock)
    holder.start()
    mirror.original_swap = presented.set
    try:
        assert entered.wait(2)
        started = time.perf_counter()
        mirror.swap()
        assert time.perf_counter() - started < 0.1
        assert presented.is_set()
        assert reader.calls == 0
    finally:
        release.set()
        holder.join(timeout=2)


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
        costs, downscales, reads = [], [], []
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
            downscales.append(metadata["downscale_ms"])
            reads.append(metadata["readback_ms"])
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
                  f"pre_swap_mean={sum(downscales[1:]) / 11:.3f}, "
                  f"post_swap_mean={sum(reads[1:]) / 11:.3f}; renderer={renderer}")
    finally:
        if mirror:
            mirror.close()
        context.close()
