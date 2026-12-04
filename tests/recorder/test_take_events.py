import time

import pytest

from visualz.recorder.service import Recorder
from visualz.recorder.sim import SimCapture
from test_recorder import TestDrive


@pytest.mark.parametrize("finish", ["stop", "disk_error", "backlog"])
def test_actual_take_start_is_stable_and_failures_emit_stop(tmp_path, finish):
    recorder = Recorder(SimCapture(channels=2, rate=100), tmp_path, TestDrive,
                        backlog_seconds=1)
    try:
        before = time.monotonic()
        first = recorder.record()
        after = time.monotonic()
        start = first["take_events"][-1]
        assert before <= start["start_at"] <= after
        assert start["start_at"] == first["take_start_at"]
        assert start["take_id"] == first["take_id"]
        assert start["action"] == "start"
        recorder.pause()
        recorder.resume()
        assert recorder.status()["take_events"] == [start]
        if finish == "stop":
            recorder.stop()
        elif finish == "disk_error":
            recorder._fail(OSError("drive removed"))
        else:
            recorder.submit(missing=200)
        stopped = recorder.status()
        end = stopped["take_events"][-1]
        assert end == {**start, "action": "stop", "sequence": start["sequence"] + 1}
        assert stopped["take_start_at"] == start["start_at"]
    finally:
        recorder.close()


def test_take_events_survive_short_takes_and_are_bounded(tmp_path):
    recorder = Recorder(SimCapture(channels=1), tmp_path, TestDrive)
    try:
        for _ in range(34):
            recorder.record()
            recorder.stop()
        status = recorder.status()
        assert len(status["take_events"]) == 64
        assert status["take_events"][-1]["sequence"] == 68
        assert status["take_events"][-1]["action"] == "stop"
        assert status["take_events"][-2]["action"] == "start"
        assert len({e["take_id"] for e in status["take_events"]}) == 32
    finally:
        recorder.close()
