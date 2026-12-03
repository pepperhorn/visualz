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
                assert a["sequence"] != b["sequence"]
                a.pop("sequence")
                b.pop("sequence")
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


def make_recovery_take(tmp_path):
    drive = TestDrive(tmp_path)
    take = TakeWriter(drive, [1, 3], 44100, 24)
    take.write(np.full((4, 3), 65536, np.int32))
    take.flush()
    take.write(np.full((4, 3), 131072, np.int32))
    take.close(flush=False)
    return drive, tmp_path / take.name


@pytest.mark.parametrize("artifact", ["directory", "metadata", "wav", "device", "not-regular"])
def test_recovery_refuses_descendant_mounts_before_any_mutation(tmp_path, monkeypatch, artifact):
    from pathlib import Path
    from types import SimpleNamespace
    from visualz.recorder.recover import recover

    drive, take = make_recovery_take(tmp_path)
    originals = {path: path.read_bytes() for path in take.glob("*.wav")}
    real_mount_id, real_fstat = drives.mount_id, os.fstat
    target = {"directory": take.name, "metadata": "take.json"}.get(artifact, "ch-03.wav")

    def filename(fd):
        return Path(os.readlink(f"/proc/self/fd/{fd}")).name

    def overlaid_mount(fd):
        return "foreign-mount" if filename(fd) == target else real_mount_id(fd)

    def wrong_stat(fd):
        result = real_fstat(fd)
        if filename(fd) != target:
            return result
        return SimpleNamespace(
            st_dev=result.st_dev + (1 if artifact == "device" else 0),
            st_mode=0 if artifact == "not-regular" else result.st_mode,
            st_size=result.st_size,
        )

    try:
        if artifact in ("device", "not-regular"):
            monkeypatch.setattr(os, "fstat", wrong_stat)
        else:
            monkeypatch.setattr(drives, "mount_id", overlaid_mount)
        with pytest.raises(OSError):
            recover(drive, take.name)
        assert all(path.read_bytes() == data for path, data in originals.items())
    finally:
        drive.close()


@pytest.mark.parametrize(
    "field,value",
    [
        ("bit_depth", 0),
        ("bit_depth", True),
        ("bit_depth", 32),
        ("rate", 0),
        ("rate", 384001),
        ("rate", 44100.0),
        ("frames", -1),
        ("frames", True),
        ("frames", 2**63),
        ("channels", []),
        ("channels", [1, 1]),
        ("channels", [0, 3]),
        ("channels", [1, 257]),
        ("channels", [True]),
        ("segments", []),
        ("segments", [{"segment": 1, "start_frame": 1}]),
        ("segments", [{"segment": 2, "start_frame": 0}]),
        ("segments", [{"segment": 1, "start_frame": 0}, {"segment": 3, "start_frame": 2}]),
        ("segments", [{"segment": 1, "start_frame": 0}, {"segment": 2, "start_frame": 0}]),
        ("segments", [{"segment": 1, "start_frame": 0}, {"segment": 2, "start_frame": 5}]),
    ],
)
def test_invalid_checkpoint_declines_without_wav_mutation(tmp_path, field, value):
    from visualz.recorder.recover import recover

    drive, take = make_recovery_take(tmp_path)
    originals = {path: path.read_bytes() for path in take.glob("*.wav")}
    metadata = json.loads((take / "take.json").read_text())
    metadata[field] = value
    (take / "take.json").write_text(json.dumps(metadata))
    try:
        with pytest.raises(ValueError):
            recover(drive, take.name)
        assert all(path.read_bytes() == data for path, data in originals.items())
    finally:
        drive.close()


def test_recovery_keeps_exact_validated_wav_descriptors(tmp_path, monkeypatch):
    from visualz.recorder import recover as recovery

    drive, take = make_recovery_take(tmp_path)
    original_validate = recovery.validate_descriptor
    moved = False

    def replace_after_validation(authorized, fd, **kwargs):
        nonlocal moved
        identity = original_validate(authorized, fd, **kwargs)
        if os.readlink(f"/proc/self/fd/{fd}").endswith("/ch-03.wav") and not moved:
            moved = True
            (take / "ch-01.wav").rename(take / "original-ch-01.wav")
            (take / "ch-01.wav").write_bytes(b"replacement must stay untouched")
        return identity

    monkeypatch.setattr(recovery, "validate_descriptor", replace_after_validation)
    try:
        assert recovery.recover(drive, take.name) == 4
        assert (take / "ch-01.wav").read_bytes() == b"replacement must stay untouched"
        with wave.open(str(take / "original-ch-01.wav")) as audio:
            assert audio.getnframes() == 4
    finally:
        drive.close()


@pytest.mark.parametrize("mode", ["short", "zero", "failure"])
def test_checkpoint_positional_header_write_completion(tmp_path, monkeypatch, mode):
    drive = TestDrive(tmp_path)
    take = TakeWriter(drive, [1, 3], 44100, 24)
    take.write(np.zeros((4, 3), np.int32))
    old_metadata = (tmp_path / take.name / "take.json").read_bytes()
    original = os.pwrite
    offsets = []

    def write(fd, data, offset):
        offsets.append(offset)
        if mode == "zero":
            return 0
        if mode == "failure":
            raise OSError(errno.ENOSPC, "header full")
        return original(fd, data[:7], offset)

    try:
        with monkeypatch.context() as patch:
            patch.setattr(os, "pwrite", write)
            if mode == "short":
                take.flush()
                assert offsets[:7] == [0, 7, 14, 21, 28, 35, 42]
                assert json.loads((tmp_path / take.name / "take.json").read_text())["frames"] == 4
                for path in (tmp_path / take.name).glob("*.wav"):
                    with wave.open(str(path)) as audio:
                        assert audio.getnframes() == 4
            else:
                with pytest.raises(OSError):
                    take.flush()
                assert (tmp_path / take.name / "take.json").read_bytes() == old_metadata
    finally:
        take.close(flush=False)
        drive.close()


@pytest.mark.parametrize("mode", ["short", "zero", "failure"])
def test_recovery_header_completion_before_truncation(tmp_path, monkeypatch, mode):
    from visualz.recorder.recover import recover

    drive, take = make_recovery_take(tmp_path)
    originals = {path: path.read_bytes() for path in take.glob("*.wav")}
    original = os.pwrite

    def write(fd, data, offset):
        if mode == "zero":
            return 0
        if mode == "failure":
            raise OSError(errno.ENOSPC, "header full")
        return original(fd, data[:7], offset)

    monkeypatch.setattr(os, "pwrite", write)
    try:
        if mode == "short":
            assert recover(drive, take.name) == 4
            for path in take.glob("*.wav"):
                with wave.open(str(path)) as audio:
                    assert audio.getnframes() == 4
                    assert audio.readframes(4) == b"\x00\x01\x00" * 4
                assert path.stat().st_size == 56
        else:
            with pytest.raises(OSError):
                recover(drive, take.name)
            assert all(path.read_bytes() == data for path, data in originals.items())
    finally:
        drive.close()


async def test_shared_sequence_and_stale_take_http_ws_contract(tmp_path):
    from aiohttp.test_utils import TestClient, TestServer

    recorder = Recorder(SimCapture(channels=2), tmp_path, TestDrive)
    sequences = []
    async with TestClient(TestServer(create_app(recorder))) as client:

        async def post(action, body=None):
            response = await client.post("/api/" + action, json={} if body is None else body)
            payload = await response.json()
            if response.status == 200:
                sequences.append(payload["sequence"])
            return response.status, payload

        response = await client.get("/api/status")
        sequences.append((await response.json())["sequence"])
        _, first = await post("record")
        _, stopped = await post("stop", {"expected_take": first["take_id"]})
        _, second = await post("record")
        assert second["take"] != first["take"]
        for action in ("pause", "resume", "stop"):
            before = recorder.status()
            status, failure = await post(action, {"expected_take": first["take_id"]})
            assert status == 409
            assert "take changed" in failure["error"]
            after = recorder.status()
            before.pop("sequence")
            after.pop("sequence")
            assert after == before
        for action, state in [("pause", "paused"), ("resume", "recording")]:
            status, snapshot = await post(action, {"expected_take": second["take_id"]})
            assert status == 200 and snapshot["state"] == state
        async with client.ws_connect("/ws") as socket:
            snapshot = await socket.receive_json()
            sequences.append(snapshot["sequence"])
            status, snapshot = await post("pause")  # Legacy empty body remains valid.
            assert status == 200 and snapshot["state"] == "paused"
        status, snapshot = await post("stop")
        assert status == 200 and snapshot["state"] == "idle"
        assert all(type(s) is int and s > 0 for s in sequences)
        assert all(a < b for a, b in zip(sequences, sequences[1:]))


def test_partial_header_then_no_progress_keeps_checkpoint_and_recovery_length(
    tmp_path, monkeypatch
):
    from visualz.recorder.recover import recover

    drive, take_path = make_recovery_take(tmp_path)
    metadata = (take_path / "take.json").read_bytes()
    sizes = {p: p.stat().st_size for p in take_path.glob("*.wav")}
    original = os.pwrite
    calls = 0

    def partial_then_stuck(fd, data, offset):
        nonlocal calls
        calls += 1
        return original(fd, data[:7], offset) if calls == 1 else 0

    monkeypatch.setattr(os, "pwrite", partial_then_stuck)
    try:
        with pytest.raises(OSError, match="no progress"):
            recover(drive, take_path.name)
        assert (take_path / "take.json").read_bytes() == metadata
        assert all(path.stat().st_size == size for path, size in sizes.items())
    finally:
        drive.close()


def test_recovery_valid_segmented_take(tmp_path):
    from visualz.recorder.recover import recover

    drive = TestDrive(tmp_path)
    take = TakeWriter(drive, [1, 3], 44100, 24, segment_bytes=12)
    samples = np.arange(21, dtype=np.int32).reshape(7, 3) << 16
    try:
        take.write(samples)
        take.close()
        assert recover(drive, take.name) == 7
        for channel in (1, 3):
            paths = [
                tmp_path / take.name / f"ch-{channel:02d}.wav",
                tmp_path / take.name / f"ch-{channel:02d}-part-0002.wav",
            ]
            result = []
            for path in paths:
                with wave.open(str(path)) as audio:
                    result.extend(unpack(audio.readframes(audio.getnframes()), 24))
            assert result == (samples[:, channel - 1] >> 8).tolist()
    finally:
        take.close(flush=False)
        drive.close()


def test_snapshot_sequences_are_shared_across_threads_and_takes(tmp_path):
    from concurrent.futures import ThreadPoolExecutor

    recorder = Recorder(SimCapture(channels=2), tmp_path, TestDrive)
    try:
        with ThreadPoolExecutor(max_workers=4) as pool:
            values = list(pool.map(lambda _: recorder.status()["sequence"], range(80)))
        assert sorted(values) == list(range(1, 81))
        first = recorder.record()["sequence"]
        second = recorder.stop()["sequence"]
        third = recorder.record()["sequence"]
        assert 80 < first < second < third
    finally:
        recorder.close()


@pytest.mark.parametrize("move_old_folder", [False, True])
async def test_take_id_guards_retained_and_reused_basenames(tmp_path, monkeypatch, move_old_folder):
    from datetime import datetime
    from uuid import UUID
    from aiohttp.test_utils import TestClient, TestServer
    from visualz.recorder import writer

    class FixedDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, 2, 12, 0, 0, tzinfo=tz)

    monkeypatch.setattr(writer, "datetime", FixedDatetime)
    recorder = Recorder(SimCapture(channels=3), tmp_path, TestDrive)
    async with TestClient(TestServer(create_app(recorder))) as client:
        initial = await (await client.get("/api/status")).json()
        assert initial["take"] is initial["take_id"] is None
        first = await (
            await client.post("/api/record", json={"channels": [1], "bit_depth": 16})
        ).json()
        assert UUID(first["take_id"]).version == 4
        recorder.submit(np.ones((8, 3), np.int32))
        recorder.queue.join()
        stopped = await (
            await client.post("/api/stop", json={"expected_take": first["take_id"]})
        ).json()
        assert stopped["take_id"] == first["take_id"]
        if move_old_folder:
            (tmp_path / first["take"]).rename(tmp_path / "archived")
        second = await (
            await client.post("/api/record", json={"channels": [3], "bit_depth": 24})
        ).json()
        assert (second["take"] == first["take"]) == move_old_folder
        assert second["take_id"] != first["take_id"]
        assert UUID(second["take_id"]).version == 4
        for expected in (first["take_id"], first["take"], second["take"]):
            response = await client.post("/api/stop", json={"expected_take": expected})
            assert response.status == 409
            assert "take changed" in (await response.json())["error"]
        current = await (await client.get("/api/status")).json()
        assert current["state"] == "recording"
        assert current["take_id"] == second["take_id"]
        assert current["channels"] == [3] and current["frames"] == 0
        async with client.ws_connect("/ws") as socket:
            snapshot = await socket.receive_json()
            assert snapshot.pop("type") == "status"
            assert snapshot.pop("sequence") > current.pop("sequence")
            assert snapshot == current
        result = await client.post("/api/stop", json={"expected_take": second["take_id"]})
        assert result.status == 200


async def test_arming_keeps_previous_snapshot_until_atomic_publication(tmp_path, monkeypatch):
    import asyncio
    import threading
    from aiohttp.test_utils import TestClient, TestServer

    opening, open_release = threading.Event(), threading.Event()
    prepared, publish_release, stop_waiting = (
        threading.Event(),
        threading.Event(),
        threading.Event(),
    )
    calls = 0

    def factory(path):
        nonlocal calls
        calls += 1
        if calls == 2:
            opening.set()
            assert open_release.wait(5)
        return TestDrive(path)

    recorder = Recorder(SimCapture(channels=3), tmp_path, factory)
    recorder.record(channels=[1], bit_depth=16)
    recorder.submit(np.zeros((8, 3), np.int32))
    recorder.queue.join()
    recorder._fail(OSError("previous drive error"))
    recorder.stop()
    previous = recorder.status()
    real_request, real_stop = recorder._request, recorder.stop

    def held_request(kind, data):
        result = real_request(kind, data)
        if kind == "start":
            prepared.set()
            assert publish_release.wait(5)
        return result

    def held_stop(*args, **kwargs):
        stop_waiting.set()
        return real_stop(*args, **kwargs)

    monkeypatch.setattr(recorder, "_request", held_request)
    monkeypatch.setattr(recorder, "stop", held_stop)
    try:
        async with TestClient(TestServer(create_app(recorder))) as client:

            async def post(action, data):
                response = await client.post("/api/" + action, json=data)
                return response.status, await response.json()

            recording = asyncio.create_task(post("record", {"channels": [3], "bit_depth": 24}))
            assert await asyncio.to_thread(opening.wait, 5)
            previous.pop("sequence")
            for phase in ("opening", "prepared"):
                if phase == "prepared":
                    open_release.set()
                    assert await asyncio.to_thread(prepared.wait, 5)
                snapshot = await (await client.get("/api/status")).json()
                snapshot.pop("sequence")
                assert snapshot == previous
                async with client.ws_connect("/ws") as socket:
                    snapshot = await socket.receive_json()
                    snapshot.pop("sequence")
                    snapshot.pop("type")
                    assert snapshot == previous
            stale_stop = asyncio.create_task(post("stop", {"expected_take": previous["take_id"]}))
            assert await asyncio.to_thread(stop_waiting.wait, 5)
            assert not stale_stop.done()
            publish_release.set()
            code, published = await asyncio.wait_for(recording, 3)
            assert code == 200
            assert published["take_id"] != previous["take_id"]
            assert published["channels"] == [3] and published["bit_depth"] == 24
            assert published["frames"] == published["written_frames"] == published["dropouts"] == 0
            assert published["state"] == "recording" and published["error"] is None
            assert (await asyncio.wait_for(stale_stop, 3))[0] == 409
            snapshot = await (await client.get("/api/status")).json()
            assert snapshot["take_id"] == published["take_id"] and snapshot["state"] == "recording"
    finally:
        open_release.set()
        publish_release.set()
        recorder.close()


@pytest.mark.parametrize("alias", ["segments", "channels", "outside-take"])
def test_recovery_refuses_aliased_and_hardlinked_wavs_without_mutation(tmp_path, alias):
    from visualz.recorder.recover import recover

    drive = TestDrive(tmp_path)
    take = TakeWriter(drive, [1, 3], 44100, 24, segment_bytes=12)
    take.write(np.arange(21, dtype=np.int32).reshape(7, 3) << 16)
    take.close()
    directory = tmp_path / take.name
    original = directory / "ch-01.wav"
    target = {
        "segments": directory / "ch-01-part-0002.wav",
        "channels": directory / "ch-03.wav",
        "outside-take": tmp_path / "external-hardlink.wav",
    }[alias]
    if target.exists():
        target.unlink()
    os.link(original, target)
    before = {path: path.read_bytes() for path in directory.glob("*.wav")}
    before[target] = target.read_bytes()
    try:
        with pytest.raises(OSError, match="Aliased or hardlinked"):
            recover(drive, take.name)
        assert all(path.read_bytes() == data for path, data in before.items())
    finally:
        drive.close()


def test_recovery_rejects_duplicate_descriptor_identity_with_single_links(tmp_path, monkeypatch):
    from visualz.recorder.recover import recover

    drive = TestDrive(tmp_path)
    take = TakeWriter(drive, [1], 44100, 24, segment_bytes=12)
    take.write(np.zeros((7, 1), np.int32))
    take.close()
    directory = tmp_path / take.name
    before = {path: path.read_bytes() for path in directory.glob("*.wav")}
    real_open = os.open

    def alias_open(path, flags, *args, **kwargs):
        if path == "ch-01-part-0002.wav":
            path = "ch-01.wav"
        return real_open(path, flags, *args, **kwargs)

    monkeypatch.setattr(os, "open", alias_open)
    try:
        with pytest.raises(OSError, match="Aliased or hardlinked"):
            recover(drive, take.name)
        assert all(path.read_bytes() == data for path, data in before.items())
    finally:
        drive.close()


@pytest.mark.parametrize("depth", [16, 24])
def test_fragmented_44100_capture_batches_checks_and_stops(tmp_path, monkeypatch, depth):
    import threading
    import time
    from concurrent.futures import ThreadPoolExecutor

    class MeasuredDrive(TestDrive):
        checks = 0
        writes = []

        def check_space(self, required_bytes=0):
            self.checks += 1
            # videopi's measured identity/free-space rate was 234 checks/second.
            time.sleep(1 / 234)
            return super().check_space(required_bytes)

    signal = (np.arange(44100 * 32, dtype=np.int32).reshape(-1, 32) - 700000) << 8

    class FragmentedCapture(SimCapture):
        offset = 0
        fragments = 0
        proceed = threading.Event()
        completed = threading.Event()

        def read(self):
            if self.offset == len(signal):
                self.completed.set()
                return None, 0
            if self.offset:
                assert self.proceed.wait(5)
                # Ten fragments total 441 frames (10 ms), including single frames.
                pattern = [1, 87, 1, 87, 1, 87, 1, 87, 1, 88]
                count = pattern[self.fragments % len(pattern)]
                self.fragments += 1
            else:
                count = 4096
            samples = signal[self.offset : self.offset + count]
            self.offset += len(samples)
            return samples, 0

    drive = MeasuredDrive(tmp_path)
    source = FragmentedCapture(channels=32, rate=44100)
    recorder = Recorder(source, tmp_path, lambda _: drive)
    original = TakeWriter.write
    entered, release = threading.Event(), threading.Event()

    def held_write(take, samples):
        entered.set()
        assert release.wait(5)
        drive.writes.append(len(samples))
        original(take, samples)

    monkeypatch.setattr(TakeWriter, "write", held_write)
    try:
        recorder.record(channels=[1, 3], bit_depth=depth)
        initial_checks = drive.checks
        recorder.start_capture()
        assert entered.wait(5)
        source.proceed.set()
        assert source.completed.wait(5)  # Capture survives the held disk-write outlier.
        assert recorder.queued <= recorder.capacity
        recorder.pause()
        recorder.submit(signal, missing=44100)  # Entire paused interval excluded.
        recorder.resume()
        recorder.submit(signal[:37], missing=13)
        started = time.monotonic()
        release.set()
        with ThreadPoolExecutor() as pool:
            status = pool.submit(recorder.stop).result(timeout=2)
        stop_seconds = time.monotonic() - started
        assert status["state"] == "idle"
        assert status["frames"] == status["written_frames"] == 44150
        assert status["dropouts"] == 1
        assert max(drive.writes) <= 4096
        checks = drive.checks - initial_checks
        assert checks <= 16  # Previously roughly two checks per fragment (>1800).
        assert stop_seconds < 1
        expected = np.concatenate([signal, np.zeros((13, 32), np.int32), signal[:37]])
        for channel in (1, 3):
            with wave.open(str(tmp_path / recorder.take / f"ch-{channel:02d}.wav")) as audio:
                assert unpack(audio.readframes(44150), depth) == (
                    expected[:, channel - 1] >> (32 - depth)
                ).tolist()
        metadata = json.loads((tmp_path / recorder.take / "take.json").read_text())
        assert metadata["dropouts"] == [{"frame": 44100, "frames": 13}]
        print(f"fragments={source.fragments}, checks={checks}, stop={stop_seconds:.3f}s")
    finally:
        release.set()
        recorder.close()


def test_large_write_bounds_space_authorization_and_detects_mount_loss(tmp_path):
    class RemovingDrive(TestDrive):
        requests = []

        def check_space(self, required_bytes=0):
            self.requests.append(required_bytes)
            if len(self.requests) == 3:
                self.present = False
            return super().check_space(required_bytes)

    drive = RemovingDrive(tmp_path)
    take = TakeWriter(drive, [1, 3], 44100, 24)
    try:
        with pytest.raises(OSError, match="removed"):
            take.write(np.zeros((20000, 32), np.int32))
        assert drive.requests == [0, 4096 * 3 * 2, 4096 * 3 * 2]
        assert take.frames == 4096
        metadata = json.loads((tmp_path / take.name / "take.json").read_text())
        assert metadata["frames"] == 0
    finally:
        take.close(flush=False)
        drive.close()


def test_segment_rotation_checks_space_before_creating_next_files(tmp_path):
    drive = TestDrive(tmp_path)
    take = TakeWriter(drive, [1, 3], 44100, 16, segment_bytes=4)
    try:
        take.write(np.zeros((2, 3), np.int32))

        def full(required_bytes=0):
            raise OSError("USB drive has less than 16 MiB free")

        drive.check_space = full
        with pytest.raises(OSError, match="16 MiB"):
            take.write(np.zeros((1, 3), np.int32))
        assert not list((tmp_path / take.name).glob("*-part-*.wav"))
        assert take.frames == 2
    finally:
        take.close()
        drive.close()


@pytest.mark.parametrize("fault", ["assembly", "append", "completion"])
def test_batch_allocation_failure_keeps_prefetched_stop_and_accounting(tmp_path, monkeypatch, fault):
    import inspect
    import threading

    failures = 0
    entered, release, stop_queued = threading.Event(), threading.Event(), threading.Event()
    lines, first_line = inspect.getsourcelines(Recorder._write_loop)
    start_line = next(
        first_line + index for index, line in enumerate(lines) if "blocks = [samples]" in line
    )
    fault_line = next(
        first_line + index for index, line in enumerate(lines)
        if ("blocks.append(" if fault == "append" else "samples = np.concatenate(") in line
    )

    def trace(frame, event, arg):
        nonlocal failures
        if (
            frame.f_code is Recorder._write_loop.__code__
            and event == "line"
            and frame.f_lineno == start_line
            and not entered.is_set()
        ):
            entered.set()
            assert release.wait(5)
        if (
            fault != "assembly"
            and not failures
            and frame.f_code is Recorder._write_loop.__code__
            and event == "line"
            and frame.f_lineno == fault_line
            and len(frame.f_locals["blocks"]) >= 2
        ):
            pending = frame.f_locals["pending"]
            assert pending[0] == ("audio" if fault == "append" else "stop")
            failures += 1
            raise MemoryError("injected batch allocation failure")
        return trace

    old_trace = threading.gettrace()
    threading.settrace(trace)
    recorder = Recorder(SimCapture(channels=3, rate=44100), tmp_path, TestDrive)
    threading.settrace(old_trace)
    original_put = recorder.queue.put
    original_concatenate = np.concatenate
    stopped, stop_items = [], []

    def put(item, *args, **kwargs):
        original_put(item, *args, **kwargs)
        if item[0] == "stop":
            stop_items.append(item)
            stop_queued.set()

    def fail_once(blocks):
        nonlocal failures
        if fault == "assembly" and not failures:
            failures += 1
            assert len(blocks) >= 2 and stop_queued.is_set()
            raise MemoryError("injected batch allocation failure")
        return original_concatenate(blocks)

    monkeypatch.setattr(recorder.queue, "put", put)
    monkeypatch.setattr(np, "concatenate", fail_once)
    stopper = threading.Thread(target=lambda: stopped.append(recorder.stop()), daemon=True)
    try:
        recorder.record(channels=[1, 3])
        recorder.submit(np.ones((64, 3), np.int32))
        assert entered.wait(5)
        recorder.submit(np.ones((64, 3), np.int32))
        recorder.submit(np.ones((64, 3), np.int32))
        stopper.start()
        assert stop_queued.wait(5)
        release.set()
        stopper.join(timeout=2)
        assert not stopper.is_alive()
        assert failures == 1 and stopped[0]["state"] == "error"
        assert "injected batch allocation failure" in stopped[0]["error"]
        assert recorder.queued == recorder.queue.unfinished_tasks == 0
        assert recorder.writer.is_alive()
        recorder.record(channels=[1])
        recorder.submit(np.zeros((8, 3), np.int32))
        assert recorder.stop()["state"] == "idle"
        assert recorder.queued == recorder.queue.unfinished_tasks == 0
    finally:
        release.set()
        # Let a failed regression report an assertion instead of hanging cleanup.
        for item in stop_items:
            item[2].set()
        if stopper.ident is not None:
            stopper.join(timeout=2)
        recorder.close()


@pytest.mark.parametrize("partial", [None, 476, 477, 512, 750])
@pytest.mark.parametrize("check_delay", [0, 1 / 234])
def test_paced_reads_fit_1500_frame_buffer(tmp_path, partial, check_delay):
    import time

    class PacedDrive(TestDrive):
        def check_space(self, required_bytes=0):
            if check_delay:
                time.sleep(check_delay)
            return super().check_space(required_bytes)

    recorder = Recorder(
        SimCapture(channels=32, rate=44100), tmp_path, PacedDrive, buffer_seconds=1500 / 44100
    )
    counts = [1024] * 24 if partial is None else [partial, 1024] * 12
    signal = np.arange(sum(counts) * 32, dtype=np.int32).reshape(-1, 32) << 8
    try:
        recorder.record(channels=[1, 3], bit_depth=24)
        assert recorder.capacity == 1500
        started = time.monotonic()
        offset = 0
        for count in counts:
            time.sleep(max(0, started + offset / 44100 - time.monotonic()))
            recorder.submit(signal[offset : offset + count])
            offset += count
        before_stop = time.monotonic()
        status = recorder.stop()
        assert time.monotonic() - before_stop < 1
        assert status["state"] == "idle" and status["dropouts"] == 0
        assert status["frames"] == status["written_frames"] == len(signal)
        for channel in (1, 3):
            with wave.open(str(tmp_path / recorder.take / f"ch-{channel:02d}.wav")) as audio:
                assert unpack(audio.readframes(len(signal)), 24) == (
                    signal[:, channel - 1] >> 8
                ).tolist()
    finally:
        recorder.close()
