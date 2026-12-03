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
if 'v4l2' in args:
    if '-hwaccel' in args:
        sys.exit(1)
    fd = int(args[-1].split(':')[1])
    size = args[args.index('-vf') + 1].split('scale=')[-1]
    w, h = map(int, size.split(':'))
    os.write(1, b'fake-matroska-header')
    while True:
        os.write(fd, bytes([100, 50, 20]) * w * h)
        os.write(1, b'\x1f\x43\xb6\x75\x84data')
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
        frame_size=(8, 4), ffmpeg=fake_ffmpeg, expected_uuid="pinned-uuid", drive_factory=factory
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
    assert service.status()["dropped_frames"] > 0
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
    assert "hw:CARD=Tiny,DEV=0" in command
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
        with pytest.raises(ValueError, match="differs"):
            worker._capture(dict(config, device="/dev/video1"))
    finally:
        store.close()


def test_no_frame_or_uuid_fails_without_starting_a_process():
    service = Service()
    assert service.latest_frame() is None
    with pytest.raises(ValueError, match="current camera frame"):
        service.snapshot()
    with pytest.raises(ValueError, match="not streaming"):
        service.start_recording()
    service._header = b"header"
    with pytest.raises(ValueError, match="UUID"):
        service.start_recording()
    with pytest.raises(ValueError, match="timestamp"):
        service.start_recording("id", take_timestamp="../bad")


def test_stalled_capture_is_detected():
    read_fd, write_fd = os.pipe()
    try:
        with os.fdopen(read_fd, "rb", buffering=0) as stream:
            with pytest.raises(OSError, match="stalled"):
                list(clusters(stream, timeout=0.01))
    finally:
        os.close(write_fd)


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
