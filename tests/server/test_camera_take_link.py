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
from visualz.server import create_app
from visualz.camera.service import CameraAPI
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
if 'packet=pts_time,duration_time' in args:
    import re
    for base in re.findall(rb'\xe7\x82(..)\xa3\x85', Path(args[-1]).read_bytes()):
        print(str(int.from_bytes(base, 'big') / 1000) + ',0.033333333')
elif '-show_data_hash' in args:
    import hashlib
    print(json.dumps({'packets': [{'data_hash': 'SHA256:' + hashlib.sha256(b'x').hexdigest()}]}))
elif '-count_packets' in args:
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


@pytest.mark.parametrize("probe_result", ["valid", "zero", "wrong_first"])
async def test_websocket_take_link_stores_exact_start_and_sidecar(tmp_path, ffmpeg, probe_result):
    store = Store(tmp_path / "state")
    audio_path, video_path = tmp_path / "audio", tmp_path / "video"
    audio_path.mkdir()
    video_path.mkdir()
    recorder = Recorder(SimCapture(channels=2), audio_path, Drive)
    probe = ffmpeg
    if probe_result != "valid":
        executable = tmp_path / "zero-probe"
        executable.write_text(f"#!{sys.executable}\n" +
                              "import sys, json\n" +
                              f"count = {0 if probe_result == 'zero' else 1}\n" +
                              "print(json.dumps({'streams': [{'nb_read_packets': str(count)}]} "
                              "if '-count_packets' in sys.argv else "
                              "{'packets': [{'data_hash': 'SHA256:wrong'}]}))\n")
        executable.chmod(0o755)
        probe = str(executable)
    capture = Service(frame_size=(8, 4), ffmpeg=ffmpeg, ffprobe=probe, vaapi=False,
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
                await wait_for(lambda: api.enable_at is not None)
                result = await (await audio.post("/api/record", json={})).json()
                take_id, start_at = result["take_id"], result["take_start_at"]
                await wait_for(lambda: capture.status().get("start_at") == start_at)
                status = capture.status()
                assert take_id in Path(status["file"]).name
                assert status["start_at"] == start_at
                # The sidecar is written by the independent recording writer.
                await wait_for(lambda: capture.status()["file_size"] > 0)
                sidecar = json.loads(Path(status["file"] + ".json").read_text())
                assert sidecar["take_id"] == take_id
                assert sidecar["start_at"] == start_at
                assert sidecar["take_offset_ms"] == pytest.approx(
                    (start_at - sidecar["first_video_frame_monotonic"]) * 1000)
                await wait_for(lambda: (store.runtime.status().get("video", {}).get("take") or {})
                               .get("coverage_state") == "pending_verification")
                reply = await client.get("/api/stage/status")
                assert reply.status == 200
                video = (await reply.json())["video"]
                assert video["take_offset_ms"] == sidecar["take_offset_ms"]
                assert video["linked_take"] == take_id
                assert video["file_size"] >= 0
                await wait_for(lambda: store.runtime.status()["video"]["free_bytes"] > 0)
                await audio.post("/api/stop", json={"expected_take": take_id})
                await wait_for(lambda: api.capture_owner is None)
                assert not capture.status()["recording"]
                await wait_for(lambda: store.runtime.status()["video"]["take"]["coverage_state"]
                               != "pending_verification")
                final = store.runtime.status()["video"]
                assert final["take"]["take_phase"] in ("finalized", "failed")
                if probe_result != "valid":
                    if probe_result == "zero":
                        assert final["video_packets"] == 0
                        assert "no video packets" in final["error"]
                    else:
                        assert final["video_packets"] > 0
                        assert "does not match" in final["first_frame_verification_error"]
                    assert not final["take"]["take_covered"]
                    assert final["take_offset_ms"] == sidecar["take_offset_ms"]
                else:
                    assert final["video_packets"] > 0
                    assert final["take"]["take_covered"]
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


async def test_recorder_process_disconnect_stops_linked_video(tmp_path, ffmpeg):
    from aiohttp import web

    store = Store(tmp_path / "state")
    video_path = tmp_path / "video"
    video_path.mkdir()
    store.patch({"settings": {"camera": {"record_with_take": True}}})
    capture = Service(frame_size=(8, 4), ffmpeg=ffmpeg, ffprobe=ffmpeg, vaapi=False,
                      expected_uuid="fake", drive_factory=lambda uuid: Drive(video_path))
    def missing(device):
        raise FileNotFoundError("no PTZ")
    api = CameraAPI(store, capture, missing)
    api.start()
    gone = asyncio.Event()
    take_id = "process-exit"

    async def socket(request):
        if gone.is_set():
            raise web.HTTPServiceUnavailable()
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        stamp = time.monotonic()
        await ws.send_json(dict(state="recording", take_id=take_id, take_start_at=stamp,
                                take_timestamp="2026-12-04_12-00-00", take_session="process",
                                take_events=[dict(sequence=1, action="start", take_id=take_id,
                                                  start_at=stamp, take_timestamp="2026-12-04_12-00-00")]))
        await gone.wait()
        await ws.close()
        return ws

    recorder = web.Application()
    recorder.router.add_get("/ws", socket)
    try:
        await wait_for(lambda: capture.status()["preroll_available"])
        async with TestServer(recorder) as remote:
            async with TestClient(TestServer(create_app(
                store, camera_control=api, recorder_url=str(remote.make_url(""))
            ))):
                await wait_for(lambda: getattr(api.capture_owner, "take_id", None) == take_id)
                assert capture.status()["recording"]
                gone.set()  # No stop event: simulate loss of the recorder process.
                await wait_for(lambda: not capture.status()["recording"])
                await wait_for(lambda: api.capture_owner is None)
                assert api.takes["process", take_id].state == "interrupted"
                assert "disconnected" in store.runtime.status()["video"]["command_error"]
    finally:
        gone.set()
        await asyncio.to_thread(api.close)
        store.close()


async def test_completed_snapshot_is_processed_before_eof_with_busy_consumer(tmp_path):
    import threading
    from types import SimpleNamespace
    from aiohttp import web

    store = Store(tmp_path)
    store.patch({"settings": {"camera": {"record_with_take": True}}})
    calls = []
    capture = SimpleNamespace(device="/dev/fake", start=lambda: None, close=lambda: None,
                              start_recording=lambda **args: calls.append(("start", args)),
                              stop_recording=lambda **args: calls.append(("stop", args)),
                              status=lambda: {"recording": False})
    def absent(device):
        raise FileNotFoundError("no PTZ")
    api = CameraAPI(store, capture, absent)
    entered, release = threading.Event(), threading.Event()
    apply = api._apply

    def busy(item):
        if not entered.is_set():
            entered.set()
            assert release.wait(3)
        apply(item)

    api._apply = busy
    api.start()
    sent = False

    async def socket(request):
        nonlocal sent
        if sent:
            raise web.HTTPServiceUnavailable()
        sent = True
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        base = dict(state="idle", take_session="short", take_events=[],
                    take_id=None, take_start_at=None, take_timestamp=None)
        await ws.send_json(base)
        assert await asyncio.to_thread(entered.wait, 1)
        start_at = time.monotonic()
        event = dict(take_id="complete", start_at=start_at, take_timestamp="2026-12-04_12-00-00")
        await ws.send_json({**base, "take_events": [
            dict(event, sequence=1, action="start", stop_at=None),
            dict(event, sequence=2, action="stop", stop_at=time.monotonic()),
        ]})
        await ws.close()
        return ws

    remote_app = web.Application()
    remote_app.router.add_get("/ws", socket)
    try:
        async with TestServer(remote_app) as remote:
            async with TestClient(TestServer(create_app(
                store, camera_control=api, recorder_url=str(remote.make_url(""))
            ))):
                await wait_for(lambda: entered.is_set() and not api.recorder_online)
                assert not calls
                release.set()
                await wait_for(lambda: len(calls) == 2)
                assert [action for action, _ in calls] == ["start", "stop"]
                await wait_for(lambda: api.takes["short", "complete"].result is not None)
                take = api.takes["short", "complete"]
                assert api.rx_sequence == 2
                assert take.state == "finalized" and take.stop_at is not None
    finally:
        release.set()
        await asyncio.to_thread(api.close)
        store.close()
