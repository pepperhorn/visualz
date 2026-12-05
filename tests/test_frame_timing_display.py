"""Use the real Context.swap against a deterministic vblank/sleep simulator."""

import math
import os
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


@pytest.mark.parametrize("legacy", [False, True])
def test_sleep_overshoot_no_longer_accumulates_missed_vblanks(monkeypatch, legacy):
    clock, context, flips = simulated_display(monkeypatch)
    if legacy:
        def relative_swap(*, timed=False):
            context.pygame.display.flip()
            flipped_at = clock()
            remaining = context.frame_period - (flipped_at - context.last_swap)
            if remaining > 0:
                gl.time.sleep(remaining)
            context.last_swap = clock()
            if timed:
                return flipped_at, context.last_swap

        context.swap = relative_swap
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
    if not legacy:
        assert missed == result["slow_frames"] == 0
        assert result["interval_ms"]["max"] == pytest.approx(1000 / 60)
        assert max(end - start for start, end in zip(paced, paced[1:])) < 0.018
        return
    assert missed == result["slow_frames"] == 10
    assert result["interval_ms"]["max"] == pytest.approx(1000 / 30)
    assert max(end - start for start, end in zip(paced, paced[1:])) < 0.018
    assert result["slow_work_before_flip_ms"]["max"] == pytest.approx(0.5)
    assert result["slow_elapsed_before_flip_ms"]["max"] > 1000 / 60
    assert result["phase_max_ms"]["software_pacing"] > 15


def test_long_render_still_reports_missed_vblank_and_phase(monkeypatch):
    clock, context, _ = simulated_display(monkeypatch)
    timing = FrameTiming(refresh_period=1 / 60, pacing_period=1 / 60, clock=clock)
    for work in (0.0005, 0.020, 0.0005):
        timing.start_frame(clock())
        for duration in (0, 0, work, 0):
            clock.advance(duration)
            timing.mark()
        timing.finish_frame(*context.swap(timed=True))
    result = timing.summary()
    assert result["slow_frames"] == 1
    assert result["slow_frames_by_longest_phase"]["engine.draw"] == 1
    assert result["interval_ms"]["max"] == pytest.approx(1000 / 30)
    assert result["slow_work_before_flip_ms"]["max"] == pytest.approx(20)
    assert result["phase_max_ms"]["engine.draw"] == pytest.approx(20)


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
        gl.ctypes,
        "CDLL",
        Mock(
            return_value=SimpleNamespace(
                SDL_GetCurrentDisplayMode=function,
                SDL_GL_GetCurrentWindow=Mock(return_value=123),
                SDL_GetWindowDisplayIndex=Mock(return_value=1),
            )
        ),
    )
    pygame = SimpleNamespace(base=SimpleNamespace(__file__="/pygame/base.so"))
    assert gl.display_mode_refresh(pygame) == 120
    function.side_effect = None
    function.return_value = -1
    assert gl.display_mode_refresh(pygame) is None
    assert gl.display_refresh(pygame) == 60  # Existing software fallback stays unchanged.


@pytest.mark.parametrize("window,index", [(123, 1), (123, -1), (None, 0)])
def test_mode_query_uses_only_the_current_gl_windows_display(monkeypatch, window, index):
    def get_mode(display_index, mode):
        mode._obj.refresh_rate = {0: 120, 1: 60}[display_index]
        return 0

    query = Mock(side_effect=get_mode)
    get_display = Mock(return_value=index)
    sdl = SimpleNamespace(
        SDL_GetCurrentDisplayMode=query,
        SDL_GL_GetCurrentWindow=Mock(return_value=window),
        SDL_GetWindowDisplayIndex=get_display,
    )
    monkeypatch.setattr(gl.ctypes, "CDLL", Mock(return_value=sdl))
    pygame = SimpleNamespace(base=SimpleNamespace(__file__="/pygame/base.so"))
    if window and index >= 0:
        refresh = gl.display_mode_refresh(pygame)
        assert refresh == 60
        assert query.call_args.args[0] == 1
        get_display.assert_called_once_with(window)
        clock = Clock()
        timing = FrameTiming(refresh_period=1 / refresh, clock=clock)
        for _ in range(61):
            frame(timing, clock, [0, 0, 0, 0, 1 / 60])
        assert timing.summary()["slow_frames"] == 0
    else:
        assert gl.display_mode_refresh(pygame) is None
        query.assert_not_called()


def test_missing_window_query_api_is_unknown_without_querying_display_zero(monkeypatch):
    query = Mock()
    monkeypatch.setattr(
        gl.ctypes, "CDLL", Mock(return_value=SimpleNamespace(SDL_GetCurrentDisplayMode=query))
    )
    pygame = SimpleNamespace(base=SimpleNamespace(__file__="/pygame/base.so"))
    assert gl.display_mode_refresh(pygame) is None
    query.assert_not_called()


@pytest.mark.parametrize("deadline_offset", [-50e-9, 0, 50e-9])
def test_near_deadline_pacing_is_identical_with_timing_on_or_off(monkeypatch, deadline_offset):
    def run(timed):
        clock = Clock()
        flips, sleeps, reads = [], [], []
        period = 1 / 60

        def monotonic():
            reads.append(clock())
            result = clock()
            clock.advance(100e-9)
            return result

        def flip():
            if not flips:
                clock.now = period + deadline_offset
                flips.append(1)
            else:
                vblank = math.floor(clock.now / period) + 1
                clock.now = vblank * period
                flips.append(vblank)

        def sleep(duration):
            sleeps.append(duration)
            clock.advance(duration + 0.0003)

        monkeypatch.setattr(gl.time, "monotonic", monotonic)
        monkeypatch.setattr(gl.time, "sleep", sleep)
        context = gl.Context.__new__(gl.Context)
        context.pygame = SimpleNamespace(display=SimpleNamespace(flip=flip))
        context.frame_period, context.last_swap = period, 0
        context.swap(timed=timed)
        first_sleeps = list(sleeps)
        clock.advance(0.0165)
        context.swap(timed=timed)
        return flips, sleeps, reads, context.last_swap, first_sleeps

    untimed = run(False)
    assert run(True) == untimed
    assert untimed[0] == ([1, 3] if deadline_offset < 0 else [1, 2])
    assert bool(untimed[4]) == (deadline_offset < 0)


@pytest.mark.skipif(not os.environ.get("DISPLAY"), reason="Requires two-screen Xvfb")
def test_real_stage_window_on_second_monitor_uses_second_mode(monkeypatch):
    pygame = pytest.importorskip("pygame")
    pygame.display.init()
    try:
        if pygame.display.get_num_displays() < 2:
            pytest.skip("Requires two-screen Xvfb")
    finally:
        pygame.display.quit()
    monkeypatch.setenv("PYGAME_DISPLAY", "1")
    context = gl.Context((320, 180), window=True)
    try:
        sdl = gl.ctypes.CDLL(pygame.base.__file__)

        def mode(index, result):
            result._obj.refresh_rate = {0: 120, 1: 60}[index]
            return 0

        query = Mock(side_effect=mode)
        monkeypatch.setattr(
            gl.ctypes,
            "CDLL",
            Mock(
                return_value=SimpleNamespace(
                    SDL_GL_GetCurrentWindow=sdl.SDL_GL_GetCurrentWindow,
                    SDL_GetWindowDisplayIndex=sdl.SDL_GetWindowDisplayIndex,
                    SDL_GetCurrentDisplayMode=query,
                )
            ),
        )
        assert gl.display_mode_refresh(context.pygame) == 60
        assert query.call_args.args[0] == 1
    finally:
        context.close()
