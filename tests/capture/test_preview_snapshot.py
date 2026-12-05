"""Preview copies do not consume the renderer's latest frame."""

from threading import Lock
import time

from PIL import Image

from visualz.capture import Service


def test_preview_is_independent_and_never_holds_lock_during_copy():
    capture = Service.__new__(Service)
    capture._lock = Lock()
    capture._frame = Image.new("RGB", (640, 360), "red")
    capture._frames = 7
    capture._frame_time = time.monotonic()
    capture._last_read = 2
    capture._last_read_time = None
    copy = capture._frame.copy

    def unlocked_copy():
        assert not capture._lock.locked()
        return copy()

    capture._frame.copy = unlocked_copy
    image, seq, captured = capture.preview_snapshot()
    assert image.size == (640, 360) and seq == 7
    assert captured == capture._frame_time
    assert capture._last_read == 2 and capture._last_read_time is None
    assert capture.latest_frame() is not None
    assert capture._last_read == 7
    capture._lock.acquire()
    try:
        assert capture.preview_snapshot() is None
    finally:
        capture._lock.release()
    capture._frame_time -= 3
    assert capture.preview_snapshot() is None
    capture._frame = None
    assert capture.preview_snapshot() is None
