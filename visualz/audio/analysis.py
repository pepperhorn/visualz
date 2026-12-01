"""NumPy-only stereo features; no device or GL dependencies."""

from types import MappingProxyType
import numpy as np


def neutral(sequence=0):
    return MappingProxyType(
        dict(
            level=0.0,
            bass=0.0,
            mid=0.0,
            treble=0.0,
            beat=False,
            beat_sequence=sequence,
            left=0.0,
            right=0.0,
            spectrum=(0.0,) * 64,
            waveform_left=(0.0,) * 256,
            waveform_right=(0.0,) * 256,
        )
    )


class Features:
    def __init__(self, sequence=0):
        self.sequence = sequence
        self.envelope = 0.02
        self.previous = 0.0
        self.last_beat = -1.0
        self.smoothed = np.zeros(6)

    def analyse(self, stereo, rate, settings, now):
        samples = np.asarray(stereo, dtype=float) * settings["gain"]
        samples = np.nan_to_num(samples)
        rms = np.sqrt(np.mean(samples**2, axis=0))
        # Channel energy avoids cancellation of opposite-phase stereo feeds.
        spectra = abs(np.fft.rfft(samples * np.hanning(len(samples))[:, None], axis=0))
        spectrum = np.sqrt(np.mean(spectra**2, axis=1)) / max(1, len(samples) / 2)
        frequencies = np.fft.rfftfreq(len(samples), 1 / rate)
        bands = [
            np.sqrt(np.sum(spectrum[(frequencies >= lo) & (frequencies < hi)] ** 2))
            for lo, hi in ((20, 250), (250, 4000), (4000, rate / 2 + 1))
        ]
        level = float(np.sqrt(np.mean(rms**2)))
        self.envelope = max(level, self.envelope * 0.995, 0.0001)
        scale = settings["sensitivity"] / self.envelope
        raw = np.clip(np.array([level, *bands, *rms]) * scale, 0, 1)
        smoothing = min(settings["smoothing"], 0.995)
        self.smoothed = smoothing * self.smoothed + (1 - smoothing) * raw
        beat = bool(level > max(0.0001, self.previous * 1.5) and now - self.last_beat > 0.18)
        self.previous = 0.9 * self.previous + 0.1 * level
        if beat:
            self.last_beat = now
            self.sequence += 1
        result = dict(
            zip(("level", "bass", "mid", "treble", "left", "right"), map(float, self.smoothed))
        )
        result["beat"] = beat
        result["beat_sequence"] = self.sequence
        bins = np.geomspace(1, max(2, len(spectrum) - 1), 65).astype(int)
        result["spectrum"] = tuple(
            float(np.clip(np.max(spectrum[a : max(a + 1, b)]) * scale, 0, 1))
            for a, b in zip(bins, bins[1:])
        )
        for index, name in enumerate(("waveform_left", "waveform_right")):
            wave = np.interp(
                np.linspace(0, len(samples) - 1, 256), np.arange(len(samples)), samples[:, index]
            )
            result[name] = tuple(np.clip(wave * scale, -1, 1))
        return MappingProxyType(result)
