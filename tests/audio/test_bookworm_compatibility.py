"""Set VISUALZ_BOOKWORM_ALSA_DIR to an extracted Bookworm dist-packages directory.

The same executable test runs against the installed binding by default. The
native adapter's real libasound path is always exercised, without USB hardware.
"""

import os
from pathlib import Path
import subprocess
import sys
import alsaaudio
import pytest
from visualz.audio.device import NativePCM


@pytest.mark.parametrize(
    "fmt,bytes_per_sample",
    [
        (alsaaudio.PCM_FORMAT_S32_LE, 4),
        (alsaaudio.PCM_FORMAT_S16_LE, 2),
        (alsaaudio.PCM_FORMAT_FLOAT_LE, 4),
    ],
)
def test_native_applied_configuration_and_read(fmt, bytes_per_sample):
    pcm = NativePCM("null", 32, 48000, fmt)
    try:
        assert pcm.info() == dict(channels=32, rate=48000, format=fmt)
        frames, data = pcm.read()
        assert frames == 1024
        assert len(data) == frames * 32 * bytes_per_sample
    finally:
        pcm.close()
        pcm.close()


def test_packaged_binding_capture_subprocess():
    directory = os.environ.get("VISUALZ_BOOKWORM_ALSA_DIR")
    if directory:
        assert Path(directory).is_dir(), "Bookworm test directory is missing"
    script = """
import sys
if sys.argv[1]:
    sys.path.insert(0, sys.argv[1])
import alsaaudio
from visualz.audio import open_capture
from visualz.audio.device import NativePCM
if sys.argv[1]:
    assert not hasattr(alsaaudio.PCM, 'info')
    assert '0.8.4' in next(__import__('pathlib').Path(sys.argv[1]).glob('pyalsaaudio-*.egg-info/PKG-INFO')).read_text()
    try:
        alsaaudio.PCM(type=alsaaudio.PCM_CAPTURE, mode=alsaaudio.PCM_NONBLOCK,
            device='null', channels=32, rate=48000, format=alsaaudio.PCM_FORMAT_S32_LE,
            periodsize=1024)
    except TypeError:
        pass
    else:
        raise AssertionError('The packaged constructor did not reproduce the compatibility failure')
for left, right in ((0, 1), (30, 31)):
    pcm, count, rate, dtype, divisor, maximum = open_capture(alsaaudio, 'null', left, right)
    try:
        if sys.argv[1]:
            assert isinstance(pcm, NativePCM)
        actual = pcm.info()
        assert count == actual['channels'] == max(left, right) + 1
        assert rate == actual['rate'] == 44100
        assert actual['format'] == alsaaudio.PCM_FORMAT_S32_LE
        assert dtype == '<i4'
        frames, data = pcm.read()
        assert frames == 1024 and len(data) == frames * count * 4
    finally:
        pcm.close()
print('capture verified:', alsaaudio.__file__)
"""
    result = subprocess.run(
        [sys.executable, "-c", script, directory or ""], capture_output=True, text=True, timeout=10
    )
    assert result.returncode == 0, result.stdout + result.stderr
