import errno
import threading
import time

import pytest

from visualz.camera.service import CameraAPI
from visualz.state import Store
from test_ptz import FakeV4L2


def wait_for(predicate, timeout=3):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.01)
    raise AssertionError("camera worker timed out")


class Capture:
    device = "/dev/fake"

    def __init__(self):
        self.started, self.closed = False, False
        self.recording = False
        self.gate = None
        self.calls = []
        self.metadata = {}

    def start(self):
        self.started = True

    def start_recording(self, **kwargs):
        self.calls.append(kwargs)
        if self.gate:
            self.gate.wait(3)
        self.recording = True
        return {}

    def stop_recording(self, *, stop_at=None):
        self.recording = False

    def status(self):
        return dict(recording=self.recording, **self.metadata)

    def close(self):
        self.closed = True


@pytest.fixture
def camera_api(tmp_path):
    store, capture, fake = Store(tmp_path), Capture(), FakeV4L2()
    control = fake.controller()
    api = CameraAPI(store, capture, lambda device: control)
    api.start()
    wait_for(lambda: api.ptz is not None)
    try:
        yield api, store, capture, fake, control
    finally:
        if capture.gate:
            capture.gate.set()
        api.close()
        store.close()


def test_absolute_save_rename_recall_and_restart(camera_api):
    api, store, capture, fake, control = camera_api
    api.absolute(pan=999999, tilt=-999999, zoom=99)
    wait_for(lambda: bool(control.status()["pending"]))
    for _ in range(3):
        fake.advance(control)
    assert fake.values["pan_absolute"] == 468000
    assert fake.values["tilt_absolute"] == -324000
    api.save_position(2)
    wait_for(lambda: store.get()["settings"]["camera"]["positions"][2]["pan"] == 468000)
    api.rename_position(2, "Drummer")
    wait_for(lambda: store.get()["settings"]["camera"]["positions"][2]["name"] == "Drummer")
    api.absolute(pan=0, tilt=0, zoom=0)
    wait_for(lambda: control.status()["pending"])
    for _ in range(3):
        fake.advance(control)
    api.recall_position(2, duration=0.1)
    wait_for(lambda: control.status()["moving"])
    for _ in range(8):
        fake.advance(control)
    assert fake.values["pan_absolute"] == 468000
    assert fake.values["zoom_absolute"] == 99
    assert capture.started


def test_deadman_survives_blocked_recording_and_refreshes(camera_api):
    api, store, capture, fake, control = camera_api
    capture.gate = threading.Event()
    api.start_recording()
    wait_for(lambda: capture.calls)
    api.hold(pan=80)
    wait_for(lambda: control.status()["pending"])
    fake.advance(control)
    assert fake.values["pan_speed"] == 80
    for _ in range(3):
        time.sleep(0.2)
        api.hold(pan=80)
        time.sleep(0.03)
        fake.advance(control)
        assert fake.values["pan_speed"] == 80
    wait_for(lambda: fake.values["pan_speed"] == 0, timeout=1)
    assert not capture.recording
    api.hold(pan=80)
    wait_for(lambda: control.status()["pending"])
    fake.advance(control)
    api.stop_motion()
    wait_for(lambda: fake.values["pan_speed"] == 0)


def test_stale_hold_never_moves_and_unplug_is_reported(camera_api):
    api, store, capture, fake, control = camera_api
    api.hold(pan=80, _received_at=time.monotonic() - 1)
    wait_for(lambda: "expired" in (store.runtime.status().get("camera_control", {}).get("command_error") or ""))
    fake.advance(control)
    assert fake.values["pan_speed"] == 0
    fake.device_error = errno.ENODEV
    wait_for(lambda: store.runtime.status()["camera_control"].get("gone"))
    assert store.runtime.status()["camera_control"]["ptz"] is False
    assert api.threads[0].is_alive()


@pytest.mark.parametrize("missing", [False, True])
def test_non_ptz_and_missing_camera_are_clean_errors(tmp_path, missing):
    store, capture = Store(tmp_path), Capture()
    fake = FakeV4L2({"brightness": (0, 100, 1)})
    control = fake.controller()

    def factory(device):
        if missing:
            raise FileNotFoundError("camera missing")
        return control

    api = CameraAPI(store, capture, factory)
    api.start()
    try:
        api.absolute(pan=100)
        wait_for(lambda: store.runtime.status().get("camera_control", {}).get("command_error"))
        assert store.runtime.status()["camera_control"]["ptz"] is False
        assert api.threads[0].is_alive()
        api.rename_position(0, "Spare")
        wait_for(lambda: store.get()["settings"]["camera"]["positions"][0]["name"] == "Spare")
    finally:
        api.close()
        control.close()
        store.close()


def test_deadman_survives_blocked_preset_persistence(camera_api, monkeypatch):
    api, store, capture, fake, control = camera_api
    api.hold(pan=60)
    wait_for(lambda: control.status()["pending"])
    fake.advance(control)
    entered, release = threading.Event(), threading.Event()
    transaction = store.transaction

    def slow_transaction(change):
        entered.set()
        release.wait(3)
        return transaction(change)

    monkeypatch.setattr(store, "transaction", slow_transaction)
    api.rename_position(0, "Slow disk")
    assert entered.wait(1)
    try:
        wait_for(lambda: fake.values["pan_speed"] == 0, timeout=1)
    finally:
        release.set()


def recorder_snapshot(events=(), *, state="idle", session="session"):
    last = events[-1] if events else {}
    return dict(take_session=session, take_events=list(events), state=state,
                take_id=last.get("take_id"), take_start_at=last.get("start_at"),
                take_timestamp=last.get("take_timestamp"))


def event(sequence, action, take_id="take1"):
    return dict(sequence=sequence, action=action, take_id=take_id,
                start_at=time.monotonic(), stop_at=time.monotonic() if action == "stop" else None, take_timestamp="2026-12-04_12-00-00")


@pytest.fixture
def linked_api(tmp_path):
    """No worker threads: the test applies the ordered inbox itself."""
    store, capture = Store(tmp_path), Capture()
    api = CameraAPI(store, capture, lambda device: None)
    try:
        yield api, store, capture
    finally:
        api.close()
        store.close()


def deliver(api, snapshot):
    api.recorder_status(snapshot)
    api.process_pending()
    api._publish_video()
    return api.store.runtime.status()["video"]


def test_short_take_events_reconnect_and_disabled_link(linked_api):
    api, store, capture = linked_api
    start, stop = event(1, "start"), event(2, "stop")
    stop["start_at"] = start["start_at"]
    deliver(api, recorder_snapshot())
    deliver(api, recorder_snapshot([start], state="recording"))
    assert not capture.calls  # Disabled setting never starts video.
    store.patch({"settings": {"camera": {"record_with_take": True}}})
    deliver(api, recorder_snapshot([start], state="recording"))
    assert capture.calls == [{k: start[k] for k in ("take_id", "start_at", "take_timestamp")}]
    deliver(api, recorder_snapshot([start], state="recording"))
    assert len(capture.calls) == 1  # Reconnect/status replay is idempotent.
    video = deliver(api, recorder_snapshot([start, stop]))
    assert not capture.recording
    assert video["linked_take"] is None
    assert video["take"]["take_late"]  # Started after enabling, from the open-take marker.
    # A whole short take between WS snapshots is still delivered in sequence.
    start2, stop2 = event(3, "start", "short"), event(4, "stop", "short")
    deliver(api, recorder_snapshot([start, stop, start2, stop2]))
    assert capture.calls[-1]["take_id"] == "short"
    assert not capture.recording


def test_link_fallback_is_visible_and_disabling_stops_video(camera_api):
    api, store, capture, fake, control = camera_api
    store.patch({"settings": {"camera": {"record_with_take": True}}})
    capture.metadata = dict(pending=False, preroll_fallback="start_before_buffer", take_offset_ms=-300)
    api.recorder_status(recorder_snapshot([event(1, "start")], state="recording"))
    wait_for(lambda: (store.runtime.status().get("video", {}).get("take") or {}).get("coverage_error"))
    video = store.runtime.status()["video"]
    assert video["take"]["take_covered"] is False
    assert video["take_offset_ms"] == video["take"]["take_offset_ms"] == -300
    store.patch({"settings": {"camera": {"record_with_take": False}}})
    wait_for(lambda: store.runtime.status()["video"]["linked_take"] is None)
    assert not capture.recording
    assert store.runtime.status()["video"]["take"]["take_phase"] == "interrupted"


async def test_http_and_ws_hold_deadlines_include_queue_delay(camera_api):
    import asyncio
    from aiohttp.test_utils import TestClient, TestServer
    from visualz.server import create_app

    api, store, capture, fake, control = camera_api
    async with TestClient(TestServer(create_app(store))) as client:
        for websocket in (False, True):
            command = dict(target="camera", name="hold", args={"pan": 80})
            if websocket:
                ws = await client.ws_connect("/ws")
                await ws.receive_json()
                await ws.send_json({"type": "command", **command})
                while (await ws.receive_json()).get("type") != "command":
                    pass
                await ws.close()
            else:
                response = await client.post("/api/stage/command", json=command)
                assert response.status == 202
            await asyncio.sleep(0.55)
            store.runtime.drain_commands()
            for _ in range(50):
                error = store.runtime.status().get("camera_control", {}).get("command_error") or ""
                if "expired" in error:
                    break
                await asyncio.sleep(0.01)
            assert "expired" in error
            fake.advance(control)
            assert fake.values["pan_speed"] == 0


def test_unplug_during_hold_does_not_kill_deadman(camera_api):
    api, store, capture, fake, control = camera_api
    api.hold(pan=60)
    wait_for(lambda: control.status()["pending"])
    fake.advance(control)
    fake.device_error = errno.ENODEV
    wait_for(lambda: control.status()["gone"])
    time.sleep(0.6)
    assert api.threads[2].is_alive()
    assert store.runtime.status()["camera_control"]["ptz"] is False


def test_lost_take_events_stop_linked_video_before_resync(linked_api):
    api, store, capture = linked_api
    store.patch({"settings": {"camera": {"record_with_take": True}}})
    deliver(api, recorder_snapshot([event(1, "start")], state="recording"))
    assert capture.recording
    video = deliver(api, recorder_snapshot([event(70, "stop")]))
    assert "lost" in video["command_error"]
    assert not capture.recording
    assert video["linked_take"] is None
    assert video["take"]["take_phase"] == "interrupted"
    deliver(api, recorder_snapshot([event(70, "stop")]))
    assert api.session == "session" and not api.inbox


async def test_disconnected_websocket_hold_expires(camera_api):
    import asyncio
    from aiohttp.test_utils import TestClient, TestServer
    from visualz.server import create_app

    api, store, capture, fake, control = camera_api
    async with TestClient(TestServer(create_app(store))) as client:
        ws = await client.ws_connect("/ws")
        await ws.receive_json()
        await ws.send_json(dict(type="command", target="camera", name="hold", args={"pan": 70}))
        while (await ws.receive_json()).get("type") != "command":
            pass
        store.runtime.drain_commands()
        for _ in range(50):
            if control.status()["pending"]:
                break
            await asyncio.sleep(0.01)
        fake.advance(control)
        assert fake.values["pan_speed"] == 70
        await ws.close()
        for _ in range(80):
            if fake.values["pan_speed"] == 0:
                break
            await asyncio.sleep(0.01)
        assert fake.values["pan_speed"] == 0


@pytest.mark.parametrize("worker_queued", [False, True])
async def test_known_disconnect_cancels_queued_holds(camera_api, monkeypatch, worker_queued):
    import asyncio
    from aiohttp.test_utils import TestClient, TestServer
    from visualz.server import create_app

    api, store, capture, fake, control = camera_api
    entered, release = threading.Event(), threading.Event()
    transaction = store.transaction

    def blocked_save(change):
        entered.set()
        release.wait(3)
        return transaction(change)

    if worker_queued:
        monkeypatch.setattr(store, "transaction", blocked_save)
        api.rename_position(0, "Gated save")
        assert entered.wait(1)
    try:
        async with TestClient(TestServer(create_app(store, camera_control=api))) as client:
            ws = await client.ws_connect("/ws")
            await ws.receive_json()
            await ws.send_json(dict(type="command", target="camera", name="hold", args={"pan": 70}))
            while (await ws.receive_json()).get("type") != "command":
                pass
            if worker_queued:
                store.runtime.drain_commands()
            await ws.close()
            for _ in range(100):
                if not api.connections:
                    break
                await asyncio.sleep(.001)
            assert not api.connections
            store.runtime.drain_commands()
            release.set()
            for _ in range(100):
                error = store.runtime.status().get("camera_control", {}).get("command_error") or ""
                if "closed" in error:
                    break
                await asyncio.sleep(.001)
            assert "closed" in error
            fake.advance(control)
            assert fake.values["pan_speed"] == 0
            assert not any(name == "pan_speed" and value for _, name, value in fake.writes)
    finally:
        release.set()


def test_read_only_omitted_axis_does_not_block_writable_pan(tmp_path):
    from visualz.camera import ptz

    fake = FakeV4L2()
    fake.flags["tilt_speed"] = ptz.READ_ONLY
    control = fake.controller()
    store, capture = Store(tmp_path), Capture()
    api = CameraAPI(store, capture, lambda device: control)
    api.start()
    try:
        api.hold(pan=70)
        wait_for(lambda: control.status()["pending"])
        fake.advance(control)
        assert fake.values["pan_speed"] == 70
        api.hold(tilt=10)
        wait_for(lambda: "read-only" in (
            store.runtime.status().get("camera_control", {}).get("command_error") or ""))
        assert fake.values["tilt_speed"] == 0
        api.stop_motion()
        wait_for(lambda: fake.values["pan_speed"] == 0)
    finally:
        api.close()
        store.close()


def test_enable_link_does_not_drop_immediately_completed_take(linked_api):
    api, store, capture = linked_api
    deliver(api, recorder_snapshot())
    store.patch({"settings": {"camera": {"record_with_take": True}}})
    start, stop = event(1, "start", "quick"), event(2, "stop", "quick")
    deliver(api, recorder_snapshot([start, stop]))
    assert len(capture.calls) == 1
    assert capture.calls[0]["take_id"] == "quick"
    assert not capture.recording
    assert api.takes["session", "quick"].state == "finalized"


def test_enable_boundary_excludes_previously_completed_takes(linked_api):
    api, store, capture = linked_api
    deliver(api, recorder_snapshot())
    start, stop = event(1, "start", "old"), event(2, "stop", "old")
    store.patch({"settings": {"camera": {"record_with_take": True}}})
    deliver(api, recorder_snapshot([start, stop]))
    assert not capture.calls
    assert not api.takes and api.rx_sequence == 2


def test_disconnect_stops_only_the_connections_active_hold(camera_api):
    api, store, capture, fake, control = camera_api
    first, second = api.connect(), api.connect()
    api.hold(pan=70, _connection=first)
    wait_for(lambda: api.hold_owner == first)
    for _ in range(3):
        fake.advance(control)
    assert fake.values["pan_speed"] == 70
    api.hold(pan=80, _connection=second)
    wait_for(lambda: api.hold_owner == second)
    for _ in range(3):
        fake.advance(control)
    assert fake.values["pan_speed"] == 80
    api.disconnect(first)
    time.sleep(0.1)  # Several dead-man passes: the other connection's hold is untouched.
    assert fake.values["pan_speed"] == 80 and api.hold_owner == second
    api.disconnect(second)
    wait_for(lambda: fake.values["pan_speed"] == 0)


def test_write_only_speed_controls_survive_polling_and_track_actual_writes(tmp_path):
    from visualz.camera import ptz

    class WriteOnly(FakeV4L2):
        reads = []

        def __call__(self, fd, request, data):
            import struct
            name = self.names.get(struct.unpack_from("=I", data)[0])
            if request == ptz.VIDIOC_G_CTRL:
                self.reads.append(name)
                if name in ("pan_speed", "tilt_speed"):
                    raise OSError(errno.EACCES, "write-only")
            return super().__call__(fd, request, data)

    fake = WriteOnly()
    fake.flags.update(pan_speed=ptz.WRITE_ONLY, tilt_speed=ptz.WRITE_ONLY)
    control = fake.controller()
    store, capture = Store(tmp_path), Capture()
    api = CameraAPI(store, capture, lambda device: control)
    api.start()
    try:
        for _ in range(4):
            api.hold(pan=70)
            wait_for(lambda: api.hold_owner is None and api.deadline is not None)
            for _ in range(3):
                fake.advance(control)
            time.sleep(.2)  # Poll every 200 ms while refreshing faster than expiry.
            assert fake.values["pan_speed"] == 70
            api._publish_ptz()
            assert store.runtime.status()["camera_control"]["values"]["pan_speed"] == 70
        with pytest.raises(ValueError, match="write-only"):
            control.get("pan_speed")
        assert fake.values["pan_speed"] == 70
        assert "pan_speed" not in fake.reads and "tilt_speed" not in fake.reads
        assert not store.runtime.status()["camera_control"]["error"]
        api.stop_motion()
        wait_for(lambda: fake.values["pan_speed"] == 0)
        api._publish_ptz()
        assert store.runtime.status()["camera_control"]["values"]["pan_speed"] == 0
    finally:
        api.close()
        store.close()


def test_mixed_axis_save_recall_and_explicit_set_share_capability_rules(tmp_path):
    from visualz.camera import ptz

    fake = FakeV4L2()
    fake.flags.update(tilt_absolute=ptz.READ_ONLY, zoom_absolute=ptz.WRITE_ONLY)
    fake.values.update(pan_absolute=7200, tilt_absolute=14400)
    control = fake.controller()
    store, capture = Store(tmp_path), Capture()
    api = CameraAPI(store, capture, lambda device: control)
    api.start()
    try:
        api.save_position(0)
        wait_for(lambda: store.get()["settings"]["camera"]["positions"][0]["pan"] == 7200)
        saved = store.get()["settings"]["camera"]["positions"][0]
        assert saved["tilt"] == 14400  # Read-only is still readable for Save.
        assert store.runtime.status()["camera_control"]["skipped_axes"] == {"zoom_absolute": "write-only"}
        fake.values["pan_absolute"] = 0
        api.recall_position(0, duration=.1)
        wait_for(lambda: control.status()["moving"])
        for _ in range(8):
            fake.advance(control)
        assert fake.values["pan_absolute"] == 7200
        assert fake.values["tilt_absolute"] == 14400
        skipped = store.runtime.status()["camera_control"]["skipped_axes"]
        assert skipped == {"tilt_absolute": "read-only", "zoom_absolute": "write-only"}
        api.absolute(tilt=0)
        wait_for(lambda: "read-only" in (store.runtime.status()["camera_control"].get("command_error") or ""))
        api.absolute(zoom=40)  # Absolute write needs no read; this axis remains usable.
        wait_for(lambda: control.status()["pending"])
        for _ in range(3):
            fake.advance(control)
        api._publish_ptz()
        assert store.runtime.status()["camera_control"]["values"]["zoom_absolute"] == 40
    finally:
        api.close()
        store.close()


async def test_slow_zero_write_after_disconnect_does_not_block_server(tmp_path):
    """Review r5: the stop ioctl runs on the dead-man thread, not the event loop."""
    import asyncio
    import struct
    from aiohttp.test_utils import TestClient, TestServer
    from visualz.camera import ptz
    from visualz.server import create_app

    entered = threading.Event()

    class SlowStop(FakeV4L2):
        slow = False

        def __call__(self, fd, request, data):
            if (self.slow and request == ptz.VIDIOC_S_CTRL
                    and self.names.get(struct.unpack_from("=I", data)[0]) == "pan_speed"
                    and struct.unpack_from("=i", data, 4)[0] == 0):
                entered.set()
                time.sleep(0.75)
            return super().__call__(fd, request, data)

    fake = SlowStop()
    control = fake.controller()
    store, capture = Store(tmp_path), Capture()
    api = CameraAPI(store, capture, lambda device: control)
    api.start()
    try:
        wait_for(lambda: api.ptz is not None)
        async with TestClient(TestServer(create_app(store, camera_control=api))) as client:
            ws = await client.ws_connect("/ws")
            await ws.receive_json()
            await ws.send_json(dict(type="command", target="camera", name="hold", args={"pan": 70}))
            while (await ws.receive_json()).get("type") != "command":
                pass
            store.runtime.drain_commands()
            await asyncio.to_thread(wait_for, lambda: control.status()["pending"])
            fake.advance(control)
            assert fake.values["pan_speed"] == 70
            fake.slow = True
            started = time.monotonic()
            await ws.close()
            assert await asyncio.to_thread(entered.wait, 1)
            reply = await client.get("/api/stage/status")
            assert reply.status == 200
            other = await client.ws_connect("/ws")  # Setup takes no lock held across I/O.
            await other.receive_json()
            assert time.monotonic() - started < 0.5  # The zero write alone takes 0.75 s.
            await other.close()
            await asyncio.to_thread(wait_for, lambda: fake.values["pan_speed"] == 0)
    finally:
        api.close()
        store.close()


@pytest.mark.parametrize("pending", [False, True])
async def test_disconnect_cancels_hold_at_dispatch(tmp_path, monkeypatch, pending):
    """Close a real WS after validation, or with speeds pending in PTZ."""
    import asyncio
    from aiohttp.test_utils import TestClient, TestServer
    from visualz.server import create_app
    from visualz.camera.ptz import PTZController

    store, capture, fake = Store(tmp_path), Capture(), FakeV4L2()
    control = PTZController(12, ioctl=fake, clock=lambda: fake.now)
    api = CameraAPI(store, capture, lambda device: control)
    api.start()
    await asyncio.to_thread(wait_for, lambda: api.ptz is not None)
    entered, release = threading.Event(), threading.Event()
    hold = control.hold

    def gated_hold(**speeds):
        if pending:
            result = hold(**speeds)
            assert control._pending["pan_speed"] == 70
        entered.set()
        assert release.wait(3)
        if not pending:
            result = hold(**speeds)
        # Run dispatch before releasing the service's motion lock to the dead-man.
        fake.advance(control)
        return result

    monkeypatch.setattr(control, "hold", gated_hold)
    try:
        async with TestClient(TestServer(create_app(store, camera_control=api))) as client:
            ws = await client.ws_connect("/ws")
            await ws.receive_json()
            await ws.send_json(dict(type="command", target="camera", name="hold", args={"pan": 70}))
            while (await ws.receive_json()).get("type") != "command":
                pass
            store.runtime.drain_commands()
            assert await asyncio.to_thread(entered.wait, 1)
            await ws.close()
            for _ in range(100):
                if not api.connections:
                    break
                await asyncio.sleep(.001)
            assert not api.connections
            release.set()
            await asyncio.to_thread(wait_for, lambda: store.runtime.status()["camera_control"].get(
                "last_action") == "hold")
            assert not any(name == "pan_speed" and value for _, name, value in fake.writes)
    finally:
        release.set()
        await asyncio.to_thread(api.close)
        store.close()


async def test_disconnect_during_hold_claim_is_ordered_before_or_after_commit(tmp_path, monkeypatch):
    """Review r1: close between the cancellation read and deadline evaluation."""
    import asyncio
    import struct
    from aiohttp.test_utils import TestClient, TestServer
    from visualz.camera import ptz
    from visualz.server import create_app

    flag_read, release, cancelled_done = (threading.Event() for _ in range(3))
    order = []
    claim_condition = threading.Condition(threading.Lock())

    class ClaimCondition:
        def __enter__(self):
            if threading.current_thread().name != "camera-ptz" and flag_read.is_set():
                release.set()  # Cancel is trying to enter the claim critical section.
            return claim_condition.__enter__()

        def __exit__(self, *args):
            return claim_condition.__exit__(*args)

    class CheckedV4L2(FakeV4L2):
        def __call__(self, fd, request, data):
            if (request == ptz.VIDIOC_S_CTRL
                    and self.names[struct.unpack_from("=I", data)[0]] == "pan_speed"
                    and struct.unpack_from("=i", data, 4)[0] == 70):
                assert cancelled_done.wait(3)
                assert claim_condition.acquire(blocking=False), "ioctl inside claim condition"
                claim_condition.release()
                order.append("write")
            return super().__call__(fd, request, data)

    fake, store, capture = CheckedV4L2(), Store(tmp_path), Capture()
    control = ptz.PTZController(12, ioctl=fake)
    api = CameraAPI(store, capture, lambda device: control)
    clock = api.clock

    def deadline_clock():
        if threading.current_thread().name == "camera-ptz":
            order.append("deadline")
        return clock()

    api.clock = deadline_clock
    api.start()
    try:
        await asyncio.to_thread(wait_for, lambda: api.ptz is not None)
        async with TestClient(TestServer(create_app(store, camera_control=api))) as client:
            ws = await client.ws_connect("/ws")
            await ws.receive_json()
            token = next(iter(api.connections))
            cancellation = api.connection_cancels[token]
            cancellation.claim_condition = ClaimCondition()
            read, cancel = cancellation.is_set, cancellation.set

            def gated_read():
                result = read()
                if threading.current_thread().name == "camera-ptz" and not flag_read.is_set():
                    order.append("flag")
                    flag_read.set()
                    assert release.wait(3)
                return result

            def traced_cancel():
                order.append("cancel_requested")
                cancel()
                order.append("cancelled")
                cancelled_done.set()
                release.set()  # On the old Event-only code, cancel wins before releasing dispatch.

            monkeypatch.setattr(cancellation, "is_set", gated_read)
            monkeypatch.setattr(cancellation, "set", traced_cancel)
            await ws.send_json(dict(type="command", target="camera", name="hold", args={"pan": 70}))
            while (await ws.receive_json()).get("type") != "command":
                pass
            store.runtime.drain_commands()
            assert await asyncio.to_thread(flag_read.wait, 1)
            assert [v for _, name, v in fake.writes if name == "pan_speed"] == [0]
            await ws.close()
            await asyncio.to_thread(wait_for, lambda: "cancelled" in order)
            await asyncio.to_thread(wait_for, lambda: "write" in order and fake.values["pan_speed"] == 0)
            assert order.index("flag") < order.index("cancel_requested") < order.index("deadline")
            assert order.index("deadline") < order.index("cancelled"), order
    finally:
        release.set()
        await asyncio.to_thread(api.close)
        store.close()
