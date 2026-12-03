"""Aligned mono PCM segments with periodically durable WAV headers."""

from datetime import datetime
import json
import os
import re
import struct
import time
from uuid import uuid4

import numpy as np

from .drives import validate_descriptor


def pcm_bytes(samples, depth):
    shifted = samples.astype(np.int32) >> (32 - depth)
    if depth == 16:
        return shifted.astype("<i2").tobytes()
    return shifted.astype("<i4").view(np.uint8).reshape(-1, 4)[:, :3].tobytes()


def header(size, rate, width):
    return struct.pack(
        "<4sI4s4sIHHIIHH4sI",
        b"RIFF",
        36 + size,
        b"WAVE",
        b"fmt ",
        16,
        1,
        1,
        rate,
        rate * width,
        width,
        width * 8,
        b"data",
        size,
    )


def write_header(fd, data):
    offset = 0
    while offset < len(data):
        written = os.pwrite(fd, data[offset:], offset)
        if written <= 0:
            raise OSError("WAV header write made no progress")
        offset += written


class TakeWriter:
    def __init__(self, drive, channels, rate, depth, gig_name="", segment_bytes=1_000_000_000):
        self.drive, self.channels, self.rate, self.depth = drive, channels, rate, depth
        self.take_id = str(uuid4())
        self.width = depth // 8
        self.limit = segment_bytes // self.width
        if self.limit < 1:
            raise ValueError("Segment size is smaller than one sample")
        self.frames, self.segment_frames, self.segment = 0, 0, 0
        self.files, self.fd = [], None
        self.abort_event = None
        self.dropouts, self.segments = [], []
        self.started = datetime.now().astimezone().isoformat()
        slug = re.sub(r"[^\w .-]", "_", gig_name).strip(" .-")[:80]
        base = (slug + "-" if slug else "") + datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        drive.check_space()
        for suffix in range(10000):
            self.name = base + (f"-{suffix}" if suffix else "")
            try:
                os.mkdir(self.name, dir_fd=drive.fd)
                break
            except FileExistsError:
                continue
        else:
            raise OSError("Cannot allocate a unique take name")
        self.fd = os.open(self.name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=drive.fd)
        self.last_flush = time.monotonic()
        try:
            validate_descriptor(drive, self.fd, directory=True)
            self._open_segment()
            self.flush()
            os.fsync(drive.fd)
        except Exception:
            self.close(flush=False)
            raise

    def _open_segment(self):
        self.drive.check()
        self.segment += 1
        self.segment_frames = 0
        self.segments.append({"segment": self.segment, "start_frame": self.frames})
        try:
            for channel in self.channels:
                suffix = "" if self.segment == 1 else f"-part-{self.segment:04d}"
                name = f"ch-{channel:02d}{suffix}.wav"
                fd = os.open(
                    name,
                    os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                    0o644,
                    dir_fd=self.fd,
                )
                stream = os.fdopen(fd, "wb", buffering=0)
                self.files.append(stream)
                validate_descriptor(self.drive, stream.fileno())
                write_header(stream.fileno(), header(0, self.rate, self.width))
                stream.seek(44)
        except Exception:
            self.close(flush=False)
            raise

    def write(self, samples):
        offset = 0
        while offset < len(samples):
            if self.abort_event is not None and self.abort_event.is_set():
                raise OSError("USB drive too slow: audio backlog exceeded limit")
            if self.segment_frames == self.limit:
                self.drive.check_space()
                self.flush()
                for stream in self.files:
                    stream.close()
                self.files = []
                self._open_segment()
            count = min(4096, len(samples) - offset, self.limit - self.segment_frames)
            self.drive.check_space(count * self.width * len(self.channels))
            for channel, stream in zip(self.channels, self.files):
                data = memoryview(
                    pcm_bytes(samples[offset : offset + count, channel - 1], self.depth)
                )
                while data:
                    written = stream.write(data)
                    if not written:
                        raise OSError("USB write made no progress")
                    data = data[written:]
            self.frames += count
            self.segment_frames += count
            offset += count
            if time.monotonic() - self.last_flush >= 1:
                self.flush()

    def gap(self, count, total_channels):
        if not count:
            return
        self.dropouts.append({"frame": self.frames, "frames": count})
        while count:
            block = min(count, 4096)
            self.write(np.zeros((block, total_channels), dtype=np.int32))
            count -= block

    def flush(self):
        self.drive.check()
        for stream in self.files:
            validate_descriptor(self.drive, stream.fileno())
            stream.flush()
            write_header(
                stream.fileno(), header(self.segment_frames * self.width, self.rate, self.width)
            )
            os.fsync(stream.fileno())
        metadata = dict(
            take_id=self.take_id,
            start_time=self.started,
            channels=self.channels,
            rate=self.rate,
            bit_depth=self.depth,
            frames=self.frames,
            dropouts=[
                dict(frame=d["frame"], frames=min(d["frames"], self.frames - d["frame"]))
                for d in self.dropouts
                if d["frame"] < self.frames
            ],
            segments=self.segments,
        )
        fd = os.open(
            ".take.json.tmp",
            os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK,
            0o644,
            dir_fd=self.fd,
        )
        with os.fdopen(fd, "w") as stream:
            validate_descriptor(self.drive, stream.fileno())
            os.ftruncate(stream.fileno(), 0)
            json.dump(metadata, stream, indent=2)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(".take.json.tmp", "take.json", src_dir_fd=self.fd, dst_dir_fd=self.fd)
        os.fsync(self.fd)
        self.last_flush = time.monotonic()

    def close(self, flush=True):
        try:
            if flush and self.fd is not None:
                self.flush()
        finally:
            for stream in self.files:
                stream.close()
            self.files = []
            if self.fd is not None:
                os.close(self.fd)
                self.fd = None
