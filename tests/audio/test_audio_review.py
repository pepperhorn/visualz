from types import SimpleNamespace
import numpy as np
import pytest
from visualz.audio import open_capture, Analyser
from visualz.audio.analysis import Features
from visualz.schema import defaults
from visualz.render.control import Cycle
from visualz.state import Store


def negotiated_alsa(info):
    opened = []

    class PCM:
        def __init__(self, **kwargs):
            self.requested, self.closed = kwargs, False
            opened.append(self)

        def info(self):
            return info

        def close(self):
            self.closed = True

    alsa = SimpleNamespace(
        PCM=PCM,
        PCM_CAPTURE=1,
        PCM_NONBLOCK=1,
        PCM_FORMAT_S32_LE=10,
        PCM_FORMAT_S16_LE=2,
        PCM_FORMAT_FLOAT_LE=14,
        ALSAAudioError=OSError,
    )
    return alsa, opened


def test_negotiated_pcm_mismatch_is_used_for_decoding_and_status(tmp_path, monkeypatch):
    import sys
    from threading import Event
    from types import MappingProxyType

    actual = dict(channels=32, rate=48000, format=2)
    alsa, opened = negotiated_alsa(actual)
    original_pcm = alsa.PCM
    data = np.zeros((1024, 32), dtype="<i2")
    data[:, 30], data[:, 31] = 16000, -8000
    analysed, published = Event(), Event()
    captured = {}

    def read(self):
        return 1024, data.tobytes()

    original_pcm.read = read
    monkeypatch.setattr("visualz.audio.device.constraints", lambda device: ([32], 32))
    monkeypatch.setitem(sys.modules, "alsaaudio", alsa)
    store = Store(tmp_path)
    store.patch({"settings": {"audio": dict(device="hw:XUSB", left_channel=30, right_channel=31)}})
    worker = Analyser(store)
    monkeypatch.setattr(worker, "_enumerate", lambda alsa: None)
    original_publish = worker._publish

    def analyse(self, stereo, rate, settings, now):
        captured.update(stereo=stereo, rate=rate)
        analysed.set()
        return MappingProxyType(dict(level=0.5, beat=False, beat_sequence=0))

    def publish(**extra):
        original_publish(**extra)
        if analysed.is_set():
            published.set()

    monkeypatch.setattr(Features, "analyse", analyse)
    monkeypatch.setattr(worker, "_publish", publish)
    worker.start()
    try:
        assert published.wait(2)
        assert opened[0].requested["format"] == 10
        assert opened[0].requested["rate"] == 44100
        assert captured["rate"] == 48000
        assert captured["stereo"].shape == (1024, 2)
        np.testing.assert_allclose(captured["stereo"][0], [16000 / 32768, -8000 / 32768])
        status = store.runtime.status()["audio"]
        assert (status["capture_channels"], status["rate"], status["format"]) == (32, 48000, "<i2")
    finally:
        worker.close()
        store.close()
    assert opened[0].closed


@pytest.mark.parametrize(
    "info",
    [
        dict(channels=16, rate=48000, format=2),
        dict(channels=32, rate=48000, format=999),
        dict(channels=32, rate=0, format=10),
    ],
)
def test_unsupported_negotiated_pcm_is_closed(monkeypatch, info):
    alsa, opened = negotiated_alsa(info)
    monkeypatch.setattr("visualz.audio.device.constraints", lambda device: ([32], 32))
    with pytest.raises(ValueError):
        open_capture(alsa, "hw:test", 30, 31)
    assert len(opened) == 1
    assert opened[0].closed


def test_supported_negotiated_width_is_returned(monkeypatch):
    alsa, opened = negotiated_alsa(dict(channels=8, rate=48000, format=14))
    monkeypatch.setattr("visualz.audio.device.constraints", lambda device: ([32], 32))
    pcm, count, rate, dtype, divisor, maximum = open_capture(alsa, "hw:test", 2, 3)
    assert (count, rate, dtype, divisor) == (8, 48000, "<f4", 1.0)
    pcm.close()


def test_capture_onset_between_render_ticks_survives_false_boolean():
    features = Features()
    settings = defaults()["settings"]["audio"]
    quiet = np.zeros((1024, 2))
    first = features.analyse(quiet, 44100, settings, 0.0)
    onset = features.analyse(np.ones((1024, 2)) * 0.1, 44100, settings, 0.023)
    latest = features.analyse(quiet, 44100, settings, 0.046)
    assert onset["beat"] and not latest["beat"]
    assert latest["beat_sequence"] == 1
    for fps in (24, 30):
        cycle = Cycle()
        config = dict(enabled=True, trigger="beats", interval=1)
        assert not cycle.tick(config, 0.0, first["beat"], first["beat_sequence"])
        assert cycle.tick(config, 2 / fps, latest["beat"], latest["beat_sequence"])
        assert not cycle.tick(config, 3 / fps, latest["beat"], latest["beat_sequence"])
