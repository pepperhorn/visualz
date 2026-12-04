"""Take and manual-recording lifecycles, checked against an independent reference model."""

from copy import deepcopy
import random
import threading

import pytest

from visualz.camera.service import CameraAPI


class Runtime:
    def __init__(self):
        self.values = {}

    def register_command(self, *args):
        pass

    def publish_status(self, target, values):
        self.values[target] = {**self.values.get(target, {}), **deepcopy(values)}

    def status(self):
        return self.values


class Store:
    def __init__(self, linked=True):
        self.runtime = Runtime()
        self.state = {"settings": {"camera": {"record_with_take": linked}}}

    def snapshot(self):
        return self.state

    def subscribe(self, callback):
        return lambda: None


class Capture:
    """One recording slot, like visualz.capture.Service. Unplug ends the file with an error."""

    device = "/dev/fake"

    def __init__(self):
        self.streaming, self.fail_next = True, False
        self.active = None
        self.calls = []
        self.gate = None
        self.manual_count = 0

    def start(self):
        pass

    def close(self):
        pass

    def start_recording(self, take_id=None, start_at=None, take_timestamp=None):
        self.calls.append(("start", take_id))
        if self.gate is not None:
            self.gate(take_id)
        if self.active and not self.active["finalized"]:
            raise ValueError("Camera is already recording")
        if not self.streaming:
            raise ValueError("Camera is not streaming")
        if self.fail_next:
            self.fail_next = False
            raise OSError("drive setup failed")
        if take_id is None:
            self.manual_count += 1
        name = take_id or f"manual-{self.manual_count}"
        self.active = dict(file=name, finalized=False, error=None)
        return {"file": name}

    def stop_recording(self, *, stop_at=None):
        self.calls.append(("stop", self.active and self.active["file"]))
        if self.active:
            self.active["finalized"] = True
        return self.status()

    def unplug(self):
        self.streaming = False
        if self.active and not self.active["finalized"]:
            self.active.update(finalized=True, error="camera unplugged")

    def recover(self):
        self.streaming = True

    def status(self):
        live = dict(streaming=self.streaming, capture_error=None if self.streaming else "offline",
                    recording=False, recording_error=None, error=None, preroll_available=True)
        if self.active:
            live.update(recording=not self.active["finalized"],
                        recording_finalized=self.active["finalized"], finalizing=False,
                        file=self.active["file"], recording_error=self.active["error"],
                        error=self.active["error"], video_packets=10, pending=False,
                        first_video_frame_verified=True, first_video_frame_monotonic=-1,
                        video_start_monotonic=-1, video_end_monotonic=1e12,
                        take_offset_ms=1000, preroll_fallback=None)
        return live


class Recorder:
    """The recorder's event log: sequenced start/stop events in a 64-event window."""

    def __init__(self, name="s0"):
        self.session, self.sequence, self.events = name, 0, []
        self.take, self.count, self.clock = None, 0, 0.0

    def _event(self, action):
        self.sequence += 1
        self.clock += 1
        event = dict(sequence=self.sequence, action=action, take_id=self.take["take_id"],
                     start_at=self.take["start_at"], take_timestamp="2026-12-04_12-00-00",
                     stop_at=self.clock if action == "stop" else None)
        self.events.append(event)

    def start(self):
        if self.take is None:
            self.count += 1
            self.clock += 1
            self.take = dict(take_id=f"{self.session}-T{self.count}", start_at=self.clock)
            self._event("start")

    def stop(self):
        if self.take is not None:
            self._event("stop")
            self.take = None

    def snapshot(self):
        take = self.take or {}
        return dict(take_session=self.session, take_events=[dict(e) for e in self.events[-64:]],
                    state="recording" if self.take else "idle", take_id=take.get("take_id"),
                    take_start_at=take.get("start_at"), take_timestamp="2026-12-04_12-00-00")


def make_api(store=None, capture=None):
    store, capture = store or Store(), capture or Capture()
    # Link enabled before every take: all recorder start times are later than this.
    return CameraAPI(store, capture, clock=lambda: 0.0), store, capture


def run(api):
    api.process_pending()
    api._publish_video()
    return api.store.runtime.status()["video"]


def test_first_failure_does_not_discard_later_completed_take_before_eof():
    for failure in ("start", "stop"):
        api, store, capture = make_api()
        recorder = Recorder()
        if failure == "start":
            capture.fail_next = True
        recorder.start()
        recorder.stop()
        recorder.start()
        recorder.stop()
        if failure == "stop":
            stop = capture.stop_recording

            def failing_stop(**kwargs):
                capture.stop_recording = stop
                stop()
                capture.active["error"] = "take finalization failed"
                return capture.status()
            capture.stop_recording = failing_stop
        api.recorder_status(recorder.snapshot())
        api.recorder_disconnected()
        run(api)
        a, b = api.takes["s0", "s0-T1"], api.takes["s0", "s0-T2"]
        assert a.state == "failed" and a.result["take_error"]
        assert b.state == "finalized" and b.result["take_covered"]
        assert a.stop_received and b.stop_received
        results = store.runtime.status()["video"]["take_results"]
        assert [r["take_id"] for r in results] == ["s0-T1", "s0-T2"]


def test_log_gap_does_not_discard_retained_completed_takes():
    api, store, capture = make_api()
    recorder = Recorder()
    recorder.start()
    api.recorder_status(recorder.snapshot())
    run(api)
    recorder.stop()
    for _ in range(31):
        recorder.start()
        recorder.stop()
    recorder.start()
    recorder.stop()
    recorder.start()  # The window has lost T1's stop: 66 events since its start.
    api.recorder_status(recorder.snapshot())
    video = run(api)
    first = api.takes["s0", "s0-T1"]
    assert first.state == "interrupted" and "lost" in first.result["take_error"]
    assert [api.takes["s0", f"s0-T{n}"].state for n in range(3, 34)] == ["finalized"] * 31
    assert api.takes["s0", "s0-T34"].state == "recording"
    assert video["linked_take"] == "s0-T34"


# Review r4 finding 1.
def test_manual_start_after_camera_recovery_settles_linked_take_first():
    api, store, capture = make_api()
    recorder = Recorder()
    recorder.start()
    api.recorder_status(recorder.snapshot())
    run(api)
    take = api.takes["s0", "s0-T1"]
    assert take.state == "recording"
    capture.unplug()   # Capture ends the file before the worker polls again.
    capture.recover()
    api.start_recording()
    recorder.stop()
    api.recorder_status(recorder.snapshot())
    api.recorder_disconnected()
    video = run(api)
    assert take.state == "failed" and take.result["take_error"] == "camera unplugged"
    assert take.stop_received and video["linked_take"] is None
    assert api.manual.state == "recording" and video["manual"]["state"] == "recording"
    assert video["recording"] and video["file"] == "manual-1"
    assert api.capture_owner is api.manual
    saved = deepcopy(take.result)
    api.recorder_connected()
    api.recorder_status(recorder.snapshot())
    run(api)
    assert take.result == saved


# Review r4 finding 2.
def test_rejected_linked_start_keeps_manual_recording_visible():
    api, store, capture = make_api()
    api.start_recording()
    run(api)
    recorder = Recorder()
    recorder.start()
    recorder.stop()
    api.recorder_status(recorder.snapshot())
    video = run(api)
    take = api.takes["s0", "s0-T1"]
    assert take.state == "failed" and "Manual video recording is running" in take.result["take_error"]
    assert capture.calls == [("start", None)]  # The rejected take never touched capture.
    assert video["recording"] and video["file"] == "manual-1"
    assert video["manual"] == dict(state="recording", reason=None, file="manual-1", error=None)
    assert video["take"]["take_phase"] == "failed" and video["take"]["file"] is None
    assert [r["take_id"] for r in video["take_results"]] == ["s0-T1"]
    assert "Manual video" in video["command_error"]
    api.stop_recording()
    video = run(api)
    assert video["manual"]["state"] == "stopped" and not video["recording"]


# Review r4 finding 3.
def test_rolling_window_cannot_erase_received_take_before_eof():
    api, store, capture = make_api()
    recorder = Recorder()
    api.recorder_status(recorder.snapshot())
    run(api)
    for _ in range(33):  # The worker is held back: nothing is applied yet.
        recorder.start()
        recorder.stop()
        api.recorder_status(recorder.snapshot())
    api.recorder_disconnected()
    assert sum(1 for item in api.inbox if item[0] == "event") == 66
    run(api)
    states = [api.takes["s0", f"s0-T{n}"].state for n in range(1, 34)]
    assert states == ["finalized"] * 33
    assert [call for call in capture.calls if call[0] == "start"] == [
        ("start", f"s0-T{n}") for n in range(1, 34)]


# Review r4 finding 4, through the real worker thread.
def test_stage_shutdown_drains_queued_stop_and_eof():
    capture = Capture()
    arming, release = threading.Event(), threading.Event()

    def gate(take_id):
        if take_id == "s0-T1":
            arming.set()
            assert release.wait(3)
    capture.gate = gate

    def absent(device):
        raise FileNotFoundError("no PTZ")
    store = Store()
    api = CameraAPI(store, capture, absent, clock=lambda: 0.0)
    api.start()
    recorder = Recorder()
    closing = None
    try:
        recorder.start()
        api.recorder_status(recorder.snapshot())
        assert arming.wait(3)
        recorder.stop()
        recorder.start()
        recorder.stop()
        api.recorder_status(recorder.snapshot())
        api.recorder_disconnected()
        closing = threading.Thread(target=api.close)
        closing.start()
        while not api.closing:
            pass
        api.recorder_status(recorder.snapshot())  # After shutdown begins: not accepted.
        release.set()
        closing.join(5)
        assert not closing.is_alive()
        a, b = api.takes["s0", "s0-T1"], api.takes["s0", "s0-T2"]
        assert a.state == "finalized" and a.result["take_covered"]
        assert b.state == "finalized" and b.result["take_covered"]
        assert not api.inbox
    finally:
        release.set()
        if closing is None:
            api.close()


def test_shutdown_interrupts_open_take_and_stops_manual_once():
    api, store, capture = make_api()
    recorder = Recorder()
    recorder.start()
    api.recorder_status(recorder.snapshot())
    run(api)
    api.close()
    take = api.takes["s0", "s0-T1"]
    assert take.state == "interrupted" and "shutdown" in take.result["take_error"]
    with pytest.raises(ValueError, match="stopping"):
        api.start_recording()

    api, store, capture = make_api()
    api.start_recording()
    api.close()
    assert api.manual.state == "stopped"
    assert capture.calls == [("start", None), ("stop", "manual-1")]


def test_history_evicts_oldest_outcomes_but_never_an_open_take():
    api, store, capture = make_api()
    api.take_history = 3
    recorder = Recorder()
    for _ in range(4):
        recorder.start()
        recorder.stop()
    recorder.start()
    api.recorder_status(recorder.snapshot())
    video = run(api)
    assert [key[1] for key in api.takes] == ["s0-T3", "s0-T4", "s0-T5"]
    assert api.takes["s0", "s0-T5"].state == "recording"
    assert [r["take_id"] for r in video["take_results"]] == ["s0-T3", "s0-T4"]


class Model:
    """Reference rules, written from the spec rather than from the implementation.

    Capture faults are observed before every applied input: a holder whose file the
    camera ended fails before anything else can touch it.
    """

    def __init__(self):
        self.takes, self.manual = {}, None
        self.holder, self.holder_dead = None, False
        self.camera_ok, self.fail_armed = True, False
        self.session = None

    def unplug(self):
        self.camera_ok = False
        if self.holder is not None:
            self.holder_dead = True

    def settle(self):
        if self.holder is not None and self.holder_dead:
            if self.holder == "manual":
                self.manual = ("failed", "camera unplugged")
            else:
                self.takes[self.holder] = ("failed", "camera unplugged")
            self.holder = None

    def capture_start(self):
        """Return an error for a refused start, consuming a one-shot failure."""
        if not self.camera_ok:
            return "Camera is not streaming"
        if self.fail_armed:
            self.fail_armed = False
            return "drive setup failed"
        return None

    def interrupt(self, why):
        if self.holder not in (None, "manual"):
            self.takes[self.holder] = ("interrupted", why)
            self.holder = None

    def start_take(self, key):
        self.interrupt("newer take")
        if self.manual == ("recording", None):
            self.takes[key] = ("failed", "Manual video recording is running")
            return
        error = self.capture_start()
        if error:
            self.takes[key] = ("failed", error)
        else:
            self.takes[key] = ("recording", None)
            self.holder, self.holder_dead = key, False

    def apply(self, item):
        self.settle()
        kind = item[0]
        if kind in ("event", "open"):
            key = (self.session, item[1]["take_id"])
            if kind == "open" or item[1]["action"] == "start":
                if key not in self.takes:
                    self.start_take(key)
            elif key not in self.takes:
                self.takes[key] = ("failed", "Take start event was lost")
            elif self.takes[key][0] == "recording":
                self.takes[key] = ("finalized", None)
                self.holder = None
        elif kind == "session":
            self.interrupt("restarted")
            self.session = item[1]
        elif kind == "gap":
            self.interrupt("lost")
        elif kind == "disconnect":
            self.interrupt("disconnected")
        elif kind == "manual" and item[1] == "start":
            if self.manual != ("recording", None) and self.holder is None:
                error = self.capture_start()
                self.manual = ("failed", error) if error else ("recording", None)
                if not error:
                    self.holder, self.holder_dead = "manual", False
        elif kind in ("manual", "shutdown"):
            if kind == "shutdown":
                self.interrupt("shutdown")
            if self.manual == ("recording", None):
                self.manual = ("stopped", None)
                self.holder = None


class Receipt:
    """Expected inbox: every delivered event exactly once, in order, with markers."""

    def __init__(self):
        self.items, self.session, self.sequence = [], None, 0
        self.online, self.resync = True, False

    def deliver(self, snapshot):
        if not self.online:
            return
        events = snapshot["take_events"]
        if snapshot["take_session"] != self.session:
            self.session = snapshot["take_session"]
            self.sequence = events[0]["sequence"] - 1 if events else 0
            self.items.append(("session", self.session))
            self.resync = True
        fresh = [e for e in events if e["sequence"] > self.sequence]
        if fresh and fresh[0]["sequence"] > self.sequence + 1:
            self.items.append(("gap", fresh[0]["sequence"] - self.sequence - 1))
            self.resync = True
        self.items += [("event", e) for e in fresh]
        self.sequence = fresh[-1]["sequence"] if fresh else self.sequence
        if self.resync:
            self.resync = False
            if snapshot["state"] == "recording":
                self.items.append(("open", dict(take_id=snapshot["take_id"],
                                                start_at=snapshot["take_start_at"],
                                                take_timestamp=snapshot["take_timestamp"])))


def check(api, model, frozen, delivered):
    assert set(api.takes) == set(model.takes)
    for key, (state, why) in model.takes.items():
        take = api.takes[key]
        assert take.state == state, (key, take.state, take.result, model.takes[key])
        if take.result is not None:
            assert why is None or why in take.result["take_error"], (key, take.result["take_error"], why)
            assert take.result["take_covered"] is (state == "finalized")
            frozen.setdefault(key, deepcopy(take.result))
            assert take.result == frozen[key], key  # Terminal results never change.
    for key in delivered:
        assert api.takes[key].stop_received  # A completed take is never dropped.
    expected = model.manual[0] if model.manual else None
    assert (api.manual.state if api.manual else None) == expected
    video = api.store.runtime.status()["video"]
    if expected == "recording":  # Manual video is never hidden by a take outcome.
        assert video["manual"]["state"] == "recording"
        assert video["recording"] and video["file"] == api.manual.file
    if model.manual and model.manual[1]:
        assert model.manual[1] in api.manual.result["reason"]


OPS = (["rec_start"] * 6 + ["rec_stop"] * 6 + ["deliver"] * 10 + ["eof"] * 2 +
       ["reconnect"] * 3 + ["restart"] + ["burst"] + ["manual_start"] * 2 +
       ["manual_stop"] * 2 + ["unplug"] + ["recover"] * 2 + ["fail_start"] + ["process"] * 6)


def test_random_event_orders_match_reference_model():
    rng = random.Random(20261204)
    for iteration in range(3000):
        api, store, capture = make_api()
        api.take_history = 1 << 20  # Retention is tested separately; the model keeps all.
        recorder, model, receipt = Recorder(), Model(), Receipt()
        frozen, delivered, sessions = {}, set(), 0

        def deliver():
            snapshot = recorder.snapshot()
            api.recorder_status(snapshot)
            if receipt.online:
                receipt.deliver(snapshot)
                starts = {e["take_id"] for e in snapshot["take_events"] if e["action"] == "start"}
                delivered.update((recorder.session, e["take_id"]) for e in snapshot["take_events"]
                                 if e["action"] == "stop" and e["take_id"] in starts)

        def process(count):
            assert list(api.inbox) == receipt.items, iteration
            for item in receipt.items[:count]:
                model.apply(item)
            model.settle()
            del receipt.items[:count]
            api.process_pending(count)
            api._publish_video()
            check(api, model, frozen, ())  # Completeness is checked once all is applied.

        for _ in range(rng.randint(1, 40)):
            op = rng.choice(OPS)
            if op == "rec_start":
                recorder.start()
            elif op == "rec_stop":
                recorder.stop()
            elif op == "deliver":
                deliver()
            elif op == "eof" and receipt.online:
                api.recorder_disconnected()
                receipt.online = False
                receipt.items.append(("disconnect",))
            elif op == "reconnect" and not receipt.online:
                api.recorder_connected()
                receipt.online = True
                deliver()
            elif op == "restart":
                if rng.random() < .5:
                    recorder.stop()  # Graceful exit publishes the final stop.
                    deliver()
                if receipt.online:
                    api.recorder_disconnected()
                    receipt.online = False
                    receipt.items.append(("disconnect",))
                sessions += 1
                recorder = Recorder(f"s{sessions}")
            elif op == "burst":
                for _ in range(rng.choice((31, 32, 33))):
                    recorder.start()
                    recorder.stop()
                if rng.random() < .5:
                    recorder.start()
            elif op in ("manual_start", "manual_stop"):
                action = op.split("_")[1]
                getattr(api, f"{action}_recording")()
                receipt.items.append(("manual", action))
            elif op == "unplug":
                capture.unplug()
                model.unplug()
            elif op == "recover":
                capture.recover()
                model.camera_ok = True
            elif op == "fail_start":
                capture.fail_next = model.fail_armed = True
            elif op == "process":
                process(rng.randint(0, len(receipt.items)))
        # Stage shutdown at this point: everything accepted is applied, then shutdown.
        assert list(api.inbox) == receipt.items, iteration
        api.close()
        for item in receipt.items + [("shutdown",)]:
            model.apply(item)
        model.settle()
        receipt.items.clear()
        assert delivered <= set(model.takes)
        check(api, model, frozen, delivered)
        assert not any(take.open for take in api.takes.values())
        assert api.manual is None or not api.manual.open
