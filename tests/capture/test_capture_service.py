from io import BytesIO
import os
from pathlib import Path
import subprocess
import sys
import time

from PIL import Image
import pytest

from visualz.capture import CLUSTER, Service, clusters


def wait_for(predicate):
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.01)
    pytest.fail("capture did not reach expected state")


@pytest.fixture
def fake_ffmpeg(tmp_path):
    script = tmp_path / "ffmpeg"
    script.write_text(
        f"#!{sys.executable}\n"
        + r"""
import os, sys, time
from pathlib import Path
args = sys.argv[1:]
if '-count_packets' in args:
    import json
    count = int(b'\xa3\x85' in Path(args[-1]).read_bytes())
    print(json.dumps({'streams': [{'nb_read_packets': str(count)}]}))
    sys.exit(0)
if 'v4l2' in args:
    if '-hwaccel' in args:
        sys.exit(1)
    fd = int(args[-1].split(':')[1])
    size = args[args.index('-vf') + 1].split('scale=')[-1]
    w, h = map(int, size.split(':'))
    os.write(1, b'fake-matroska-header')
    while True:
        os.write(fd, bytes([100, 50, 20]) * w * h)
        os.write(1, b'\x1f\x43\xb6\x75\x87\xa3\x85\x81\x00\x00\x80x')
        time.sleep(0.02)
else:
    fd = int(args[-1].split(':')[1])
    while True:
        data = os.read(0, 65536)
        if not data:
            break
        os.write(fd, data)
"""
    )
    script.chmod(0o755)
    return str(script)


class FakeDrive:
    free = 1024**3

    def __init__(self, path):
        self.path = path
        self.closed = False

    def check_space(self, minimum):
        if self.free < minimum:
            raise OSError("reserve")
        return self.free

    def create(self, name):
        return os.open(self.path / name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o640)

    def discard(self, name, fd):
        (self.path / name).unlink()

    def close(self):
        self.closed = True


@pytest.fixture
def capture(tmp_path, fake_ffmpeg):
    drives = []

    def factory(uuid):
        assert uuid == "pinned-uuid"
        drive = FakeDrive(tmp_path)
        drives.append(drive)
        return drive

    service = Service(
        frame_size=(8, 4),
        ffmpeg=fake_ffmpeg,
        ffprobe=fake_ffmpeg,
        expected_uuid="pinned-uuid",
        drive_factory=factory,
    )
    service.start()
    try:
        wait_for(lambda: service.status()["streaming"])
        yield service, drives
    finally:
        service.close()


def test_frames_snapshot_and_recording_share_owner(capture):
    service, drives = capture
    wait_for(lambda: service.status()["frames"] > 2)
    owner = service._process.pid
    image = service.latest_frame()
    image.putpixel((0, 0), (0, 0, 0))
    assert service.snapshot().getpixel((0, 0)) == (100, 50, 20)
    assert service.status()["decoder"] == "software"
    assert service.status()["restarts"] >= 1  # failed VAAPI has fallen back
    wait_for(lambda: service.status()["dropped_frames"] > 0)
    result = service.start_recording("take123", take_timestamp="2026-12-03_10-00-00")
    assert Path(result["file"]).name == "2026-12-03_10-00-00-take123-camera.mp4"
    wait_for(lambda: service.status()["file_size"] > 0)
    assert service.status()["free_bytes"] == FakeDrive.free
    assert service._process.pid == owner
    assert service.snapshot().size == (8, 4)
    result = service.stop_recording()
    assert not result["recording"]
    assert drives[0].closed
    assert Path(result["file"]).read_bytes().startswith(b"fake-matroska-header")
    assert service._process.pid == owner
    service.start_recording()
    wait_for(lambda: service.status()["file_size"] > 0)
    assert service._process.pid == owner


def test_space_guard_and_safe_names(capture):
    service, drives = capture
    for name in ("../take", "a/b", "", ".hidden", "x" * 129):
        with pytest.raises(ValueError, match="take id"):
            service.start_recording(name)
    service.minimum_free_bytes = FakeDrive.free + 1
    with pytest.raises(OSError, match="reserve"):
        service.start_recording("low")
    assert drives[-1].closed
    assert not list(drives[-1].path.glob("*camera*"))


def test_low_disk_stops_muxer_without_stopping_capture(capture):
    service, drives = capture
    service.start_recording("low-during-take")
    wait_for(lambda: service.status()["file_size"] > 0)
    drives[-1].free = 0
    wait_for(lambda: not service._recording.thread.is_alive())
    assert "reserve" in service.status()["error"]
    assert service.status()["streaming"]
    assert drives[-1].closed


def test_capture_supervision_finalizes_recording_and_restarts(capture):
    service, drives = capture
    service.start_recording("interrupted")
    wait_for(lambda: service.status()["file_size"] > 0)
    process = service._process
    process.kill()
    wait_for(lambda: service._process is not None and service._process.pid != process.pid)
    wait_for(lambda: service.status()["streaming"])
    assert not service.status()["recording"]
    assert drives[-1].closed
    assert service._recording.process.poll() == 0
    stopped = service.stop_recording()
    assert "Camera capture exited" in stopped["error"]
    assert stopped["video_packets"] > 0
    assert stopped["streaming"]
    # A failed start must not erase the previous take's failure.
    reserve = service.minimum_free_bytes
    service.minimum_free_bytes = FakeDrive.free + 1
    with pytest.raises(OSError, match="reserve"):
        service.start_recording("failed-start")
    assert service.stop_recording()["error"] == stopped["error"]
    service.minimum_free_bytes = reserve
    assert service.start_recording("next-take")["error"] is None
    wait_for(lambda: service.status()["file_size"] > 0)
    assert service.stop_recording()["error"] is None


def test_muxer_failure_and_close_reap_children(capture):
    service, drives = capture
    service.start_recording("muxer-failed")
    recording = service._recording
    recording.process.kill()
    wait_for(lambda: not recording.thread.is_alive())
    assert service.status()["error"]
    assert drives[-1].closed
    owner = service._process
    service.close()
    assert owner.poll() is not None
    assert not service._thread.is_alive()


def test_commands_stream_copy_mic_vaapi_and_mjpeg():
    service = Service()
    command = service.command(99, True)
    assert command.count("/dev/video0") == 1
    assert command[command.index("-c:v") + 1] == "copy"
    assert "plughw:CARD=Tiny,DEV=0" in command
    assert "hwdownload,format=nv12,scale=640:360" in command
    assert command[-1] == "pipe:99"
    service = Service(input_format="mjpeg", microphone=None)
    command = service.command(99, False)
    assert "mjpeg" in command and "alsa" not in command
    assert "-hwaccel" not in command


def test_mjpeg_records_matroska(capture):
    service, _ = capture
    service.input_format = "mjpeg"
    result = service.start_recording("zoom")
    assert result["file"].endswith("-camera.mkv")
    wait_for(lambda: service.status()["file_size"] > 0)
    service.stop_recording()


def test_cluster_boundaries_and_limits():
    class SmallReads(BytesIO):
        def read(self, size):
            return super().read(min(3, size))

    data = b"header" + CLUSTER + b"\x84data" + CLUSTER + b"\x81x"
    assert list(clusters(SmallReads(data))) == [
        (b"header", CLUSTER + b"\x84data"),
        (b"header", CLUSTER + b"\x81x"),
    ]
    with pytest.raises(ValueError, match="limit"):
        list(clusters(BytesIO(b"header" + CLUSTER + b"\x01" + b"\xff" * 7)))


def test_still_worker_uses_service_and_keeps_picture_processing(tmp_path, monkeypatch):
    from visualz.camera import Worker
    from visualz.state import Store

    class Capture:
        device = "/dev/video0"

        def snapshot(self):
            return Image.new("RGB", (40, 20), "white")

    def busy(*args, **kwargs):
        pytest.fail("still worker reopened the camera")

    monkeypatch.setattr(subprocess, "Popen", busy)
    store = Store(tmp_path)
    worker = Worker(store, capture_service=Capture())
    config = dict(device=None, mirror=True, rotation=90, brightness=-0.5, keep_count=2, save=True)
    try:
        for _ in range(3):
            worker._take("set", config)
        assert len(worker.photos("set")) == 2
        assert worker.latest("set").size == (20, 40)
        assert worker.latest("set").getpixel((0, 0)) == (127, 127, 127)
        assert len(list((tmp_path / "camera/set").glob("*.jpg"))) == 2
        worker._delete("set")
        assert worker.latest("set") is None

    finally:
        store.close()


def test_no_frame_or_uuid_fails_without_starting_a_process():
    service = Service()
    assert service.latest_frame() is None
    with pytest.raises(ValueError, match="current camera frame"):
        service.snapshot()
    with pytest.raises(ValueError, match="not streaming"):
        service.start_recording()
    from types import SimpleNamespace

    service._process = SimpleNamespace(poll=lambda: None)
    with service._lock:
        service._set_owner_state_locked(service._process, "online", header=b"header")
    with pytest.raises(ValueError, match="UUID"):
        service.start_recording()
    with pytest.raises(ValueError, match="timestamp"):
        service.start_recording("id", take_timestamp="../bad")


def test_stalled_capture_is_detected():
    from types import SimpleNamespace

    service = Service()
    owner = SimpleNamespace(poll=lambda: None)
    with service._lock:
        service._process = owner
        service._set_owner_state_locked(owner, "online", header=b"header")
        service._owner_deadline = time.monotonic() - 1
        assert "stalled" in service._owner_error_locked(owner)
        assert service._owner_state == "failed"


def test_recording_backpressure_does_not_block_live_frames(capture, monkeypatch):
    from threading import Event
    from visualz.capture import _Recording

    service, _ = capture
    release = Event()
    original_write = _Recording._write

    def paused_write(recording, data):
        assert release.wait(3)
        original_write(recording, data)

    monkeypatch.setattr(_Recording, "_write", paused_write)
    service.start_recording("slow-disk")
    recording = service._recording
    before = service.status()["frames"]
    try:
        wait_for(lambda: recording.end.is_set())
        assert "overflow" in recording.error
        assert service.status()["frames"] > before + 10
        assert service.snapshot().size == (8, 4)
    finally:
        release.set()
        recording.thread.join(5)
    assert not recording.thread.is_alive()


def test_zero_video_packets_fail_validation(capture, monkeypatch):
    service, _ = capture
    with service._lock:
        service._buffer.entries.clear()
        monkeypatch.setattr(service._buffer, "append", lambda cluster, clock: [])
    service.start_recording("no-keyframe")
    time.sleep(0.1)
    assert service.status()["pending"]
    result = service.stop_recording()
    assert result["video_packets"] == 0
    assert "no video packets" in result["error"]


def test_recording_periodically_syncs_and_syncs_on_stop(capture, monkeypatch):
    service, _ = capture
    original = os.fsync
    synced = []

    def sync(fd):
        synced.append((fd, time.monotonic()))
        original(fd)

    monkeypatch.setattr(os, "fsync", sync)
    service.start_recording("durable")
    recording = service._recording
    wait_for(lambda: any(fd == recording.fd for fd, _ in synced))
    assert recording.thread.is_alive()
    count = len(synced)
    assert synced[0][1] - recording.started < 2
    service.stop_recording()
    assert len(synced) > count
    assert service.status()["error"] is None


def test_snapshot_copy_does_not_hold_frame_lock():
    from threading import Event, Thread, current_thread

    service = Service()
    copying, release, rendered = Event(), Event(), Event()

    class GatedImage:
        def copy(self):
            if current_thread().name == "snapshot-test":
                copying.set()
                assert release.wait(2)
            return Image.new("RGB", (1, 1))

    service._frame, service._frame_time = GatedImage(), time.monotonic()
    snapshot = Thread(target=service.snapshot, name="snapshot-test")
    snapshot.start()
    assert copying.wait(1)

    def render():
        assert service.latest_frame().size == (1, 1)
        rendered.set()

    caller = Thread(target=render)
    caller.start()
    try:
        assert rendered.wait(0.5)
    finally:
        release.set()
        snapshot.join(2)
        caller.join(2)


def test_frame_access_drops_on_lock_contention():
    from threading import Event, Thread

    service = Service()
    finished = Event()

    def read():
        assert service.latest_frame() is None
        with pytest.raises(ValueError, match="busy"):
            service.snapshot()
        finished.set()

    service._lock.acquire()
    caller = Thread(target=read)
    caller.start()
    try:
        assert finished.wait(0.5)
    finally:
        service._lock.release()
        caller.join(2)


def test_close_cannot_join_a_restarted_generation(fake_ffmpeg, monkeypatch):
    from threading import Event, Thread

    service = Service(frame_size=(8, 4), ffmpeg=fake_ffmpeg, vaapi=False)
    exited, release, closed = Event(), Event(), Event()
    original = service._run

    def gated_run():
        original()
        exited.set()
        assert release.wait(3)

    monkeypatch.setattr(service, "_run", gated_run)
    service.start()
    wait_for(lambda: service.status()["streaming"])
    old_thread, process = service._thread, service._process
    closer = Thread(target=lambda: (service.close(), closed.set()))
    closer.start()
    assert exited.wait(2)
    try:
        with pytest.raises(ValueError, match="closing"):
            service.start()
        assert service._thread is old_thread
        assert not closed.is_set()
    finally:
        release.set()
        closer.join(3)
    assert closed.is_set()
    assert process.poll() is not None
    assert not old_thread.is_alive()
    # A later explicit start is a new generation with its own complete close.
    monkeypatch.setattr(service, "_run", original)
    service.start()
    wait_for(lambda: service.status()["streaming"])
    process = service._process
    service.close()
    assert process.poll() is not None
    assert not service._thread.is_alive()


def test_stop_close_and_capture_exit_reap_all_children(capture):
    from threading import Barrier, Thread

    service, _ = capture
    service.start_recording("concurrent-stop")
    wait_for(lambda: service.status()["file_size"] > 0)
    owner, muxer = service._process, service._recording.process
    gate = Barrier(3)
    errors = []

    def finish(action):
        gate.wait()
        try:
            action()
        except Exception as exc:
            errors.append(exc)

    stopper = Thread(target=finish, args=(service.stop_recording,))
    closer = Thread(target=finish, args=(service.close,))
    stopper.start()
    closer.start()
    gate.wait()
    owner.kill()
    stopper.join(5)
    closer.join(5)
    assert not errors
    assert not stopper.is_alive() and not closer.is_alive()
    assert owner.poll() is not None
    assert muxer.poll() is not None
    assert not service._thread.is_alive()


def test_deliberate_close_does_not_fail_the_take(capture):
    service, _ = capture
    service.start_recording("deliberate-close")
    wait_for(lambda: service.status()["file_size"] > 0)
    service.close()
    result = service.stop_recording()
    assert result["video_packets"] > 0
    assert not result["recording"]
    assert result["error"] is None


def test_stop_observes_dead_owner_before_supervisor_handles_eof(capture, monkeypatch):
    from threading import Event

    service, _ = capture
    service.start_recording("dead-before-stop")
    wait_for(lambda: service.status()["file_size"] > 0)
    owner = service._process
    eof, release = Event(), Event()
    original_read = owner.stdout.read

    def gated_read(size):
        data = original_read(size)
        if not data:
            eof.set()
            assert release.wait(10)
        return data

    monkeypatch.setattr(owner.stdout, "read", gated_read)
    owner.kill()
    owner.wait(timeout=2)
    try:
        assert eof.wait(2)
        result = service.stop_recording()
        assert result["video_packets"] > 0
        assert "Camera capture exited" in result["error"]
        assert not service.status()["streaming"]
        with pytest.raises(ValueError, match="exited"):
            service.start_recording("already-dead")
    finally:
        release.set()
    wait_for(lambda: service._process is not None and service._process is not owner)
    wait_for(lambda: service.status()["streaming"])
    assert service.stop_recording()["error"] == result["error"]


@pytest.mark.parametrize("close_owner", [False, True])
@pytest.mark.parametrize("pause_at", ["drive", "muxer", "worker"])
def test_start_rejects_owner_lost_during_setup(capture, monkeypatch, pause_at, close_owner):
    from threading import Event, Thread

    service, drives = capture
    service.start_recording("previous-take")
    wait_for(lambda: service.status()["file_size"] > 0)
    previous_status = service.stop_recording()
    previous = service._recording
    owner = service._process
    paused, release = Event(), Event()
    muxers, outcomes = [], []

    class GatedDrive(FakeDrive):
        def create(self, name):
            fd = super().create(name)
            if pause_at == "drive":
                paused.set()
                assert release.wait(10)
            return fd

    drive = GatedDrive(drives[-1].path)
    service.drive_factory = lambda uuid: drive
    original_popen = subprocess.Popen

    def popen(command, **kwargs):
        process = original_popen(command, **kwargs)
        if pause_at == "muxer" and "v4l2" not in command:
            muxers.append(process)
            paused.set()
            assert release.wait(10)
        return process

    monkeypatch.setattr(subprocess, "Popen", popen)
    original_thread_start = Thread.start

    def thread_start(thread):
        original_thread_start(thread)
        if pause_at == "worker" and thread.name == "camera-recording":
            paused.set()
            assert release.wait(10)

    monkeypatch.setattr(Thread, "start", thread_start)

    def start_take():
        try:
            outcomes.append(service.start_recording("offline-start"))
        except Exception as exc:
            outcomes.append(exc)

    starter = Thread(target=start_take)
    closer = None
    starter.start()
    try:
        assert paused.wait(2)
        if close_owner:
            closer = Thread(target=service.close)
            closer.start()
            wait_for(lambda: service._closing)
        else:
            owner.kill()
            owner.wait(timeout=2)
        wait_for(lambda: service._header is None)
    finally:
        release.set()
        starter.join(5)
        if closer is not None:
            closer.join(5)
            assert not closer.is_alive()
    assert not starter.is_alive()
    assert len(outcomes) == 1 and isinstance(outcomes[0], ValueError), outcomes
    assert any(reason in str(outcomes[0]) for reason in ("offline", "exited", "closing"))
    assert service._recording is previous
    assert previous.status()["file"] == previous_status["file"]
    assert not list(drive.path.glob("*offline-start*"))
    assert drive.closed
    assert all(process.poll() is not None for process in muxers)


def test_start_rejects_muxer_dead_before_commit(capture, monkeypatch):
    import visualz.capture as capture_module

    service, drives = capture
    created = []
    original = capture_module._Recording

    def dead_muxer(*args, **kwargs):
        recording = original(*args, **kwargs)
        recording.process.kill()
        recording.process.wait(timeout=2)
        created.append(recording)
        return recording

    monkeypatch.setattr(capture_module, "_Recording", dead_muxer)
    with pytest.raises(OSError, match="muxer exited during setup"):
        service.start_recording("dead-muxer")
    assert not created[0].thread.is_alive()
    assert drives[-1].closed
    assert not list(drives[-1].path.glob("*dead-muxer*"))
    assert service._recording is None


@pytest.mark.parametrize("active_take", [False, True])
def test_stalled_owner_is_unavailable_before_retirement(capture, monkeypatch, active_take):
    import signal
    from threading import Event, current_thread

    service, drives = capture
    if active_take:
        service.start_recording("before-stall")
        wait_for(lambda: service.status()["file_size"] > 0)
    owner = service._process
    failed, release = Event(), Event()
    original_lock = service._lock

    class GateAfterFailure:
        def acquire(self, *args, **kwargs):
            return original_lock.acquire(*args, **kwargs)

        def release(self):
            original_lock.release()
            if (
                current_thread() is service._thread
                and not failed.is_set()
                and service._error == "Camera capture stalled"
            ):
                failed.set()
                assert release.wait(10)

        def __enter__(self):
            self.acquire()
            return self

        def __exit__(self, *args):
            self.release()

    monkeypatch.setattr(service, "_lock", GateAfterFailure())
    owner.send_signal(signal.SIGSTOP)
    try:
        assert failed.wait(10)
        assert owner.poll() is None
        owner.send_signal(signal.SIGCONT)
        status = service.status()
        assert not status["streaming"]
        assert status["capture_state"] == "failed"
        if active_take:
            result = service.stop_recording()
            assert "stalled" in result["error"]
            assert result["video_packets"] > 0
        before = len(drives)
        with pytest.raises(ValueError, match="stalled"):
            service.start_recording("after-stall")
        assert len(drives) == before
        if drives:
            assert not list(drives[-1].path.glob("*after-stall*"))
    finally:
        owner.send_signal(signal.SIGCONT)
        release.set()
    wait_for(lambda: service._process is not None and service._process is not owner)
    wait_for(lambda: service.status()["streaming"])
    assert service.status()["capture_state"] == "online"


@pytest.mark.parametrize("action", ["start", "stop"])
def test_watchdog_decision_and_fault_publication_exclude_recording_actions(
    capture, monkeypatch, action
):
    import signal
    from threading import Event, Thread, current_thread

    service, drives = capture
    if action == "stop":
        service.start_recording("interrupted-at-watchdog")
        wait_for(lambda: service.status()["file_size"] > 0)
    owner = service._process
    decided, release, attempted, finished = Event(), Event(), Event(), Event()
    original_fail = service._fail_owner_locked
    outcomes = []

    def gated_fail(process, error):
        if current_thread() is service._thread and error == "Camera capture stalled":
            decided.set()
            assert release.wait(5)
        original_fail(process, error)

    monkeypatch.setattr(service, "_fail_owner_locked", gated_fail)
    owner.send_signal(signal.SIGSTOP)
    with service._lock:
        service._owner_deadline = time.monotonic() - 1

    def invoke():
        attempted.set()
        try:
            outcomes.append(
                service.start_recording("during-decision")
                if action == "start"
                else service.stop_recording()
            )
        except Exception as exc:
            outcomes.append(exc)
        finally:
            finished.set()

    caller = Thread(target=invoke)
    try:
        assert decided.wait(2)
        assert owner.poll() is None
        # This is the former decision/publication gap, now inside the state lock.
        acquired = service._lock.acquire(blocking=False)
        if acquired:
            service._lock.release()
        assert not acquired
        caller.start()
        assert attempted.wait(1)
        assert not finished.wait(0.1)
    finally:
        owner.send_signal(signal.SIGCONT)
        release.set()
        if caller.ident is not None:
            caller.join(5)
    assert finished.is_set()
    if action == "start":
        assert isinstance(outcomes[0], ValueError), outcomes
        assert service._recording is None
        assert not drives
    else:
        assert isinstance(outcomes[0], dict), outcomes
        assert "stalled" in outcomes[0]["error"]
        assert outcomes[0]["video_packets"] > 0
    wait_for(lambda: service._process is not None and service._process is not owner)
    wait_for(lambda: service.status()["streaming"])
    if action == "stop":
        assert "stalled" in service.stop_recording()["error"]


@pytest.mark.parametrize("action", ["start", "stop"])
def test_recording_action_checks_expired_deadline_before_supervisor_decides(
    capture, monkeypatch, action
):
    import signal
    from threading import Event, current_thread
    import visualz.capture as capture_module

    service, drives = capture
    if action == "stop":
        service.start_recording("before-expiry")
        wait_for(lambda: service.status()["file_size"] > 0)
    owner = service._process
    paused, release = Event(), Event()
    original_select = capture_module.select.select

    def gated_select(*args):
        if current_thread() is service._thread and not paused.is_set():
            paused.set()
            assert release.wait(5)
        return original_select(*args)

    monkeypatch.setattr(capture_module.select, "select", gated_select)
    owner.send_signal(signal.SIGSTOP)
    try:
        assert paused.wait(2)
        with service._lock:
            service._owner_deadline = time.monotonic() - 1
        if action == "start":
            with pytest.raises(ValueError, match="stalled"):
                service.start_recording("expired-before-supervisor")
            assert not drives
        else:
            result = service.stop_recording()
            assert "stalled" in result["error"]
            assert result["video_packets"] > 0
        assert service.status()["capture_state"] == "failed"
    finally:
        owner.send_signal(signal.SIGCONT)
        release.set()


@pytest.mark.parametrize("pause_at", ["thread", "process"])
def test_close_during_capture_launch_does_not_hold_state_lock_or_publish_owner(
    fake_ffmpeg, monkeypatch, pause_at
):
    from threading import Event, Thread

    service = Service(frame_size=(8, 4), ffmpeg=fake_ffmpeg, vaapi=False)
    paused, release, closed = Event(), Event(), Event()
    processes, errors = [], []
    original_start, original_popen = Thread.start, subprocess.Popen

    def thread_start(thread):
        if pause_at == "thread" and thread.name == "camera-capture":
            paused.set()
            assert release.wait(5)
        original_start(thread)

    def popen(command, **kwargs):
        process = original_popen(command, **kwargs)
        processes.append(process)
        if pause_at == "process":
            paused.set()
            assert release.wait(5)
        return process

    monkeypatch.setattr(Thread, "start", thread_start)
    monkeypatch.setattr(subprocess, "Popen", popen)

    def start():
        try:
            service.start()
        except Exception as exc:
            errors.append(exc)

    def close():
        service.close()
        closed.set()

    starter, closer = Thread(target=start), Thread(target=close)
    starter.start()
    try:
        assert paused.wait(2)
        acquired = service._lock.acquire(blocking=False)
        if acquired:
            service._lock.release()
        assert acquired
        closer.start()
        wait_for(lambda: service._closing)
    finally:
        release.set()
        starter.join(5)
        if closer.ident is not None:
            closer.join(5)
        service.close()
    assert not errors
    assert closed.is_set()
    assert not service._thread.is_alive()
    assert service._process is None
    assert service.status()["capture_state"] == "offline"
    assert all(process.poll() is not None for process in processes)


def test_explicit_hw_microphone_uses_alsa_adaptation():
    command = Service(microphone="hw:CARD=Tiny,DEV=0").command(99, False)
    assert command[command.index("alsa") + 2] == "plughw:CARD=Tiny,DEV=0"
    assert "hw:CARD=Tiny,DEV=0" not in command


def test_preview_drops_require_a_recent_reader(monkeypatch):
    service = Service(frame_size=(1, 1))
    owner = object()
    service._process = owner
    service._owner_state = "online"
    now = 10.0
    monkeypatch.setattr("visualz.capture.time.monotonic", lambda: now)

    def frames(count):
        service._read_frames(BytesIO(b"\x01\x02\x03" * count), owner)

    # Opening the preview before the first image does not activate a reader.
    assert service.latest_frame() is None
    frames(5)
    assert service._frames == 5
    assert service._dropped == 0
    assert service.latest_frame().size == (1, 1)
    frames(1)
    assert service._dropped == 0
    frames(2)
    assert service._dropped == 2
    now += 1.1
    frames(5)
    assert service._dropped == 2
    service.latest_frame()
    frames(2)
    assert service._dropped == 3


@pytest.mark.parametrize("high_fd", [False, True])
def test_failed_capture_logs_bounded_stderr(tmp_path, caplog, monkeypatch, high_fd):
    if high_fd:
        import fcntl

        original_popen = subprocess.Popen

        def popen(*args, **kwargs):
            process = original_popen(*args, **kwargs)
            fd = fcntl.fcntl(process.stderr, fcntl.F_DUPFD_CLOEXEC, 1024)
            process.stderr.close()
            process.stderr = os.fdopen(fd, "rb", buffering=0)
            assert process.stdout.fileno() < 1024 <= process.stderr.fileno()
            return process

        monkeypatch.setattr(subprocess, "Popen", popen)
    script = tmp_path / "failed-ffmpeg"
    script.write_text(
        f"#!{sys.executable}\n"
        "import os, sys\n"
        "os.write(2, b'x' * 100000 + b'cannot set channel count to 2\\n')\n"
        "sys.exit(251)\n"
    )
    script.chmod(0o755)
    service = Service(ffmpeg=str(script), vaapi=False)
    service.start()
    try:
        wait_for(lambda: any("stderr tail:" in record.message for record in caplog.records))
        messages = [r.message for r in caplog.records if "stderr tail:" in r.message]
        assert "Camera capture exited (251)" in messages[0]
        assert messages[0].endswith("cannot set channel count to 2\n")
        assert len(messages[0].split("stderr tail: ", 1)[1]) == 4096
        assert "251" in service.status()["capture_error"]
    finally:
        service.close()


@pytest.mark.parametrize("operation", ["restart", "close"])
def test_inherited_stderr_does_not_block_capture_cleanup(tmp_path, operation, caplog):
    import signal
    from threading import Thread

    script = tmp_path / "inherited-stderr-ffmpeg"
    script.write_text(
        f"#!{sys.executable}\n"
        "import os, subprocess, sys, time\n"
        "from pathlib import Path\n"
        f"directory = Path({str(tmp_path)!r})\n"
        "first = not list(directory.glob('helper-*'))\n"
        "helper = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'], "
        "stdout=subprocess.DEVNULL)\n"
        "(directory / f'helper-{os.getpid()}').write_text(str(helper.pid))\n"
        "os.write(2, b'helper retains stderr\\n')\n"
        f"if first and {operation == 'restart'!r}: sys.exit(251)\n"
        "time.sleep(60)\n"
    )
    script.chmod(0o755)
    service = Service(ffmpeg=str(script), vaapi=False)
    closer = None
    service.start()
    try:
        wait_for(lambda: list(tmp_path.glob("helper-*")))
        if operation == "restart":
            deadline = time.monotonic() + 2
            while len(list(tmp_path.glob("helper-*"))) < 2 and time.monotonic() < deadline:
                time.sleep(0.01)
            assert len(list(tmp_path.glob("helper-*"))) == 2
            assert service.status()["restarts"] >= 1
            assert any("Camera capture exited (251)" in r.message
                       and "helper retains stderr" in r.message for r in caplog.records)
        closer = Thread(target=service.close, daemon=True)
        closer.start()
        closer.join(2)
        assert not closer.is_alive(), "capture close waited for inherited stderr EOF"
    finally:
        for marker in tmp_path.glob("helper-*"):
            try:
                os.kill(int(marker.read_text()), signal.SIGTERM)
            except ProcessLookupError:
                pass
        if closer:
            closer.join(5)
        service.close()
