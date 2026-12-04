"""The installed mirror wrapper preserves swap timing and capture ordering."""

from types import SimpleNamespace

import pytest

from visualz.frame_timing import FrameTiming
from visualz.render.mirror import NAME, SIZE, StageMirror
from visualz.state.runtime import Runtime


@pytest.fixture
def wrapped_context():
    clock = SimpleNamespace(now=100.0)
    events, calls = [], []
    result = [None]

    def swap(**kwargs):
        calls.append(kwargs)
        events.append("swap")
        clock.now += 0.002
        flipped_at = clock.now
        clock.now += 0.001
        result[0] = (flipped_at, clock.now) if kwargs.get("timed") else None
        return result[0]

    def downscale(size):
        events.append("downscale")
        clock.now += 0.003

    def read():
        events.append("read")
        clock.now += 0.005
        return b"\0\0\0\xff" * (SIZE[0] * SIZE[1])

    context = SimpleNamespace(size=(1920, 1080), swap=swap)
    runtime = Runtime()
    reader = SimpleNamespace(downscale=downscale, read=read, close=lambda: None)
    mirror = StageMirror(context, runtime, readback=reader, clock=lambda: clock.now)
    yield SimpleNamespace(context=context, runtime=runtime, reader=reader, mirror=mirror,
                          clock=clock, events=events, calls=calls, result=result)
    mirror.close()
    mirror.worker.join(timeout=2)
    assert not mirror.worker.is_alive()


@pytest.mark.parametrize("kwargs", [{}, {"timed": False}, {"timed": True}])
@pytest.mark.parametrize("path", ["idle", "throttled", "capture", "downscale", "read", "closed"])
def test_swap_arguments_and_result_survive_mirror(wrapped_context, kwargs, path):
    wrapped = wrapped_context
    if path != "idle":
        wrapped.runtime.image(NAME)
    if path == "throttled":
        wrapped.mirror.next_capture = wrapped.clock.now + 1
    if path in ("downscale", "read"):
        def fail(*args):
            wrapped.events.append(path)
            raise RuntimeError("capture unavailable")

        setattr(wrapped.reader, path, fail)
    if path == "closed":
        original = wrapped.mirror.original_swap

        def close_during_swap(**kwargs):
            wrapped.mirror.close()
            return original(**kwargs)

        wrapped.mirror.original_swap = close_during_swap

    result = wrapped.context.swap(**kwargs)
    assert result is wrapped.result[0]
    assert (result is not None) == bool(kwargs.get("timed"))
    assert wrapped.calls == [kwargs]
    if path in ("idle", "throttled"):
        assert wrapped.events == ["swap"]
    elif path in ("downscale", "closed"):
        assert wrapped.events == ["downscale", "swap"]
    else:
        assert wrapped.events == ["downscale", "swap", "read"]
    if path in ("downscale", "read"):
        assert wrapped.mirror.closed
        # Failure restores the original context method for subsequent frames.
        assert wrapped.context.swap(**kwargs) is wrapped.result[0]
        assert wrapped.calls == [kwargs, kwargs]


def test_capture_costs_remain_in_flip_intervals(wrapped_context):
    wrapped = wrapped_context
    timing = FrameTiming(clock=lambda: wrapped.clock.now)

    def frame():
        timing.start_frame(wrapped.clock.now)
        for _ in range(4):
            timing.mark()
        timing.finish_frame(*wrapped.context.swap(timed=True))

    frame()
    wrapped.runtime.image(NAME)
    frame()
    frame()  # Capture is throttled; the preceding pixel read is between frames.
    summary = timing.summary()
    assert summary["samples"] == 2
    assert wrapped.events == ["swap", "downscale", "swap", "read", "swap"]
    assert summary["phase_max_ms"]["context.flip"] == pytest.approx(5)
    assert summary["phase_max_ms"]["between_frames"] == pytest.approx(5)
    assert summary["phase_max_ms"]["software_pacing"] == pytest.approx(1)
    assert summary["interval_ms"]["max"] == pytest.approx(8)
