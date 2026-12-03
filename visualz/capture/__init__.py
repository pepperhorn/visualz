"""Single-owner UVC capture with latest-only frames and stream-copy recording.

Create one Service per device. Call start()/close() at application startup/shutdown.
latest_frame() returns an owned RGB PIL image, or None before the first frame;
snapshot() raises when no current frame is available. Neither waits for ffmpeg.
"""

from datetime import datetime, timezone
import os
import json
import math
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


def keyframe_cluster(cluster, keyframe_offset=None):
    """Drop leading video and audio preceding the keyframe, preserving PTS.

    Active recordings still receive the original cluster. Only new file starts
    and new pre-roll history use this independent-decode boundary.
    """
    _, blocks = cluster_blocks(cluster)
    keyframe = next(
        b
        for b in blocks
        if b[2] == 1 and b[4] and (keyframe_offset is None or b[0] == keyframe_offset)
    )
    drop = {
        b[0]
        for b in blocks
        if (b[2] == 1 and b[0] < keyframe[0]) or (b[2] != 1 and b[3] < keyframe[3])
    }
    _, offset = ebml_value(cluster, 4)
    body = b"".join(
        cluster[start:end]
        for tag, start, _, end in ebml_elements(cluster, offset)
        if start not in drop and tag not in {0xBF, 0xA7, 0xAB}
    )
    length = next(n for n in range(1, 9) if len(body) < (1 << (7 * n)) - 1)
    size = (len(body) | (1 << (7 * length))).to_bytes(length, "big")
    return CLUSTER + size + body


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

    def _run(self):
        synced = time.monotonic()
        metadata_written = False
        try:
            self._write(self.header)
            for data in self.preroll:
                if not metadata_written:
                    self._write_metadata()
                    metadata_written = True
                self._write(data)
            with self.service._lock:
                self.preroll = ()
            while not self.end.is_set() or not self.queue.empty():
                free = self.drive.check_space(self.service.minimum_free_bytes)
                with self.service._lock:
                    self.free = free
                    if self.process.poll() is not None:
                        self.error = self.error or "Video recording muxer exited"
                        self.end.set()
                        raise OSError(self.error)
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
            except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
                with self.service._lock:
                    self.error = self.error or f"Video recording validation failed: {exc}"
            size = os.fstat(self.fd).st_size
            os.close(self.fd)
            self.drive.close()
            with self.service._lock:
                self.bytes, self.finished = size, time.monotonic()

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
            finalizing=self.end.is_set() and self.thread.is_alive(),
            video_packets=self.video_packets,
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
        microphone="hw:CARD=Tiny,DEV=0",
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
        self._preroll = []
        self._preparing = None
        self._preroll_bytes = 0
        self._preroll_reason = "cold_start"
        self._clock_offset = self._wall_offset = None
        self.device, self.input_format = device, input_format
        self.capture_size, self.frame_size, self.fps = capture_size, frame_size, fps
        self.microphone, self.expected_uuid = microphone, expected_uuid
        self.minimum_free_bytes, self.vaapi, self.ffmpeg = minimum_free_bytes, vaapi, ffmpeg
        self.drive_factory = drive_factory
        self.ffprobe = ffprobe
        self._lock, self._lifecycle = Lock(), RLock()
        self._closing = False
        self._closed = Event()
        self._closed.set()
        self._stop = Event()
        self._thread = self._process = self._recording = None
        self._frame = self._header = None
        self._owner_state = "offline"
        self._owner_deadline = None
        self._capture_started = Event()
        self._capture_started.set()
        self._frame_time = 0
        self._error = None
        self._frames = self._dropped = self._restarts = self._last_read = 0
        self._decoder = "software"

    def devices(self):
        return [dict(id=self.device, name=self.device)]

    def command(self, frame_fd, hardware):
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
        if self.microphone:
            command += ["-thread_queue_size", "256", "-f", "alsa", "-i", self.microphone]
        command += ["-map", "0:v:0", "-c:v", "copy"]
        if self.microphone:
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
                if self._frames > self._last_read:
                    self._dropped += 1
                self._frame, self._frame_time = image, time.monotonic()
                self._frames += 1

    def _run(self):
        hardware = self.vaapi and self.input_format == "h264"
        while not self._stop.is_set():
            read_fd, write_fd = os.pipe()
            frames = None
            process = None
            try:
                with self._lock:
                    if self._stop.is_set():
                        break
                    self._set_owner_state_locked(self._process, "starting")
                process = subprocess.Popen(
                    self.command(write_fd, hardware),
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                    pass_fds=(write_fd,),
                    bufsize=0,
                )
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
                    process.stdout.close()
                if frames:
                    frames.join()
                    stream.close()
                if read_fd is not None:
                    os.close(read_fd)
                self.stop_recording()
            if hardware:
                hardware = False
            if not self._stop.wait(0.5):
                with self._lock:
                    self._restarts += 1

    def _drop_preparing_locked(self, preparing, reason):
        preparing.update(first=None, bytes=0, reason=reason, fallback=reason)
        preparing["data"].clear()

    def _bounded_history_locked(self, data, first, size, requested, now):
        """Retain a decodable suffix within both caps, including its continuation."""
        if size > self.preroll_max_bytes:
            reason = "byte_limit"
        elif now - first > self.preroll_max_seconds:
            reason = "time_limit"
        else:
            return data, first, size, None
        eligible = future = None
        tail_size = len(self._header)
        for index in range(len(data) - 1, -1, -1):
            cluster = data[index]
            base, blocks = cluster_blocks(cluster)
            for block in blocks:
                if block[2] != 1 or not block[4]:
                    continue
                start = (base + block[3]) / 1000 + self._clock_offset
                if now - start > self.preroll_max_seconds:
                    continue
                if start <= requested and eligible is not None and start <= eligible[0]:
                    continue
                if start > requested and future is not None and start >= future[0]:
                    continue
                boundary = keyframe_cluster(cluster, block[0])
                bounded_size = tail_size + len(boundary)
                if bounded_size <= self.preroll_max_bytes:
                    candidate = (start, index, boundary, bounded_size)
                    if start <= requested:
                        eligible = candidate
                    else:
                        future = candidate
            tail_size += len(cluster)
        selected = eligible or future
        if selected is None:
            return [], None, 0, reason
        start, index, boundary, bounded_size = selected
        return [boundary] + data[index + 1 :], start, bounded_size, reason

    def _expire_preroll_locked(self, now):
        if self._preroll:
            data, first, size, reason = self._bounded_history_locked(
                [data for data, _ in self._preroll],
                self._preroll[0][1],
                self._preroll_bytes,
                float("inf"),
                now,
            )
            if reason is not None:
                self._preroll = [(block, first if n == 0 else None) for n, block in enumerate(data)]
                self._preroll_bytes = size
                self._preroll_reason = None if data else reason
        preparing = self._preparing
        if preparing is not None and preparing["first"] is not None:
            data, first, size, reason = self._bounded_history_locked(
                preparing["data"],
                preparing["first"],
                preparing["bytes"],
                preparing["requested"],
                now,
            )
            if reason is not None:
                if data:
                    preparing.update(
                        data=data,
                        first=first,
                        bytes=size,
                        reason=None,
                        fallback=reason if first > preparing["requested"] else None,
                    )
                else:
                    self._drop_preparing_locked(preparing, reason)

    def _select_start_locked(self, cluster, requested, *, fallback=False):
        base, blocks = cluster_blocks(cluster)
        keys = [
            (b, (base + b[3]) / 1000 + self._clock_offset) for b in blocks if b[2] == 1 and b[4]
        ]
        eligible = [entry for entry in keys if entry[1] <= requested]
        if eligible:
            block, first_at = max(eligible, key=lambda entry: entry[1])
        elif fallback and keys:
            block, first_at = min(keys, key=lambda entry: entry[1])
        else:
            return None
        return keyframe_cluster(cluster, block[0]), first_at

    def _prepare_start_locked(self, requested):
        preparing = dict(
            data=[],
            first=None,
            bytes=0,
            requested=requested,
            reason=self._preroll_reason or "start_before_buffer",
            fallback=None,
        )
        if self._preroll:
            selected = self._select_start_locked(self._preroll[0][0], requested, fallback=True)
            if selected is not None:
                data, first_at = selected
                history = [data] + [data for data, _ in self._preroll[1:]]
                preparing.update(
                    data=history,
                    first=first_at,
                    bytes=len(self._header) + sum(map(len, history)),
                    reason=None,
                    fallback=preparing["reason"] if first_at > requested else None,
                )
        return preparing

    def _relay_cluster_locked(self, cluster, arrived):
        first, last, keyframe = video_timing(cluster)
        if self._clock_offset is None and first is not None:
            # A complete cluster arrives after its final frame. Anchor once per
            # owner; preserve media intervals rather than pipe scheduling jitter.
            self._clock_offset = arrived - last
            self._wall_offset = time.time() - arrived
        first_at = None if first is None else first + self._clock_offset
        boundary = keyframe_cluster(cluster) if keyframe else cluster
        if keyframe:
            self._preroll.clear()
            self._preroll_bytes = len(self._header)
            self._preroll_reason = None
        if self._preroll or keyframe:
            # Keep every keyframe in the boundary cluster so Start can choose
            # the latest one at or before its requested time.
            self._preroll.append((boundary, first_at))
            self._preroll_bytes += len(boundary)
        self._expire_preroll_locked(arrived)
        preparing = self._preparing
        if preparing is not None:
            selected = (
                self._select_start_locked(cluster, preparing["requested"]) if keyframe else None
            )
            if selected is None and preparing["first"] is None and keyframe:
                selected = self._select_start_locked(cluster, preparing["requested"], fallback=True)
            if selected is not None and (
                preparing["first"] is None
                or selected[1] > preparing["first"]
                or selected[1] <= preparing["requested"] < preparing["first"]
            ):
                data, start = selected
                reason = preparing["reason"]
                preparing.update(
                    data=[data],
                    first=start,
                    bytes=len(self._header) + len(data),
                    reason=None,
                    fallback=reason if start > preparing["requested"] else None,
                )
            elif preparing["first"] is not None:
                preparing["data"].append(cluster)
                preparing["bytes"] += len(cluster)
            self._expire_preroll_locked(arrived)
        recording = self._recording
        if recording and not recording.end.is_set():
            if recording.pending:
                if not keyframe:
                    return
                cluster, first_at = self._select_start_locked(
                    cluster, recording.metadata["start_at"], fallback=True
                )
                recording.pending = False
                self._first_frame_locked(recording, first_at)
            try:
                recording.queue.put_nowait(cluster)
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
            self._last_read = self._frames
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
        if state == "starting":
            self._owner_deadline = time.monotonic() + 5
        elif state not in {"online", "starting"}:
            self._owner_deadline = None
        if state == "online":
            self._header, self._error = header, None
        else:
            self._header = self._frame = None
            self._preroll.clear()
            self._preroll_bytes = 0
            self._preroll_reason = "cold_start"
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

    def start_recording(self, take_id=None, start_at=None, *, take_timestamp=None):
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
                self._expire_preroll_locked(time.monotonic())
                preparing = self._prepare_start_locked(requested)
                self._preparing = preparing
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
                        self._expire_preroll_locked(time.monotonic())
                        if preparing["first"] is not None:
                            recording.preroll = tuple(preparing["data"])
                            recording.pending = False
                            recording.fallback = preparing["fallback"]
                            self._first_frame_locked(recording, preparing["first"])
                        else:
                            recording.fallback = preparing["reason"]
                        self._preparing = None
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
                    self._preparing = None

    def stop_recording(self):
        with self._lifecycle:
            with self._lock:
                recording = self._end_recording_locked()
            if recording:
                recording.stop()
            return self.status()

    def status(self):
        with self._lock:
            healthy = self._owner_error_locked(self._process) is None
            recording = self._recording
            self._expire_preroll_locked(time.monotonic())
            result = dict(
                preroll_bytes=self._preroll_bytes,
                preroll_available=bool(self._preroll),
                preroll_reason=self._preroll_reason,
                device=self.device,
                capture_state=self._owner_state,
                streaming=healthy,
                decoder=self._decoder,
                frames=self._frames,
                dropped_frames=self._dropped,
                restarts=self._restarts,
                recording=False,
                error=self._error,
            )
            if recording:
                capture_error = result["error"]
                result.update(recording._status_locked())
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
