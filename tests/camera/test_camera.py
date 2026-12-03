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
        "visualz.camera.Worker._grab",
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


@pytest.mark.parametrize("service_alias", [False, True])
@pytest.mark.parametrize("managed_device", [None, "", "/dev/video-owned"])
def test_running_worker_skips_owned_device_and_preserves_other_camera(
    tmp_path, monkeypatch, managed_device, service_alias
):
    from io import BytesIO
    from pathlib import Path
    import os
    import struct
    from types import SimpleNamespace

    owned, other = str(tmp_path / "video-owned"), str(tmp_path / "video-other")
    Path(owned).touch()
    Path(other).touch()
    alias = tmp_path / "camera-by-id"
    alias.symlink_to(owned)
    if managed_device == "/dev/video-owned":
        managed_device = owned
    opened, grabbed = [], []
    original_open, original_glob = os.open, Path.glob

    def device_open(path, flags, *args, **kwargs):
        if str(path) in {owned, other}:
            opened.append(str(path))
            return original_open("/dev/null", flags)
        return original_open(path, flags, *args, **kwargs)

    def glob(path, pattern):
        if path == Path("/dev") and pattern == "video*":
            return iter([Path(owned), Path(other)])
        return original_glob(path, pattern)

    def ioctl(fd, code, capability):
        capability[:8] = b"uvcvideo"
        capability[16:21] = b"Other"
        struct.pack_into("II", capability, 84, 1, 0)

    class Capture:
        device = str(alias) if service_alias else owned

        def devices(self):
            return [dict(id=self.device, name="Managed camera")]

        def snapshot(self):
            return Image.new("RGB", (32, 24), "blue")

    content = BytesIO()
    Image.new("RGB", (40, 20), "white").save(content, "JPEG")

    def grab(command):
        grabbed.append(command[command.index("-i") + 1])
        return SimpleNamespace(returncode=0, stdout=content.getvalue())

    monkeypatch.setattr(os, "open", device_open)
    monkeypatch.setattr(Path, "glob", glob)
    monkeypatch.setattr("visualz.camera.fcntl.ioctl", ioctl)
    store = Store(tmp_path)
    managed, unmanaged = picture_set(), picture_set()
    managed["camera"]["device"] = managed_device
    unmanaged["id"] = "other"
    unmanaged["camera"]["device"] = other
    store.patch({"picture_sets": {"crowd": managed, "other": unmanaged}})
    worker = Worker(store, capture_service=Capture())
    monkeypatch.setattr(worker, "_grab", grab)
    worker.start()
    try:
        worker.snap("crowd")
        worker.snap("other")
        wait_for(lambda: worker.latest("crowd") is not None and worker.latest("other") is not None)
        assert owned not in opened
        assert other in opened
        assert grabbed == [other]
        assert worker.latest("crowd").size == (32, 24)
        assert worker.latest("other").size == (40, 20)
        assert worker.devices()[0] == dict(id=Capture.device, name="Managed camera")
    finally:
        worker.close()
        store.close()
