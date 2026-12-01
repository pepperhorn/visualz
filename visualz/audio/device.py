"""Bounded ALSA probing and native capture for Bookworm Python bindings.

pyalsaaudio.PCM defaults to stereo/44.1k/S16 and can fail before getchannels()
on fixed-width mixers. Its getchannels() also scans an unbounded plugin range.
This probe never configures the stream and bounds channel tests to 256.
"""

import ctypes as C
from ctypes.util import find_library

CAPTURE = 1
NONBLOCK = 1
RW_INTERLEAVED = 3


def library():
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
        "snd_pcm_hw_params_set_access": [pointer, pointer, C.c_int],
        "snd_pcm_hw_params_set_format": [pointer, pointer, C.c_int],
        "snd_pcm_hw_params_set_channels": [pointer, pointer, C.c_uint],
        "snd_pcm_hw_params_set_rate_near": [
            pointer,
            pointer,
            C.POINTER(C.c_uint),
            C.POINTER(C.c_int),
        ],
        "snd_pcm_hw_params_set_period_size_near": [
            pointer,
            pointer,
            C.POINTER(C.c_ulong),
            C.POINTER(C.c_int),
        ],
        "snd_pcm_hw_params_set_buffer_size_near": [pointer, pointer, C.POINTER(C.c_ulong)],
        "snd_pcm_hw_params": [pointer, pointer],
        "snd_pcm_hw_params_current": [pointer, pointer],
        "snd_pcm_hw_params_get_channels": [pointer, C.POINTER(C.c_uint)],
        "snd_pcm_hw_params_get_rate": [pointer, C.POINTER(C.c_uint), C.POINTER(C.c_int)],
        "snd_pcm_hw_params_get_format": [pointer, C.POINTER(C.c_int)],
        "snd_pcm_hw_params_get_period_size": [pointer, C.POINTER(C.c_ulong), C.POINTER(C.c_int)],
        "snd_pcm_format_physical_width": [C.c_int],
        "snd_pcm_prepare": [pointer],
        "snd_pcm_readi": [pointer, pointer, C.c_ulong],
        "snd_strerror": [C.c_int],
    }
    for name, args in signatures.items():
        getattr(lib, name).argtypes = args
    lib.snd_strerror.restype = C.c_char_p
    lib.snd_pcm_readi.restype = C.c_long
    lib.snd_pcm_hw_params_free.restype = None
    return lib


def check(lib, result):
    if result < 0:
        raise OSError(lib.snd_strerror(result).decode())


def constraints(device):
    lib = library()

    handle, params = C.c_void_p(), C.c_void_p()
    check(lib, lib.snd_pcm_open(C.byref(handle), device.encode(), CAPTURE, NONBLOCK))
    try:
        check(lib, lib.snd_pcm_hw_params_malloc(C.byref(params)))
        check(lib, lib.snd_pcm_hw_params_any(handle, params))
        maximum = C.c_uint()
        check(lib, lib.snd_pcm_hw_params_get_channels_max(params, C.byref(maximum)))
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


class NativePCM:
    """Bookworm-compatible interleaved capture on one owned ALSA handle.

    No pyalsaaudio object layout or newer Python binding API is assumed.
    Applied parameters are queried on this same handle after hw_params.
    """

    def __init__(self, device, channels, rate, format, periodsize=1024):
        self.lib = lib = library()
        self.handle, params = C.c_void_p(), C.c_void_p()
        try:
            check(lib, lib.snd_pcm_open(C.byref(self.handle), device.encode(), CAPTURE, NONBLOCK))
            check(lib, lib.snd_pcm_hw_params_malloc(C.byref(params)))
            check(lib, lib.snd_pcm_hw_params_any(self.handle, params))
            check(lib, lib.snd_pcm_hw_params_set_access(self.handle, params, RW_INTERLEAVED))
            check(lib, lib.snd_pcm_hw_params_set_format(self.handle, params, format))
            check(lib, lib.snd_pcm_hw_params_set_channels(self.handle, params, channels))
            requested_rate, period = C.c_uint(rate), C.c_ulong(periodsize)
            check(
                lib,
                lib.snd_pcm_hw_params_set_rate_near(
                    self.handle, params, C.byref(requested_rate), None
                ),
            )
            check(
                lib,
                lib.snd_pcm_hw_params_set_period_size_near(
                    self.handle, params, C.byref(period), None
                ),
            )
            buffer_size = C.c_ulong(period.value * 4)
            check(
                lib,
                lib.snd_pcm_hw_params_set_buffer_size_near(
                    self.handle, params, C.byref(buffer_size)
                ),
            )
            check(lib, lib.snd_pcm_hw_params(self.handle, params))
            check(lib, lib.snd_pcm_hw_params_current(self.handle, params))
            count, applied_rate, fmt = C.c_uint(), C.c_uint(), C.c_int()
            check(lib, lib.snd_pcm_hw_params_get_channels(params, C.byref(count)))
            check(lib, lib.snd_pcm_hw_params_get_rate(params, C.byref(applied_rate), None))
            check(lib, lib.snd_pcm_hw_params_get_format(params, C.byref(fmt)))
            check(lib, lib.snd_pcm_hw_params_get_period_size(params, C.byref(period), None))
            width = lib.snd_pcm_format_physical_width(fmt.value)
            if (
                not 1 <= count.value <= 256
                or not 1 <= period.value <= 65536
                or width <= 0
                or width % 8
            ):
                raise ValueError("Unsupported native PCM dimensions/format")
            self.parameters = dict(channels=count.value, rate=applied_rate.value, format=fmt.value)
            self.period = period.value
            self.frame_bytes = count.value * (width // 8)
            self.buffer = C.create_string_buffer(self.period * self.frame_bytes)
            check(lib, lib.snd_pcm_prepare(self.handle))
        except Exception:
            self.close()
            raise
        finally:
            if params:
                lib.snd_pcm_hw_params_free(params)

    def info(self):
        return dict(self.parameters)

    def read(self):
        import errno

        frames = self.lib.snd_pcm_readi(self.handle, self.buffer, self.period)
        if frames == -errno.EAGAIN:
            return 0, b""
        if frames == -errno.EPIPE:
            check(self.lib, self.lib.snd_pcm_prepare(self.handle))
            return 0, b""
        check(self.lib, frames)
        return frames, self.buffer.raw[: frames * self.frame_bytes]

    def close(self):
        if self.handle:
            self.lib.snd_pcm_close(self.handle)
            self.handle = C.c_void_p()
