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
        api._recorder_update(dict(take_session="session", state="idle", take_events=[
            dict(event, sequence=1, action="start", stop_at=None),
            dict(event, sequence=2, action="stop", stop_at=stop_at),
        ]))
        api._publish_video()
        status = store.runtime.status()["video"]
        assert status["video_packets"] == 1
        assert status["first_video_frame_verified"]
        assert not status["error"]
        assert status["video_start_monotonic"] == pytest.approx(first_at, abs=.001)
        assert status["video_end_monotonic"] == pytest.approx(first_at + 1/30, abs=.001)
        assert status["take_stop_at"] == stop_at
        assert status["take_covered"] is covered
    finally:
        service.stop_recording()
        api.unsubscribe()
        store.close()
