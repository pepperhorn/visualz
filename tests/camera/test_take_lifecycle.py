"""Take terminal states survive unrelated take failures and later live faults."""

from copy import deepcopy

import pytest

from visualz.camera.service import CameraAPI
from visualz.state import Store


class Capture:
    device = "/dev/fake"

    def __init__(self):
        self.active = None
        self.calls = []
        self.fail = set()
        self.error = None
        self.capture_error = None
        self.finalized = False
        self.hook = lambda phase, take: None

    def start_recording(self, take_id, **args):
        self.calls.append(("start", take_id))
        self.hook("arm", take_id)
        if take_id in self.fail or self.capture_error:
            raise OSError("drive setup failed" if take_id in self.fail else self.capture_error)
        self.active, self.error, self.finalized = take_id, None, False
        self.hook("start", take_id)

    def stop_recording(self, **args):
        self.calls.append(("stop", self.active))
        self.hook("stop", self.active)
        self.hook("finalise", self.active)
        self.finalized = True

    def unplug(self):
        self.capture_error = "camera unplugged"
        if self.active and not self.finalized:
            self.error = self.capture_error
            self.finalized = True

    def status(self):
        return dict(recording=bool(self.active) and not self.finalized,
                    recording_finalized=self.finalized, finalizing=False,
                    file=self.active, error=self.error or self.capture_error,
                    recording_error=self.error, capture_error=self.capture_error,
                    streaming=not self.capture_error, video_packets=10,
                    first_video_frame_verified=True, first_video_frame_monotonic=99,
                    video_start_monotonic=99, video_end_monotonic=110,
                    take_offset_ms=1000, pending=False, preroll_fallback=None)


def snapshot(events, state="idle"):
    last = events[-1] if events else {}
    return dict(take_session="session", state=state, take_events=events,
                take_id=last.get("take_id"), take_start_at=last.get("start_at"),
                take_timestamp=last.get("take_timestamp"))


def event(seq, action, take):
    return dict(sequence=seq, action=action, take_id=take, start_at=100,
                stop_at=101 if action == "stop" else None, take_timestamp="2026-12-04_12-00-00")


def drain(api):
    with api.recorder_lock:
        messages = list(api.recorder_messages)
        api.recorder_messages.clear()
    for kind, payload in messages:
        if kind == "status":
            api._recorder_update(payload)
        else:
            api._stop_disconnected()
    api._publish_video()


@pytest.mark.parametrize("first_failure", ["start", "stop"])
def test_first_failure_does_not_discard_later_completed_take_before_eof(tmp_path, first_failure):
    store, capture = Store(tmp_path), Capture()
    store.patch({"settings": {"camera": {"record_with_take": True}}})
    api = CameraAPI(store, capture, clock=lambda: 90)
    if first_failure == "start":
        capture.fail.add("A")
    else:
        def fail_stop(phase, take):
            if phase == "stop" and take == "A":
                raise OSError("take finalization failed")
        capture.hook = fail_stop
    try:
        api.recorder_status(snapshot([event(1, "start", "A"), event(2, "stop", "A"),
                                      event(3, "start", "B"), event(4, "stop", "B")]))
        api.recorder_disconnected()
        drain(api)
        a, b = api.takes["session", "A"], api.takes["session", "B"]
        assert a.phase == ("failed_start" if first_failure == "start" else "failed")
        assert a.result["error"]
        assert b.phase == "finalized" and b.result["take_covered"]
        assert a.stop_received and b.stop_received
        assert capture.calls == ([("start", "A")] +
                                 ([("stop", "A")] if first_failure == "stop" else []) +
                                 [("start", "B"), ("stop", "B")])
        assert api.sequence == 4 and api.interrupted_take is None
        assert {r["take_id"] for r in store.runtime.status()["video"]["take_results"]} == {"A", "B"}
    finally:
        api.unsubscribe()
        store.close()


# Both external faults are injected at every boundary, including failed arming.
@pytest.mark.parametrize("phase,fault,complete_before_fault", [
    (phase, fault, completed)
    for phase in ("arm", "start", "start_failure", "stop", "finalise", "finalised")
    for fault in ("disconnect", "unplug")
    for completed in ((False, True) if phase in ("arm", "start", "start_failure") else (True,))
])
def test_lifecycle_each_take_finishes_once_and_results_never_change(tmp_path, phase, fault,
                                                                  complete_before_fault):
    store, capture = Store(tmp_path), Capture()
    store.patch({"settings": {"camera": {"record_with_take": True}}})
    api = CameraAPI(store, capture, clock=lambda: 90)
    transitions = []
    finish = api._finish_take

    def observed_finish(take, status, final_phase):
        if take.result is None:
            transitions.append((take.take_id, final_phase))
        finish(take, status, final_phase)

    api._finish_take = observed_finish
    fired = False

    def inject(where, take):
        nonlocal fired
        if take != "A" or fired or where != phase:
            return
        fired = True
        api._publish_video()
        assert store.runtime.status()["video"]["take_phase"] == api.current_take.phase
        if fault == "disconnect":
            api.recorder_disconnected()
        else:
            capture.unplug()

    capture.hook = inject
    if phase == "start_failure":
        capture.fail.add("A")
        capture.hook = lambda where, take: inject("start_failure", take) if where == "arm" else None
    try:
        # The complete log is accepted before EOF, including faults during arming or finalisation.
        early = phase in ("arm", "start", "start_failure") and not complete_before_fault
        api.recorder_status(snapshot([event(1, "start", "A")] if early else
                                     [event(1, "start", "A"), event(2, "stop", "A")],
                                     state="recording" if early else "idle"))
        drain(api)
        drain(api)  # Process an EOF injected while a start/stop call was in flight.
        if early:
            terminal = deepcopy(api.takes["session", "A"].result)
            assert terminal is not None
            api.recorder_connected()
            api.recorder_status(snapshot([event(1, "start", "A"), event(2, "stop", "A")]))
            drain(api)
            assert api.takes["session", "A"].result == terminal
        if phase == "finalised":
            inject("finalised", "A")
            drain(api)
        assert fired
        a = api.takes["session", "A"]
        assert a.result is not None and a.stop_received
        assert len([key for key, _ in transitions if key == "A"]) == 1
        saved = deepcopy(a.result)
        # A later unrelated completed take must still be processed, after device recovery.
        capture.capture_error = None
        capture.hook = lambda *_: None
        api.recorder_connected()
        api.recorder_status(snapshot([event(1, "start", "A"), event(2, "stop", "A"),
                                      event(3, "start", "B"), event(4, "stop", "B")]))
        drain(api)
        b = api.takes["session", "B"]
        assert b.phase == "finalized" and b.stop_received
        assert b.result["take_covered"]
        assert a.result == saved
        assert len(transitions) == 2 and len(set(key for key, _ in transitions)) == 2
        b_saved = deepcopy(b.result)
        capture.unplug()
        api.recorder_disconnected()
        api._publish_video()
        drain(api)
        # Replayed stops, repeated EOF and repeated device faults cannot revise final states.
        api._recorder_update(snapshot([event(1, "start", "A"), event(2, "stop", "A"),
                                       event(3, "start", "B"), event(4, "stop", "B")]))
        api._publish_video()
        assert a.result == saved and b.result == b_saved
        assert len(transitions) == 2
    finally:
        api.unsubscribe()
        store.close()


def test_log_gap_does_not_discard_retained_completed_takes(tmp_path):
    store, capture = Store(tmp_path), Capture()
    store.patch({"settings": {"camera": {"record_with_take": True}}})
    api = CameraAPI(store, capture, clock=lambda: 90)
    try:
        api._recorder_update(snapshot([event(1, "start", "A")]))
        api._recorder_update(snapshot([event(70, "stop", "A"), event(71, "start", "B"),
                                       event(72, "stop", "B")]))
        assert api.takes["session", "A"].phase == "interrupted"
        assert "lost" in api.takes["session", "A"].result["take_error"]
        assert api.takes["session", "B"].phase == "finalized"
        assert api.takes["session", "B"].result["take_covered"]
        assert api.sequence == 72
    finally:
        api.unsubscribe()
        store.close()
