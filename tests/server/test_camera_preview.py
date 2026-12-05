"""The named image route renews bounded, off-thread camera preview demand."""

import asyncio
from io import BytesIO
from threading import get_ident
import time
from types import SimpleNamespace

from aiohttp.test_utils import TestClient, TestServer
from PIL import Image

from visualz.camera.preview import CameraPreview, NAME
from visualz.server import create_app
from visualz.state import Store


class Capture:
    def __init__(self):
        self.calls = []
        self.empty = False

    def preview_snapshot(self):
        self.calls.append(get_ident())
        if not self.empty:
            return Image.new("RGB", (640, 360)), len(self.calls), time.monotonic()


async def test_route_demand_encoding_and_retirement(tmp_path):
    store = Store(tmp_path)
    capture = Capture()
    preview = CameraPreview(store.runtime, capture)
    try:
        async with TestClient(TestServer(create_app(store))) as client:
            await asyncio.sleep(0.4)
            assert not capture.calls
            first = await client.get(f"/api/stage/image/{NAME}")
            assert first.status == 404
            await asyncio.sleep(0.4)
            response = await client.get(f"/api/stage/image/{NAME}")
            assert response.status == 200
            assert response.content_type == "image/jpeg"
            assert response.headers["Cache-Control"] == "no-store"
            assert int(response.headers["X-Frame-Seq"]) > 0
            assert Image.open(BytesIO(await response.read())).size == (480, 270)
            assert all(thread != get_ident() for thread in capture.calls)
            await asyncio.sleep(1.5)
            calls = len(capture.calls)
            await asyncio.sleep(0.5)
            assert len(capture.calls) == calls
            capture.empty = True
            await client.get(f"/api/stage/image/{NAME}")
            await asyncio.sleep(0.4)
            assert (await client.get(f"/api/stage/image/{NAME}")).status == 404
    finally:
        preview.close()
        assert store.runtime.image_snapshot(NAME) is None
        assert not preview.worker.is_alive()
        store.close()


async def test_app_registers_and_closes_preview(tmp_path):
    store = Store(tmp_path)
    capture = Capture()
    control = SimpleNamespace(capture=capture, recorder_disconnected=lambda: None)
    try:
        async with TestClient(TestServer(create_app(store, camera_control=control))) as client:
            assert (await client.get(f"/api/stage/image/{NAME}")).status == 404
            await asyncio.sleep(0.5)
            assert (await client.get(f"/api/stage/image/{NAME}")).status == 200
        assert store.runtime.image_snapshot(NAME) is None
    finally:
        store.close()
