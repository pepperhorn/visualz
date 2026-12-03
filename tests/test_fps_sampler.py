import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from visualz import __main__ as stage
from visualz import gl


@pytest.mark.parametrize("rate", [30, 60, 120])
def test_stage_fps_counts_intervals_between_completed_swaps(monkeypatch, rate):
    clock = SimpleNamespace(now=1000.0)
    swaps = []
    frames = 4 * rate + 1
    snapshot = {"settings": {"hardware_profile": "high"}}
    store = Mock()
    store.snapshot.return_value = snapshot
    context = Mock(size=(1920, 1080))
    context.running.side_effect = [True] * frames + [False]

    def swap():
        clock.now = 1100.0 + (len(swaps) + 1) / rate
        swaps.append(clock.now)

    context.swap.side_effect = swap
    server = Mock()
    server.start.side_effect = lambda: setattr(clock, "now", 1100.0)
    engine, overlay = Mock(), Mock()
    monkeypatch.setattr(sys, "argv", ["visualz", "--window", "--size", "1920x1080"])
    monkeypatch.setattr(stage, "time", SimpleNamespace(monotonic=lambda: clock.now))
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
        "Analyser": Mock(),
        "Worker": Mock(),
        "Context": context,
        "register_commands": Mock(),
        "Engine": engine,
        "Overlay": overlay,
        "Server": server,
    }.items():
        monkeypatch.setattr(stage, name, Mock(return_value=value))

    assert stage.main() == 0
    samples = [
        call.args[1]
        for call in store.runtime.publish_status.call_args_list
        if call.args[0] == "stage" and call.args[1].get("fps", 0) > 0
    ]
    assert len(samples) >= 3
    assert [sample["fps"] for sample in samples] == pytest.approx([rate] * len(samples), abs=0.1)
    assert all(sample["requested_profile"] == "high" for sample in samples)
    assert engine.draw.call_count == overlay.draw.call_count == len(swaps) == frames
    assert [call.args[-1] for call in engine.draw.call_args_list] == [1100.0] + swaps[:-1]
    assert [call.args[-1] for call in overlay.draw.call_args_list] == [1100.0] + swaps[:-1]
