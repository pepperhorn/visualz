"""Demand-driven final-output JPEGs. Low-profile/Pi capture is unqualified and off."""

import ctypes
from io import BytesIO
import logging
import sys
from queue import Empty, Full, Queue
from threading import Thread
import time

from PIL import Image

from visualz.gl import Framebuffer, api

NAME = "stage-mirror"
SIZE = (480, 270)
FPS = 2
QUALITY = 70
DEMAND_SECONDS = 10


class Readback:
    """GLES 3 downscale of the back buffer; CPU reads only the small target."""

    def __init__(self, size, output_size):
        from OpenGL import GLES3

        self.gl = GLES3
        self.target = Framebuffer(size)
        self.size = size
        self.pixels = (ctypes.c_ubyte * (size[0] * size[1] * 4))()
        # Load the entry points and warm the driver's blit path before the show loop.
        try:
            self.downscale(output_size)
            self.gl.glFinish()
        except Exception:
            self.close()
            raise
        finally:
            self.gl.glBindFramebuffer(self.gl.GL_FRAMEBUFFER, 0)

    def downscale(self, output_size):
        gl = self.gl
        try:
            gl.glBindFramebuffer(gl.GL_READ_FRAMEBUFFER, 0)
            gl.glBindFramebuffer(gl.GL_DRAW_FRAMEBUFFER, self.target.id)
            gl.glBlitFramebuffer(
                0, 0, *output_size, 0, 0, *self.size, gl.GL_COLOR_BUFFER_BIT, gl.GL_LINEAR
            )
        finally:
            gl.glBindFramebuffer(gl.GL_FRAMEBUFFER, 0)

    def read(self):
        gl = self.gl
        try:
            gl.glBindFramebuffer(gl.GL_READ_FRAMEBUFFER, self.target.id)
            gl.glReadPixels(
                0, 0, *self.size, gl.GL_RGBA, gl.GL_UNSIGNED_BYTE, self.pixels
            )
            return bytes(self.pixels)
        finally:
            gl.glBindFramebuffer(gl.GL_FRAMEBUFFER, 0)

    def close(self):
        self.target.close()


def jpeg(pixels, size):
    image = Image.frombytes("RGBA", size, pixels).transpose(Image.Transpose.FLIP_TOP_BOTTOM)
    buffer = BytesIO()
    image.convert("RGB").save(buffer, format="JPEG", quality=QUALITY)
    return buffer.getvalue()


class StageMirror:
    def __init__(self, context, runtime, *, fps=FPS, readback=None, clock=time.monotonic):
        self.context, self.runtime, self.clock = context, runtime, clock
        self.interval = 1 / min(5, max(0.1, fps))
        self.next_capture = 0
        self.seq = 0
        self.original_swap = context.swap
        self.readback = readback if readback is not None else Readback(SIZE, context.size)
        self.pending = Queue(maxsize=1)
        self.closed = False
        self.failure = None
        self.demand = runtime.track_image_demand(NAME, DEMAND_SECONDS)
        try:
            self.worker = Thread(target=self._encode, name="stage-mirror", daemon=True)
            self.worker.start()
        except Exception as exc:
            self.close()
            runtime.publish_status("stage", {"mirror_error": f"Encoder worker startup failed: {exc}"})
            raise
        context.swap = self.swap

    def swap(self, **kwargs):
        now = self.clock()
        if now >= self.demand.expires_at or now < self.next_capture:
            return self.original_swap(**kwargs)
        self.next_capture = now + self.interval
        started = time.perf_counter()
        captured_at = time.time()
        try:
            self.readback.downscale(self.context.size)
        except Exception:
            self._capture_failed()
            result = self.original_swap(**kwargs)
            self._offer(None)
            return result
        downscale_ms = (time.perf_counter() - started) * 1000
        result = self.original_swap(**kwargs)
        if self.closed:
            return result
        started = time.perf_counter()
        try:
            pixels = self.readback.read()
            readback_ms = (time.perf_counter() - started) * 1000
            self.seq += 1
            metadata = dict(
                width=SIZE[0], height=SIZE[1], seq=self.seq,
                captured_at=captured_at, captured_monotonic=time.monotonic(),
                capture_ms=downscale_ms + readback_ms,
                downscale_ms=downscale_ms, readback_ms=readback_ms,
            )
            self._offer((pixels, metadata))
        except Exception:
            self._capture_failed()
            self._offer(None)
        return result

    def _capture_failed(self):
        # Disable until restart; do not join the encoder or take Runtime's lock here.
        self.failure = sys.exc_info()
        self._disable()

    def _disable(self):
        self.closed = self.demand.retiring = True
        self.demand.expires_at = float("-inf")
        self.context.swap = self.original_swap

    def _offer(self, frame):
        try:
            self.pending.put_nowait(frame)
        except Full:
            try:
                self.pending.get_nowait()
            except Empty:
                pass
            self.pending.put_nowait(frame)

    def _encode(self):
        try:
            while True:
                frame = self.pending.get()
                if frame is None:
                    return
                pixels, metadata = frame
                try:
                    content = jpeg(pixels, SIZE)
                    if not self.closed:
                        self.runtime.publish_image(
                            NAME, content, "image/jpeg", metadata, generation=self.demand
                        )
                except Exception:
                    logging.exception("Stage mirror JPEG encoding failed")
        finally:
            self.runtime.close_image(NAME, self.demand)
            if self.failure is not None:
                logging.error("Stage mirror disabled after capture failure", exc_info=self.failure)
                self.failure = None

    def close(self):
        self._disable()
        self._offer(None)
        # Serialize explicit teardown with publication; failure disablement never waits here.
        self.runtime.close_image(NAME, self.demand)
        if self.readback is not None:
            self.readback.close()
            self.readback = None


def supported(profile):
    if profile != "high":
        return False
    gl = api()
    version = ctypes.cast(gl.glGetString(gl.GL_VERSION), ctypes.c_char_p).value or b""
    return version.startswith(b"OpenGL ES 3.")


def attach(context, runtime, profile):
    if not callable(getattr(context, "swap", None)):
        return None
    try:
        return StageMirror(context, runtime) if supported(profile) else None
    except Exception:
        logging.exception("Stage mirror unavailable; continuing without preview")
        return None
