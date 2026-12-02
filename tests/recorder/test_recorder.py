import errno
import json
import os
import subprocess
import sys
import wave

from aiohttp import web, ClientSession
import numpy as np
import pytest

from visualz.recorder import drives
from visualz.recorder.api import create_app
from visualz.recorder.capture import NativeCapture
from visualz.recorder.service import Recorder
from visualz.recorder.sim import SimCapture
from visualz.recorder.writer import TakeWriter, pcm_bytes


class TestDrive:
    __test__ = False

    def __init__(self, path):
        self.fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
        self.present = True

    def check(self):
        if not self.present:
            raise OSError("USB mount removed")
        return 100_000_000

    def check_space(self, required_bytes=0):
        return self.check()

    def close(self):
        os.close(self.fd)


def unpack(data, depth):
    width = depth // 8
    return [
        int.from_bytes(data[i : i + width], "little", signed=True)
        for i in range(0, len(data), width)
    ]


@pytest.mark.parametrize("depth", [16, 24])
def test_sparse_pcm_pause_dropouts_segments(tmp_path, depth):
    source = SimCapture(channels=18, rate=48000, period=6)
    recorder = Recorder(source, tmp_path, TestDrive, segment_bytes=7 * (depth // 8))
    try:
        recorder.record(channels=[1, 3, 18], bit_depth=depth, gig_name="Band/Set")
        first, _ = source.read()
        first[0, :] = -2147483648
        first[1, :] = 2147483647
        recorder.submit(first)
        recorder.pause()
        elapsed = recorder.status()["elapsed"]
        recorder.submit(first, missing=123)
        assert recorder.status()["elapsed"] == elapsed
        recorder.resume()
        second, _ = source.read()
        recorder.submit(second, missing=3)
        recorder.stop()
        status = recorder.status()
        assert status["frames"] == status["written_frames"] == 15
        assert status["elapsed"] == 15 / 48000
        assert status["dropouts"] == 1
        take = tmp_path / status["take"]
        assert take.name.startswith("Band_Set-")
        expected = np.concatenate([first, np.zeros((3, 18), np.int32), second])
        for ch in (1, 3, 18):
            segments = [take / f"ch-{ch:02d}.wav"] + sorted(take.glob(f"ch-{ch:02d}-part-*.wav"))
            actual = []
            for path in segments:
                with wave.open(str(path)) as audio:
                    assert (audio.getnchannels(), audio.getsampwidth(), audio.getframerate()) == (
                        1,
                        depth // 8,
                        48000,
                    )
                    actual.extend(unpack(audio.readframes(audio.getnframes()), depth))
            assert actual == (expected[:, ch - 1] >> (32 - depth)).tolist()
        assert len(list(take.glob("*.wav"))) == 9
        metadata = json.loads((take / "take.json").read_text())
        assert metadata["dropouts"] == [{"frame": 6, "frames": 3}]
        assert [s["start_frame"] for s in metadata["segments"]] == [0, 7, 14]
        assert metadata["start_time"][-6] in "+-"
    finally:
        recorder.close()


def test_overflow_and_lost_tail_are_silence(tmp_path):
    recorder = Recorder(SimCapture(channels=2, rate=10), tmp_path, TestDrive, buffer_seconds=0.1)
    try:
        recorder.record(channels=[2])
        recorder.submit(np.ones((4, 2), dtype=np.int32) * 65536)
        recorder.stop()
        assert recorder.status()["dropouts"] == 1
        with wave.open(str(tmp_path / recorder.take / "ch-02.wav")) as audio:
            assert audio.readframes(4) == bytes(12)
    finally:
        recorder.close()


def test_mount_removal_stops_without_recreating_path(tmp_path):
    drive = TestDrive(tmp_path)
    recorder = Recorder(SimCapture(channels=2), tmp_path, lambda path: drive)
    try:
        recorder.record()
        recorder.submit(np.zeros((5, 2), np.int32))
        recorder.queue.join()
        original = tmp_path / recorder.take
        original.rename(tmp_path / "old-take")
        drive.present = False
        recorder.submit(np.zeros((5, 2), np.int32))
        recorder.queue.join()
        assert recorder.status()["state"] == "error"
        assert "removed" in recorder.status()["error"]
        assert not original.exists()
        with wave.open(str(tmp_path / "old-take" / "ch-01.wav")) as audio:
            assert audio.getnframes() == 0  # Last header checkpoint remains valid.
    finally:
        recorder.close()


def test_usb_only_and_replaced_mount_guard(tmp_path, monkeypatch):
    with pytest.raises(OSError, match="USB"):
        drives.USBDrive(tmp_path)
    mount = ("42", "8:1", tmp_path, "vfat")
    monkeypatch.setattr(drives, "selected_mount", lambda fd: mount)
    monkeypatch.setattr(drives, "mount_id", lambda fd: "42")
    drive = drives.USBDrive(tmp_path)
    try:
        monkeypatch.setattr(drives, "selected_mount", lambda path: ("43", *mount[1:]))
        with pytest.raises(OSError, match="removed or replaced"):
            drive.check()
    finally:
        drive.close()


def test_missing_directory_is_never_created(tmp_path):
    path = tmp_path / "missing"
    with pytest.raises(FileNotFoundError):
        drives.USBDrive(path)
    assert not path.exists()


@pytest.mark.parametrize("depth", [16, 24])
def test_pcm_extremes_against_integer_reference(depth):
    samples = np.array([-2147483648, -1, 0, 1, 65536, 2147483647], np.int32)
    expected = b"".join(
        (int(n) >> (32 - depth)).to_bytes(depth // 8, "little", signed=True) for n in samples
    )
    assert pcm_bytes(samples, depth) == expected


def test_unique_take_and_durable_header(tmp_path):
    drive = TestDrive(tmp_path)
    first = TakeWriter(drive, [1], 44100, 24, "Band")
    second = TakeWriter(drive, [1], 44100, 24, "Band")
    try:
        assert first.name != second.name
        first.write(np.ones((8, 1), np.int32) * 65536)
        first.flush()
        with wave.open(str(tmp_path / first.name / "ch-01.wav")) as audio:
            assert audio.getnframes() == 8
    finally:
        first.close()
        second.close()
        drive.close()


def test_native_full_width_real_libasound():
    capture = NativeCapture("null", channels=32, rate=44100)
    try:
        samples, missing = capture.read()
        assert samples.shape == (1024, 32)
        assert samples.dtype == np.int32
        assert missing == 0
        assert capture.rate == 44100
    finally:
        capture.close()


def test_bookworm_binding_subprocess():
    directory = os.environ.get("VISUALZ_BOOKWORM_ALSA_DIR", "")
    script = """
import sys
if sys.argv[1]: sys.path.insert(0, sys.argv[1])
from visualz.recorder.capture import NativeCapture
capture = NativeCapture('null', channels=32, rate=48000)
try:
    assert capture.read()[0].shape == (1024, 32)
finally:
    capture.close()
"""
    result = subprocess.run(
        [sys.executable, "-c", script, directory], capture_output=True, text=True, timeout=10
    )
    assert result.returncode == 0, result.stderr


def test_native_recovery_gap(monkeypatch):
    capture = NativeCapture("null", channels=32, rate=44100)
    try:
        monkeypatch.setattr(capture.pcm.lib, "snd_pcm_readi", lambda *args: -errno.EPIPE)
        samples, missing = capture.read()
        assert samples is None
        assert missing >= 1024
    finally:
        capture.close()


async def test_http_transport_two_clients_and_validation(tmp_path):
    recorder = Recorder(SimCapture(channels=18), tmp_path, TestDrive)
    runner = web.AppRunner(create_app(recorder))
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]
    base = f"http://127.0.0.1:{port}"
    try:
        async with ClientSession() as client:
            async with client.post(base + "/api/record", json={"channels": [0]}) as response:
                assert response.status == 400
            async with client.post(
                base + "/api/record", json={"channels": [1, 18], "bit_depth": 16}
            ) as response:
                assert (await response.json())["state"] == "recording"
            for action, state in [("pause", "paused"), ("resume", "recording"), ("stop", "idle")]:
                async with client.post(base + "/api/" + action) as response:
                    assert (await response.json())["state"] == state
            async with (
                client.ws_connect(base + "/ws") as first,
                client.ws_connect(base + "/ws") as second,
            ):
                a, b = await first.receive_json(), await second.receive_json()
                assert a == b
                assert len(a["meters"]) == 18
    finally:
        await runner.cleanup()


def test_killed_process_leaves_checkpointed_wav(tmp_path):
    script = r"""
import os, sys, time
import numpy as np
from visualz.recorder.writer import TakeWriter
class Drive:
    def __init__(self): self.fd = os.open(sys.argv[1], os.O_RDONLY | os.O_DIRECTORY)
    def check(self): return 100000000
    def check_space(self, required_bytes=0): return self.check()
writer = TakeWriter(Drive(), [1, 3], 44100, 24)
writer.write(np.full((4410, 3), 65536, dtype=np.int32))
writer.flush()
print(writer.name, flush=True)
time.sleep(60)
"""
    process = subprocess.Popen(
        [sys.executable, "-c", script, str(tmp_path)], stdout=subprocess.PIPE, text=True
    )
    try:
        name = process.stdout.readline().strip()
        assert name
        process.kill()
        process.wait(timeout=5)
        for channel in (1, 3):
            with wave.open(str(tmp_path / name / f"ch-{channel:02d}.wav")) as audio:
                assert audio.getnframes() == 4410
                assert audio.readframes(4410) == b"\x00\x01\x00" * 4410
    finally:
        if process.poll() is None:
            process.kill()
            process.wait(timeout=5)
        process.stdout.close()


def test_capture_failure_finalizes_take(tmp_path):
    class BrokenSource(SimCapture):
        def read(self):
            raise OSError("capture disconnected")

    recorder = Recorder(BrokenSource(channels=2), tmp_path, TestDrive)
    try:
        recorder.record()
        recorder.submit(np.zeros((7, 2), np.int32))
        recorder.start_capture()
        recorder.capture.join(timeout=5)
        recorder.queue.join()
        assert recorder.status()["state"] == "error"
        assert recorder.status()["error"] == "capture disconnected"
        with wave.open(str(tmp_path / recorder.take / "ch-01.wav")) as audio:
            assert audio.getnframes() == 7
    finally:
        recorder.close()


def test_slow_writer_does_not_block_capture_and_gap_stays_aligned(tmp_path, monkeypatch):
    import threading

    entered, release = threading.Event(), threading.Event()
    original = TakeWriter.write

    def slow_write(take, samples):
        entered.set()
        assert release.wait(5)
        original(take, samples)

    monkeypatch.setattr(TakeWriter, "write", slow_write)
    recorder = Recorder(SimCapture(channels=2, rate=10), tmp_path, TestDrive, buffer_seconds=0.2)
    block = np.full((2, 2), 65536, np.int32)
    try:
        recorder.record(channels=[1, 2], bit_depth=16)
        recorder.submit(block)
        assert entered.wait(5)
        recorder.submit(block)
        recorder.submit(block)
        assert recorder.queued == 2
        assert recorder.status()["frames"] == 6
        assert recorder.status()["dropouts"] == 1
        release.set()
        recorder.stop()
        for channel in (1, 2):
            with wave.open(str(tmp_path / recorder.take / f"ch-{channel:02d}.wav")) as audio:
                assert unpack(audio.readframes(6), 16) == [1, 1, 1, 1, 0, 0]
    finally:
        release.set()
        recorder.close()


def test_stacked_local_mount_over_usb_uses_kernel_fd_identity(tmp_path, monkeypatch):
    fd = os.open(tmp_path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        identity = os.fstat(fd)
        mount_id = drives.mount_id(fd)
        local_device = f"{os.major(identity.st_dev)}:{os.minor(identity.st_dev)}"
    finally:
        os.close(fd)
    monkeypatch.setattr(
        drives,
        "mounts",
        lambda: [
            ("90001", "8:1", tmp_path, "vfat"),
            (mount_id, local_device, tmp_path, "ext4"),
        ],
    )
    with pytest.raises(OSError, match="USB"):
        drive = drives.USBDrive(tmp_path)
        TakeWriter(drive, [1], 44100, 24)
    assert not list(tmp_path.iterdir())
    monkeypatch.setattr(drives, "mounts", lambda: [(mount_id, "8:1", tmp_path, "vfat")])
    with pytest.raises(OSError, match="different device"):
        drives.USBDrive(tmp_path)


def test_expected_uuid_rejects_other_usb_at_same_path(tmp_path, monkeypatch):
    mount = ("42", "8:1", tmp_path, "vfat")
    monkeypatch.setattr(drives, "selected_mount", lambda fd: mount)
    monkeypatch.setattr(drives, "mount_id", lambda fd: "42")
    monkeypatch.setattr(drives, "uuid_device", lambda uuid: "8:1")
    drive = drives.USBDrive(tmp_path, expected_uuid="ABCD-1234")
    try:
        drive.check()
        monkeypatch.setattr(drives, "selected_mount", lambda fd: ("43", "8:2", tmp_path, "vfat"))
        with pytest.raises(OSError):
            drive.check()
        with pytest.raises(OSError, match="UUID"):
            drives.USBDrive(tmp_path, expected_uuid="ABCD-1234")
        assert not list(tmp_path.iterdir())
    finally:
        drive.close()


def test_uuid_lookup_fails_closed(tmp_path, monkeypatch):
    import stat
    from types import SimpleNamespace
    from pathlib import Path

    with pytest.raises(ValueError):
        drives.uuid_device("../wrong")
    monkeypatch.setattr(Path, "stat", lambda self: SimpleNamespace(st_mode=stat.S_IFREG, st_rdev=0))
    with pytest.raises(OSError, match="block device"):
        drives.uuid_device("ABCD-1234")
    monkeypatch.setattr(
        Path, "stat", lambda self: SimpleNamespace(st_mode=stat.S_IFBLK, st_rdev=os.makedev(8, 1))
    )
    assert drives.uuid_device("ABCD-1234") == "8:1"

    def missing(self):
        raise FileNotFoundError("UUID absent")

    monkeypatch.setattr(Path, "stat", missing)
    with pytest.raises(FileNotFoundError):
        drives.uuid_device("ABCD-1234")


def test_capture_failure_while_record_opens_take(tmp_path):
    import threading
    from concurrent.futures import ThreadPoolExecutor

    opening, release, fail_capture = threading.Event(), threading.Event(), threading.Event()

    class FailingSource(SimCapture):
        def read(self):
            assert fail_capture.wait(5)
            raise OSError("capture disconnected during Record")

    def drive_factory(path):
        opening.set()
        assert release.wait(5)
        return TestDrive(path)

    recorder = Recorder(FailingSource(channels=2), tmp_path, drive_factory)
    recorder.start_capture()
    try:
        with ThreadPoolExecutor() as pool:
            recording = pool.submit(recorder.record)
            assert opening.wait(5)
            fail_capture.set()
            recorder.capture.join(5)
            assert not recorder.capture.is_alive()
            release.set()
            with pytest.raises(ValueError, match="capture disconnected"):
                recording.result(timeout=5)
        recorder.queue.join()
        assert recorder.status()["state"] == "error"
        assert recorder.status()["error"]
        for path in tmp_path.glob("*/*.wav"):
            with wave.open(str(path)) as audio:
                assert audio.getnframes() == 0
    finally:
        fail_capture.set()
        release.set()
        recorder.close()


async def test_active_websocket_shutdown_finalizes_take(tmp_path):
    import asyncio

    recorder = Recorder(SimCapture(channels=2), tmp_path, TestDrive)
    recorder.record()
    recorder.submit(np.zeros((12, 2), np.int32))
    runner = web.AppRunner(create_app(recorder), shutdown_timeout=2)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]
    try:
        async with ClientSession() as client:
            async with client.ws_connect(f"http://127.0.0.1:{port}/ws") as socket:
                assert (await socket.receive_json())["state"] == "recording"
                await asyncio.wait_for(runner.cleanup(), timeout=1)
        for path in tmp_path.glob("*/*.wav"):
            with wave.open(str(path)) as audio:
                assert audio.getnframes() == 12
    finally:
        await runner.cleanup()


@pytest.mark.parametrize("between_blocks", [False, True])
def test_low_space_uses_reserve_for_common_checkpoint(tmp_path, between_blocks):
    import threading

    reserve_seen = threading.Event()

    class LowSpaceDrive(TestDrive):
        low = False

        def check_space(self, required_bytes=0):
            self.check()
            if self.low:
                reserve_seen.set()
                raise OSError("USB reserve reached")

    drive = LowSpaceDrive(tmp_path)
    recorder = Recorder(SimCapture(channels=2), tmp_path, lambda path: drive)
    try:
        recorder.record()
        recorder.submit(np.zeros((7, 2), np.int32))
        recorder.queue.join()
        drive.low = True
        if not between_blocks:
            recorder.submit(np.zeros((5, 2), np.int32))
        assert reserve_seen.wait(3)
        # Stop is serialized behind in-flight checkpoint work, including the idle check.
        recorder.stop()
        assert recorder.status()["state"] == "error"
        metadata = json.loads((tmp_path / recorder.take / "take.json").read_text())
        assert metadata["frames"] == 7
        for path in (tmp_path / recorder.take).glob("*.wav"):
            with wave.open(str(path)) as audio:
                assert audio.getnframes() == 7
    finally:
        recorder.close()


@pytest.mark.parametrize("fault", ["headers", "metadata-write", "metadata-replace"])
def test_interrupted_checkpoint_retains_common_recoverable_boundary(tmp_path, monkeypatch, fault):
    from visualz.recorder.recover import recover

    drive = TestDrive(tmp_path)
    take = TakeWriter(drive, [1, 3], 44100, 24)
    take.write(np.full((10, 3), 65536, np.int32))
    take.flush()
    old_metadata = (tmp_path / take.name / "take.json").read_bytes()
    take.write(np.full((10, 3), 131072, np.int32))
    real_pwrite = os.pwrite
    calls = 0

    def interrupted_header(fd, data, offset):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise KeyboardInterrupt("power cut between WAV header updates")
        return real_pwrite(fd, data, offset)

    def full_metadata(data, stream, **kwargs):
        stream.write('{"partial":')
        stream.flush()
        raise OSError(errno.ENOSPC, "No space for metadata")

    def failed_replace(*args, **kwargs):
        raise OSError(errno.ENOSPC, "No space for rename")

    try:
        with monkeypatch.context() as patch:
            if fault == "headers":
                patch.setattr(os, "pwrite", interrupted_header)
            elif fault == "metadata-write":
                patch.setattr(json, "dump", full_metadata)
            else:
                patch.setattr(os, "replace", failed_replace)
            with pytest.raises((KeyboardInterrupt, OSError)):
                take.flush()
        assert (tmp_path / take.name / "take.json").read_bytes() == old_metadata
        take.close(flush=False)
        assert recover(drive, take.name) == 10
        assert recover(drive, take.name) == 10  # Idempotent after interruption during recovery.
        for channel in (1, 3):
            with wave.open(str(tmp_path / take.name / f"ch-{channel:02d}.wav")) as audio:
                assert audio.getnframes() == 10
                assert audio.readframes(10) == b"\x00\x01\x00" * 10
    finally:
        take.close(flush=False)
        drive.close()


def test_enospc_mid_block_checkpoints_only_common_completed_frames(tmp_path, monkeypatch):
    drive = TestDrive(tmp_path)
    take = TakeWriter(drive, [1, 2], 44100, 24)
    take.write(np.zeros((4, 2), np.int32))
    original = take.files[1]

    class FullStream:
        def write(self, data):
            raise OSError(errno.ENOSPC, "Full midway through selected tracks")

        def __getattr__(self, name):
            return getattr(original, name)

    take.files[1] = FullStream()
    try:
        with pytest.raises(OSError):
            take.write(np.zeros((4, 2), np.int32))
        take.close()
        metadata = json.loads((tmp_path / take.name / "take.json").read_text())
        assert metadata["frames"] == 4
        for path in (tmp_path / take.name).glob("*.wav"):
            with wave.open(str(path)) as audio:
                assert audio.getnframes() == 4
    finally:
        take.close(flush=False)
        drive.close()


def test_sustained_slow_writer_bounds_timeline_and_stop(tmp_path, monkeypatch):
    import threading
    from concurrent.futures import ThreadPoolExecutor

    steps = threading.Semaphore(0)
    entered = threading.Semaphore(0)
    original = TakeWriter.write

    def continuously_slow(take, samples):
        entered.release()
        assert steps.acquire(timeout=5)
        original(take, samples)

    monkeypatch.setattr(TakeWriter, "write", continuously_slow)
    recorder = Recorder(
        SimCapture(channels=2, rate=10), tmp_path, TestDrive, buffer_seconds=0.2, backlog_seconds=1
    )
    block = np.zeros((2, 2), np.int32)
    try:
        recorder.record()
        recorder.submit(block)
        # Each disk step allows capture twice as much audio as the writer can consume.
        for _ in range(3):
            assert entered.acquire(timeout=5)
            recorder.submit(block)
            recorder.submit(block)
            steps.release()
        assert entered.acquire(timeout=5)
        while recorder.status()["state"] == "recording":
            recorder.submit(block)
        assert "too slow" in recorder.status()["error"]
        assert recorder.status()["frames"] - recorder.status()["written_frames"] <= 10
        steps.release()
        with ThreadPoolExecutor() as pool:
            state = pool.submit(recorder.stop).result(timeout=2)
        assert state["state"] == "error"
        metadata = json.loads((tmp_path / recorder.take / "take.json").read_text())
        for path in (tmp_path / recorder.take).glob("*.wav"):
            with wave.open(str(path)) as audio:
                assert audio.getnframes() == metadata["frames"]
    finally:
        steps.release()
        recorder.close()


def test_path_overlay_same_device_and_inode_but_different_mount_is_rejected(tmp_path, monkeypatch):
    mount = ("42", "8:1", tmp_path, "vfat")
    monkeypatch.setattr(drives, "selected_mount", lambda fd: mount)
    monkeypatch.setattr(drives, "mount_id", lambda fd: "42")
    drive = drives.USBDrive(tmp_path)
    try:
        # Reopening a bind mount can have identical stat identity but a new mount ID.
        monkeypatch.setattr(drives, "mount_id", lambda fd: "42" if fd == drive.fd else "43")
        with pytest.raises(OSError, match="mount was replaced"):
            drive.check()
        assert not list(tmp_path.iterdir())
    finally:
        drive.close()


def test_low_space_check_reserves_next_block_bytes(tmp_path, monkeypatch):
    from types import SimpleNamespace

    mount = ("42", "8:1", tmp_path, "vfat")
    monkeypatch.setattr(drives, "selected_mount", lambda fd: mount)
    monkeypatch.setattr(drives, "mount_id", lambda fd: "42")
    drive = drives.USBDrive(tmp_path)
    try:
        monkeypatch.setattr(
            os, "fstatvfs", lambda fd: SimpleNamespace(f_bavail=16 * 1024 * 1024 + 10, f_frsize=1)
        )
        drive.check_space(10)
        with pytest.raises(OSError, match="16 MiB"):
            drive.check_space(11)
        drive.check()  # Metadata checkpoint remains allowed inside the reserve.
    finally:
        drive.close()
