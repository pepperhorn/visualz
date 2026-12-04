import time

import pytest

from visualz.recorder.service import Recorder
from visualz.recorder.sim import SimCapture
from test_recorder import TestDrive


@pytest.mark.parametrize("finish", ["stop", "disk_error", "backlog"])
def test_actual_take_start_is_stable_and_failures_emit_stop(tmp_path, finish):
    recorder = Recorder(SimCapture(channels=2, rate=100), tmp_path, TestDrive,
                        backlog_seconds=1)
    try:
        before = time.monotonic()
        first = recorder.record()
        after = time.monotonic()
        start = first["take_events"][-1]
        assert before <= start["start_at"] <= after
        assert start["start_at"] == first["take_start_at"]
        assert start["take_id"] == first["take_id"]
        assert start["action"] == "start"
        recorder.pause()
        recorder.resume()
        assert recorder.status()["take_events"] == [start]
        if finish == "stop":
            recorder.stop()
        elif finish == "disk_error":
            recorder._fail(OSError("drive removed"))
        else:
            recorder.submit(missing=200)
        stopped = recorder.status()
        end = stopped["take_events"][-1]
        assert end["stop_at"] >= start["start_at"]
        assert end == {**start, "action": "stop", "sequence": start["sequence"] + 1,
                       "stop_at": stopped["take_stop_at"]}
        assert stopped["take_start_at"] == start["start_at"]
    finally:
        recorder.close()


def test_take_events_survive_short_takes_and_are_bounded(tmp_path):
    recorder = Recorder(SimCapture(channels=1), tmp_path, TestDrive)
    try:
        for _ in range(34):
            recorder.record()
            recorder.stop()
        status = recorder.status()
        assert len(status["take_events"]) == 64
        assert status["take_events"][-1]["sequence"] == 68
        assert status["take_events"][-1]["action"] == "stop"
        assert status["take_events"][-2]["action"] == "start"
        assert len({e["take_id"] for e in status["take_events"]}) == 32
    finally:
        recorder.close()


def test_slow_arming_uses_audio_writer_filename_timestamp(tmp_path):
    class SlowDrive(TestDrive):
        delayed = False

        def check_space(self, required_bytes=0):
            if not self.delayed:
                self.delayed = True
                time.sleep(1.05)
            return super().check_space(required_bytes)

    recorder = Recorder(SimCapture(channels=1), tmp_path, SlowDrive)
    try:
        status = recorder.record(gig_name="Band-Set")
        assert status["take_timestamp"] in status["take"]
        assert status["take_events"][-1]["take_timestamp"] == status["take_timestamp"]
        assert status["take_events"][-1]["take_id"] == status["take_id"]
    finally:
        recorder.close()


async def test_shutdown_during_arming_never_leaves_an_unpaired_start(tmp_path):
    import asyncio
    import threading
    from aiohttp import ClientSession, WSMsgType, web
    from visualz.recorder.api import create_app

    entered, release = threading.Event(), threading.Event()

    class GatedDrive(TestDrive):
        def __init__(self, path):
            super().__init__(path)
            entered.set()
            assert release.wait(3)

    recorder = Recorder(SimCapture(channels=1), tmp_path, GatedDrive)
    runner = web.AppRunner(create_app(recorder), shutdown_timeout=2)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    base = f"http://127.0.0.1:{site._server.sockets[0].getsockname()[1]}"
    try:
        async with ClientSession() as client:
            async with client.ws_connect(base + "/ws") as socket:
                await socket.receive_json()
                record = asyncio.create_task(client.post(base + "/api/record", json={}))
                assert await asyncio.to_thread(entered.wait, 1)
                shutdown = asyncio.create_task(runner.cleanup())
                for _ in range(100):
                    if recorder.closing:
                        break
                    await asyncio.sleep(.005)
                assert recorder.closing
                assert recorder.writer.is_alive()
                release.set()
                snapshots = []
                while True:
                    message = await socket.receive(timeout=3)
                    if message.type != WSMsgType.TEXT:
                        break
                    snapshots.append(message.json())
                response = await record
                assert response.status == 400
                await response.read()
                await asyncio.wait_for(shutdown, 3)
                assert snapshots
                events = snapshots[-1]["take_events"]
                assert not events or events[-1]["action"] == "stop"
                assert snapshots[-1]["state"] != "recording"
                assert not recorder.writer.is_alive()
                with pytest.raises(ValueError, match="closing"):
                    recorder.record()
    finally:
        release.set()
        await runner.cleanup()
