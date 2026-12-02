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
    monkeypatch.setattr(drives, "selected_mount", lambda path: mount)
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
