"""Exercise the opt-in summary through the real main-loop status cadence."""

import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from visualz import __main__ as stage, gl
from visualz.frame_timing import FrameTiming


@pytest.mark.parametrize("enabled", [False, True])
def test_timing_status_is_opt_in_and_keeps_fps(monkeypatch, enabled):
    clock = SimpleNamespace(now=100.0)
    store = Mock()
    store.snapshot.return_value = {"settings": {"hardware_profile": "high"}}
    context = Mock(size=(320, 180))
    context.running.side_effect = [True] * 125 + [False]
    context.swap.side_effect = lambda: setattr(clock, "now", clock.now + 1 / 60)

    def clock_fn():
        return clock.now

    timing_factory = Mock(side_effect=lambda: FrameTiming(clock=clock_fn))
    if not enabled:
        timing_factory.side_effect = AssertionError("Timing must not be constructed when disabled")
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
    assert timing_factory.call_count == int(enabled)
    for sample in samples:
        assert sample["fps"] == pytest.approx(60)
        assert ("frame_timing" in sample) == enabled
        if enabled:
            summary = sample["frame_timing"]
            assert summary["samples"] >= 60
            assert summary["interval_ms"]["p50"] == pytest.approx(1000 / 60)
            assert summary["phase_max_ms"]["context.swap"] == pytest.approx(1000 / 60)
            assert summary["slow_frames"] == 0
