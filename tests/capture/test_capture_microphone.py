from pathlib import Path
import time
from threading import Event, Thread, current_thread

from visualz.camera.service import CameraAPI
from visualz.state import Store
import visualz.capture as capture_module

import pytest

from visualz.capture import Service
from test_capture_service import FakeDrive, fake_ffmpeg, wait_for  # noqa: F401


@pytest.fixture
def microphone_capture(tmp_path, fake_ffmpeg):  # noqa: F811
    busy = tmp_path / "busy"
    attempts = tmp_path / "attempts"
    script = Path(fake_ffmpeg)
    script.write_text(
        script.read_text().replace(
            "if 'v4l2' in args:",
            "if 'v4l2' in args:\n"
            f"    with open({str(attempts)!r}, 'a') as log: log.write(str('alsa' in args) + '\\n')\n"
            f"    if 'alsa' in args and Path({str(busy)!r}).exists():\n"
            "        os.write(2, b'[alsa @ fake] cannot open audio device plughw:CARD=Tiny,DEV=0 "
            "(Device or resource busy)\\n')\n"
            "        sys.exit(251)",
        )
    )
    service = Service(
        frame_size=(8, 4),
        ffmpeg=fake_ffmpeg,
        ffprobe=fake_ffmpeg,
        vaapi=False,
        expected_uuid="uuid",
        drive_factory=lambda uuid: FakeDrive(tmp_path),
    )
    try:
        yield service, busy, attempts
    finally:
        service.close()
        assert service.status()["microphone"]["state"] != "active"


def start_busy(fixture):
    service, busy, attempts = fixture
    busy.touch()
    service.start()
    wait_for(lambda: service.status()["streaming"])
    assert service.status()["microphone"]["state"] == "unavailable"
    assert "Device or resource busy" in service.status()["microphone"]["reason"]
    assert attempts.read_text().splitlines() == ["True", "False"]
    return service, busy, attempts


def retry_now(service):
    with service._lock:
        service._microphone_retry_at = time.monotonic() - 1


def test_busy_microphone_falls_back_once_and_recovers(microphone_capture):
    service, busy, attempts = start_busy(microphone_capture)
    owner = service._process
    time.sleep(0.7)
    assert service._process is owner
    assert service.status()["restarts"] == 1
    assert service._microphone_retry_at > time.monotonic() + 50
    busy.unlink()
    retry_now(service)
    wait_for(lambda: service.status()["microphone"]["state"] == "active")
    assert service.status()["microphone"]["reason"] is None
    assert service._process is not owner
    assert attempts.read_text().splitlines() == ["True", "False", "True"]


def test_still_busy_retry_returns_to_video_without_loop(microphone_capture):
    service, _, attempts = start_busy(microphone_capture)
    retry_now(service)
    wait_for(lambda: attempts.read_text().splitlines() == ["True", "False", "True", "False"])
    wait_for(lambda: service.status()["streaming"])
    owner = service._process
    time.sleep(0.7)
    assert service._process is owner
    assert service.status()["microphone"]["state"] == "unavailable"
    assert service._microphone_retry_at > time.monotonic() + 50


def test_free_microphone(microphone_capture):
    service, _, attempts = microphone_capture
    service.start()
    wait_for(lambda: service.status()["streaming"])
    assert service.status()["microphone"] == dict(state="active", reason=None)
    assert service.status()["restarts"] == 0
    assert attempts.read_text().splitlines() == ["True"]


def test_disabled_microphone(fake_ffmpeg):  # noqa: F811
    service = Service(microphone=None, ffmpeg=fake_ffmpeg, vaapi=False, frame_size=(8, 4))
    service.start()
    try:
        wait_for(lambda: service.status()["streaming"])
        assert service.status()["microphone"] == dict(state="disabled", reason=None)
        assert service.status()["restarts"] == 0
    finally:
        service.close()


def test_recovery_waits_for_recording_and_preserves_file(microphone_capture):
    service, busy, _ = start_busy(microphone_capture)
    service.start_recording("video-only")
    wait_for(lambda: service.status()["file_size"] > 0)
    owner = service._process
    busy.unlink()
    retry_now(service)
    time.sleep(0.3)
    assert service._process is owner
    assert service.status()["recording"]
    result = service.stop_recording()
    assert result["error"] is None
    assert result["video_packets"] > 0
    assert Path(result["file"]).exists()
    wait_for(lambda: service.status()["microphone"]["state"] == "active")


def test_recovery_waits_for_pending_preroll_setup(microphone_capture):
    service, busy, _ = start_busy(microphone_capture)
    paused, release = Event(), Event()
    original_factory = service.drive_factory
    outcomes = []

    def factory(uuid):
        paused.set()
        assert release.wait(5)
        return original_factory(uuid)

    service.drive_factory = factory
    owner = service._process

    def record():
        outcomes.append(service.start_recording("reserved"))

    starter = Thread(target=record)
    starter.start()
    try:
        assert paused.wait(2)
        assert service._buffer.reservation is not None
        busy.unlink()
        retry_now(service)
        time.sleep(0.3)
        assert service._process is owner
        assert service.status()["streaming"]
    finally:
        release.set()
        starter.join(5)
    assert not starter.is_alive()
    assert outcomes[0]["recording"]
    assert service._process is owner
    assert service.stop_recording()["error"] is None
    wait_for(lambda: service.status()["microphone"]["state"] == "active")


def test_non_audio_failure_does_not_disable_microphone(microphone_capture):
    service, _, attempts = microphone_capture
    script = Path(service.ffmpeg)
    script.write_text(
        script.read_text().replace(
            "if 'v4l2' in args:",
            "if 'v4l2' in args:\n"
            f"    if not Path({str(attempts)!r}).exists():\n"
            "        os.write(2, b'cannot open video device /dev/video0\\n')\n"
            f"        Path({str(attempts)!r}).write_text('failed-video\\n')\n"
            "        sys.exit(1)",
        )
    )
    service.start()
    wait_for(lambda: service.status()["streaming"])
    assert service.status()["microphone"]["state"] == "active"
    assert attempts.read_text().splitlines() == ["failed-video", "True"]


@pytest.mark.parametrize(
    "error",
    [
        "cannot open audio device plughw:CARD=Tiny,DEV=0 (Permission denied)",
        "cannot set parameters (Invalid argument)",
    ],
)
def test_other_microphone_open_failures_fall_back(microphone_capture, error):
    service, _, _ = microphone_capture
    script = Path(service.ffmpeg)
    script.write_text(
        script.read_text().replace(
            "cannot open audio device plughw:CARD=Tiny,DEV=0 (Device or resource busy)",
            error,
        )
    )
    busy = microphone_capture[1]
    busy.touch()
    service.start()
    wait_for(lambda: service.status()["streaming"])
    assert service.status()["microphone"] == dict(
        state="unavailable", reason="[alsa @ fake] " + error
    )
    assert service.status()["restarts"] == 1


@pytest.fixture
def linked_camera(microphone_capture, tmp_path):
    service, _, _ = microphone_capture
    store = Store(tmp_path / "state")
    store.patch({"settings": {"camera": {"record_with_take": True}}})
    api = CameraAPI(store, service, lambda device: None)
    try:
        yield api
    finally:
        api.close()
        store.close()


def enqueue_start(api, kind):
    if kind == "manual":
        api.start_recording()
        return
    start = time.monotonic()
    event = dict(
        sequence=1,
        action="start",
        take_id="queued",
        start_at=start,
        take_timestamp="2026-12-04_12-00-00",
    )
    api.recorder_status(
        dict(
            take_session="session",
            take_events=[event] if kind == "linked" else [],
            state="recording",
            take_id="queued",
            take_start_at=start,
            take_timestamp=event["take_timestamp"],
        )
    )


def assert_recording(api, kind):
    owner = api.manual if kind == "manual" else api.takes["session", "queued"]
    assert owner.state == "recording"
    assert api.capture.status()["recording"]
    assert api.capture._pending_starts == 0


@pytest.mark.parametrize("kind", ["linked", "manual", "open"])
def test_queued_start_prevents_retry(microphone_capture, linked_camera, monkeypatch, kind):
    service, busy, _ = start_busy(microphone_capture)
    api = linked_camera
    owner = service._process
    paused, release, cycled = Event(), Event(), Event()
    original_select = capture_module.select.select

    def gated_select(*args):
        if current_thread() is service._thread:
            if not paused.is_set():
                paused.set()
                assert release.wait(5)
            else:
                cycled.set()
        return original_select(*args)

    monkeypatch.setattr(capture_module.select, "select", gated_select)
    try:
        assert paused.wait(2)
        enqueue_start(api, kind)
        assert service._pending_starts > 0
        busy.unlink()
        retry_now(service)
    finally:
        release.set()
    assert cycled.wait(2)
    assert service._process is owner
    assert service.status()["preroll_available"]
    api.process_pending()
    assert_recording(api, kind)
    assert service._process is owner
    assert service.status()["take_offset_ms"] >= 0


@pytest.mark.parametrize("kind", ["linked", "manual", "open"])
def test_start_during_retry_waits_for_new_owner(
    microphone_capture, linked_camera, monkeypatch, kind
):
    service, busy, _ = start_busy(microphone_capture)
    api = linked_camera
    owner = service._process
    paused, release, waiting, done = Event(), Event(), Event(), Event()
    terminate = owner.terminate
    wait = service._microphone_retry_finished.wait

    def gated_terminate():
        paused.set()
        assert release.wait(5)
        terminate()

    def observed_wait(timeout):
        waiting.set()
        return wait(timeout)

    def drain():
        api.process_pending()
        done.set()

    monkeypatch.setattr(owner, "terminate", gated_terminate)
    monkeypatch.setattr(service._microphone_retry_finished, "wait", observed_wait)
    worker = Thread(target=drain)
    busy.unlink()
    retry_now(service)
    try:
        assert paused.wait(2)
        assert not service.status()["streaming"]
        enqueue_start(api, kind)
        worker.start()
        assert waiting.wait(2)
        assert not done.is_set()
        assert service._recording is None
    finally:
        release.set()
        if worker.ident is not None:
            worker.join(5)
    assert done.is_set()
    assert_recording(api, kind)
    assert service._process is not owner
    assert service.status()["microphone"]["state"] == "active"


@pytest.mark.parametrize("vaapi_fails", [False, True])
def test_microphone_and_decoder_fallbacks_are_independent(microphone_capture, vaapi_fails):
    service, busy, attempts = microphone_capture
    script = Path(service.ffmpeg)
    source = script.read_text().replace(
        "str('alsa' in args)",
        "str('-hwaccel' in args) + ',' + str('alsa' in args)",
    )
    if not vaapi_fails:
        source = source.replace("if '-hwaccel' in args:", "if False:")
    script.write_text(source)
    service.vaapi = True
    busy.touch()
    service.start()
    wait_for(lambda: service.status()["streaming"])
    assert service.status()["microphone"]["state"] == "unavailable"
    assert service.status()["decoder"] == ("software" if vaapi_fails else "vaapi")
    busy.unlink()
    retry_now(service)
    wait_for(lambda: service.status()["microphone"]["state"] == "active")
    expected = ["True,True", "True,False"]
    if vaapi_fails:
        expected += ["False,False", "False,True"]
    else:
        expected += ["True,True"]
    assert attempts.read_text().splitlines() == expected
    assert service.status()["decoder"] == ("software" if vaapi_fails else "vaapi")


@pytest.mark.parametrize("kind", ["manual", "linked"])
def test_shutdown_cancels_three_starts_waiting_for_no_media(
    microphone_capture, linked_camera, tmp_path, monkeypatch, kind
):
    service, busy, _ = start_busy(microphone_capture)
    api = linked_camera
    owner = service._process
    stall = tmp_path / "stall"
    script = Path(service.ffmpeg)
    script.write_text(
        script.read_text().replace(
            "if 'v4l2' in args:",
            f"if 'v4l2' in args and Path({str(stall)!r}).exists(): time.sleep(60)\n"
            "if 'v4l2' in args:",
        )
    )
    stall.touch()
    busy.unlink()
    retry_now(service)
    wait_for(lambda: service._process is not None and service._process is not owner)
    assert not service.status()["streaming"]
    waiting, closed = Event(), Event()
    original_wait, original_error = service._microphone_retry_finished.wait, api._error
    errors = []

    def observed_wait(timeout):
        waiting.set()
        return original_wait(timeout)

    def record_error(error):
        if error:
            errors.append(str(error))
        original_error(error)

    monkeypatch.setattr(service._microphone_retry_finished, "wait", observed_wait)
    monkeypatch.setattr(api, "_error", record_error)
    if kind == "manual":
        for _ in range(3):
            api.start_recording()
            api.stop_recording()
    else:
        start = time.monotonic()
        events = [
            dict(
                sequence=2 * n - 1 + stop,
                action="stop" if stop else "start",
                take_id=f"queued{n}",
                start_at=start,
                take_timestamp="2026-12-04_12-00-00",
                stop_at=start if stop else None,
            )
            for n in range(1, 4)
            for stop in (0, 1)
        ]
        api.recorder_status(dict(take_session="session", take_events=events, state="idle"))
        api.recorder_disconnected()
    worker = Thread(target=api._record_loop, name="camera-recording")
    api.threads = [worker]
    worker.start()
    assert waiting.wait(2)

    def close():
        api.close()
        closed.set()

    closer = Thread(target=close)
    started = time.monotonic()
    closer.start()
    try:
        assert closed.wait(2), "shutdown waited for replacement media or repeated start timeouts"
        assert time.monotonic() - started < 2
        assert not worker.is_alive()
        assert service._pending_starts == 0
        assert len([e for e in errors if "Camera start cancelled: stage shutdown" in e]) == 3
        assert not api.inbox
        if kind == "linked":
            assert len(api.takes) == 3
            for take in api.takes.values():
                assert take.state == "failed" and take.stop_received
                assert take.result["take_error"] == "Camera start cancelled: stage shutdown"
        else:
            assert api.manual.state == "failed"
            assert api.manual.result["reason"] == "Camera start cancelled: stage shutdown"
        assert not service._thread.is_alive()
    finally:
        service.cancel_recording_starts()
        closer.join(3)


def test_queued_starts_share_one_retry_deadline(microphone_capture, monkeypatch):
    service, _, _ = microphone_capture
    service._microphone_retry_finished.clear()
    service._microphone_retrying = True
    now = [100.0]
    service._microphone_retry_deadline = 110.0
    waits = []
    monkeypatch.setattr(capture_module.time, "monotonic", lambda: now[0])

    def no_media(timeout):
        waits.append(timeout)
        now[0] += timeout
        return False

    monkeypatch.setattr(service._microphone_retry_finished, "wait", no_media)
    for _ in range(3):
        with pytest.raises(ValueError, match="did not restore streaming"):
            service.start_recording()
    assert waits == [10.0, 0.0, 0.0]
    assert service._pending_starts == 0


def queue_take(api, kind):
    """Queue a complete take: Start, Stop, then recorder EOF for a linked take."""
    if kind == "manual":
        api.start_recording()
        api.stop_recording()
        return
    start = time.monotonic()
    events = [
        dict(sequence=1, action="start", take_id="queued", start_at=start,
             take_timestamp="2026-12-04_12-00-00", stop_at=None),
        dict(sequence=2, action="stop", take_id="queued", start_at=start,
             take_timestamp="2026-12-04_12-00-00", stop_at=time.monotonic()),
    ]
    api.recorder_status(dict(take_session="session", take_events=events, state="idle"))
    api.recorder_disconnected()


def close_with_held_worker(api, service, monkeypatch):
    """Close while the live worker holds its first item until the cancellation hook has run."""
    held, release, cancelled = Event(), Event(), Event()
    apply, cancel = api._apply, service.cancel_recording_starts

    def gated_apply(item):
        if not held.is_set():
            held.set()
            assert release.wait(5)
        apply(item)

    def observed_cancel():
        cancel()
        cancelled.set()

    monkeypatch.setattr(api, "_apply", gated_apply)
    monkeypatch.setattr(service, "cancel_recording_starts", observed_cancel)
    worker = Thread(target=api._record_loop, name="camera-recording")
    api.threads = [worker]
    worker.start()
    return held, release, cancelled


@pytest.mark.parametrize("kind", ["linked", "manual"])
@pytest.mark.parametrize("microphone", ["disabled", "unavailable", "recovered"])
def test_shutdown_drains_queued_take_on_healthy_capture(
    microphone_capture, linked_camera, monkeypatch, kind, microphone
):
    service, busy, _ = microphone_capture
    api = linked_camera
    if microphone == "disabled":
        service.microphone, service._microphone_state = None, "disabled"
        service.start()
        wait_for(lambda: service.status()["streaming"])
    else:
        start_busy(microphone_capture)
    if microphone == "recovered":
        busy.unlink()
        retry_now(service)
        wait_for(lambda: service.status()["microphone"]["state"] == "active")
    wait_for(lambda: service.status()["preroll_available"])
    held, release, cancelled = close_with_held_worker(api, service, monkeypatch)
    queue_take(api, kind)
    assert held.wait(2)
    closer = Thread(target=api.close)
    started = time.monotonic()
    closer.start()
    try:
        assert cancelled.wait(2)
    finally:
        release.set()
    closer.join(10)
    assert not closer.is_alive()
    assert time.monotonic() - started < 5
    assert not api.inbox and service._pending_starts == 0
    owner = api.manual if kind == "manual" else api.takes["session", "queued"]
    assert owner.state == ("stopped" if kind == "manual" else "finalized"), owner.result
    result = owner.result
    assert (result["reason"] if kind == "manual" else result["take_error"]) is None
    assert result["video_packets"] > 0
    assert Path(result["file"]).exists()
