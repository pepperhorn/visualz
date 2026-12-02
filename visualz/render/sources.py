"""Coalesced source preparation; disk and decoder work stays off the GL thread."""

import subprocess
import json
import os
import select
import time
from threading import Condition, Thread
from PIL import Image, ImageFilter, ImageOps
from visualz.media.archive import checked_path


def clip_position(elapsed, duration, playback, beat=False, previous=0.0, rng=None):
    if playback == "beat-jump":
        return rng.uniform(0, duration) if beat else previous % duration
    phase = elapsed % (duration * (2 if playback == "ping-pong" else 1))
    return min(phase, 2 * duration - phase) if playback == "ping-pong" else phase


class ClipClock:
    """Integrate playback rate, retaining ping-pong direction in the phase."""

    def __init__(self):
        self.reset()

    def reset(self):
        self.key, self.last, self.phase = None, None, 0.0

    def position(self, key, now, duration, playback, speed, beat, rng, waiting=False):
        if key != self.key:
            self.key, self.phase = key, 0.0
        elif not waiting:
            self.phase += max(0.0, now - self.last) * speed
        self.last = now
        position = clip_position(self.phase, duration, playback, beat, self.phase, rng)
        if playback == "beat-jump":
            self.phase = position
        else:
            self.phase %= duration * (2 if playback == "ping-pong" else 1)
        return position


def fit_image(image, size, fit):
    image = image.convert("RGBA")
    if fit == "blurred-fill":
        background = ImageOps.fit(image, size).filter(ImageFilter.GaussianBlur(12))
        foreground = ImageOps.contain(image, size)
        background.paste(
            foreground, ((size[0] - foreground.width) // 2, (size[1] - foreground.height) // 2)
        )
        return background
    return ImageOps.fit(image, size)


class Sources:
    def __init__(self, store, camera):
        self.store, self.camera = store, camera
        self._condition = Condition()
        self._request = None
        self._closed = False
        self._generation = 0
        self._wanted = None
        self._loading_generation = 0
        self.ready = {}
        self._ready_key = None
        self.failed = (-1, {})
        self._cache = {}
        self.durations = {}
        self.dimensions = {}
        self._decoder = None
        self._decode_key = None
        self._position = 0.0
        self._frame = None
        self._thread = Thread(target=self._run, name="gallery-decoder", daemon=True)
        self._thread.start()

    @staticmethod
    def request_key(items, size, fit):
        return (
            tuple(
                (item["asset"], item["type"], item.get("playback"), item.get("audio_speed"))
                for item in items
            ),
            size,
            fit,
        )

    def ready_for(self, items, size, fit):
        """Return only frames published for this complete decoder request."""
        with self._condition:
            key = self.request_key(items, size, fit)
            return self.ready if self._ready_key == self._wanted == key else {}

    def request_failed(self, generation, items, size, fit):
        with self._condition:
            failed_generation, failures = self.failed
            return (
                generation == self._generation == failed_generation
                and self._wanted == self.request_key(items, size, fit)
                and items[0]["asset"] in failures
            )

    def request(self, items, size, fit, positions):
        with self._condition:
            wanted = self.request_key(items, size, fit)
            if wanted != self._wanted:
                self._generation += 1
                self._wanted = wanted
            self._request = (items, size, fit, positions, self._generation)
            self._condition.notify_all()
            return self._generation

    def _load(self, item, size, fit, position):
        key = item["asset"]
        cache_key = (key, size, fit)
        if item["type"] == "camera":
            if cache_key not in self._cache:
                self._cache[cache_key] = fit_image(item["image"], size, fit)
            return self._cache[cache_key]
        path = checked_path(self.store.data_dir, key)
        if item["type"] == "clip":
            if key not in self.durations:
                result = subprocess.run(
                    [
                        "ffprobe",
                        "-v",
                        "error",
                        "-show_entries",
                        "format=duration:stream=width,height",
                        "-of",
                        "json",
                        str(path),
                    ],
                    capture_output=True,
                    timeout=3,
                )
                if result.returncode:
                    raise ValueError(
                        "Clip probe failed: " + result.stderr.decode(errors="replace")[-300:]
                    )
                info = json.loads(result.stdout)
                self.durations = {
                    **self.durations,
                    key: max(0.1, float(info["format"]["duration"])),
                }
                self.dimensions[key] = (info["streams"][0]["width"], info["streams"][0]["height"])
            width, height = self.dimensions[key]
            scale = min(size[0] / width, size[1] / height)
            raw_size = (max(1, round(width * scale)), max(1, round(height * scale)))
            frame_bytes = raw_size[0] * raw_size[1] * 4
            position %= self.durations[key]
            decoder_key = (key, size, fit)
            if (
                self._decode_key != decoder_key
                or position < self._position - 0.08
                or position > self._position + 0.5
            ):
                self._close_decoder()
                self._decoder = subprocess.Popen(
                    [
                        "ffmpeg",
                        "-nostdin",
                        "-v",
                        "error",
                        "-threads",
                        "1",
                        "-ss",
                        str(position),
                        "-i",
                        str(path),
                        "-an",
                        "-vf",
                        f"scale={raw_size[0]}:{raw_size[1]},fps=15",
                        "-threads",
                        "1",
                        "-f",
                        "rawvideo",
                        "-pix_fmt",
                        "rgba",
                        "pipe:1",
                    ],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                )
                self._decode_key, self._position, self._frame = decoder_key, position - 1 / 15, None
            while self._frame is None or position - self._position >= 1 / 15:
                content, deadline = bytearray(), time.monotonic() + 2
                while len(content) < frame_bytes:
                    if (
                        self._closed
                        or self._generation != self._loading_generation
                        or time.monotonic() >= deadline
                    ):
                        self._close_decoder()
                        raise ValueError("Clip decoder stopped or timed out")
                    if select.select([self._decoder.stdout], [], [], 0.05)[0]:
                        data = os.read(self._decoder.stdout.fileno(), frame_bytes - len(content))
                        if not data:
                            self._close_decoder()
                            raise ValueError("Clip decoder reached end of stream")
                        content.extend(data)
                self._frame = fit_image(
                    Image.frombytes("RGBA", raw_size, bytes(content)), size, fit
                )
                self._position += 1 / 15
            return self._frame
        if cache_key not in self._cache:
            with Image.open(path) as image:
                self._cache[cache_key] = fit_image(image, size, fit)
        return self._cache[cache_key]

    def _close_decoder(self):
        if self._decoder is not None:
            self._decoder.kill()
            self._decoder.communicate()
        self._decoder, self._decode_key = None, None

    def _run(self):
        while True:
            with self._condition:
                self._condition.wait_for(lambda: self._closed or self._request is not None)
                if self._closed:
                    self._close_decoder()
                    return
                items, size, fit, positions, generation = self._request
                self._loading_generation = generation
                self._request = None
            cache_keys = {(item["asset"], size, fit) for item in items}
            self._cache = {k: v for k, v in self._cache.items() if k in cache_keys}
            clip = next((item for item in items if item["type"] == "clip"), None)
            if clip is None or self._decode_key != (clip["asset"], size, fit):
                self._close_decoder()
            ready, failures = {}, {}
            # Decode only the incoming clip; the outgoing GL texture freezes.
            clip_seen = False
            for item in items:
                if item["type"] == "clip" and clip_seen:
                    continue
                clip_seen |= item["type"] == "clip"
                try:
                    image = self._load(item, size, fit, positions.get(item["asset"], 0.0))
                    old = self.ready.get(item["asset"])
                    ready[item["asset"]] = (
                        old if old and old[1] is image else (time.monotonic(), image)
                    )
                except Exception as exc:
                    failures[item["asset"]] = str(exc)
                    if generation == self._generation and not self._closed:
                        self.store.runtime.publish_status("gallery", {"error": str(exc)})
            with self._condition:
                if generation != self._generation:
                    continue
                keys = {item["asset"] for item in items}
                self._cache = {k: v for k, v in self._cache.items() if k in cache_keys}
                self.durations = {k: v for k, v in self.durations.items() if k in keys}
                self.dimensions = {k: v for k, v in self.dimensions.items() if k in keys}
                self.ready = ready
                self._ready_key = self.request_key(items, size, fit)
                self.failed = (generation, failures)
                self._condition.notify_all()
                self._condition.wait_for(
                    lambda: self._closed or generation != self._generation, timeout=1 / 15
                )

    def close(self):
        with self._condition:
            self._closed = True
            self._condition.notify_all()
        self._thread.join(4)
