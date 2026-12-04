"""Capture stays independent of disk latency; queue overflow becomes timed silence."""

import queue
import threading
import time
import re
from collections import deque
from uuid import uuid4

import numpy as np

from .drives import USBDrive
from .writer import TakeWriter


UNSET = object()


class TakeMismatch(ValueError):
    pass


class Recorder:
    def __init__(
        self,
        source,
        record_dir,
        drive_factory=USBDrive,
        buffer_seconds=5,
        segment_bytes=1_000_000_000,
        backlog_seconds=10,
    ):
        self.source, self.record_dir, self.drive_factory = source, record_dir, drive_factory
        self.segment_bytes = segment_bytes
        self.lock, self.operation = threading.Lock(), threading.RLock()
        self.closing = False
        self.queue = queue.Queue()
        self.capacity = max(1, int(source.rate * buffer_seconds))
        self.backlog_limit = max(1, int(source.rate * backlog_seconds))
        self.abort_write = threading.Event()
        self.sequence = 0
        self.queued = 0
        self.state, self.error, self.take = "idle", None, None
        self.capture_error = None
        self.failure_revision = 0
        self.take_id = None
        self.take_start_at = None
        self.take_stop_at = None
        self.take_timestamp = None
        self.take_session = uuid4().hex
        self.take_events = deque(maxlen=64)
        self.take_sequence = 0
        self._event_active = False
        self.channels = list(range(1, source.channels + 1))
        self.depth, self.frames, self.written, self.dropouts = 24, 0, 0, 0
        self.meters = [dict(peak=0.0, clip=False) for _ in self.channels]
        self.quit = threading.Event()
        self.writer = threading.Thread(target=self._write_loop, daemon=True)
        self.capture = threading.Thread(target=self._capture_loop, daemon=True)
        self.writer.start()

    def start_capture(self):
        self.capture.start()

    def status(self):
        with self.lock:
            self.sequence += 1
            return dict(
                sequence=self.sequence,
                state=self.state,
                error=self.error,
                take=self.take,
                take_id=self.take_id,
                take_start_at=self.take_start_at,
                take_stop_at=self.take_stop_at,
                take_timestamp=self.take_timestamp,
                take_session=self.take_session,
                take_events=[dict(event) for event in self.take_events],
                rate=self.source.rate,
                channel_count=self.source.channels,
                channels=list(self.channels),
                bit_depth=self.depth,
                elapsed=self.frames / self.source.rate,
                frames=self.frames,
                written_frames=self.written,
                bytes_written=self.written * len(self.channels) * (self.depth // 8),
                dropouts=self.dropouts,
                meters=[dict(channel=i + 1, **m) for i, m in enumerate(self.meters)],
            )

    def _take_event_locked(self, action):
        if action == "stop" and not self._event_active:
            return
        self._event_active = action == "start"
        self.take_stop_at = time.monotonic() if action == "stop" else None
        self.take_sequence += 1
        self.take_events.append(dict(
            sequence=self.take_sequence, action=action, take_id=self.take_id,
            start_at=self.take_start_at, stop_at=self.take_stop_at, take_timestamp=self.take_timestamp,
        ))

    def _request(self, kind, data):
        event = threading.Event()
        result = {"error": None, "value": None}
        self.queue.put((kind, data, event, result))
        event.wait()
        if result["error"] is not None:
            raise ValueError(result["error"])
        return result["value"]

    def record(self, channels=None, bit_depth=24, gig_name=""):
        with self.operation:
            channels = list(range(1, self.source.channels + 1)) if channels is None else channels
            if (
                not isinstance(channels, list)
                or not channels
                or any(type(c) is not int or not 1 <= c <= self.source.channels for c in channels)
                or len(set(channels)) != len(channels)
            ):
                raise ValueError("channels must be unique one-based USB channel numbers")
            if type(bit_depth) is not int or bit_depth not in (16, 24):
                raise ValueError("bit_depth must be 16 or 24")
            if not isinstance(gig_name, str) or len(gig_name) > 200:
                raise ValueError("gig_name must be a string of at most 200 characters")
            with self.lock:
                if self.closing:
                    raise ValueError("Recorder is closing")
                if self.capture_error is not None:
                    raise ValueError(self.capture_error + "; restart the recorder service")
                if self.state not in ("idle", "error"):
                    raise ValueError("Stop the current take first")
                revision = self.failure_revision
            name, take_id, stamp = self._request("start", (sorted(channels), bit_depth, gig_name))
            with self.lock:
                failed = (self.closing or self.capture_error is not None
                          or self.failure_revision != revision)
                failure = "Recorder is closing" if self.closing else self.capture_error or self.error
                if not failed:
                    self.take, self.take_id = name, take_id
                    self.channels, self.depth = sorted(channels), bit_depth
                    self.frames = self.written = self.dropouts = 0
                    self.take_start_at = time.monotonic()
                    self.take_timestamp = stamp
                    self.error, self.state = None, "recording"
                    self._take_event_locked("start")
            if failed:
                self._request("stop", None)
                raise ValueError(
                    (failure or "Recorder failed while arming") + "; restart the recorder service"
                )
        return self.status()

    def _check_take(self, expected_take):
        if expected_take is not UNSET and expected_take != self.take_id:
            raise TakeMismatch("The take changed; refresh status before controlling it")

    def pause(self, expected_take=UNSET):
        with self.lock:
            self._check_take(expected_take)
            if self.state != "recording":
                raise ValueError("Recorder is not recording")
            self.state = "paused"
        return self.status()

    def resume(self, expected_take=UNSET):
        with self.lock:
            self._check_take(expected_take)
            if self.state != "paused":
                raise ValueError("Recorder is not paused")
            self.state = "recording"
        return self.status()

    def stop(self, expected_take=UNSET):
        with self.operation:
            with self.lock:
                self._check_take(expected_take)
                if self.state not in ("recording", "paused", "error"):
                    raise ValueError("Recorder has no take to stop")
                self.state = "stopping"
                self._take_event_locked("stop")
                frames = self.frames if not self.error else None
            self._request("stop", frames)
            with self.lock:
                self.state = "error" if self.error else "idle"
        return self.status()

    def submit(self, samples=None, missing=0):
        with self.lock:
            if samples is not None and len(samples):
                values = np.max(np.abs(samples.astype(np.int64)), axis=0)
                self.meters = [
                    dict(peak=float(v / 2147483648), clip=bool(v >= 2147418112)) for v in values
                ]
            if self.state != "recording":
                return
            position = self.frames
            count = 0 if samples is None else len(samples)
            if self.frames + missing + count - self.written > self.backlog_limit:
                self.error, self.state = "USB drive too slow: audio backlog exceeded limit", "error"
                self.failure_revision += 1
                self._take_event_locked("stop")
                self.abort_write.set()
                self.queue.put(("abort", None, None, None))
                return
            self.frames += missing + count
            if missing:
                self.dropouts += 1
            if count and self.queued + count <= self.capacity:
                self.queued += count
                self.queue.put(("audio", (position + missing, samples.copy()), None, None))
            elif count:
                self.dropouts += 1

    def _capture_loop(self):
        try:
            while not self.quit.is_set():
                samples, missing = self.source.read()
                self.submit(samples, missing)
                if samples is None and not missing:
                    self.quit.wait(0.002)
        except Exception as error:
            with self.lock:
                self.capture_error = str(error)
                self.failure_revision += 1
                self.error, self.state = str(error), "error"
                self._take_event_locked("stop")
            self.queue.put(("capture_error", None, None, None))

    def _fail(self, error):
        with self.lock:
            self.failure_revision += 1
            self.error, self.state = str(error), "error"
            self._take_event_locked("stop")

    def _write_loop(self):
        take, drive = None, None
        while True:
            try:
                kind, data, event, result = self.queue.get(timeout=0.2)
            except queue.Empty:
                try:
                    if drive:
                        drive.check_space()
                except OSError as error:
                    self._fail(error)
                    if take:
                        self._finish_failed_take(take)
                    take = None
                    drive.close()
                    drive = None
                continue
            try:
                if kind == "quit":
                    return
                if kind == "start":
                    if take:
                        take.close(flush=False)
                        take = None
                    if drive:
                        drive.close()
                        drive = None
                    with self.lock:
                        if self.capture_error is not None:
                            raise ValueError(self.capture_error)
                        self.abort_write.clear()
                    channels, depth, gig = data
                    drive = self.drive_factory(self.record_dir)
                    take = TakeWriter(
                        drive, channels, self.source.rate, depth, gig, self.segment_bytes
                    )
                    take.abort_event = self.abort_write
                    # TakeWriter allocates the filename timestamp before slow I/O.
                    # Return it explicitly, including gig prefixes and collision suffixes.
                    stamp = re.search(
                        r"([0-9]{4}-[0-9]{2}-[0-9]{2}_[0-9]{2}-[0-9]{2}-[0-9]{2})(?:-[0-9]+)?$",
                        take.name,
                    ).group(1)
                    result["value"] = (take.name, take.take_id, stamp)
                elif kind == "audio":
                    position, samples = data
                    with self.lock:
                        self.queued -= len(samples)
                    if take and not self.abort_write.is_set():
                        take.gap(position - take.frames, self.source.channels)
                        take.write(samples)
                        with self.lock:
                            if take.take_id == self.take_id:
                                self.written = take.frames
                elif kind in ("capture_error", "abort"):
                    if take:
                        take.close()
                        take = None
                    if drive:
                        drive.close()
                        drive = None
                elif kind == "stop":
                    if take:
                        if data is not None:
                            take.gap(max(0, data - take.frames), self.source.channels)
                        take.close()
                        with self.lock:
                            if take.take_id == self.take_id:
                                self.written = take.frames
                        take = None
                    if drive:
                        drive.close()
                        drive = None
            except Exception as error:
                self._fail(error)
                if result is not None:
                    result["error"] = str(error)
                if take:
                    self._finish_failed_take(take)
                    take = None
                if drive:
                    drive.close()
                    drive = None
            finally:
                if event:
                    event.set()
                self.queue.task_done()

    def _finish_failed_take(self, take):
        try:
            take.close()
        except OSError:
            # A missing mount or failed checkpoint retains the prior atomic metadata.
            pass
        with self.lock:
            if take.take_id == self.take_id:
                self.written = take.frames

    def close(self):
        # Reject starts immediately, then serialize teardown with an arming take.
        with self.lock:
            self.closing = True
        with self.operation:
            if not self.writer.is_alive():
                with self.lock:
                    self._take_event_locked("stop")
                return
            self.quit.set()
            if self.capture.is_alive():
                self.capture.join(timeout=5)
            try:
                if self.state in ("recording", "paused", "error"):
                    self.stop()
            finally:
                with self.lock:
                    self._take_event_locked("stop")
                self._request("quit", None)
                self.writer.join(timeout=5)
                self.source.close()
