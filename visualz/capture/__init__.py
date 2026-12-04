"""Single-owner UVC capture with latest-only frames and stream-copy recording.

Create one Service per device. Call start()/close() at application startup/shutdown.
latest_frame() returns an owned RGB PIL image, or None before the first frame;
snapshot() raises when no current frame is available. Neither waits for ffmpeg.
"""

from dataclasses import dataclass, replace
from datetime import datetime, timezone
import os
import json
import hashlib
import math
import logging
from queue import Empty, Full, Queue
import re
import select
import subprocess
from threading import Event, Lock, RLock, Thread
import time
from uuid import uuid4

from PIL import Image

from .storage import RecordingDrive


CLUSTER = b"\x1f\x43\xb6\x75"
MAX_CLUSTER = 16 * 1024 * 1024
STDERR_TAIL_BYTES = 4096
PREVIEW_READER_TIMEOUT = 1.0
MICROPHONE_RETRY_SECONDS = 60.0
MICROPHONE_RETRY_TIMEOUT = 10.0
logger = logging.getLogger(__name__)


class ClusterParser:
    def __init__(self):
        self.buffer = bytearray()
        self.header = None

    def feed(self, chunk):
        self.buffer.extend(chunk)
        buffer = self.buffer
        if self.header is None:
            position = buffer.find(CLUSTER)
            if position < 0:
                if len(buffer) > MAX_CLUSTER:
                    raise ValueError("Capture header exceeds limit")
                return []
            self.header = bytes(buffer[:position])
            del buffer[:position]
        result = []
        while len(buffer) >= 5:
            if buffer[:4] != CLUSTER:
                raise ValueError("Invalid capture cluster")
            first = buffer[4]
            length = next((n for n in range(1, 9) if first & (1 << (8 - n))), 0)
            if not length:
                raise ValueError("Invalid capture cluster size")
            if len(buffer) < 4 + length:
                break
            size = int.from_bytes(buffer[4 : 4 + length], "big") & ((1 << (7 * length)) - 1)
            if size > MAX_CLUSTER:
                raise ValueError("Capture cluster exceeds limit")
            total = 4 + length + size
            if len(buffer) < total:
                break
            result.append((self.header, bytes(buffer[:total])))
            del buffer[:total]
        return result


def clusters(stream):
    parser = ClusterParser()
    while chunk := stream.read(65536):
        yield from parser.feed(chunk)


def ebml_value(data, offset, *, identifier=False):
    first = data[offset]
    length = next(n for n in range(1, 9) if first & (1 << (8 - n)))
    end = offset + length
    value = int.from_bytes(data[offset:end], "big")
    if not identifier:
        value &= (1 << (7 * length)) - 1
    return value, end


def ebml_elements(data, offset=0):
    while offset < len(data):
        start = offset
        identifier, offset = ebml_value(data, offset, identifier=True)
        size, offset = ebml_value(data, offset)
        end = offset + size
        yield identifier, start, offset, end
        offset = end


def cluster_blocks(cluster):
    """Read ffmpeg track blocks, including BlockGroups without ReferenceBlock."""
    _, offset = ebml_value(cluster, 4)
    base, blocks = 0, []
    for identifier, start, payload, end in ebml_elements(cluster, offset):
        if identifier == 0xE7:
            base = int.from_bytes(cluster[payload:end], "big")
        elif identifier in {0xA3, 0xA0}:
            block, keyframe = payload, False
            if identifier == 0xA0:
                children = list(ebml_elements(cluster[payload:end]))
                keyframe = not any(tag == 0xFB for tag, *_ in children)
                block = next((payload + pos for tag, _, pos, _ in children if tag == 0xA1), None)
                if block is None:
                    continue
            track, flags = ebml_value(cluster, block)
            relative = int.from_bytes(cluster[flags : flags + 2], "big", signed=True)
            if identifier == 0xA3:
                keyframe = bool(cluster[flags + 2] & 0x80)
            blocks.append((start, end, track, relative, keyframe))
    return base, blocks


def first_video_packet_hash(cluster):
    """Hash the first un-laced video payload, before stream-copy remuxing."""
    _, offset = ebml_value(cluster, 4)
    for tag, _, payload, end in ebml_elements(cluster, offset):
        if tag == 0xA0:
            block = next(((pos, stop) for child, _, pos, stop in
                          ebml_elements(cluster[payload:end]) if child == 0xA1), None)
            if block is None:
                continue
            payload, end = payload + block[0], payload + block[1]
        elif tag != 0xA3:
            continue
        track, flags = ebml_value(cluster, payload)
        if track == 1:
            if cluster[flags + 2] & 0x06:  # A laced block is not one packet.
                return None
            return "SHA256:" + hashlib.sha256(cluster[flags + 3:end]).hexdigest()
    return None


def video_timing(cluster):
    """Return start/last video PTS and whether the cluster contains a keyframe.

    Start is the first keyframe's own PTS when present, otherwise the first
    video block's PTS. ffmpeg's Matroska TimestampScale defaults to 1 ms.
    """
    base, blocks = cluster_blocks(cluster)
    video = [b for b in blocks if b[2] == 1]
    if not video:
        return None, None, False
    keyframe = next((b for b in video if b[4]), None)
    first = keyframe if keyframe is not None else video[0]
    return (base + first[3]) / 1000, (base + max(b[3] for b in video)) / 1000, keyframe is not None


def video_keyframe(cluster):
    return video_timing(cluster)[2]


def cluster_slice(cluster, video_start=0, video_end=None, audio_start=None, audio_end=None):
    base, blocks = cluster_blocks(cluster)
    keep = set()
    for start, _, track, relative, _ in blocks:
        pts = (base + relative) / 1000
        if track == 1:
            selected = start >= video_start and (video_end is None or start < video_end)
        else:
            selected = (audio_start is None or pts >= audio_start) and (
                audio_end is None or pts < audio_end
            )
        if selected:
            keep.add(start)
    if not keep:
        return None
    _, offset = ebml_value(cluster, 4)
    body = b"".join(
        cluster[start:end]
        for tag, start, _, end in ebml_elements(cluster, offset)
        if tag not in {0xBF, 0xA7, 0xAB} and (tag not in {0xA3, 0xA0} or start in keep)
    )
    length = next(n for n in range(1, 9) if len(body) < (1 << (7 * n)) - 1)
    size = (len(body) | (1 << (7 * length))).to_bytes(length, "big")
    return CLUSTER + size + body


def keyframe_cluster(cluster, keyframe_offset=None):
    base, blocks = cluster_blocks(cluster)
    key = next(
        b
        for b in blocks
        if b[2] == 1 and b[4] and (keyframe_offset is None or b[0] == keyframe_offset)
    )
    return cluster_slice(cluster, key[0], audio_start=(base + key[3]) / 1000)


@dataclass(frozen=True)
class PreRollEntry:
    pts: float
    monotonic: float
    chunks: tuple[bytes, ...]

    @property
    def size(self):
        return sum(map(len, self.chunks))


def select_start(entries, start_at):
    """Choose the latest covering keyframe, otherwise the earliest future one."""
    if not entries:
        return None
    eligible = [entry for entry in entries if entry.monotonic <= start_at]
    entry = (
        max(eligible, key=lambda entry: entry.monotonic)
        if eligible
        else min(entries, key=lambda entry: entry.monotonic)
    )
    return entry, (start_at - entry.monotonic) * 1000


@dataclass
class Reservation:
    requested: float
    header: bytes | None
    entries: tuple[PreRollEntry, ...] = ()
    reason: str = "cold_start"
    fallback: str | None = None
    error: str | None = None

    @property
    def first(self):
        return self.entries[0].monotonic if self.entries else None

    @property
    def data(self):
        return tuple(chunk for entry in self.entries for chunk in entry.chunks)

    @property
    def size(self):
        return len(self.header or b"") + sum(entry.size for entry in self.entries)


class PreRollBuffer:
    """One keyframe-entry sequence; its caller owns synchronization."""

    def __init__(self):
        self.header = None
        self.entries = []
        self.reason = "cold_start"
        self.reservation = None

    @property
    def size(self):
        return (
            len(self.header or b"") + sum(entry.size for entry in self.entries)
            if self.entries
            else 0
        )

    def append(self, cluster, clock_offset):
        base, blocks = cluster_blocks(cluster)
        keys = [block for block in blocks if block[2] == 1 and block[4]]
        prefix = (
            cluster_slice(cluster, video_end=keys[0][0], audio_end=(base + keys[0][3]) / 1000)
            if keys
            else cluster
        )
        if self.entries and prefix:
            last = self.entries[-1]
            self.entries[-1] = replace(last, chunks=last.chunks + (prefix,))
        added = []
        for index, key in enumerate(keys):
            next_key = keys[index + 1] if index + 1 < len(keys) else None
            pts = (base + key[3]) / 1000
            segment = cluster_slice(
                cluster,
                key[0],
                next_key[0] if next_key else None,
                pts,
                (base + next_key[3]) / 1000 if next_key else None,
            )
            entry = PreRollEntry(pts, pts + clock_offset, (segment,))
            self.entries.append(entry)
            added.append(entry)
        return added

    def trim(self, max_bytes, max_seconds, now):
        """Drop only whole oldest entries, keeping the earliest fitting suffix."""
        reason = None
        size = self.size
        while self.entries:
            if size > max_bytes:
                reason = "byte_limit"
            elif now - self.entries[0].monotonic > max_seconds:
                reason = "time_limit"
            else:
                break
            size -= self.entries.pop(0).size
        self.reason = None if self.entries else reason or self.reason
        self.resolve(trim_reason=reason)

    def reserve(self, requested):
        reservation = Reservation(
            requested, self.header, reason=self.reason or "start_before_buffer"
        )
        self.reservation = reservation
        return self.resolve()

    def resolve(self, reservation=None, *, trim_reason=None, error=None, finish=False):
        reservation = reservation or self.reservation
        if reservation is None or reservation is not self.reservation:
            return reservation
        if error:
            reservation.error = reservation.error or error
            reservation.entries = ()
        else:
            selected = select_start(self.entries, reservation.requested)
            if selected:
                entry, offset = selected
                index = self.entries.index(entry)
                reservation.entries = tuple(self.entries[index:])
                reservation.fallback = (
                    trim_reason or reservation.fallback or reservation.reason
                    if offset < 0
                    else None
                )
            else:
                reservation.entries = ()
                reservation.reason = trim_reason or self.reason or reservation.reason
                reservation.fallback = reservation.reason
        if finish or error:
            self.reservation = None
        return reservation

    def reset(self, error):
        self.resolve(error=error, finish=True)
        self.entries.clear()
        self.header = None
        self.reason = "cold_start"


def reap(process, timeout=3):
    try:
        process.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        process.terminate()
        try:
            process.wait(timeout=1)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


class _Recording:
    def __init__(self, service, drive, fd, path, header, owner):
        self.service, self.drive, self.fd, self.path = service, drive, fd, path
        self.queue = Queue(16)
        self.end = Event()
        self.started = time.monotonic()
        self.finished = None
        self.bytes = 0
        self.free = 0
        self.error = None
        self.header = header
        self.owner = owner
        self.pending = True
        self.video_packets = 0
        self.first_packet_hash = None
        self.first_video_frame_verified = False
        self.first_frame_verification_error = None
        self.video_start_monotonic = self.video_end_monotonic = None
        self.last_video_frame_monotonic = None
        self.video_span_error = None
        self.last_relay_frame = None
        self.preroll = ()
        self.metadata = {}
        self.fallback = None
        command = [
            service.ffmpeg,
            "-nostdin",
            "-v",
            "error",
            "-i",
            "pipe:0",
            "-map",
            "0:v:0",
            "-map",
            "0:a?",
            "-c",
            "copy",
        ]
        if service.input_format == "h264":
            command += [
                "-movflags",
                "+frag_keyframe+empty_moov+default_base_moof",
                "-frag_duration",
                "1000000",
                "-f",
                "mp4",
            ]
        else:
            command += ["-cluster_time_limit", "1000", "-f", "matroska"]
        command += ["-flush_packets", "1", f"pipe:{fd}"]
        self.process = subprocess.Popen(
            command,
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            pass_fds=(fd,),
        )
        self._commit = Event()
        self._cancelled = False
        self.thread = None
        try:
            os.set_blocking(self.process.stdin.fileno(), False)
            self.thread = Thread(target=self._await_commit, name="camera-recording", daemon=True)
            self.thread.start()
        except Exception:
            self.abort()
            raise

    def _await_commit(self):
        self._commit.wait()
        with self.service._lock:
            cancelled = self._cancelled
        if not cancelled:
            self._run()

    def abort(self):
        with self.service._lock:
            self._cancelled = True
            self._commit.set()
        if self.thread is not None and self.thread.is_alive():
            self.thread.join()
        self.process.stdin.close()
        reap(self.process)

    def _write(self, data):
        if self.first_packet_hash is None and data.startswith(CLUSTER):
            self.first_packet_hash = first_video_packet_hash(data)
        data = memoryview(data)
        deadline = time.monotonic() + 1
        while data:
            with self.service._lock:
                if time.monotonic() > deadline:
                    self.error = self.error or "Video recording writer stalled"
                    self.end.set()
                    raise OSError(self.error)
            _, writable, _ = select.select([], [self.process.stdin], [], 0.1)
            if writable:
                try:
                    data = data[os.write(self.process.stdin.fileno(), data) :]
                except BlockingIOError:
                    continue

    def _check_writer(self):
        """Check the reserve and muxer before any media write; never under the lock."""
        free = self.drive.check_space(self.service.minimum_free_bytes)
        with self.service._lock:
            self.free = free
            if self.process.poll() is not None:
                self.error = self.error or "Video recording muxer exited"
                self.end.set()
                raise OSError(self.error)

    def _run(self):
        synced = time.monotonic()
        metadata_written = False
        try:
            self._check_writer()
            self._write(self.header)
            for data in self.preroll:
                self._check_writer()
                if not metadata_written:
                    self._write_metadata()
                    metadata_written = True
                self._write(data)
            with self.service._lock:
                self.preroll = ()
            while not self.end.is_set() or not self.queue.empty():
                self._check_writer()
                if time.monotonic() - synced >= 1:
                    os.fsync(self.fd)
                    synced = time.monotonic()
                try:
                    data = self.queue.get(timeout=0.1)
                except Empty:
                    continue
                if not metadata_written:
                    self._write_metadata()
                    metadata_written = True
                self._write(data)
                size = os.fstat(self.fd).st_size
                with self.service._lock:
                    self.bytes = size
        except (OSError, ValueError) as exc:
            with self.service._lock:
                self.error = self.error or str(exc)
                self.end.set()
        finally:
            with self.service._lock:
                self.end.set()
            self.process.stdin.close()
            reap(self.process)
            with self.service._lock:
                if self.process.returncode and not self.error:
                    self.error = f"Video recording muxer exited ({self.process.returncode})"
            try:
                if not metadata_written:
                    self._write_metadata()
                os.fsync(self.fd)
                probe = subprocess.run(
                    [
                        self.service.ffprobe,
                        "-v",
                        "error",
                        "-select_streams",
                        "v:0",
                        "-count_packets",
                        "-show_entries",
                        "stream=nb_read_packets",
                        "-of",
                        "json",
                        f"/proc/self/fd/{self.fd}",
                    ],
                    pass_fds=(self.fd,),
                    capture_output=True,
                    timeout=30,
                    check=True,
                )
                streams = json.loads(probe.stdout)["streams"]
                packets = sum(int(v.get("nb_read_packets", 0)) for v in streams)
                with self.service._lock:
                    self.video_packets = packets
                    if not packets:
                        self.error = self.error or "Recording contains no video packets"
                if packets:
                    self._verify_first_frame()
                    if self.first_video_frame_verified:
                        self._probe_video_span()
            except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
                with self.service._lock:
                    self.error = self.error or f"Video recording validation failed: {exc}"
            size = os.fstat(self.fd).st_size
            os.close(self.fd)
            self.drive.close()
            with self.service._lock:
                self.bytes, self.finished = size, time.monotonic()

    def _verify_first_frame(self):
        # Only matching encoded payloads can bind the file's first video frame
        # to the monotonic mapping selected by pre-roll. Slow probing stays unlocked.
        try:
            probe = subprocess.run(
                [self.service.ffprobe, "-v", "error", "-select_streams", "v:0",
                 "-read_intervals", "%+#1", "-show_packets", "-show_data_hash", "sha256",
                 "-show_entries", "packet=data_hash", "-of", "json",
                 f"/proc/self/fd/{self.fd}"],
                pass_fds=(self.fd,), capture_output=True, timeout=30, check=True,
            )
            actual = json.loads(probe.stdout)["packets"][0]["data_hash"]
            if self.first_packet_hash is None or actual != self.first_packet_hash:
                raise ValueError("First video packet does not match the pre-roll frame")
            with self.service._lock:
                self.first_video_frame_verified = True
        except (OSError, ValueError, KeyError, IndexError, subprocess.SubprocessError) as exc:
            with self.service._lock:
                self.first_frame_verification_error = str(exc)

    def _probe_video_span(self):
        """Stream packet timestamps with bounded memory; map from the verified first packet."""
        process = None
        try:
            process = subprocess.Popen(
                [self.service.ffprobe, "-v", "error", "-select_streams", "v:0",
                 "-show_packets", "-show_entries", "packet=pts_time,duration_time",
                 "-of", "csv=p=0", f"/proc/self/fd/{self.fd}"],
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, pass_fds=(self.fd,),
            )
            deadline, pending = time.monotonic() + 30, b""
            first = low = high = None
            last_duration = 1 / self.service.fps

            def accept(line):
                nonlocal first, low, high, last_duration
                if not line.strip():
                    return
                fields = line.decode().strip().split(",")
                pts = float(fields[0])
                if not math.isfinite(pts):
                    raise ValueError("Video packet timestamp is not finite")
                try:
                    duration = float(fields[1])
                except (ValueError, IndexError):
                    duration = 1 / self.service.fps
                if not math.isfinite(duration) or duration <= 0:
                    duration = 1 / self.service.fps
                if first is None:
                    first = low = high = pts
                low = min(low, pts)
                if pts >= high:
                    high, last_duration = pts, duration

            while True:
                if time.monotonic() >= deadline:
                    raise OSError("Video timestamp probe timed out")
                ready, _, _ = select.select([process.stdout], [], [], 0.1)
                if not ready:
                    continue
                data = os.read(process.stdout.fileno(), 65536)
                if not data:
                    if pending:
                        accept(pending)
                    break
                pending += data
                lines = pending.split(b"\n")
                pending = lines.pop()
                if len(pending) > 4096:
                    raise ValueError("Invalid video timestamp probe output")
                for line in lines:
                    accept(line)
            if process.wait(timeout=max(.01, deadline - time.monotonic())) != 0 or first is None:
                raise ValueError("No verified video timestamps in finalized file")
            with self.service._lock:
                origin = self.metadata["first_video_frame_monotonic"] - first
                self.video_start_monotonic = origin + low
                self.last_video_frame_monotonic = origin + high
                self.video_end_monotonic = origin + high + last_duration
        except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
            with self.service._lock:
                self.video_span_error = str(exc)
        finally:
            if process is not None:
                if process.poll() is None:
                    process.kill()
                process.wait()
                process.stdout.close()

    def _write_metadata(self):
        with self.service._lock:
            metadata = dict(self.metadata)
        fd = self.drive.create(self.path.name + ".json")
        with os.fdopen(fd, "w") as stream:
            json.dump(metadata, stream, indent=2, allow_nan=False)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())

    def stop(self):
        with self.service._lock:
            self.end.set()
        self.thread.join()

    def status(self):
        with self.service._lock:
            return self._status_locked()

    def _status_locked(self):
        return dict(
            recording=self.thread.is_alive() and not self.end.is_set(),
            pending=self.pending and not self.end.is_set(),
            finalizing=self.end.is_set() and self.finished is None,
            recording_finalized=self.finished is not None,
            video_packets=self.video_packets,
            first_video_frame_verified=self.first_video_frame_verified,
            first_frame_verification_error=self.first_frame_verification_error,
            video_start_monotonic=self.video_start_monotonic,
            video_end_monotonic=self.video_end_monotonic,
            last_video_frame_monotonic=self.last_video_frame_monotonic,
            video_span_error=self.video_span_error,
            file=str(self.path),
            elapsed=(self.finished or time.monotonic()) - self.started,
            file_size=self.bytes,
            free_bytes=self.free,
            error=self.error,
            preroll_fallback=self.fallback,
            **self.metadata,
        )


class Service:
    def __init__(
        self,
        device="/dev/video0",
        *,
        input_format="h264",
        capture_size=(1920, 1080),
        frame_size=(640, 360),
        fps=30,
        microphone="plughw:CARD=Tiny,DEV=0",
        expected_uuid=None,
        minimum_free_bytes=256 * 1024 * 1024,
        preroll_max_bytes=8 * 1024 * 1024,
        preroll_max_seconds=6.0,
        vaapi=True,
        ffmpeg="ffmpeg",
        ffprobe="ffprobe",
        drive_factory=RecordingDrive,
    ):
        if input_format not in {"h264", "mjpeg"}:
            raise ValueError("Capture supports h264 or mjpeg")
        if any(type(v) is not int or v <= 0 for v in (*capture_size, *frame_size, fps)):
            raise ValueError("Capture dimensions and frame rate must be positive integers")
        if minimum_free_bytes < 16 * 1024 * 1024:
            raise ValueError("Recording reserve must be at least 16 MiB")
        if (
            preroll_max_bytes <= 0
            or not math.isfinite(preroll_max_seconds)
            or preroll_max_seconds <= 0
        ):
            raise ValueError("Pre-roll limits must be positive and finite")
        self.preroll_max_bytes = preroll_max_bytes
        self.preroll_max_seconds = preroll_max_seconds
        self._buffer = PreRollBuffer()
        self._clock_offset = self._wall_offset = None
        self.device, self.input_format = device, input_format
        self.capture_size, self.frame_size, self.fps = capture_size, frame_size, fps
        self.microphone, self.expected_uuid = microphone, expected_uuid
        self._microphone_state = "offline" if microphone else "disabled"
        self._microphone_reason = None
        self._microphone_retry_at = 0.0
        self._pending_starts = 0
        self._starts_cancelled = False
        self._microphone_retrying = False
        self._microphone_retry_deadline = 0.0
        self._microphone_retry_finished = Event()
        self._microphone_retry_finished.set()
        self.minimum_free_bytes, self.vaapi, self.ffmpeg = minimum_free_bytes, vaapi, ffmpeg
        self.drive_factory = drive_factory
        self.ffprobe = ffprobe
        self._lock, self._lifecycle = Lock(), RLock()
        self._closing = False
        self._closed = Event()
        self._closed.set()
        self._stop = Event()
        self._thread = self._process = self._recording = None
        self._frame = None
        self._owner_state = "offline"
        self._owner_deadline = None
        self._capture_started = Event()
        self._capture_started.set()
        self._frame_time = 0
        self._last_read_time = None
        self._error = None
        self._frames = self._dropped = self._restarts = self._last_read = 0
        self._decoder = "software"

    def devices(self):
        return [dict(id=self.device, name=self.device)]

    def command(self, frame_fd, hardware, *, microphone=True):
        command = [self.ffmpeg, "-nostdin", "-v", "error", "-threads", "1"]
        if hardware:
            command += [
                "-hwaccel",
                "vaapi",
                "-hwaccel_device",
                "/dev/dri/renderD128",
                "-hwaccel_output_format",
                "vaapi",
            ]
        command += [
            "-f",
            "v4l2",
            "-input_format",
            self.input_format,
            "-video_size",
            "%dx%d" % self.capture_size,
            "-framerate",
            str(self.fps),
            "-i",
            self.device,
        ]
        if self.microphone and microphone:
            device = "plug" + self.microphone if self.microphone.startswith("hw:") else self.microphone
            command += ["-thread_queue_size", "256", "-f", "alsa", "-i", device]
        command += ["-map", "0:v:0", "-c:v", "copy"]
        if self.microphone and microphone:
            command += ["-map", "1:a:0", "-c:a", "aac", "-b:a", "128k"]
        command += [
            "-cluster_time_limit",
            "250",
            "-cluster_size_limit",
            "1048576",
            "-live",
            "1",
            "-f",
            "matroska",
            "pipe:1",
        ]
        filters = "hwdownload,format=nv12," if hardware else ""
        filters += "scale=%d:%d" % self.frame_size
        return command + [
            "-map",
            "0:v:0",
            "-an",
            "-vf",
            filters,
            "-threads",
            "1",
            "-pix_fmt",
            "rgb24",
            "-f",
            "rawvideo",
            f"pipe:{frame_fd}",
        ]

    def start(self):
        with self._lock:
            if self._closing:
                raise ValueError("Capture service is closing")
            if self._thread and (self._thread.is_alive() or not self._capture_started.is_set()):
                return
            self._stop.clear()
            self._starts_cancelled = self._microphone_retrying = False
            self._set_owner_state_locked(self._process, "starting")
            thread = Thread(target=self._run, name="camera-capture", daemon=True)
            started = Event()
            self._thread, self._capture_started = thread, started
        try:
            thread.start()
        except Exception:
            with self._lock:
                self._set_owner_state_locked(self._process, "offline")
                self._thread = None
            raise
        finally:
            started.set()

    def _read_frames(self, stream, owner):
        size = self.frame_size[0] * self.frame_size[1] * 3
        while not self._stop.is_set():
            data = bytearray()
            while len(data) < size:
                chunk = stream.read(size - len(data))
                if not chunk:
                    return
                data.extend(chunk)
            image = Image.frombytes("RGB", self.frame_size, bytes(data))
            with self._lock:
                if self._process is not owner or self._owner_state not in {"starting", "online"}:
                    return
                now = time.monotonic()
                if (self._last_read_time is not None
                        and now - self._last_read_time < PREVIEW_READER_TIMEOUT
                        and self._frames > self._last_read):
                    self._dropped += 1
                self._frame, self._frame_time = image, now
                self._frames += 1

    @staticmethod
    def _read_stderr(stream, tail, finished):
        os.set_blocking(stream.fileno(), False)
        poller = select.poll()
        poller.register(stream, select.POLLIN)
        while True:
            final_read = finished.is_set()
            if not final_read and not poller.poll(50):
                continue
            chunk = stream.read(65536 if final_read else STDERR_TAIL_BYTES)
            if not chunk:
                return
            tail.extend(chunk)
            del tail[:-STDERR_TAIL_BYTES]
            if final_read:
                return

    def _run(self):
        hardware = self.vaapi and self.input_format == "h264"
        while not self._stop.is_set():
            read_fd, write_fd = os.pipe()
            frames = stderr_reader = None
            stderr_tail = bytearray()
            stderr_finished = Event()
            process = None
            microphone_failure = retrying_microphone = False
            try:
                with self._lock:
                    if self._stop.is_set():
                        break
                    self._set_owner_state_locked(self._process, "starting")
                    microphone = bool(self.microphone) and time.monotonic() >= self._microphone_retry_at
                    if microphone:
                        self._microphone_state = "starting"
                process = subprocess.Popen(
                    self.command(write_fd, hardware, microphone=microphone),
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    pass_fds=(write_fd,),
                    bufsize=0,
                )
                stderr_reader = Thread(
                    target=self._read_stderr, args=(process.stderr, stderr_tail, stderr_finished), daemon=True
                )
                stderr_reader.start()
                with self._lock:
                    if self._stop.is_set() or self._closing:
                        break
                    self._process = process
                    self._set_owner_state_locked(process, "starting")
                    self._decoder = "vaapi" if hardware else "software"
                os.close(write_fd)
                write_fd = None
                stream = os.fdopen(read_fd, "rb", buffering=0)
                read_fd = None
                frames = Thread(target=self._read_frames, args=(stream, process), daemon=True)
                frames.start()
                parser = ClusterParser()
                while True:
                    try:
                        readable = select.select([process.stdout], [], [], 0.1)[0]
                        chunk = process.stdout.read(65536) if readable else None
                        io_error = None
                    except OSError as exc:
                        chunk, io_error = None, exc
                    with self._lock:
                        if self._stop.is_set():
                            break
                        error = self._owner_error_locked(process, allow_starting=True)
                        if error:
                            raise OSError(error)
                        if io_error is not None:
                            self._fail_owner_locked(process, str(io_error))
                            raise io_error
                        if (not microphone and self.microphone
                                and time.monotonic() >= self._microphone_retry_at
                                and self._buffer.reservation is None
                                and self._pending_starts == 0
                                and not self._starts_cancelled
                                and (self._recording is None or self._recording.finished is not None)):
                            # Retire atomically with the idle check so Start cannot
                            # reserve this generation's pre-roll before cleanup.
                            self._microphone_retry_deadline = time.monotonic() + MICROPHONE_RETRY_TIMEOUT
                            self._microphone_retrying = True
                            self._microphone_retry_finished.clear()
                            retrying_microphone = True
                            self._set_owner_state_locked(process, "offline")
                            break
                        if chunk is None:
                            continue
                        if not chunk:
                            error = f"Camera capture exited ({process.poll()})"
                            self._fail_owner_locked(process, error)
                            raise OSError(error)
                        try:
                            decoded = parser.feed(chunk)
                        except ValueError as exc:
                            self._fail_owner_locked(process, str(exc))
                            raise
                        self._owner_deadline = time.monotonic() + 5
                        for header, cluster in decoded:
                            self._set_owner_state_locked(process, "online", header=header)
                            self._microphone_retrying = False
                            self._microphone_retry_finished.set()
                            if microphone:
                                self._microphone_state = "active"
                                self._microphone_reason = None
                            self._relay_cluster_locked(cluster, time.monotonic())
            except (OSError, ValueError) as exc:
                with self._lock:
                    if not self._stop.is_set() and self._owner_state != "failed":
                        self._fail_owner_locked(process, str(exc))
            finally:
                with self._lock:
                    self._set_owner_state_locked(process, "offline")
                if write_fd is not None:
                    os.close(write_fd)
                if process is not None:
                    if process.poll() is None:
                        process.terminate()
                    reap(process)
                    stderr_finished.set()
                    if stderr_reader and stderr_reader.ident is not None:
                        stderr_reader.join()
                    process.stderr.close()
                    stderr_text = stderr_tail.decode("utf-8", errors="replace")
                    if microphone and process.returncode and not self._stop.is_set():
                        reason = next((line for line in stderr_text.splitlines() if re.search(
                            r"\[alsa @|cannot (open audio device|set (channel count|sample rate))"
                            r"|Error opening input file " + re.escape(self.microphone), line,
                            re.IGNORECASE,
                        )), None)
                        if reason:
                            microphone_failure = True
                            with self._lock:
                                self._microphone_state = "unavailable"
                                self._microphone_reason = reason
                                self._microphone_retry_at = time.monotonic() + MICROPHONE_RETRY_SECONDS
                    if process.returncode and not self._stop.is_set():
                        logger.warning("Camera capture exited (%s); stderr tail: %s",
                                       process.returncode, stderr_text)
                    process.stdout.close()
                if frames:
                    frames.join()
                    stream.close()
                if read_fd is not None:
                    os.close(read_fd)
                self.stop_recording()
            if hardware and not (microphone_failure or retrying_microphone):
                hardware = False
            if not self._stop.wait(0.5):
                with self._lock:
                    self._restarts += 1

    @property
    def _header(self):
        return self._buffer.header

    def _trim_buffer_locked(self, now):
        self._buffer.trim(self.preroll_max_bytes, self.preroll_max_seconds, now)

    def _relay_cluster_locked(self, cluster, arrived):
        first, last, _ = video_timing(cluster)
        if self._clock_offset is None and first is not None:
            self._clock_offset = arrived - last
            self._wall_offset = time.time() - arrived
        added = self._buffer.append(cluster, self._clock_offset)
        self._trim_buffer_locked(arrived)
        recording = self._recording
        if recording and not recording.end.is_set():
            # One queue item per arrival, however many keyframes it holds.
            data = cluster
            if recording.pending:
                selected = select_start(added, recording.metadata["start_at"])
                if selected is None:
                    return
                entry, _ = selected
                data = b"".join(
                    chunk for entry in added[added.index(entry) :] for chunk in entry.chunks
                )
                recording.pending = False
                self._first_frame_locked(recording, selected[0].monotonic)
            try:
                recording.queue.put_nowait(data)
                if last is not None:
                    recording.last_relay_frame = self._clock_offset + last
            except Full:
                recording.error = recording.error or "Video recording queue overflow"
                recording.end.set()

    def _first_frame_locked(self, recording, first_at):
        recording.metadata.update(
            first_video_frame_monotonic=first_at,
            first_video_frame_wall_time=first_at + self._wall_offset,
            take_offset_ms=(recording.metadata["start_at"] - first_at) * 1000,
        )

    def latest_frame(self):
        if not self._lock.acquire(blocking=False):
            return None
        try:
            image = self._frame
            if image is not None:
                self._last_read = self._frames
                self._last_read_time = time.monotonic()
        finally:
            self._lock.release()
        return image.copy() if image is not None else None

    def snapshot(self):
        if not self._lock.acquire(blocking=False):
            raise ValueError("Camera frame is busy")
        try:
            image, captured = self._frame, self._frame_time
        finally:
            self._lock.release()
        if image is None or time.monotonic() - captured > 2:
            raise ValueError("No current camera frame")
        return image.copy()

    def _set_owner_state_locked(self, owner, state, *, header=None, error=None):
        if self._process is not owner:
            return
        self._owner_state = state
        if state in {"offline", "failed", "closing"} and self._microphone_state in {"active", "starting"}:
            self._microphone_state = "offline"
        if state == "starting":
            self._owner_deadline = time.monotonic() + 5
        elif state not in {"online", "starting"}:
            self._owner_deadline = None
        if state == "online":
            self._buffer.header, self._error = header, None
        else:
            self._buffer.reset(error or f"Camera capture is {state}")
            self._frame = None
            self._last_read_time = None
            self._clock_offset = self._wall_offset = None
        if error is not None:
            self._error = error
        if state == "offline":
            self._process = None

    def _owner_error_locked(self, owner, *, allow_starting=False):
        if owner is None or self._process is not owner:
            return "Camera capture generation is offline"
        if self._owner_state != "online" and not (
            allow_starting and self._owner_state == "starting"
        ):
            return (
                self._error
                if self._owner_state == "failed"
                else f"Camera capture is {self._owner_state}"
            )
        code = owner.poll()
        if code is not None:
            error = f"Camera capture exited ({code})"
            self._fail_owner_locked(owner, error)
            return error
        if self._owner_deadline is not None and time.monotonic() >= self._owner_deadline:
            error = "Camera capture stalled"
            self._fail_owner_locked(owner, error)
            return error
        return None

    def _fail_owner_locked(self, owner, error):
        self._set_owner_state_locked(owner, "failed", error=error)
        recording = self._recording
        if recording and recording.owner is owner and not recording.end.is_set():
            recording.error = recording.error or error

    def _end_recording_locked(self):
        recording = self._recording
        if recording and not recording.end.is_set():
            error = self._owner_error_locked(recording.owner)
            if error:
                self._fail_owner_locked(recording.owner, error)
            recording.end.set()
        return recording

    def recording_start_pending(self, delta):
        """Memory-only receipt hook: retain pre-roll until a queued start is handled."""
        with self._lock:
            self._pending_starts += delta

    def cancel_recording_starts(self):
        """Stop mic retries and fail starts waiting on one; starts on healthy capture proceed."""
        with self._lock:
            self._starts_cancelled = True
            self._microphone_retry_finished.set()

    def start_recording(self, take_id=None, start_at=None, *, take_timestamp=None):
        self.recording_start_pending(1)
        try:
            # Do not hold the lifecycle lock while the supervisor finalizes its old owner.
            with self._lock:
                deadline = self._microphone_retry_deadline
            self._microphone_retry_finished.wait(max(0, deadline - time.monotonic()))
            with self._lock:
                if self._microphone_retrying:
                    if self._starts_cancelled:
                        raise ValueError("Camera start cancelled: stage shutdown")
                    raise ValueError("Camera microphone retry did not restore streaming")
            return self._start_recording(take_id, start_at, take_timestamp=take_timestamp)
        finally:
            self.recording_start_pending(-1)

    def _start_recording(self, take_id=None, start_at=None, *, take_timestamp=None):
        """Reuse an audio take's id and YYYY-MM-DD_HH-MM-SS timestamp when linked."""
        requested = time.monotonic() if start_at is None else start_at
        requested_wall = time.time() + (requested - time.monotonic())
        if not math.isfinite(requested) or requested > time.monotonic():
            raise ValueError("start_at must be a finite monotonic timestamp at or before now")
        if take_timestamp is not None and not re.fullmatch(
            r"[0-9]{4}-[0-9]{2}-[0-9]{2}_[0-9]{2}-[0-9]{2}-[0-9]{2}", take_timestamp
        ):
            raise ValueError("Invalid take timestamp")
        if take_id is not None and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}", take_id):
            raise ValueError("Invalid take id")
        with self._lifecycle:
            if self._recording and self._recording.status()["recording"]:
                raise ValueError("Camera is already recording")
            self.stop_recording()
            with self._lock:
                owner = self._process
                error = self._owner_error_locked(owner)
                if error:
                    raise ValueError("Camera is not streaming: " + error)
                header = self._header
                self._trim_buffer_locked(time.monotonic())
                preparing = self._buffer.reserve(requested)
            try:
                if not self.expected_uuid:
                    raise ValueError("Configure the VZREC filesystem UUID before recording")
                drive = self.drive_factory(self.expected_uuid)
                fd = recording = None
                try:
                    drive.check_space(self.minimum_free_bytes)
                    stamp = take_timestamp or datetime.now(timezone.utc).strftime(
                        "%Y-%m-%d_%H-%M-%S"
                    )
                    name = stamp + "-" + (take_id or uuid4().hex[:8]) + "-camera"
                    name += ".mp4" if self.input_format == "h264" else ".mkv"
                    fd = drive.create(name)
                    with self._lock:
                        error = self._owner_error_locked(owner)
                        if error:
                            raise ValueError(error)
                    recording = _Recording(self, drive, fd, drive.path / name, header, owner)
                    # Fail Start, not the writer, when the reserve cannot hold the pre-roll.
                    with self._lock:
                        preroll_bytes = preparing.size
                    drive.check_space(self.minimum_free_bytes + preroll_bytes)
                    with self._lock:
                        error = self._owner_error_locked(owner)
                        if error:
                            raise ValueError(error)
                        if recording.process.poll() is not None:
                            raise OSError("Video recording muxer exited during setup")
                        recording.metadata = dict(
                            take_id=take_id,
                            start_at=requested,
                            start_at_wall_time=requested_wall,
                            first_video_frame_monotonic=None,
                            first_video_frame_wall_time=None,
                            take_offset_ms=None,
                            clock_mapping_method="first_cluster_arrival_minus_last_video_pts; "
                            "Matroska TimestampScale=1ms; fixed per-owner offset; "
                            "wall=monotonic+paired_wall_offset",
                        )
                        self._trim_buffer_locked(time.monotonic())
                        self._buffer.resolve(preparing, finish=True)
                        if preparing.error:
                            raise ValueError(preparing.error)
                        if preparing.first is not None:
                            recording.preroll = preparing.data
                            recording.pending = False
                            recording.fallback = preparing.fallback
                            self._first_frame_locked(recording, preparing.first)
                        else:
                            recording.fallback = preparing.reason
                        self._recording = recording
                        recording._commit.set()
                        return recording._status_locked()
                except Exception:
                    if recording is not None:
                        recording.abort()
                    if fd is not None:
                        try:
                            drive.discard(name, fd)
                        finally:
                            os.close(fd)
                            drive.close()
                    else:
                        drive.close()
                    raise
            finally:
                with self._lock:
                    self._buffer.resolve(preparing, error="Recording setup cancelled", finish=True)

    def stop_recording(self, *, stop_at=None):
        if stop_at is not None and not math.isfinite(stop_at):
            raise ValueError("Invalid take stop time")
        with self._lifecycle:
            deadline = time.monotonic() + .5
            while stop_at is not None:
                with self._lock:
                    recording = self._recording
                    if (recording is None or recording.end.is_set() or recording.error
                            or self._owner_error_locked(self._process) is not None
                            or (recording.last_relay_frame is not None
                                and recording.last_relay_frame >= stop_at)):
                        break
                remaining = deadline - time.monotonic()
                if remaining <= 0 or self._stop.wait(min(.02, remaining)):
                    break
            with self._lock:
                recording = self._end_recording_locked()
            if recording:
                recording.stop()
            return self.status()

    def status(self):
        with self._lock:
            healthy = self._owner_error_locked(self._process) is None
            recording = self._recording
            self._trim_buffer_locked(time.monotonic())
            result = dict(
                preroll_bytes=self._buffer.size,
                preroll_available=bool(self._buffer.entries),
                preroll_reason=self._buffer.reason,
                device=self.device,
                capture_state=self._owner_state,
                microphone=dict(state=self._microphone_state, reason=self._microphone_reason),
                streaming=healthy,
                decoder=self._decoder,
                frames=self._frames,
                dropped_frames=self._dropped,
                restarts=self._restarts,
                recording=False,
                error=self._error,
                capture_error=self._error,
                recording_error=None,
            )
            if recording:
                capture_error = result["error"]
                result.update(recording._status_locked())
                result["recording_error"] = recording.error
                result["error"] = result["error"] or capture_error
            return result

    def close(self):
        with self._lock:
            already_closing = self._closing
            if not already_closing:
                self._closing = True
                self._closed.clear()
                self._end_recording_locked()
                self._set_owner_state_locked(self._process, "closing")
                self._stop.set()
                self._starts_cancelled = True
                self._microphone_retry_finished.set()
                thread, started = self._thread, self._capture_started
        if already_closing:
            self._closed.wait()
            return
        try:
            started.wait()
            if thread and thread.ident is not None:
                thread.join()
            self.stop_recording()
        finally:
            with self._lock:
                self._set_owner_state_locked(self._process, "offline")
                self._closing = False
                self._closed.set()
