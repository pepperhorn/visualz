"""Nonblocking ALSA capture with runtime negotiation and immutable features."""

import time
from threading import Event, Thread
import numpy as np
from visualz.audio.analysis import Features, neutral
from visualz.audio.device import constraints, candidates, NativePCM


def open_capture(alsa, device, left, right):
    """Configure native width, rate and format together; failures close in ALSA."""
    error = None
    for count, rate, fmt, _, _, maximum in candidates(alsa, device, left, right):
        try:
            if hasattr(alsa.PCM, "info"):
                pcm = alsa.PCM(
                    type=alsa.PCM_CAPTURE,
                    mode=alsa.PCM_NONBLOCK,
                    device=device,
                    channels=count,
                    rate=rate,
                    format=fmt,
                    periodsize=1024,
                )
            else:
                pcm = NativePCM(device, count, rate, fmt)
        except (alsa.ALSAAudioError, OSError) as exc:
            error = exc
            continue
        try:
            info = pcm.info()
            count, rate = info["channels"], info["rate"]
            formats = {
                alsa.PCM_FORMAT_S32_LE: ("<i4", 2147483648.0),
                alsa.PCM_FORMAT_S16_LE: ("<i2", 32768.0),
                alsa.PCM_FORMAT_FLOAT_LE: ("<f4", 1.0),
            }
            if info["format"] not in formats:
                raise ValueError(f"Unsupported negotiated format: {info['format']}")
            mono = count == 1 and left == 0 and right == 1
            if not 1 <= count <= 256 or rate <= 0 or (not mono and max(left, right) >= count):
                raise ValueError("Negotiated PCM cannot supply the selected channels/rate")
            dtype, divisor = formats[info["format"]]
            return pcm, count, rate, dtype, divisor, maximum
        except Exception:
            pcm.close()
            raise
    raise ValueError(f"No supported capture configuration for {device}: {error}")


class Analyser:
    def __init__(self, store):
        self.store, self.runtime = store, store.runtime
        self._sequence = 0
        self._frame = neutral(self._sequence)
        self._devices = []
        self._stop, self._refresh = Event(), Event()
        self._thread = None
        self.runtime.register_command("audio", "refresh_devices", self.refresh_devices)
        self._publish()

    def _publish(self, **extra):
        self.runtime.publish_status(
            "audio",
            dict(
                devices=self._devices,
                levels={
                    k: v
                    for k, v in self._frame.items()
                    if k not in ("spectrum", "waveform_left", "waveform_right")
                },
                **extra,
            ),
        )

    def start(self):
        if self._thread is None:
            self._thread = Thread(target=self._run, name="audio-capture", daemon=True)
            self._thread.start()

    def snapshot(self):
        return self._frame

    def devices(self):
        return list(self._devices)

    def refresh_devices(self):
        self._refresh.set()
        return {"queued": True}

    def _enumerate(self, alsa):
        result = []
        for name in alsa.pcms(alsa.PCM_CAPTURE):
            try:
                _, maximum = constraints(name)
                result.append(dict(id=name, name=name, channels=maximum))
            except Exception:
                result.append(dict(id=name, name=name, channels=None))
        self._devices = result

    def _run(self):
        try:
            import alsaaudio as alsa
        except ImportError as exc:
            self._publish(error=str(exc))
            return
        pcm, selected = None, None
        features = Features(self._sequence)
        last_data, last_devices = time.monotonic(), -100.0
        try:
            while not self._stop.is_set():
                now = time.monotonic()
                settings = self.store.snapshot()["settings"]["audio"]
                key = (settings["device"], settings["left_channel"], settings["right_channel"])
                try:
                    if now - last_devices > 10 or self._refresh.is_set():
                        self._refresh.clear()
                        self._enumerate(alsa)
                        last_devices = now
                    if key != selected:
                        if pcm is not None:
                            pcm.close()
                        pcm, selected = None, None
                        self._frame = neutral(self._sequence)
                        if key[0] is not None:
                            pcm, channels, rate, dtype, divisor, maximum = open_capture(alsa, *key)
                            self._publish(
                                channels=maximum,
                                capture_channels=channels,
                                rate=rate,
                                format=dtype,
                                error=None,
                            )
                        selected = key
                        features = Features(self._sequence)
                    if pcm is None:
                        self._publish()
                        self._stop.wait(0.1)
                        continue
                    count, data = pcm.read()
                    if count > 0:
                        if len(data) != count * channels * np.dtype(dtype).itemsize:
                            raise ValueError(
                                "PCM buffer size does not match negotiated configuration"
                            )
                        samples = np.frombuffer(data, dtype=dtype).reshape(count, channels)
                        left, right = key[1], min(key[2], channels - 1)
                        stereo = samples[:, [left, right]].astype(float) / divisor
                        self._frame = features.analyse(stereo, rate, settings, now)
                        self._sequence = self._frame["beat_sequence"]
                        last_data = now
                    elif now - last_data > 0.25:
                        self._frame = neutral(self._sequence)
                    self._publish()
                    self._stop.wait(0.005)
                except Exception as exc:
                    if pcm is not None:
                        pcm.close()
                    pcm, selected = None, None
                    self._frame = neutral(self._sequence)
                    self._publish(error=str(exc))
                    self._stop.wait(1)
        finally:
            if pcm is not None:
                pcm.close()

    def close(self):
        self._stop.set()
        if self._thread:
            self._thread.join(2)
