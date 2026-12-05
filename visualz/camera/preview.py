"""Demand-driven camera JPEGs, independent of capture and renderer readers."""

from io import BytesIO
import logging
from threading import Event, Thread
import time

from PIL import Image

NAME = "camera-preview"


class CameraPreview:
    def __init__(self, runtime, capture):
        self.runtime, self.capture = runtime, capture
        self.demand = runtime.track_image_demand(NAME, within=1)
        self.stop = Event()
        self.worker = Thread(target=self._run, name=NAME, daemon=True)
        self.worker.start()

    def _run(self):
        while not self.stop.wait(1 / 3):
            if time.monotonic() >= self.demand.expires_at:
                continue
            try:
                frame = self.capture.preview_snapshot()
                if frame is None:
                    self.runtime.publish_image(NAME, None, generation=self.demand)
                    continue
                image, seq, captured = frame
                image.thumbnail((480, 270), Image.Resampling.BILINEAR)
                buffer = BytesIO()
                image.save(buffer, format="JPEG", quality=70)
                self.runtime.publish_image(NAME, buffer.getvalue(), metadata={
                    "seq": seq, "captured_monotonic": captured,
                    "width": image.width, "height": image.height,
                }, generation=self.demand)
            except Exception:
                logging.exception("Camera preview failed")
                self.runtime.publish_image(NAME, None, generation=self.demand)

    def close(self):
        self.runtime.close_image(NAME, self.demand)
        self.stop.set()
        self.worker.join()
