import time
from PIL import Image
import pytest
from visualz.camera import Worker
from visualz.state import Store


def picture_set():
    return dict(
        id="crowd",
        name="Crowd",
        items=[],
        order="sequential",
        fit="fill",
        transition="flow-warp",
        trigger="seconds",
        interval=30,
        amount=0.5,
        camera=dict(
            enabled=False,
            device=None,
            interval=5,
            keep_count=2,
            save=False,
            mirror=False,
            rotation=0,
            brightness=0,
        ),
    )


def wait_for(predicate):
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.01)
    pytest.fail("worker did not finish")


def test_camera_queue_retention_memory_disk_and_delete(tmp_path, monkeypatch):
    store = Store(tmp_path)
    ps = picture_set()
    store.patch({"picture_sets": {"crowd": ps}})
    worker = Worker(store)
    monkeypatch.setattr("visualz.camera.discover_devices", lambda: [])
    monkeypatch.setattr(worker, "_capture", lambda config: Image.new("RGB", (32, 24), "red"))
    worker.start()
    try:
        for expected in (1, 2):
            worker.snap("crowd")
            wait_for(lambda: len(worker.photos("crowd")) == expected)
        first = worker.photos("crowd")[0][0]
        worker.snap("crowd")
        wait_for(lambda: worker.photos("crowd")[0][0] != first)
        assert not (tmp_path / "camera").exists()
        assert worker.latest("crowd").size == (32, 24)
        store.patch({"picture_sets": {"crowd": {"camera": {"save": True}}}})
        worker.snap("crowd")
        wait_for(lambda: len(list((tmp_path / "camera" / "crowd").glob("*.jpg"))) == 1)
        worker.clear("crowd")
        wait_for(lambda: not worker.photos("crowd"))
        assert not list((tmp_path / "camera" / "crowd").glob("*.jpg"))
        assert store.runtime.status()["camera"]["latest"] is None
    finally:
        worker.close()
        store.close()
    assert not worker._thread.is_alive()


def test_missing_camera_does_not_stop_worker(tmp_path, monkeypatch):
    store = Store(tmp_path)
    store.patch({"picture_sets": {"crowd": picture_set()}})
    monkeypatch.setattr("visualz.camera.discover_devices", lambda: [])
    worker = Worker(store)
    worker.start()
    try:
        worker.snap("crowd")
        wait_for(lambda: store.runtime.status()["camera"].get("error"))
        assert worker.latest("crowd") is None
        assert worker._thread.is_alive()
        assert not store.runtime.status()["camera"]["present"]
    finally:
        worker.close()
        store.close()


def test_capture_controls_and_saved_photo_restore(tmp_path, monkeypatch):
    from io import BytesIO
    from types import SimpleNamespace

    content = BytesIO()
    Image.new("RGB", (40, 20), "white").save(content, "JPEG")
    monkeypatch.setattr(
        "visualz.camera.subprocess.run",
        lambda *args, **kwargs: SimpleNamespace(returncode=0, stdout=content.getvalue()),
    )
    store = Store(tmp_path)
    worker = Worker(store)
    config = dict(
        picture_set()["camera"],
        device="/dev/video-test",
        mirror=True,
        rotation=90,
        brightness=-0.5,
        save=True,
    )
    try:
        image = worker._capture(config)
        assert image.size == (20, 40)
        assert 120 <= image.getpixel((10, 10))[0] <= 130
        worker._take("crowd", config)
        restored = Worker(store)
        restored._restore("crowd", config)
        assert restored.latest("crowd").size == (20, 40)
        restored._delete("crowd")
        assert not list((tmp_path / "camera" / "crowd").glob("*.jpg"))
    finally:
        store.close()
