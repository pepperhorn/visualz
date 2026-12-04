"""Bounded relay history and take timing without a physical camera."""

import json
from pathlib import Path
from types import SimpleNamespace
import time

import pytest

from visualz.capture import CLUSTER, Service, video_timing
from test_capture_service import FakeDrive, fake_ffmpeg  # noqa: F401


def cluster(pts, *, keyframe=False, relative=0):
    body = b"\xe7\x82" + pts.to_bytes(2, "big")
    body += b"\xa3\x85\x81" + relative.to_bytes(2, "big", signed=True)
    body += bytes([0x80 if keyframe else 0]) + b"x"
    return CLUSTER + bytes([0x80 | len(body)]) + body


def relay_service(**options):
    service = Service(**options)
    owner = SimpleNamespace(poll=lambda: None)
    service._process = owner
    service._set_owner_state_locked(owner, "online", header=b"header")
    return service


def test_block_timing_includes_signed_relative_pts():
    assert video_timing(cluster(1000, relative=-33, keyframe=True)) == (0.967, 0.967, True)


@pytest.mark.parametrize("limit", ["bytes", "time"])
def test_caps_drop_history_and_next_keyframe_recovers(limit):
    service = relay_service(
        preroll_max_bytes=64 if limit == "bytes" else 4096, preroll_max_seconds=0.5
    )
    with service._lock:
        assert service._buffer.reason == "cold_start"
        service._relay_cluster_locked(cluster(0, keyframe=True), 100)
        for n in range(1, 5):
            service._relay_cluster_locked(
                cluster(n * 100), 100 + n * (0.2 if limit == "time" else 0.1)
            )
        assert not service._buffer.entries
        assert service._buffer.size == 0
        assert service._buffer.reason == ("byte_limit" if limit == "bytes" else "time_limit")
        service._relay_cluster_locked(cluster(500, keyframe=True), 100.5)
        assert len(service._buffer.entries) == 1
        assert service._buffer.size <= service.preroll_max_bytes
        assert service._buffer.reason is None


def test_keyframes_remain_until_status_expires_history(monkeypatch):
    service = relay_service()
    now = time.monotonic()
    with service._lock:
        service._relay_cluster_locked(cluster(0, keyframe=True), now)
        service._relay_cluster_locked(cluster(100), now + 0.1)
        service._relay_cluster_locked(cluster(200, keyframe=True), now + 0.2)
        assert [entry.pts for entry in service._buffer.entries] == [0, 0.2]
    monkeypatch.setattr("visualz.capture.time.monotonic", lambda: now + 7)
    assert not service.status()["preroll_available"]
    assert service.status()["preroll_reason"] == "time_limit"


@pytest.fixture
def manual_service(tmp_path, request):
    executable = request.getfixturevalue("fake_ffmpeg")
    service = relay_service(
        ffmpeg=executable,
        ffprobe=executable,
        expected_uuid="fake",
        drive_factory=lambda uuid: FakeDrive(tmp_path),
    )
    try:
        yield service
    finally:
        service.stop_recording()


def test_controlled_clock_offset_and_sidecar(manual_service, monkeypatch):
    service = manual_service
    now = time.monotonic()
    with monkeypatch.context() as clock:
        clock.setattr("visualz.capture.time.time", lambda: 1700000000)
        clock.setattr("visualz.capture.time.monotonic", lambda: now)
        with service._lock:
            service._relay_cluster_locked(cluster(1000, keyframe=True), now - 0.6)
            service._relay_cluster_locked(cluster(1200), now - 0.4)
        result = service.start_recording("timed", now - 0.1)
    assert not result["pending"]
    assert result["first_video_frame_monotonic"] == pytest.approx(now - 0.6)
    assert result["take_offset_ms"] == pytest.approx(500, abs=0.001)
    stopped = service.stop_recording()
    metadata = json.loads(Path(result["file"] + ".json").read_text())
    for name, value in metadata.items():
        assert value == stopped[name] == result[name]
    assert metadata["start_at_wall_time"] == pytest.approx(1699999999.9)
    assert metadata["first_video_frame_wall_time"] == pytest.approx(1699999999.4)
    assert metadata["clock_mapping_method"]
    assert stopped["error"] is None
    assert Path(result["file"]).read_bytes() == b"header" + cluster(1000, keyframe=True) + cluster(
        1200
    )


@pytest.mark.parametrize(
    "reason", ["cold_start", "byte_limit", "time_limit", "start_before_buffer"]
)
def test_pending_fallback_and_first_keyframe_timing(manual_service, reason):
    service = manual_service
    now = time.monotonic()
    with service._lock:
        if reason == "start_before_buffer":
            service._relay_cluster_locked(cluster(1000, keyframe=True), now)
        else:
            service._buffer.reason = reason
    result = service.start_recording("pending", now - 0.1)
    assert result["pending"] == (reason != "start_before_buffer")
    assert result["preroll_fallback"] == reason
    if result["pending"]:
        assert result["take_offset_ms"] is None
    else:
        assert result["take_offset_ms"] < 0
    with service._lock:
        service._relay_cluster_locked(cluster(2000, keyframe=True), now + 0.2)
    result = service.stop_recording()
    assert not result["pending"]
    assert result["take_offset_ms"] < 0  # Fallback reports missing coverage honestly.
    assert result["video_packets"] > 0
    assert json.loads(Path(result["file"] + ".json").read_text())["take_offset_ms"] < 0


def test_history_is_invalidated_on_owner_failure():
    service = relay_service()
    with service._lock:
        service._relay_cluster_locked(cluster(1000, keyframe=True), time.monotonic())
        service._fail_owner_locked(service._process, "lost input")
        assert not service._buffer.entries
        assert service._clock_offset is None


def test_start_preserves_requested_gop_across_slow_setup(manual_service):
    service = manual_service
    now = time.monotonic()
    old = cluster(1000, keyframe=True)
    following = cluster(1500, keyframe=True)
    with service._lock:
        service._relay_cluster_locked(old, now - 0.5)
    factory = service.drive_factory

    def create_drive(uuid):
        drive = factory(uuid)
        create = drive.create

        def create_file(name):
            assert service._lock.acquire(blocking=False)
            try:
                if not name.endswith(".json"):
                    service._relay_cluster_locked(following, now)
            finally:
                service._lock.release()
            return create(name)

        drive.create = create_file
        return drive

    service.drive_factory = create_drive
    started = service.start_recording("cross-gop", now - 0.1)
    assert not started["pending"]
    assert started["first_video_frame_monotonic"] == pytest.approx(now - 0.5)
    result = service.stop_recording()
    assert Path(result["file"]).read_bytes() == b"header" + old + following
    assert result["error"] is None


def test_preparing_history_also_obeys_byte_cap(manual_service):
    service = manual_service
    now = time.monotonic()
    service.preroll_max_bytes = 32
    with service._lock:
        service._relay_cluster_locked(cluster(1000, keyframe=True), now - 0.1)
    factory = service.drive_factory

    def create_drive(uuid):
        with service._lock:
            service._relay_cluster_locked(cluster(1100), now)
            assert service._buffer.reservation.reason == "byte_limit"
            assert not service._buffer.reservation.data
        return factory(uuid)

    service.drive_factory = create_drive
    started = service.start_recording("prepare-cap")
    assert started["pending"]
    assert started["preroll_fallback"] == "byte_limit"
    assert service._buffer.reservation is None
    service.stop_recording()


@pytest.mark.parametrize("block_group", [False, True])
def test_midcluster_keyframe_trim_preserves_timing_and_aligned_audio(block_group):
    from queue import Queue
    from threading import Event

    from visualz.capture import cluster_blocks, keyframe_cluster, video_keyframe, select_start

    def element(tag, body):
        return bytes([tag, 0x80 | len(body)]) + body

    def block(track, pts, keyframe=False):
        body = bytes([0x80 | track]) + pts.to_bytes(2, "big", signed=True)
        body += bytes([0x80 if keyframe else 0]) + b"x"
        if block_group:
            group = element(0xA1, body)
            if not keyframe:
                group += element(0xFB, b"\xff")
            return element(0xA0, group)
        return element(0xA3, body)

    body = element(0xE7, (1000).to_bytes(2, "big"))
    body += block(1, -10) + block(2, 10) + block(2, 50)
    body += block(1, 40, True) + block(1, 80)
    original = CLUSTER + bytes([0x80 | len(body)]) + body
    assert video_keyframe(original)
    assert video_timing(original) == (1.04, 1.08, True)
    trimmed = keyframe_cluster(original)
    base, blocks = cluster_blocks(trimmed)
    assert base == 1000
    assert [(b[2], b[3], b[4]) for b in blocks] == [(2, 50, False), (1, 40, True), (1, 80, False)]
    assert video_timing(trimmed) == (1.04, 1.08, True)
    service = relay_service()
    with service._lock:
        service._relay_cluster_locked(original, 100)
        entry = service._buffer.entries[0]
        data, first_at = entry.chunks[0], entry.monotonic
        assert data == trimmed
        assert select_start(service._buffer.entries, 100)[0].chunks[0] == trimmed
        assert first_at == pytest.approx(99.96)
        recording = SimpleNamespace(
            metadata={"start_at": 100}, pending=True, end=Event(), queue=Queue()
        )
        service._recording = recording
        service._relay_cluster_locked(original, 100)
        assert not recording.pending
        assert recording.queue.get_nowait() == trimmed
        assert recording.metadata["take_offset_ms"] == pytest.approx(40)


@pytest.mark.parametrize("phase", ["drive", "muxer"])
@pytest.mark.parametrize("history", ["cold_start", "time_limit"])
def test_keyframe_during_setup_is_handed_to_recording(manual_service, monkeypatch, phase, history):
    import visualz.capture as capture_module

    service = manual_service
    now = time.monotonic()
    if history == "time_limit":
        with service._lock:
            service._relay_cluster_locked(cluster(0, keyframe=True), now - 8)
    key = cluster(9000, keyframe=True)
    during = cluster(9100)
    live = cluster(9200)

    def inject():
        with service._lock:
            assert service._buffer.reservation is not None
            assert service._buffer.reservation.reason == history
            service._relay_cluster_locked(key, now + 1)
            service._relay_cluster_locked(during, now + 1.1)
            assert service._buffer.reservation.data == (key, during)

    if phase == "drive":
        factory = service.drive_factory

        def setup(uuid):
            inject()
            return factory(uuid)

        service.drive_factory = setup
    else:
        original = capture_module._Recording

        def setup(*args):
            recording = original(*args)
            inject()
            return recording

        monkeypatch.setattr(capture_module, "_Recording", setup)
    started = service.start_recording("setup-keyframe", now)
    assert not started["pending"]
    assert started["preroll_fallback"] == history
    assert started["take_offset_ms"] == pytest.approx(-1000)
    with service._lock:
        assert service._buffer.reservation is None
        service._relay_cluster_locked(live, now + 1.2)
    stopped = service.stop_recording()
    assert stopped["video_packets"] > 0
    assert stopped["error"] is None
    assert Path(stopped["file"]).read_bytes() == b"header" + key + during + live
    assert (
        json.loads(Path(stopped["file"] + ".json").read_text())["take_offset_ms"]
        == started["take_offset_ms"]
    )


@pytest.mark.parametrize("input_format", ["mjpeg", "h264"])
@pytest.mark.parametrize("request_ms,expected_ms", [(510, 467), (400, 367)])
def test_latest_eligible_keyframe_inside_cluster(
    manual_service, input_format, request_ms, expected_ms
):
    from visualz.capture import cluster_blocks

    service = manual_service
    service.input_format = input_format
    if input_format == "mjpeg" and request_ms == 400:
        expected_ms = 400
    now = time.monotonic()

    def block(track, pts, key):
        return (
            b"\xa3\x85"
            + bytes([0x80 | track])
            + pts.to_bytes(2, "big", signed=True)
            + bytes([0x80 if key else 0])
            + b"x"
        )

    # Every video frame is independent in MJPEG; H.264 includes a delta
    # frame. Both include keys on either side of a request.
    points = [(267, True), (367, True), (400, input_format == "mjpeg"), (467, True)]
    body = b"\xe7\x82\x00\x00"
    for pts, key in points:
        body += block(2, pts, False) + block(1, pts, key)
    raw = CLUSTER + bytes([0x80 | len(body)]) + body
    with service._lock:
        service._relay_cluster_locked(raw, now - 0.2)
        offset = service._clock_offset
    started = service.start_recording("latest-key", offset + request_ms / 1000)
    assert not started["pending"]
    assert started["first_video_frame_monotonic"] == pytest.approx(offset + expected_ms / 1000)
    assert started["take_offset_ms"] == pytest.approx(request_ms - expected_ms)
    stopped = service.stop_recording()
    assert stopped["error"] is None
    recorded = Path(stopped["file"]).read_bytes()[len(b"header") :]
    _, blocks = cluster_blocks(recorded)
    assert next(b for b in blocks if b[2] == 1)[3] == expected_ms
    assert all(b[3] >= expected_ms for b in blocks if b[2] == 2)


@pytest.mark.parametrize("cap,pending", [(32, False), (21, True)])
def test_setup_byte_overflow_keeps_new_boundary_if_it_fits(manual_service, cap, pending):
    service = manual_service
    now = time.monotonic()
    with service._lock:
        service._relay_cluster_locked(cluster(1000, keyframe=True), now - 0.1)
    service.preroll_max_bytes = cap
    factory = service.drive_factory
    incoming = cluster(1200, keyframe=True)

    def setup(uuid):
        with service._lock:
            service._relay_cluster_locked(incoming, now + 0.1)
            assert (
                sum(entry.size for entry in service._buffer.reservation.entries)
                + len(service._header)
                <= cap
            )
        return factory(uuid)

    service.drive_factory = setup
    started = service.start_recording("overflow-key", now)
    assert started["pending"] == pending
    assert started["preroll_fallback"] == "byte_limit"
    if not pending:
        assert started["take_offset_ms"] == pytest.approx(-100)
        stopped = service.stop_recording()
        assert stopped["video_packets"] > 0
        assert stopped["error"] is None
        assert Path(stopped["file"]).read_bytes() == b"header" + incoming
    else:
        assert started["take_offset_ms"] is None


@pytest.mark.parametrize("reason", ["byte_limit", "time_limit"])
def test_cap_retries_later_keyframe_in_same_cluster(reason):
    service = relay_service(preroll_max_bytes=22 if reason == "byte_limit" else 4096)
    now = time.monotonic()
    body = cluster(0, keyframe=True)[5:]
    body += b"\xa3\x85\x81" + (7000).to_bytes(2, "big", signed=True) + b"\x80x"
    raw = CLUSTER + bytes([0x80 | len(body)]) + body
    with service._lock:
        service._relay_cluster_locked(raw, now)
        assert service._buffer.entries
        assert service._buffer.entries[0].monotonic == pytest.approx(now)
        assert video_timing(service._buffer.entries[0].chunks[0])[0] == 7
        assert service._buffer.size <= service.preroll_max_bytes
    assert service.status()["preroll_available"]
