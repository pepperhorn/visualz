"""Demand-driven final-output JPEGs. Low-profile/Pi capture is unqualified and off."""

import ctypes
from io import BytesIO
import logging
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
            self._downscale(output_size)
            self.gl.glFinish()
        except Exception:
            self.close()
            raise
        finally:
            self.gl.glBindFramebuffer(self.gl.GL_FRAMEBUFFER, 0)

    def _downscale(self, output_size):
        gl = self.gl
        gl.glBindFramebuffer(gl.GL_READ_FRAMEBUFFER, 0)
        gl.glBindFramebuffer(gl.GL_DRAW_FRAMEBUFFER, self.target.id)
        gl.glBlitFramebuffer(
            0, 0, *output_size, 0, 0, *self.size, gl.GL_COLOR_BUFFER_BIT, gl.GL_LINEAR
        )

    def capture(self, output_size):
        gl = self.gl
        try:
            self._downscale(output_size)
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
        self.readback = readback if readback is not None else Readback(SIZE, context.size)
        self.pending = Queue(maxsize=1)
        self.closed = False
        self.original_swap = context.swap
        runtime.track_image_demand(NAME)
        context.swap = self.swap
        self.worker = Thread(target=self._encode, name="stage-mirror", daemon=True)
        self.worker.start()

    def swap(self):
        self.capture()
        self.original_swap()

    def capture(self):
        now = self.clock()
        if self.closed or now < self.next_capture or not self.runtime.image_demanded(
            NAME, DEMAND_SECONDS
        ):
            return
        self.next_capture = now + self.interval
        started = time.perf_counter()
        try:
            pixels = self.readback.capture(self.context.size)
            self.seq += 1
            metadata = dict(
                width=SIZE[0], height=SIZE[1], seq=self.seq,
                captured_at=time.time(), capture_ms=(time.perf_counter() - started) * 1000,
            )
            self._offer((pixels, metadata))
        except Exception:
            # A preview failure must not terminate the show or retry every frame.
            logging.exception("Stage mirror disabled after capture failure")
            self.close()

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
        while True:
            frame = self.pending.get()
            if frame is None:
                return
            pixels, metadata = frame
            try:
                content = jpeg(pixels, SIZE)
                if not self.closed:
                    self.runtime.publish_image(NAME, content, "image/jpeg", metadata)
            except Exception:
                logging.exception("Stage mirror JPEG encoding failed")

    def close(self):
        self.closed = True
        self.context.swap = self.original_swap
        self._offer(None)
        if self.worker is not None:
            self.worker.join(timeout=1)
        if self.readback is not None:
            self.readback.close()
            self.readback = None
        self.runtime.publish_image(NAME, None)


def supported(profile):
    if profile != "high":
        return False
    gl = api()
    version = ctypes.cast(gl.glGetString(gl.GL_VERSION), ctypes.c_char_p).value or b""
    return version.startswith(b"OpenGL ES 3.")


def attach(context, runtime, profile):
    try:
        return StageMirror(context, runtime) if supported(profile) else None
    except Exception:
        logging.exception("Stage mirror unavailable; continuing without preview")
        return None
