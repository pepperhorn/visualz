import json

import pytest

from visualz.frame_timing import FrameTiming, PHASES


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += seconds


def frame(timing, clock, durations, gap=0):
    clock.advance(gap)
    timing.start_frame(clock())
    for duration in durations[:-1]:
        clock.advance(duration)
        timing.mark()
    clock.advance(durations[-1])
    timing.finish_frame(clock(), clock())


def test_percentiles_slow_frames_and_phase_attribution_with_fake_clock():
    clock = Clock()
    timing = FrameTiming(refresh_period=1 / 60, clock=clock)
    assert timing.summary() is None
    frame(timing, clock, [0, 0, 0, 0, 0.016])  # Establish swap baseline.
    for interval, phase in ((0.010, 4), (0.020, 4), (0.030, 2), (0.040, 0)):
        durations = [0] * 5
        durations[phase] = interval
        frame(timing, clock, durations)
    result = timing.summary()
    assert result["samples"] == 4
    assert result["interval_ms"] == pytest.approx({"p50": 25, "p95": 38.5, "p99": 39.7, "max": 40})
    assert result["refresh_period_ms"] == pytest.approx(1000 / 60)
    assert result["refresh_period_source"] == "reported"
    assert result["slow_frames"] == 2
    assert result["slow_frames_by_longest_phase"] == {
        **dict.fromkeys((*PHASES, "between_frames", "software_pacing"), 0),
        "engine.draw": 1,
        "drain_commands": 1,
    }
    assert result["phase_max_ms"]["engine.draw"] == pytest.approx(30)


def test_window_eviction_median_fallback_and_between_frame_gap():
    clock = Clock()
    timing = FrameTiming(window=3, clock=clock)
    frame(timing, clock, [0, 0, 0, 0, 0.016])
    frame(timing, clock, [0.100, 0, 0, 0, 0])  # Evicted below.
    frame(timing, clock, [0, 0, 0, 0, 0.016])
    frame(timing, clock, [0, 0, 0, 0, 0.016])
    frame(timing, clock, [0, 0, 0, 0, 0.016], gap=0.040)
    result = timing.summary()
    assert len(timing.frames) == result["samples"] == 3
    assert result["refresh_period_source"] == "median_interval"
    assert result["refresh_period_ms"] == pytest.approx(16)
    assert result["slow_frames"] == 1
    assert result["slow_frames_by_longest_phase"]["between_frames"] == 1
    assert result["slow_frames_by_longest_phase"]["drain_commands"] == 0
    assert result["phase_max_ms"]["drain_commands"] == 0
    assert len(json.dumps(result)) < 1500


def test_all_phase_durations_and_strict_slow_threshold():
    clock = Clock()
    timing = FrameTiming(refresh_period=1 / 60, clock=clock)
    frame(timing, clock, [0] * 5)
    frame(timing, clock, [0.001, 0.002, 0.003, 0.004, 0.015])  # Exactly 1.5 periods.
    result = timing.summary()
    assert result["slow_frames"] == 0
    assert result["phase_max_ms"] == pytest.approx(
        {
            **dict(zip(PHASES, [1, 2, 3, 4, 15])),
            "between_frames": 0,
            "software_pacing": 0,
        }
    )
