"""Coverage requires actual finalized video at both ends of the audio interval."""

from io import BytesIO
import shutil
import subprocess
import time
from types import SimpleNamespace

import pytest

from visualz.camera.service import CameraAPI
from visualz.capture import Service, clusters
from visualz.state import Store
from test_camera_take_link import Drive


@pytest.mark.parametrize("interval,covered", [("before_start", False), ("short_tail", False), ("whole", True)])
def test_single_frame_file_only_covers_a_take_within_its_video_interval(tmp_path, interval, covered):
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg or not shutil.which("ffprobe"):
        pytest.skip("real ffmpeg and ffprobe required")
    source = tmp_path / "single.mkv"
    subprocess.run([ffmpeg, "-v", "error", "-f", "lavfi", "-i", "color=s=32x32:r=30",
                    "-frames:v", "1", "-c:v", "libx264", "-threads", "1", "-g", "1",
                    "-f", "matroska", "-live", "1", str(source)], check=True)
    service = Service(vaapi=False, microphone=None, expected_uuid="fake",
                      drive_factory=lambda uuid: Drive(tmp_path))
    owner = SimpleNamespace(poll=lambda: None)
    first_at = time.monotonic() - 1
    with service._lock:
        service._process = owner
        for header, cluster in clusters(BytesIO(source.read_bytes())):
            service._set_owner_state_locked(owner, "online", header=header)
            service._relay_cluster_locked(cluster, first_at)
    store = Store(tmp_path / "state")
    store.patch({"settings": {"camera": {"record_with_take": True}}})
    api = CameraAPI(store, service)
    # A real enable before this historical take; all events are already received.
    api.enable_at = first_at - 1
    if interval == "before_start":
        start_at, stop_at = first_at + .2, first_at + .25
    elif interval == "short_tail":
        start_at, stop_at = first_at + .01, first_at + .2
    else:
        start_at, stop_at = first_at + .005, first_at + .025
    event = dict(take_id="one-frame", start_at=start_at, take_timestamp="2026-12-04_12-00-00")
    try:
        api.recorder_status(dict(take_session="session", state="idle", take_events=[
            dict(event, sequence=1, action="start", stop_at=None),
            dict(event, sequence=2, action="stop", stop_at=stop_at),
        ]))
        api.process_pending()
        api._publish_video()
        status = store.runtime.status()["video"]
        assert status["video_packets"] == 1
        assert status["first_video_frame_verified"]
        assert not status["error"]
        assert status["video_start_monotonic"] == pytest.approx(first_at, abs=.001)
        assert status["video_end_monotonic"] == pytest.approx(first_at + 1/30, abs=.001)
        assert status["take"]["take_stop_at"] == stop_at
        assert status["take"]["take_covered"] is covered
        assert status["take"]["take_phase"] == "finalized"
    finally:
        service.stop_recording()
        api.unsubscribe()
        store.close()


def real_relay(tmp_path, frames):
    from visualz.capture import cluster_blocks, cluster_slice

    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg or not shutil.which("ffprobe"):
        pytest.skip("real ffmpeg and ffprobe required")
    source = tmp_path / "relay.mkv"
    subprocess.run([ffmpeg, "-v", "error", "-f", "lavfi", "-i", "color=s=32x32:r=30",
                    "-frames:v", str(frames), "-c:v", "libx264", "-threads", "1", "-g", "1",
                    "-f", "matroska", "-live", "1", str(source)], check=True)
    service = Service(vaapi=False, microphone=None, expected_uuid="fake",
                      drive_factory=lambda uuid: Drive(tmp_path))
    owner = SimpleNamespace(exit_code=None)
    owner.poll = lambda: owner.exit_code
    pieces = []
    for header, cluster in clusters(BytesIO(source.read_bytes())):
        base, blocks = cluster_blocks(cluster)
        for start, _, track, relative, _ in blocks:
            if track == 1:
                pieces.append(((base + relative) / 1000,
                               cluster_slice(cluster, start, start + 1)))
    first_at = time.monotonic() - 1
    with service._lock:
        service._process = owner
        service._set_owner_state_locked(owner, "online", header=header)
        service._relay_cluster_locked(pieces[0][1], first_at)
    return service, owner, first_at, pieces


def test_linked_stop_waits_for_delayed_covering_pts_outside_capture_lock(tmp_path):
    import threading

    service, owner, first_at, pieces = real_relay(tmp_path, 3)
    assert [pts for pts, _ in pieces] == [0, .033, .067]
    service.start_recording("delayed-tail", start_at=first_at + .001)
    with service._lock:
        service._relay_cluster_locked(pieces[1][1], first_at + .033)
    waiting, release = threading.Event(), threading.Event()
    original_wait = service._stop.wait

    def gated_wait(seconds):
        waiting.set()
        assert release.wait(2)
        return original_wait(seconds)

    service._stop.wait = gated_wait
    results = []
    stopping = threading.Thread(target=lambda: results.append(
        service.stop_recording(stop_at=first_at + .0662)))
    stopping.start()
    try:
        # Old nominal-duration logic ended immediately and never reached this gate.
        assert waiting.wait(1)
        assert service._lock.acquire(blocking=False)
        try:
            assert not service._recording.end.is_set()
            service._relay_cluster_locked(pieces[2][1], first_at + .067)
        finally:
            service._lock.release()
        release.set()
        stopping.join(5)
        assert not stopping.is_alive()
        assert results[0]["video_packets"] == 3
        assert results[0]["video_end_monotonic"] >= first_at + .1 - .001
        assert results[0]["recording_error"] is None
    finally:
        release.set()
        stopping.join(5)
        service._stop.wait = original_wait
        service.stop_recording()


@pytest.mark.parametrize("failure_at", ["during_recording", "after_finalization"])
def test_verified_file_result_is_separate_from_later_device_health(tmp_path, failure_at):
    from copy import deepcopy

    service, owner, first_at, _ = real_relay(tmp_path, 1)
    store = Store(tmp_path / "state")
    store.patch({"settings": {"camera": {"record_with_take": True}}})
    api = CameraAPI(store, service, clock=lambda: first_at - 1)
    start = dict(sequence=1, action="start", take_id="stable", start_at=first_at + .005,
                 stop_at=None, take_timestamp="2026-12-04_12-00-00")
    stop = dict(start, sequence=2, action="stop", stop_at=first_at + .025)
    try:
        api.recorder_status(dict(take_session="session", state="idle", take_events=[start]))
        api.process_pending()
        if failure_at == "during_recording":
            owner.exit_code = 1
            service.status()  # Latch a real owner fault while the take is still open.
        api.recorder_status(dict(take_session="session", state="idle", take_events=[start, stop]))
        api.process_pending()
        api._publish_video()
        take = api.takes["session", "stable"]
        saved = deepcopy(take.result)
        assert saved["take_covered"] is (failure_at == "after_finalization")
        assert take.state == ("finalized" if failure_at == "after_finalization" else "failed")
        assert bool(saved["recording_error"]) is (failure_at == "during_recording")
        owner.exit_code = 1
        for _ in range(3):
            api._publish_video()
            assert take.result == saved
            status = store.runtime.status()["video"]
            assert status["take"] == saved
            assert status["recording_error"] == saved["recording_error"]
            assert status["capture_error"] and not status["streaming"]
            assert not status["preroll_available"]  # Live health is not frozen with the file.
    finally:
        service.stop_recording()
        api.unsubscribe()
        store.close()


def run(api, store):
    api.process_pending()
    api._publish_video()
    return store.runtime.status()["video"]


def test_real_capture_manual_start_after_recovery_settles_linked_take(tmp_path):
    """Review r4 finding 1: capture tore the take's file down before the worker polled."""
    service, owner, first_at, pieces = real_relay(tmp_path, 3)
    header = service._header
    store = Store(tmp_path / "state")
    store.patch({"settings": {"camera": {"record_with_take": True}}})
    api = CameraAPI(store, service, clock=lambda: first_at - 1)
    start = dict(sequence=1, action="start", take_id="A", start_at=first_at + .005,
                 stop_at=None, take_timestamp="2026-12-04_12-00-00")
    try:
        api.recorder_status(dict(take_session="session", state="recording", take_events=[start],
                                 take_id="A", take_start_at=start["start_at"],
                                 take_timestamp=start["take_timestamp"]))
        assert run(api, store)["linked_take"] == "A"
        owner.exit_code = 1
        service.stop_recording()  # Capture-side teardown finalizes A's file with the fault.
        online = SimpleNamespace(poll=lambda: None)
        with service._lock:
            service._process = online
            service._set_owner_state_locked(online, "online", header=header)
            service._relay_cluster_locked(pieces[1][1], time.monotonic())
        api.start_recording()  # Queued before the worker's next poll.
        stop = dict(start, sequence=2, action="stop", stop_at=first_at + .025)
        api.recorder_status(dict(take_session="session", state="idle", take_events=[start, stop],
                                 take_id="A", take_start_at=start["start_at"],
                                 take_timestamp=start["take_timestamp"]))
        api.recorder_disconnected()
        video = run(api, store)
        take = api.takes["session", "A"]
        assert take.state == "failed" and "Camera capture exited (1)" in take.result["take_error"]
        assert take.stop_received and video["linked_take"] is None
        assert video["manual"]["state"] == "recording" and video["recording"]
        assert video["file"] == api.manual.file != take.result["file"]
        assert video["take"] == take.result
    finally:
        api.close()
        store.close()


def test_real_capture_rejected_linked_start_keeps_manual_file_status(tmp_path):
    """Review r4 finding 2: a refused linked take must not hide the manual file."""
    service, owner, first_at, _ = real_relay(tmp_path, 1)
    store = Store(tmp_path / "state")
    store.patch({"settings": {"camera": {"record_with_take": True}}})
    api = CameraAPI(store, service, clock=lambda: first_at - 1)
    try:
        api.start_recording()
        before = run(api, store)
        assert before["recording"] and before["manual"]["state"] == "recording"
        start = dict(sequence=1, action="start", take_id="B", start_at=first_at + .005,
                     stop_at=None, take_timestamp="2026-12-04_12-00-00")
        stop = dict(start, sequence=2, action="stop", stop_at=first_at + .025)
        api.recorder_status(dict(take_session="session", state="idle", take_events=[start, stop],
                                 take_id="B", take_start_at=start["start_at"],
                                 take_timestamp=start["take_timestamp"]))
        video = run(api, store)
        assert video["recording"] and video["file"] == before["file"] == api.manual.file
        assert video["manual"]["state"] == "recording"
        assert video["take"]["take_phase"] == "failed" and video["take"]["file"] is None
        assert "Manual video recording is running" in video["take"]["take_error"]
        assert [r["take_id"] for r in video["take_results"]] == ["B"]
        api.stop_recording()
        video = run(api, store)
        assert video["manual"]["state"] == "stopped" and video["manual"]["file"] == before["file"]
    finally:
        api.close()
        store.close()
