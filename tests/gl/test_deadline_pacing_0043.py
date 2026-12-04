"""Absolute pacing keeps sleep error bounded and drops a backlog after stalls."""

from types import SimpleNamespace

import pytest

from visualz import gl


class DisplayClock:
    def __init__(self, overshoot):
        self.now = 100.0
        self.overshoot = overshoot
        self.flips = []
        self.sleeps = []

    def monotonic(self):
        return self.now

    def sleep(self, duration):
        self.sleeps.append(duration)
        self.now += duration + self.overshoot

    def flip(self):
        self.flips.append(self.now)


def display(monkeypatch, overshoot):
    clock = DisplayClock(overshoot)
    monkeypatch.setattr(gl.time, "monotonic", clock.monotonic)
    monkeypatch.setattr(gl.time, "sleep", clock.sleep)
    context = gl.Context.__new__(gl.Context)
    context.pygame = SimpleNamespace(display=SimpleNamespace(flip=clock.flip))
    context.frame_period = 1 / 60
    context.last_swap = clock.now
    return clock, context


def relative_swap(clock, context):
    """The pre-0043 algorithm, measured under the same clock and render load."""
    clock.flip()
    remaining = context.frame_period - (clock.now - context.last_swap)
    if remaining > 0:
        clock.sleep(remaining)
    context.last_swap = clock.now


@pytest.mark.parametrize("overshoot", [0.0001, 0.0002, 0.00028, 0.0003])
@pytest.mark.parametrize("timed", [False, True])
def test_mean_flip_interval_does_not_accumulate_oversleep(monkeypatch, overshoot, timed):
    means = []
    for legacy in (True, False):
        clock, context = display(monkeypatch, overshoot)
        for _ in range(601):
            clock.now += 0.001
            if legacy:
                relative_swap(clock, context)
            else:
                result = context.swap(timed=timed)
                if timed:
                    assert result == (clock.flips[-1], clock.now)
                else:
                    assert result is None
        means.append((clock.flips[-1] - clock.flips[0]) / 600)
    assert means[0] == pytest.approx(context.frame_period + overshoot)
    assert means[1] == pytest.approx(context.frame_period, rel=0.005)
    if overshoot == 0.00028:
        assert (means[0] / context.frame_period - 1) * 100 == pytest.approx(1.68)


@pytest.mark.parametrize("stall_in_sleep", [False, True])
def test_40ms_stall_resyncs_without_catchup_burst(monkeypatch, stall_in_sleep):
    clock, context = display(monkeypatch, 0.00028)
    for _ in range(10):
        clock.now += 0.001
        context.swap()
    if stall_in_sleep:
        clock.overshoot += 0.040
    else:
        clock.now += 0.040
    flipped_at, sampled_at = context.swap(timed=True)
    assert sampled_at >= flipped_at
    assert context.last_swap == sampled_at
    clock.overshoot = 0.00028
    recovered_at = clock.now
    sleeps_before = len(clock.sleeps)
    for _ in range(600):
        clock.now += 0.001
        context.swap()
    assert len(clock.sleeps) - sleeps_before == 600
    assert clock.now - recovered_at == pytest.approx(600 * context.frame_period + 0.00028)
    intervals = [end - start for start, end in zip(clock.flips[-600:], clock.flips[-599:])]
    assert intervals == pytest.approx(
        [context.frame_period + 0.00028] + [context.frame_period] * 598
    )


def test_one_late_frame_resets_schedule_without_repeated_bursts(monkeypatch):
    clock, context = display(monkeypatch, 0.0002)
    context.swap()
    anchor = context.last_swap
    clock.now = anchor + context.frame_period + 0.005
    sleeps_before = len(clock.sleeps)
    context.swap()
    assert len(clock.sleeps) == sleeps_before
    recovered_at = clock.now
    assert context.last_swap == recovered_at
    for _ in range(10):
        clock.now += 0.001
        context.swap()
    assert len(clock.sleeps) - sleeps_before == 10
    assert context.last_swap == pytest.approx(recovered_at + 10 * context.frame_period)


@pytest.mark.parametrize("stall_ms", [10, 17, 30, 40])
def test_stall_allows_at_most_one_short_flip_interval(monkeypatch, stall_ms):
    clock, context = display(monkeypatch, 0.00028)
    for _ in range(10):
        clock.now += 0.002
        context.swap()
    clock.now += 0.002 + stall_ms / 1000
    context.swap()
    stalled_flip = clock.flips[-1]
    for _ in range(601):
        clock.now += 0.002
        context.swap()
    flips = [stalled_flip, *clock.flips[-601:]]
    intervals = [end - start for start, end in zip(flips, flips[1:])]
    assert sum(interval < context.frame_period * 0.9 for interval in intervals) <= 1
    assert intervals[0] == pytest.approx(1 / 60 - 0.010 if stall_ms == 10 else 0.002)
    assert intervals[1] >= context.frame_period - 1e-9
    assert sum(intervals[1:]) / 600 == pytest.approx(context.frame_period, rel=0.005)
    assert intervals[2:] == pytest.approx([context.frame_period] * 599)


def test_30hz_stall_with_heavy_work_allows_only_one_catchup_flip(monkeypatch):
    clock, context = display(monkeypatch, 0.00028)
    context.frame_period = 1 / 30
    for _ in range(10):
        clock.now += 0.015
        context.swap()
    clock.now += 0.015 + 0.040
    context.swap()
    stalled_flip = clock.flips[-1]
    for _ in range(4):
        clock.now += 0.015
        context.swap()
    flips = [stalled_flip, *clock.flips[-4:]]
    intervals = [end - start for start, end in zip(flips, flips[1:])]
    assert intervals == pytest.approx([0.015, 1 / 30 + 0.00028, 1 / 30, 1 / 30])


@pytest.mark.parametrize("work_ms", [2, 8, 15, 16, 16.5, 16.65])
@pytest.mark.parametrize("overshoot_ms", [(0.1,), (0.2,), (0.3,), (0.1, 0.2, 0.3)])
@pytest.mark.parametrize("timed", [False, True])
def test_mean_lock_with_steady_work_near_period(monkeypatch, work_ms, overshoot_ms, timed):
    clock, context = display(monkeypatch, 0)
    sleep_count = 0

    def sleep(duration):
        nonlocal sleep_count
        clock.overshoot = overshoot_ms[sleep_count % len(overshoot_ms)] / 1000
        sleep_count += 1
        clock.sleep(duration)

    monkeypatch.setattr(gl.time, "sleep", sleep)
    for _ in range(611):
        clock.now += work_ms / 1000
        context.swap(timed=timed)
    mean = (clock.flips[-1] - clock.flips[-601]) / 600
    assert mean == pytest.approx(context.frame_period, rel=0.005)
