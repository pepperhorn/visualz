"""Deterministic signed 32-bit USB-like samples, paced at the capture rate."""

import time
import numpy as np


class SimCapture:
    def __init__(self, channels=18, rate=48000, period=1024):
        self.channels, self.rate, self.period = channels, rate, period
        self.position = 0

    def read(self):
        time.sleep(self.period / self.rate)
        frames = np.arange(self.position, self.position + self.period, dtype=np.int64)[:, None]
        channels = np.arange(self.channels)[None, :]
        self.position += self.period
        return (((frames * 7919 + channels * 104729) % (2**32)) - 2**31).astype(np.int32), 0

    def close(self):
        pass
