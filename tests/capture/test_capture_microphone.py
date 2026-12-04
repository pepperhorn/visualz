from pathlib import Path
import time
from threading import Event, Thread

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


def test_retry_retires_owner_before_unlocked_cleanup(microphone_capture, monkeypatch):
    service, busy, _ = start_busy(microphone_capture)
    owner = service._process
    paused, release = Event(), Event()
    terminate = owner.terminate

    def gated_terminate():
        paused.set()
        assert release.wait(5)
        terminate()

    monkeypatch.setattr(owner, "terminate", gated_terminate)
    busy.unlink()
    retry_now(service)
    try:
        assert paused.wait(2)
        assert not service.status()["streaming"]
        with pytest.raises(ValueError, match="offline"):
            service.start_recording("during-retry")
        assert service._recording is None
    finally:
        release.set()
    wait_for(lambda: service.status()["microphone"]["state"] == "active")
