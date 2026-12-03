"""Native full-width capture without constructing a stereo pyalsaaudio PCM."""

import ctypes as C
import errno
import time

import numpy as np

from visualz.audio.device import NativePCM, check, constraints


class NativeCapture:
    def __init__(self, device, channels=None, rate=None):
        import alsaaudio

        supported, maximum = constraints(device)
        counts = [channels] if channels else ([maximum] if maximum else [])
        if not counts or counts[0] not in supported:
            raise ValueError("Specify a supported full capture channel count with --channels")
        last_error = None
        for frequency in [rate] if rate else [44100, 48000]:
            for fmt, dtype in [
                (alsaaudio.PCM_FORMAT_S32_LE, "<i4"),
                (alsaaudio.PCM_FORMAT_S16_LE, "<i2"),
            ]:
                pcm = None
                try:
                    pcm = NativePCM(device, counts[0], frequency, fmt)
                    info = pcm.info()
                    if info != dict(channels=counts[0], rate=frequency, format=fmt):
                        raise OSError("Capture parameters differ from requested native settings")
                    self.pcm, self.dtype = pcm, dtype
                    self.period = pcm.period
                    self.channels, self.rate = info["channels"], info["rate"]
                    self.last_read = None
                    return
                except (OSError, ValueError) as error:
                    last_error = error
                    if pcm:
                        pcm.close()
        raise OSError(f"Cannot open native capture: {last_error}")

    def read(self):
        pcm = self.pcm
        frames = pcm.lib.snd_pcm_readi(pcm.handle, pcm.buffer, pcm.period)
        if frames in (0, -errno.EAGAIN):
            return None, 0
        if frames == -errno.EPIPE:
            now = time.monotonic()
            missing = max(pcm.period, round((now - (self.last_read or now)) * self.rate))
            check(pcm.lib, pcm.lib.snd_pcm_prepare(pcm.handle))
            self.last_read = now
            return None, missing
        check(pcm.lib, frames)
        self.last_read = time.monotonic()
        data = C.string_at(pcm.buffer, frames * pcm.frame_bytes)
        samples = np.frombuffer(data, dtype=self.dtype).reshape(-1, self.channels)
        if self.dtype == "<i2":
            samples = samples.astype(np.int32) << 16
        return samples, 0

    def close(self):
        self.pcm.close()
