"""Use the real Context.swap against a deterministic vblank/sleep simulator."""

import math
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from visualz import gl
from visualz.frame_timing import FrameTiming
from test_frame_timing import Clock, frame


def simulated_display(monkeypatch):
    clock = Clock()
    flips = []

    def flip():
        clock.now = (math.floor(clock.now * 60 + 1e-9) + 1) / 60
        flips.append(clock.now)

    def sleep(duration):
        clock.advance(duration + 0.00030)

    monkeypatch.setattr(gl.time, "monotonic", clock)
    monkeypatch.setattr(gl.time, "sleep", sleep)
    context = gl.Context.__new__(gl.Context)
    context.pygame = SimpleNamespace(display=SimpleNamespace(flip=flip))
    context.frame_period = 1 / 60
    context.last_swap = clock()
    return clock, context, flips


def test_flip_intervals_expose_ten_missed_vblanks_from_pacing_overshoot(monkeypatch):
    clock, context, flips = simulated_display(monkeypatch)
    timing = FrameTiming(refresh_period=1 / 60, pacing_period=1 / 60, clock=clock)
    paced = []
    for _ in range(601):
        timing.start_frame(clock())
        for work in (0, 0, 0.0005, 0):
            clock.advance(work)
            timing.mark()
        flipped_at, paced_at = context.swap(timed=True)
        timing.finish_frame(flipped_at, paced_at)
        paced.append(paced_at)
    missed = sum(round((end - start) * 60) - 1 for start, end in zip(flips, flips[1:]))
    result = timing.summary()
    assert missed == result["slow_frames"] == 10
    assert result["interval_ms"]["max"] == pytest.approx(1000 / 30)
    assert max(end - start for start, end in zip(paced, paced[1:])) < 0.018
    assert result["slow_work_before_flip_ms"]["max"] == pytest.approx(0.5)
    assert result["slow_elapsed_before_flip_ms"]["max"] > 1000 / 60
    assert result["phase_max_ms"]["software_pacing"] > 15


def test_combined_render_work_is_visible_even_when_flip_wait_is_longest(monkeypatch):
    clock, context, _ = simulated_display(monkeypatch)
    context.frame_period = None
    timing = FrameTiming(refresh_period=1 / 60, clock=clock)
    for work in ((0, 0, 0, 0), (0, 0, 0.008, 0.009)):
        timing.start_frame(clock())
        for duration in work:
            clock.advance(duration)
            timing.mark()
        timing.finish_frame(*context.swap(timed=True))
    result = timing.summary()
    assert result["slow_frames"] == 1
    assert result["slow_frames_by_longest_phase"]["context.flip"] == 1
    assert result["slow_work_before_flip_ms"]["max"] == pytest.approx(17)
    assert result["slow_elapsed_before_flip_ms"]["max"] == pytest.approx(17)


def test_reported_refresh_does_not_mistake_pacing_drift_for_the_refresh_period():
    clock = Clock()
    reported = FrameTiming(refresh_period=1 / 60, clock=clock)
    fallback = FrameTiming(clock=clock)
    for timing in (reported, fallback):
        frame(timing, clock, [0] * 5)
        for interval in [0.016967] * 599 + [0.0252]:
            frame(timing, clock, [0, 0, 0, 0, interval])
    assert reported.summary()["slow_frames"] == 1
    assert reported.summary()["display_refresh_hz"] == 60
    assert fallback.summary()["slow_frames"] == 0
    assert fallback.summary()["display_refresh_hz"] is None
    assert fallback.summary()["refresh_period_source"] == "median_interval"


def test_mode_refresh_is_uncapped_and_unknown_does_not_become_60(monkeypatch):
    def get_mode(index, mode):
        mode._obj.refresh_rate = 120
        return 0

    function = Mock(side_effect=get_mode)
    monkeypatch.setattr(
        gl.ctypes, "CDLL", Mock(return_value=SimpleNamespace(SDL_GetCurrentDisplayMode=function))
    )
    pygame = SimpleNamespace(base=SimpleNamespace(__file__="/pygame/base.so"))
    assert gl.display_mode_refresh(pygame) == 120
    function.side_effect = None
    function.return_value = -1
    assert gl.display_mode_refresh(pygame) is None
    assert gl.display_refresh(pygame) == 60  # Existing software fallback stays unchanged.
