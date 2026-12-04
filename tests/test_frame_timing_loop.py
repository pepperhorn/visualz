"""Exercise the opt-in summary through the real main-loop status cadence."""

import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from visualz import __main__ as stage, gl
from visualz.frame_timing import FrameTiming


@pytest.mark.parametrize("enabled", [False, True])
@pytest.mark.parametrize("refresh", [None, 60, 120])
def test_timing_status_is_opt_in_and_keeps_fps(monkeypatch, enabled, refresh):
    clock = SimpleNamespace(now=100.0)
    store = Mock()
    store.snapshot.return_value = {"settings": {"hardware_profile": "high"}}
    context = Mock(size=(320, 180))
    context.running.side_effect = [True] * 125 + [False]
    context.frame_period = 1 / 60

    def swap(*, timed=False):
        clock.now += 1 / 60
        if timed:
            return clock.now, clock.now

    context.swap.side_effect = swap

    def clock_fn():
        return clock.now

    timing_factory = Mock(side_effect=lambda **kwargs: FrameTiming(clock=clock_fn, **kwargs))
    if not enabled:
        timing_factory.side_effect = AssertionError("Timing must not be constructed when disabled")
    refresh_query = Mock(return_value=refresh)
    monkeypatch.setattr(stage, "display_mode_refresh", refresh_query)
    monkeypatch.setattr(stage, "FrameTiming", timing_factory)
    monkeypatch.setattr(stage, "time", SimpleNamespace(monotonic=clock_fn))
    monkeypatch.setattr(
        sys,
        "argv",
        ["visualz", "--window", "--size", "320x180"] + (["--frame-timing"] if enabled else []),
    )
    monkeypatch.setattr(stage.signal, "signal", Mock())
    monkeypatch.setattr(stage.socket, "gethostname", lambda: "test-host")
    monkeypatch.setattr(
        stage.subprocess,
        "run",
        Mock(return_value=SimpleNamespace(returncode=0, stdout="127.0.0.1")),
    )
    monkeypatch.setattr(
        gl, "api", lambda: SimpleNamespace(glGetString=lambda _: None, GL_RENDERER=0)
    )
    for name, value in {
        "Store": store,
        "Context": context,
        "Analyser": Mock(),
        "Worker": Mock(),
        "Engine": Mock(),
        "Overlay": Mock(),
        "Server": Mock(),
        "register_commands": Mock(),
    }.items():
        monkeypatch.setattr(stage, name, Mock(return_value=value))
    assert stage.main() == 0
    samples = [
        call.args[1]
        for call in store.runtime.publish_status.call_args_list
        if call.args[0] == "stage" and call.args[1].get("fps", 0) > 0
    ]
    assert len(samples) == 2
    assert timing_factory.call_count == refresh_query.call_count == int(enabled)
    for sample in samples:
        assert sample["fps"] == pytest.approx(60)
        assert ("frame_timing" in sample) == enabled
        if enabled:
            summary = sample["frame_timing"]
            assert summary["samples"] >= 60
            assert summary["interval_ms"]["p50"] == pytest.approx(1000 / 60)
            assert summary["phase_max_ms"]["context.flip"] == pytest.approx(1000 / 60)
            assert summary["display_refresh_hz"] == refresh
            assert summary["pacing_period_ms"] == pytest.approx(1000 / 60)
            assert summary["slow_frames"] == (summary["samples"] if refresh == 120 else 0)
