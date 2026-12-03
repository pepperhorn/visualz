"""Exercise real muxing with a long-GOP synthetic camera in place of V4L2/ALSA."""

import json
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

import pytest

from visualz.capture import Service


def wait_for(predicate, timeout=12):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.02)
    pytest.fail("synthetic camera timed out")


@pytest.fixture(params=["h264", "mjpeg"])
def synthetic_capture(tmp_path, request):
    input_format = request.param
    ffmpeg, ffprobe = shutil.which("ffmpeg"), shutil.which("ffprobe")
    if not ffmpeg or not ffprobe:
        pytest.skip("apt ffmpeg/ffprobe unavailable")
    fixture = tmp_path / "camera.mkv"
    subprocess.run(
        [
            ffmpeg,
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=s=64x48:r=30",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440",
            "-t",
            "8",
            "-c:v",
            "libx264" if input_format == "h264" else "mjpeg",
            "-threads",
            "1",
            "-g",
            "120",
            "-keyint_min",
            "120",
            "-sc_threshold",
            "0",
            "-c:a",
            "aac",
            str(fixture),
        ],
        check=True,
    )
    executable = tmp_path / "synthetic-camera"
    executable.write_text(
        f"#!{sys.executable}\n"
        + f"""
import os, sys
args = sys.argv[1:]
if 'v4l2' in args:
    start = args.index('-f')
    end = args.index('-i') + 2
    args[start:end] = ['-re', '-stream_loop', '-1', '-i', {str(fixture)!r}]
    audio = args.index('-thread_queue_size')
    end = args.index('-i', audio) + 2
    del args[audio:end]
    args[args.index('1:a:0')] = '0:a:0'
os.execv({ffmpeg!r}, [{ffmpeg!r}] + args)
"""
    )
    executable.chmod(0o755)

    class Drive:
        path = tmp_path

        def check_space(self, minimum):
            return 1024**3

        def create(self, name):
            return os.open(self.path / name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o640)

        def close(self):
            pass

    service = Service(
        input_format=input_format,
        frame_size=(32, 24),
        vaapi=False,
        ffmpeg=str(executable),
        expected_uuid="fake",
        drive_factory=lambda uuid: Drive(),
    )
    service.start()
    try:
        wait_for(lambda: service.status()["frames"] >= 45)
        assert service.status()["streaming"], service.status()
        yield service
    finally:
        service.close()


@pytest.mark.parametrize("kill", [False, True])
def test_mid_gop_recording_contains_decoded_video(synthetic_capture, kill):
    service = synthetic_capture
    result = service.start_recording("synthetic-take")
    assert not result["pending"]
    assert result["take_offset_ms"] >= 0
    wait_for(lambda: service.status()["file_size"] >= 5000)
    if kill:
        service._recording.process.kill()
        service._recording.thread.join(5)
        assert not service._recording.thread.is_alive()
    else:
        result = service.stop_recording()
        assert result["video_packets"] > 0, result
        assert result["error"] is None, result
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-count_frames", "-show_streams", "-of", "json", result["file"]],
        capture_output=True,
        check=True,
    )
    streams = json.loads(probe.stdout)["streams"]
    assert {s["codec_name"] for s in streams} == {service.input_format, "aac"}
    video = next(s for s in streams if s["codec_type"] == "video")
    assert int(video["nb_read_frames"]) > 0


@pytest.mark.parametrize("synthetic_capture", ["h264"], indirect=True)
def test_short_take_mid_gop_has_prerolled_video(synthetic_capture):
    service = synthetic_capture
    started = service.start_recording("short-preroll")
    assert not started["pending"]
    time.sleep(0.2)
    result = service.stop_recording()
    assert result["video_packets"] > 0
    assert result["error"] is None
    metadata = json.loads(Path(result["file"] + ".json").read_text())
    assert metadata["take_offset_ms"] == started["take_offset_ms"]
    assert metadata["take_id"] == "short-preroll"
    assert metadata["take_offset_ms"] > 500
    decoded = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", result["file"], "-f", "null", "-"],
        capture_output=True,
        check=True,
    )
    assert not decoded.stderr
    assert not result["recording"]

    def first_packet(path):
        probe = subprocess.run(
            [
                "ffprobe",
                "-v",
                "error",
                "-select_streams",
                "v:0",
                "-show_packets",
                "-show_data_hash",
                "sha256",
                "-show_entries",
                "packet=data_hash,flags",
                "-of",
                "json",
                str(path),
            ],
            capture_output=True,
            check=True,
        )
        return json.loads(probe.stdout)["packets"][0]

    previous = first_packet(Path(result["file"]).parent / "camera.mkv")
    assert "K" in previous["flags"]
    assert first_packet(result["file"]) == previous


@pytest.mark.parametrize("synthetic_capture", ["h264"], indirect=True)
def test_short_takes_across_later_gops_and_pending_midcluster(synthetic_capture, monkeypatch):
    from visualz.capture import cluster_blocks, ebml_value, video_timing

    service = synthetic_capture
    relay = service._relay_cluster_locked
    midcluster_keys = []
    keyframe_hashes = {}

    def observe(cluster, arrived):
        _, blocks = cluster_blocks(cluster)
        video = [b for b in blocks if b[2] == 1]
        if video and not video[0][4] and any(b[4] for b in video):
            midcluster_keys.append(video_timing(cluster)[0])
        relay(cluster, arrived)
        keyframe = next((b for b in video if b[4]), None)
        if keyframe is not None:
            _, offset = ebml_value(cluster, keyframe[0], identifier=True)
            _, offset = ebml_value(cluster, offset)
            _, flags = ebml_value(cluster, offset)
            packet = cluster[flags + 3 : keyframe[1]]
            first_at = video_timing(cluster)[0] + service._clock_offset
            keyframe_hashes[first_at] = "SHA256:" + hashlib.sha256(packet).hexdigest()

    monkeypatch.setattr(service, "_relay_cluster_locked", observe)

    def check_take(started):
        time.sleep(0.2)
        stopped = service.stop_recording()
        assert stopped["video_packets"] > 0, stopped
        assert stopped["error"] is None, stopped
        assert stopped["first_video_frame_monotonic"] == started["first_video_frame_monotonic"]
        assert stopped["take_offset_ms"] == started["take_offset_ms"]
        decoded = subprocess.run(
            ["ffmpeg", "-v", "error", "-i", stopped["file"], "-f", "null", "-"],
            capture_output=True,
            check=True,
        )
        assert not decoded.stderr
        probe = subprocess.run(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_packets",
                "-show_entries",
                "packet=codec_type,flags,data_hash",
                "-show_data_hash",
                "sha256",
                "-of",
                "json",
                stopped["file"],
            ],
            capture_output=True,
            check=True,
        )
        packets = json.loads(probe.stdout)["packets"]
        video = next(p for p in packets if p["codec_type"] == "video")
        assert any(p["codec_type"] == "audio" for p in packets)
        assert "K" in video["flags"]
        assert video["data_hash"] == keyframe_hashes[started["first_video_frame_monotonic"]]
        metadata = json.loads(Path(stopped["file"] + ".json").read_text())
        assert metadata["take_offset_ms"] == stopped["take_offset_ms"]

    with service._lock:
        initial_first = service._buffer.entries[0].monotonic
    for index, frames in enumerate([210, 330, 450]):
        wait_for(lambda: service.status()["frames"] >= frames)
        started = service.start_recording(f"later-gop-{index}")
        assert not started["pending"], started
        assert started["first_video_frame_monotonic"] > initial_first + 3.5
        assert started["take_offset_ms"] >= 0
        check_take(started)
    assert len(midcluster_keys) >= 2

    # Exhaust history and exercise the same boundary on the pending path.
    service.preroll_max_bytes = 1
    with service._lock:
        service._buffer.entries.clear()
    started = service.start_recording("pending-midcluster")
    assert started["pending"]
    wait_for(lambda: not service.status()["pending"])
    ready = service.status()
    assert ready["take_offset_ms"] < 0
    check_take(ready)


@pytest.mark.parametrize("synthetic_capture", ["h264"], indirect=True)
def test_keyframe_arrives_during_real_expired_history_setup(synthetic_capture):
    service = synthetic_capture
    service.preroll_max_seconds = 2
    wait_for(lambda: service.status()["frames"] >= 90)
    assert service.status()["preroll_reason"] == "time_limit"
    factory = service.drive_factory

    def setup(uuid):
        def boundary_ready():
            with service._lock:
                return service._buffer.reservation.first is not None

        wait_for(boundary_ready)
        return factory(uuid)

    service.drive_factory = setup
    started = service.start_recording("setup-fallback")
    assert not started["pending"]
    assert started["preroll_fallback"] == "time_limit"
    assert started["take_offset_ms"] < 0
    time.sleep(0.2)
    stopped = service.stop_recording()
    assert stopped["video_packets"] > 0
    assert stopped["error"] is None
    decoded = subprocess.run(
        ["ffmpeg", "-v", "error", "-xerror", "-i", stopped["file"], "-f", "null", "-"],
        capture_output=True,
        check=True,
    )
    assert not decoded.stderr


@pytest.mark.parametrize("synthetic_capture", ["h264"], indirect=True)
@pytest.mark.parametrize(
    "edge,negative",
    [
        ("setup_bytes", True),
        ("setup_time", True),
        ("setup_status_expiry", True),
        ("setup_commit_expiry", True),
        ("live_bytes", True),
        ("live_time", True),
        ("live_status_expiry", True),
        ("live_in_bounds", False),
    ],
)
def test_real_gop_cap_edges_keep_decodable_boundary(synthetic_capture, tmp_path, edge, negative):
    """Replay the real fixture deterministically through every cap entry point."""
    from types import SimpleNamespace
    from visualz.capture import ClusterParser, keyframe_cluster, video_timing

    source = synthetic_capture
    source.close()
    remux = subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-i",
            str(tmp_path / "camera.mkv"),
            "-map",
            "0",
            "-c",
            "copy",
            "-cluster_time_limit",
            "250",
            "-cluster_size_limit",
            "1048576",
            "-live",
            "1",
            "-f",
            "matroska",
            "pipe:1",
        ],
        capture_output=True,
        check=True,
    )
    parsed = ClusterParser().feed(remux.stdout)
    header = parsed[0][0]
    data = [cluster for _, cluster in parsed]
    keys = [n for n, cluster in enumerate(data) if video_timing(cluster)[2]]
    assert len(keys) >= 2
    old, following = keys[:2]
    prefix, incoming = data[old:following], data[following]
    next_cluster = data[following + 1]
    service = Service(
        expected_uuid="fake", ffmpeg=source.ffmpeg, drive_factory=source.drive_factory, vaapi=False
    )
    owner = SimpleNamespace(poll=lambda: None)
    now = time.monotonic()
    offset = now - (3 if negative else 5)
    requested = now - 0.05
    boundary_at = video_timing(incoming)[0] + offset

    def relay(cluster):
        service._relay_cluster_locked(cluster, video_timing(cluster)[1] + offset)

    try:
        with service._lock:
            service._process = owner
            service._set_owner_state_locked(owner, "online", header=header)
            if edge == "live_bytes":
                service.preroll_max_bytes = len(header) + len(keyframe_cluster(incoming))
            if edge == "live_time":
                service.preroll_max_seconds = 2
            for cluster in prefix:
                relay(cluster)
            if edge == "setup_bytes":
                service.preroll_max_bytes = service._buffer.size
                assert len(header) + len(keyframe_cluster(incoming)) <= service.preroll_max_bytes
        if edge == "live_status_expiry":
            service.preroll_max_seconds = 2
            assert not service.status()["preroll_available"]
        if edge.startswith("setup_"):
            factory = service.drive_factory

            def setup(uuid):
                with service._lock:
                    assert service._buffer.reservation.first < requested
                    if edge == "setup_time":
                        service.preroll_max_seconds = 2
                    relay(incoming)
                    if edge in {"setup_status_expiry", "setup_commit_expiry"}:
                        # The new boundary is already inside the reservation;
                        # expiry must drop its older prefix, not all its data.
                        service.preroll_max_seconds = 2
                if edge == "setup_status_expiry":
                    service.status()
                return factory(uuid)

            service.drive_factory = setup
        else:
            with service._lock:
                relay(incoming)
        started = service.start_recording("cap-edge", requested)
        assert not started["pending"], started
        assert started["first_video_frame_monotonic"] == pytest.approx(boundary_at)
        assert started["take_offset_ms"] == pytest.approx((requested - boundary_at) * 1000)
        assert (started["take_offset_ms"] < 0) == negative
        assert bool(started["preroll_fallback"]) == negative
        if edge == "setup_bytes":
            assert started["preroll_fallback"] == "byte_limit"
        elif edge.startswith("setup_"):
            assert started["preroll_fallback"] == "time_limit"
        with service._lock:
            assert service._buffer.size <= service.preroll_max_bytes
            relay(next_cluster)
        time.sleep(0.2)
        stopped = service.stop_recording()
        assert stopped["error"] is None, stopped
        assert stopped["video_packets"] > 0
        assert stopped["take_offset_ms"] == started["take_offset_ms"]
        metadata = json.loads(Path(stopped["file"] + ".json").read_text())
        assert metadata["take_offset_ms"] == started["take_offset_ms"]
        decoded = subprocess.run(
            ["ffmpeg", "-v", "error", "-xerror", "-i", stopped["file"], "-f", "null", "-"],
            capture_output=True,
            check=True,
        )
        assert not decoded.stderr
        probe = subprocess.run(
            [
                "ffprobe",
                "-v",
                "error",
                "-count_packets",
                "-show_streams",
                "-of",
                "json",
                stopped["file"],
            ],
            capture_output=True,
            check=True,
        )
        streams = json.loads(probe.stdout)["streams"]
        assert {s["codec_name"] for s in streams} == {"h264", "aac"}
        assert all(int(s["nb_read_packets"]) > 0 for s in streams)
    finally:
        service.close()


@pytest.mark.parametrize("synthetic_capture", ["mjpeg"], indirect=True)
@pytest.mark.parametrize("edge", ["bytes", "status_expiry", "start_expiry"])
def test_real_mjpeg_cap_keeps_earliest_fitting_coverage(
    synthetic_capture, tmp_path, monkeypatch, edge
):
    from types import SimpleNamespace
    from visualz.capture import ClusterParser, PreRollBuffer, cluster_blocks, video_timing

    source = synthetic_capture
    source.close()
    remux = subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-i",
            str(tmp_path / "camera.mkv"),
            "-map",
            "0",
            "-c",
            "copy",
            "-cluster_time_limit",
            "250",
            "-live",
            "1",
            "-f",
            "matroska",
            "pipe:1",
        ],
        capture_output=True,
        check=True,
    )
    parsed = ClusterParser().feed(remux.stdout)
    header, cluster = next(
        (header, cluster)
        for header, cluster in parsed
        if sum(b[2] == 1 and b[4] for b in cluster_blocks(cluster)[1]) >= 7
    )
    clock = time.monotonic()
    monkeypatch.setattr("visualz.capture.time.monotonic", lambda: clock)
    offset = clock - 0.3 - video_timing(cluster)[1]
    reference = PreRollBuffer()
    reference.header = header
    reference.append(cluster, offset)
    first, wanted = reference.entries[:2]
    requested = wanted.monotonic + 0.010
    service = Service(
        expected_uuid="fake", ffmpeg=source.ffmpeg, drive_factory=source.drive_factory, vaapi=False
    )
    owner = SimpleNamespace(poll=lambda: None)
    try:
        with service._lock:
            service._process = owner
            service._set_owner_state_locked(owner, "online", header=header)
            if edge == "bytes":
                service.preroll_max_bytes = reference.size - first.size
            service._relay_cluster_locked(cluster, clock - 0.3)
            if edge != "bytes":
                service.preroll_max_seconds = clock - wanted.monotonic + 0.001
        if edge == "status_expiry":
            service.status()
        started = service.start_recording("covering-mjpeg", requested)
        assert not started["pending"]
        assert started["preroll_fallback"] is None
        assert started["first_video_frame_monotonic"] == pytest.approx(wanted.monotonic)
        assert started["take_offset_ms"] == pytest.approx(10, abs=0.001)
        assert service._buffer.entries[0].monotonic == wanted.monotonic
        time.sleep(0.2)
        stopped = service.stop_recording()
        assert stopped["error"] is None, stopped
        assert stopped["video_packets"] > 0
        decoded = subprocess.run(
            ["ffmpeg", "-v", "error", "-xerror", "-i", stopped["file"], "-f", "null", "-"],
            capture_output=True,
            check=True,
        )
        assert not decoded.stderr
    finally:
        service.close()
