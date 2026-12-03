"""Exercise real muxing with a synthetic camera in place of V4L2/ALSA."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

import pytest

from visualz.capture import Service


@pytest.mark.parametrize("input_format", ["h264", "mjpeg"])
def test_fragmented_recording_survives_muxer_kill(tmp_path, input_format):
    ffmpeg, ffprobe = shutil.which("ffmpeg"), shutil.which("ffprobe")
    if not ffmpeg or not ffprobe:
        pytest.skip("apt ffmpeg/ffprobe unavailable")
    fixture = tmp_path / "camera.mkv"
    subprocess.run(
        [
            ffmpeg,
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=s=64x48:r=30",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440",
            "-t",
            "2",
            "-c:v",
            "libx264" if input_format == "h264" else "mjpeg",
            "-threads",
            "1",
            "-g",
            "15",
            "-c:a",
            "aac",
            str(fixture),
        ],
        check=True,
    )
    executable = tmp_path / "synthetic-camera"
    executable.write_text(
        f"#!{sys.executable}\n"
        + f"""
import os, sys
args = sys.argv[1:]
if 'v4l2' in args:
    start = args.index('-f')
    end = args.index('-i') + 2
    args[start:end] = ['-re', '-stream_loop', '-1', '-i', {str(fixture)!r}]
    audio = args.index('-thread_queue_size')
    end = args.index('-i', audio) + 2
    del args[audio:end]
    args[args.index('1:a:0')] = '0:a:0'
os.execv({ffmpeg!r}, [{ffmpeg!r}] + args)
"""
    )
    executable.chmod(0o755)

    class Drive:
        path = tmp_path

        def check_space(self, minimum):
            return 1024**3

        def create(self, name):
            return os.open(self.path / name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o640)

        def close(self):
            pass

    service = Service(
        input_format=input_format,
        frame_size=(32, 24),
        vaapi=False,
        ffmpeg=str(executable),
        expected_uuid="fake",
        drive_factory=lambda uuid: Drive(),
    )
    service.start()
    try:
        deadline = time.monotonic() + 10
        while not service.status()["streaming"] and time.monotonic() < deadline:
            time.sleep(0.02)
        assert service.status()["streaming"], service.status()
        result = service.start_recording("synthetic-take")
        deadline = time.monotonic() + 10
        while service.status()["file_size"] < 5000 and time.monotonic() < deadline:
            time.sleep(0.05)
        assert service.status()["file_size"] >= 5000, service.status()
        service._recording.process.kill()
        service._recording.thread.join(5)
        assert not service._recording.thread.is_alive()
        probe = subprocess.run(
            [ffprobe, "-v", "error", "-show_streams", "-of", "json", result["file"]],
            capture_output=True,
            check=True,
        )
        streams = json.loads(probe.stdout)["streams"]
        assert {s["codec_name"] for s in streams} == {input_format, "aac"}
        decoded = subprocess.run(
            [ffmpeg, "-v", "error", "-i", result["file"], "-map", "0:v:0", "-f", "null", "-"],
            capture_output=True,
        )
        assert decoded.returncode == 0, decoded.stderr
        assert Path(result["file"]).stat().st_size > 5000
    finally:
        service.close()
