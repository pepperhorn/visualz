"""Selection, reservation lifetime and seeded service transitions."""

from queue import Queue
import os
import random
from threading import Event, Thread
from types import SimpleNamespace

import pytest

from visualz.capture import CLUSTER, PreRollEntry, Service, select_start
from test_capture_service import FakeDrive, fake_ffmpeg  # noqa: F401


@pytest.mark.parametrize("requested,expected", [(0, 1), (1, 1), (1.5, 1), (2, 2), (4, 3)])
def test_select_start_is_pure(requested, expected):
    entries = tuple(PreRollEntry(n, n, (bytes([n]),)) for n in [1, 2, 3])
    before = tuple(entries)
    entry, offset = select_start(entries, requested)
    assert entry.monotonic == expected
    assert offset == (requested - expected) * 1000
    assert entries == before
    assert select_start((), requested) is None


def packet_cluster(pts, keys):
    body = b"\xe7\x84" + pts.to_bytes(4, "big")
    for index, key in enumerate(keys):
        relative = (index * 33).to_bytes(2, "big", signed=True)
        body += b"\xa3\x85\x82" + relative + b"\x00a"
        body += b"\xa3\x85\x81" + relative + bytes([0x80 if key else 0]) + b"v"
    return CLUSTER + (0x4000 | len(body)).to_bytes(2, "big") + body


def test_status_cancels_stalled_owner_reservation_before_expiry(tmp_path, request, monkeypatch):
    executable = request.getfixturevalue("fake_ffmpeg")
    clock = [100.0]
    monkeypatch.setattr("visualz.capture.time.monotonic", lambda: clock[0])
    service = Service(ffmpeg=executable, ffprobe=executable, expected_uuid="fake")
    owner = SimpleNamespace(poll=lambda: None)
    entered, release = Event(), Event()
    results = []
    reservation = []

    def setup(uuid):
        reservation.append(service._buffer.reservation)
        entered.set()
        assert release.wait(5)
        return FakeDrive(tmp_path)

    def start():
        try:
            service.start_recording("watchdog-expiry")
        except ValueError as error:
            results.append(str(error))

    service.drive_factory = setup
    with service._lock:
        service._process = owner
        service._set_owner_state_locked(owner, "online", header=b"header")
        service._relay_cluster_locked(packet_cluster(0, [True]), 94.5)
        service._owner_deadline = 100.5
    thread = Thread(target=start)
    thread.start()
    try:
        assert entered.wait(5)
        assert reservation[0].first == 94.5
        clock[0] = 101
        for _ in range(3):
            status = service.status()
            assert status["capture_state"] == "failed"
            assert "stalled" in status["error"]
            assert not status["preroll_available"]
        assert service._buffer.reservation is None
        assert reservation[0].error
        assert not reservation[0].entries
        assert service._header is None
    finally:
        release.set()
        thread.join(5)
        service.close()
    assert not thread.is_alive()
    assert len(results) == 1 and "stalled" in results[0]
    assert not list(tmp_path.glob("*watchdog-expiry*"))


def test_seeded_capture_state_machine(tmp_path, monkeypatch):
    import visualz.capture as capture_module

    rng = random.Random(270047)
    clock = [1000.0]
    monkeypatch.setattr("visualz.capture.time.monotonic", lambda: clock[0])
    service = Service(expected_uuid="fake")
    owner_state = {"code": None}
    pts = [0]

    def outside_lock():
        assert service._lock.acquire(blocking=False)
        service._lock.release()

    class Drive(FakeDrive):
        low_space = False

        def check_space(self, minimum):
            outside_lock()
            return super().check_space(minimum)

        def create(self, name):
            outside_lock()
            if self.low_space:
                # Enough for the reserve alone, never for reserve plus pre-roll.
                self.free = service.minimum_free_bytes
            return super().create(name)

        def discard(self, name, fd):
            outside_lock()
            return super().discard(name, fd)

        def close(self):
            outside_lock()
            super().close()

    class Recording:
        def __init__(self, service, drive, fd, path, header, owner):
            outside_lock()
            self.drive, self.fd, self.owner = drive, fd, owner
            self.end, self._commit = Event(), Event()
            self.queue = Queue(16)
            self.pending, self.error = True, None
            self.metadata, self.preroll, self.fallback = {}, (), None
            self.process = SimpleNamespace(poll=lambda: None)
            self.closed = False

        def _status_locked(self):
            return dict(
                recording=not self.end.is_set(),
                pending=self.pending and not self.end.is_set(),
                error=self.error,
                **self.metadata,
            )

        def status(self):
            with service._lock:
                return self._status_locked()

        def stop(self):
            outside_lock()
            self.end.set()
            if not self.closed:
                os.close(self.fd)
                self.drive.close()
                self.closed = True

        def abort(self):
            self.end.set()

    monkeypatch.setattr(capture_module, "_Recording", Recording)

    def restart():
        owner_state["code"] = None
        service._process = SimpleNamespace(poll=lambda: owner_state["code"])
        service._set_owner_state_locked(service._process, "starting")
        service._set_owner_state_locked(service._process, "online", header=b"header")
        pts[0] = 0

    def arrive():
        recording = service._recording
        pending = recording is not None and recording.pending and not recording.end.is_set()
        # MJPEG-like clusters with more keyframes than queue slots, often as the
        # arrival that releases a pending take.
        if rng.random() < (0.5 if pending else 0.1):
            keys = [True] * rng.randrange(17, 21)
        else:
            keys = [rng.random() < 0.6 for _ in range(rng.randrange(1, 6))]
        clock[0] += len(keys) * 0.033
        if recording is not None:
            # The writer keeps up, so a single arrival must never overflow the queue.
            while not recording.queue.empty():
                recording.queue.get_nowait()
        service._relay_cluster_locked(packet_cluster(pts[0], keys), clock[0])
        if pending and len(keys) > 16 and not recording.pending:
            edges["large_release"] += 1
        if recording is not None:
            assert recording.queue.qsize() <= 1
            assert recording.error != "Video recording queue overflow"
        service._owner_deadline = clock[0] + 5
        pts[0] += len(keys) * 33

    # Setup callbacks interleave arrival and failure with a real API Start.
    setup_action = [None]

    def setup(uuid):
        with service._lock:
            if setup_action[0] == "arrival":
                arrive()
            elif setup_action[0] == "failure":
                service._fail_owner_locked(service._process, "injected setup failure")
            elif setup_action[0] == "stall":
                service._owner_deadline = clock[0] - 0.1
        service.status()
        drive = Drive(tmp_path)
        drive.low_space = setup_action[0] == "low_space"
        return drive

    service.drive_factory = setup
    with service._lock:
        restart()
    counts = {
        name: 0
        for name in [
            "arrival",
            "bytes",
            "time",
            "expiry",
            "failure",
            "stall",
            "start",
            "stop",
            "status",
        ]
    }
    edges = {"low_space": 0, "large_release": 0}
    try:
        for iteration in range(8000):
            clock[0] += rng.random() * 0.15
            action = rng.choice(list(counts))
            counts[action] += 1
            if action == "arrival":
                with service._lock:
                    if service._owner_state != "online":
                        restart()
                    arrive()
            elif action == "bytes":
                service.preroll_max_bytes = rng.randrange(8, 1000)
            elif action == "time":
                service.preroll_max_seconds = rng.uniform(0.02, 6)
            elif action == "expiry":
                clock[0] += rng.uniform(0.1, 7)
            elif action == "failure":
                with service._lock:
                    if rng.random() < 0.5:
                        owner_state["code"] = 1
                    else:
                        service._fail_owner_locked(service._process, "injected failure")
            elif action == "stall":
                with service._lock:
                    service._owner_deadline = clock[0] - 0.1
            elif action == "start":
                service.stop_recording()
                if rng.random() < 0.5:
                    clock[0] += service.preroll_max_seconds  # cold start: history expires
                requested = clock[0] - rng.uniform(0, 3)
                setup_action[0] = rng.choice([None, "arrival", "failure", "stall", "low_space"])
                try:
                    result = service.start_recording(f"random-{iteration}", requested)
                except ValueError:
                    assert not service.status()["streaming"]
                except OSError as error:
                    assert setup_action[0] == "low_space"
                    assert "reserve" in str(error)
                    assert not list(tmp_path.glob(f"*random-{iteration}-*"))
                    assert service._recording is None or service._recording.end.is_set()
                    edges["low_space"] += 1
                else:
                    entries = list(service._buffer.entries)
                    eligible = [entry for entry in entries if entry.monotonic <= requested]
                    expected = (
                        max(eligible, key=lambda entry: entry.monotonic)
                        if eligible
                        else min(entries, key=lambda entry: entry.monotonic)
                        if entries
                        else None
                    )
                    assert result["pending"] == (expected is None)
                    if expected is not None:
                        assert result["first_video_frame_monotonic"] == expected.monotonic
                        assert result["take_offset_ms"] == pytest.approx(
                            (requested - expected.monotonic) * 1000
                        )
                    else:
                        with service._lock:
                            arrive()
            elif action == "stop":
                service.stop_recording()
            status = service.status()
            assert status["preroll_bytes"] <= service.preroll_max_bytes
            assert all(
                clock[0] - entry.monotonic <= service.preroll_max_seconds
                for entry in service._buffer.entries
            )
            if not status["streaming"]:
                assert service._buffer.reservation is None
                assert not service._buffer.entries
            assert service._buffer.reservation is None
        assert all(count > 600 for count in counts.values())
        assert all(count > 15 for count in edges.values()), edges
    finally:
        service.close()
