import time
from types import SimpleNamespace
import numpy as np
import pytest
from visualz.audio import Analyser, open_capture
from visualz.audio.analysis import Features, neutral
from visualz.audio.device import constraints
from visualz.schema import defaults
from visualz.state import Store


@pytest.mark.parametrize("frequency,band", [(80, "bass"), (900, "mid"), (8000, "treble")])
def test_bands_gain_stereo_and_silence(frequency, band):
    rate = 44100
    sine = 0.1 * np.sin(2 * np.pi * frequency * np.arange(4096) / rate)
    settings = dict(defaults()["settings"]["audio"], smoothing=0.0)
    frame = Features().analyse(np.column_stack((sine, -sine * 0.1)), rate, settings, 1.0)
    assert frame[band] > 0.8
    assert frame["left"] > frame["right"] * 5
    assert max(frame["spectrum"]) > 0.1
    assert len(frame["waveform_left"]) == 256
    assert frame["waveform_left"] != frame["waveform_right"]
    with pytest.raises(TypeError):
        frame["level"] = 0
    silence = Features().analyse(np.zeros((4096, 2)), rate, settings, 2.0)
    assert silence["level"] == 0
    assert not silence["beat"]


def test_auto_gain_quiet_loud_and_repeated_onsets():
    settings = dict(defaults()["settings"]["audio"], smoothing=0.2)
    wave = np.sin(np.arange(1024) * 0.1)
    frames = []
    for gain in (0.002, 0.2):
        analysis = Features()
        for n in range(1000):
            frame = analysis.analyse(
                np.column_stack((wave, wave)) * gain, 44100, settings, n * 0.02
            )
        frames.append(frame)
    assert abs(frames[0]["level"] - frames[1]["level"]) < 0.2
    analysis = Features()
    onsets = []
    for n in range(100):
        frame = analysis.analyse(
            np.column_stack((wave, wave)) * (0.2 if n % 25 < 2 else 0), 44100, settings, n * 0.02
        )
        if frame["beat"]:
            onsets.append(n)
    assert len(onsets) == 4


def test_x32_negotiation_configures_32_channels_before_open(monkeypatch):
    calls = []

    class Error(Exception):
        pass

    def pcm(**kwargs):
        calls.append(kwargs)
        if (kwargs["channels"], kwargs["rate"], kwargs["format"]) != (32, 44100, 10):
            raise Error("Unsupported hardware parameters")
        return SimpleNamespace(
            info=lambda: dict(
                channels=kwargs["channels"], rate=kwargs["rate"], format=kwargs["format"]
            ),
            close=lambda: None,
        )

    pcm.info = True
    alsa = SimpleNamespace(
        PCM=pcm,
        PCM_CAPTURE=1,
        PCM_NONBLOCK=1,
        PCM_FORMAT_S32_LE=10,
        PCM_FORMAT_S16_LE=2,
        PCM_FORMAT_FLOAT_LE=14,
        ALSAAudioError=Error,
    )
    monkeypatch.setattr("visualz.audio.device.constraints", lambda device: ([32], 32))
    result = open_capture(alsa, "hw:CARD=XUSB,DEV=0", 30, 31)
    assert result[1:] == (32, 44100, "<i4", 2147483648.0, 32)
    assert calls[0]["device"] == "hw:CARD=XUSB,DEV=0"
    assert calls[0]["channels"] == 32
    monkeypatch.setattr("visualz.audio.device.constraints", lambda device: ([1], 1))

    def mono(**kwargs):
        assert kwargs["channels"] == 1
        return SimpleNamespace(
            info=lambda: dict(
                channels=kwargs["channels"], rate=kwargs["rate"], format=kwargs["format"]
            ),
            close=lambda: None,
        )

    mono.info = True
    alsa.PCM = mono
    assert open_capture(alsa, "mono", 0, 1)[1] == 1


def test_real_alsa_plugin_constraints_are_bounded():
    channels, maximum = constraints("null")
    assert channels[:2] == [1, 2]
    assert maximum is None


def test_worker_missing_device_and_refresh_are_nonblocking(tmp_path, monkeypatch):
    store = Store(tmp_path)
    analyser = Analyser(store)
    monkeypatch.setattr(analyser, "_enumerate", lambda alsa: None)
    analyser.start()
    try:
        assert analyser.snapshot() == neutral()
        assert analyser.refresh_devices() == {"queued": True}
        store.patch({"settings": {"audio": {"device": "does-not-exist"}}})
        deadline = time.monotonic() + 2
        while not store.runtime.status()["audio"].get("error") and time.monotonic() < deadline:
            time.sleep(0.01)
        assert store.runtime.status()["audio"]["error"]
        assert analyser.snapshot() == neutral()
    finally:
        analyser.close()
        store.close()
    assert not analyser._thread.is_alive()


def test_32_channel_worker_selects_stereo_and_recovers_after_unplug(tmp_path, monkeypatch):
    from threading import Event
    import sys

    unplug = Event()
    rate = 44100
    wave = np.sin(2 * np.pi * 100 * np.arange(1024) / rate)
    samples = np.zeros((1024, 32), dtype="<i4")
    samples[:, 30] = wave * 200_000_000
    samples[:, 31] = -wave * 100_000_000

    class PCM:
        def read(self):
            if unplug.is_set():
                raise OSError("USB unplugged")
            return 1024, samples.tobytes()

        def close(self):
            pass

    pcm = PCM()
    monkeypatch.setitem(sys.modules, "alsaaudio", SimpleNamespace())
    monkeypatch.setattr(
        "visualz.audio.open_capture", lambda *args: (pcm, 32, rate, "<i4", 2147483648.0, 32)
    )
    store = Store(tmp_path)
    store.patch(
        {
            "settings": {
                "audio": dict(device="hw:XUSB", left_channel=30, right_channel=31, smoothing=0)
            }
        }
    )
    worker = Analyser(store)
    monkeypatch.setattr(worker, "_enumerate", lambda alsa: None)
    worker.start()
    try:
        deadline = time.monotonic() + 2
        while worker.snapshot()["level"] == 0 and time.monotonic() < deadline:
            time.sleep(0.01)
        frame = worker.snapshot()
        assert frame["left"] > frame["right"] > 0
        assert frame["bass"] > frame["treble"]
        assert frame["waveform_left"] != frame["waveform_right"]
        unplug.set()
        deadline = time.monotonic() + 2
        while not store.runtime.status()["audio"].get("error") and time.monotonic() < deadline:
            time.sleep(0.01)
        assert worker.snapshot()["level"] == 0
        assert not worker.snapshot()["beat"]
        unplug.clear()
        deadline = time.monotonic() + 3
        while worker.snapshot()["level"] == 0 and time.monotonic() < deadline:
            time.sleep(0.01)
        assert worker.snapshot()["level"] > 0
    finally:
        worker.close()
        store.close()
