"""Use real recorder HTTP/WS, simulated audio and a synthetic ffmpeg relay."""

import asyncio
import json
import os
from pathlib import Path
import sys
import time

from aiohttp.test_utils import TestClient, TestServer
import pytest

from visualz.capture import Service
from visualz.recorder.api import create_app as recorder_app
from visualz.recorder.service import Recorder
from visualz.recorder.sim import SimCapture
from visualz.server import CameraAPI, create_app
from visualz.state import Store


class Drive:
    def __init__(self, path):
        self.path = path
        self.fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)

    def check(self):
        return 1024**3

    def check_space(self, required_bytes=0):
        return self.check()

    def create(self, name):
        return os.open(self.path / name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o640)

    def discard(self, name, fd):
        (self.path / name).unlink()

    def close(self):
        os.close(self.fd)


@pytest.fixture
def ffmpeg(tmp_path):
    script = tmp_path / "fake-ffmpeg"
    script.write_text(f"#!{sys.executable}\n" + r'''
import os, sys, time, json
from pathlib import Path
args = sys.argv[1:]
if '-count_packets' in args:
    print(json.dumps({'streams': [{'nb_read_packets': str(int(b'\xa3\x85' in Path(args[-1]).read_bytes()))}]}))
elif 'v4l2' in args:
    fd = int(args[-1].split(':')[1])
    w, h = map(int, args[args.index('-vf') + 1].split('scale=')[-1].split(':'))
    os.write(1, b'fake-header')
    n = 0
    while True:
        os.write(fd, bytes([80, 40, 20]) * w * h)
        body = b'\xe7\x82' + (n * 20).to_bytes(2, 'big')
        body += b'\xa3\x85\x81\x00\x00' + bytes([0x80 if n % 50 == 0 else 0]) + b'x'
        os.write(1, b'\x1f\x43\xb6\x75' + bytes([0x80 | len(body)]) + body)
        n += 1
        time.sleep(.02)
else:
    fd = int(args[-1].split(':')[1])
    while True:
        data = os.read(0, 65536)
        if not data:
            break
        os.write(fd, data)
''')
    script.chmod(0o755)
    return str(script)


async def wait_for(predicate, timeout=5):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        await asyncio.sleep(0.01)
    raise AssertionError("take link timed out")


async def test_websocket_take_link_stores_exact_start_and_sidecar(tmp_path, ffmpeg):
    store = Store(tmp_path / "state")
    audio_path, video_path = tmp_path / "audio", tmp_path / "video"
    audio_path.mkdir()
    video_path.mkdir()
    recorder = Recorder(SimCapture(channels=2), audio_path, Drive)
    capture = Service(frame_size=(8, 4), ffmpeg=ffmpeg, ffprobe=ffmpeg, vaapi=False,
                      expected_uuid="fake", drive_factory=lambda uuid: Drive(video_path))

    def absent(device):
        raise FileNotFoundError("no PTZ test camera")

    api = CameraAPI(store, capture, absent)
    api.start()
    try:
        async with TestClient(TestServer(recorder_app(recorder))) as audio:
            async with TestClient(TestServer(create_app(
                store, camera_control=api, recorder_url=str(audio.make_url(""))
            ))) as client:
                await wait_for(lambda: capture.status()["preroll_available"])
                # Start the link from an idle status; future short take events are retained.
                store.patch({"settings": {"camera": {"record_with_take": True}}})
                await wait_for(lambda: api.link_enabled)
                result = await (await audio.post("/api/record", json={})).json()
                take_id, start_at = result["take_id"], result["take_start_at"]
                await wait_for(lambda: capture.status().get("start_at") == start_at)
                status = capture.status()
                assert take_id in Path(status["file"]).name
                assert status["start_at"] == start_at
                sidecar = json.loads(Path(status["file"] + ".json").read_text())
                assert sidecar["take_id"] == take_id
                assert sidecar["start_at"] == start_at
                assert sidecar["take_offset_ms"] == pytest.approx(
                    (start_at - sidecar["first_video_frame_monotonic"]) * 1000)
                await wait_for(lambda: store.runtime.status().get("video", {}).get("take_covered"))
                reply = await client.get("/api/stage/status")
                assert reply.status == 200
                video = (await reply.json())["video"]
                assert video["take_offset_ms"] == sidecar["take_offset_ms"]
                assert video["linked_take"] == take_id
                assert video["file_size"] >= 0
                await wait_for(lambda: store.runtime.status()["video"]["free_bytes"] > 0)
                await audio.post("/api/stop", json={"expected_take": take_id})
                await wait_for(lambda: api.linked_take is None)
                assert not capture.status()["recording"]
                assert capture.status()["video_packets"] > 0
                # Commands still work while the PTZ device is absent.
                response = await client.post("/api/stage/command", json={
                    "target": "camera", "name": "absolute", "args": {"pan": 100}})
                assert response.status == 202
                store.runtime.drain_commands()
                await wait_for(lambda: store.runtime.status()["camera_control"].get("command_error"))
                assert (await client.get("/api/stage/status")).status == 200
    finally:
        await asyncio.to_thread(api.close)
        store.close()
