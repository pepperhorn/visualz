"""Query ALSA constraints before pyalsaaudio configures a PCM stream.

pyalsaaudio.PCM defaults to stereo/44.1k/S16 and can fail before getchannels()
on fixed-width mixers. Its getchannels() also scans an unbounded plugin range.
This probe never configures the stream and bounds channel tests to 256.
"""

import ctypes as C
from ctypes.util import find_library


def constraints(device):
    lib = C.CDLL(find_library("asound"))
    pointer = C.c_void_p
    signatures = {
        "snd_pcm_open": [C.POINTER(pointer), C.c_char_p, C.c_int, C.c_int],
        "snd_pcm_close": [pointer],
        "snd_pcm_hw_params_malloc": [C.POINTER(pointer)],
        "snd_pcm_hw_params_free": [pointer],
        "snd_pcm_hw_params_any": [pointer, pointer],
        "snd_pcm_hw_params_test_channels": [pointer, pointer, C.c_uint],
        "snd_pcm_hw_params_get_channels_max": [pointer, C.POINTER(C.c_uint)],
        "snd_strerror": [C.c_int],
    }
    for name, args in signatures.items():
        getattr(lib, name).argtypes = args
    lib.snd_strerror.restype = C.c_char_p

    def check(result):
        if result < 0:
            raise ValueError(lib.snd_strerror(result).decode())

    handle, params = pointer(), pointer()
    check(lib.snd_pcm_open(C.byref(handle), device.encode(), 1, 1))
    try:
        check(lib.snd_pcm_hw_params_malloc(C.byref(params)))
        check(lib.snd_pcm_hw_params_any(handle, params))
        maximum = C.c_uint()
        check(lib.snd_pcm_hw_params_get_channels_max(params, C.byref(maximum)))
        channels = [
            n
            for n in range(1, min(256, maximum.value) + 1)
            if lib.snd_pcm_hw_params_test_channels(handle, params, n) == 0
        ]
        return channels, maximum.value if maximum.value <= 256 else None
    finally:
        if params:
            lib.snd_pcm_hw_params_free(params)
        lib.snd_pcm_close(handle)


def candidates(alsa, device, left, right):
    channels, maximum = constraints(device)
    required = max(left, right) + 1
    # A mono interface supplies both sides from channel zero at default indices.
    if channels == [1] and left == 0 and right == 1:
        required = 1
    for count in channels:
        if count < required:
            continue
        for rate in (44100, 48000, 32000, 96000):
            for fmt, dtype, divisor in (
                (alsa.PCM_FORMAT_S32_LE, "<i4", 2147483648.0),
                (alsa.PCM_FORMAT_S16_LE, "<i2", 32768.0),
                (alsa.PCM_FORMAT_FLOAT_LE, "<f4", 1.0),
            ):
                yield count, rate, fmt, dtype, divisor, maximum
