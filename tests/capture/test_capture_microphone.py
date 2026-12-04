from pathlib import Path
import time
from threading import Event, Thread

from visualz.camera.service import CameraAPI
from visualz.state import Store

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


def restart_capture(service):
    """A natural restart: the capture process dies, as on a camera or process failure."""
    owner = service._process
    owner.kill()
    wait_for(lambda: service._process is not owner and service.status()["streaming"])


def test_busy_microphone_keeps_video_online_without_restarts(microphone_capture):
    service, _, attempts = start_busy(microphone_capture)
    owner = service._process
    time.sleep(1.5)
    assert service._process is owner
    assert service.status()["streaming"]
    assert service.status()["restarts"] == 1
    assert service.status()["microphone"]["state"] == "unavailable"
    assert attempts.read_text().splitlines() == ["True", "False"]


def test_freed_microphone_waits_for_a_natural_restart(microphone_capture):
    service, busy, attempts = start_busy(microphone_capture)
    owner = service._process
    busy.unlink()
    time.sleep(1)
    assert service._process is owner
    assert service.status()["microphone"]["state"] == "unavailable"
    restart_capture(service)
    wait_for(lambda: service.status()["microphone"]["state"] == "active")
    assert service.status()["microphone"]["reason"] is None
    assert attempts.read_text().splitlines() == ["True", "False", "True"]


def test_natural_restart_with_busy_microphone_returns_to_video_once(microphone_capture):
    service, _, attempts = start_busy(microphone_capture)
    restart_capture(service)
    wait_for(lambda: len(attempts.read_text().splitlines()) == 4)
    wait_for(lambda: service.status()["streaming"])
    owner = service._process
    time.sleep(1)
    assert service._process is owner
    assert service.status()["microphone"]["state"] == "unavailable"
    assert attempts.read_text().splitlines() == ["True", "False", "True", "False"]


def test_service_restart_picks_up_freed_microphone(microphone_capture):
    service, busy, attempts = start_busy(microphone_capture)
    busy.unlink()
    service.close()
    service.start()
    wait_for(lambda: service.status()["microphone"]["state"] == "active")
    assert attempts.read_text().splitlines() == ["True", "False", "True"]


def test_freed_microphone_never_restarts_a_recording(microphone_capture):
    service, busy, _ = start_busy(microphone_capture)
    service.start_recording("video-only")
    wait_for(lambda: service.status()["file_size"] > 0)
    owner = service._process
    busy.unlink()
    time.sleep(1)
    assert service._process is owner
    result = service.stop_recording()
    assert result["error"] is None and result["video_packets"] > 0
    assert Path(result["file"]).exists()
    assert service._process is owner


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
    # A VAAPI failure is a natural restart, so it tries the mic once more.
    expected = ["True,True", "True,False"]
    if vaapi_fails:
        expected += ["False,True", "False,False"]
    assert attempts.read_text().splitlines() == expected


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


def hold_worker(api, monkeypatch):
    """Start the live worker, holding it before its first inbox item."""
    held, release = Event(), Event()
    apply = api._apply

    def gated_apply(item):
        if not held.is_set():
            held.set()
            assert release.wait(5)
        apply(item)

    monkeypatch.setattr(api, "_apply", gated_apply)
    worker = Thread(target=api._record_loop, name="camera-recording")
    api.threads = [worker]
    worker.start()
    return held, release


@pytest.mark.parametrize("kind", ["linked", "manual"])
@pytest.mark.parametrize("microphone", ["disabled", "unavailable", "active"])
def test_shutdown_drains_queued_take_on_healthy_capture(
    microphone_capture, linked_camera, monkeypatch, kind, microphone
):
    service = microphone_capture[0]
    api = linked_camera
    if microphone == "unavailable":
        start_busy(microphone_capture)
    else:
        if microphone == "disabled":
            service.microphone, service._microphone_state = None, "disabled"
        service.start()
        wait_for(lambda: service.status()["streaming"])
    assert service.status()["microphone"]["state"] == microphone
    wait_for(lambda: service.status()["preroll_available"])
    held, release = hold_worker(api, monkeypatch)
    queue_take(api, kind)
    assert held.wait(2)
    closer = Thread(target=api.close)
    started = time.monotonic()
    closer.start()
    try:
        wait_for(lambda: api.closing)
    finally:
        release.set()
    closer.join(10)
    assert not closer.is_alive()
    assert time.monotonic() - started < 5
    assert not api.inbox
    owner = api.manual if kind == "manual" else api.takes["session", "queued"]
    assert owner.state == ("stopped" if kind == "manual" else "finalized"), owner.result
    result = owner.result
    assert (result["reason"] if kind == "manual" else result["take_error"]) is None
    assert result["video_packets"] > 0
    assert Path(result["file"]).exists()
