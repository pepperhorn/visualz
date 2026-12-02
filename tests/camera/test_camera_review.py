from threading import Event
import asyncio
from contextlib import contextmanager
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile
import pytest
import subprocess
import sys
from PIL import Image
from visualz.camera import Worker, image_key
from visualz.state import Store


def picture_set(set_id, enabled=False):
    return dict(
        id=set_id,
        name="Room",
        items=[],
        order="sequential",
        fit="fill",
        transition="flow-warp",
        trigger="seconds",
        interval=30,
        amount=0.5,
        camera=dict(
            enabled=enabled,
            device="/dev/fake",
            interval=5,
            keep_count=2,
            save=False,
            mirror=False,
            rotation=0,
            brightness=0,
        ),
    )


def test_long_set_id_snap_and_clear_and_job_errors_do_not_kill_worker(tmp_path, monkeypatch):
    store = Store(tmp_path)
    long_id = "x" * 100
    store.patch({"picture_sets": {long_id: picture_set(long_id), "bad": picture_set("bad")}})
    worker = Worker(store)
    monkeypatch.setattr("visualz.camera.discover_devices", lambda: [])
    monkeypatch.setattr(worker, "_capture", lambda config: Image.new("RGB", (32, 24), "red"))
    snapped, cleared, restore_error, delete_error = Event(), Event(), Event(), Event()
    original_restore, original_delete = worker._restore, worker._delete
    original_job = worker._job

    def restore(set_id, config):
        if set_id == "bad":
            raise OSError("restore permission denied")
        original_restore(set_id, config)

    def delete(set_id):
        if set_id == "bad":
            raise OSError("delete permission denied")
        original_delete(set_id)

    def job(function, *args):
        original_job(function, *args)
        if function == worker._take:
            snapped.set()
        if function == worker._restore and args[0] == "bad":
            restore_error.set()
        if function == worker._delete:
            (delete_error if args[0] == "bad" else cleared).set()

    monkeypatch.setattr(worker, "_restore", restore)
    monkeypatch.setattr(worker, "_delete", delete)
    monkeypatch.setattr(worker, "_job", job)
    worker.start()
    try:
        assert restore_error.wait(2)
        worker.clear("bad")
        assert delete_error.wait(2)
        assert worker._thread.is_alive()
        worker.snap(long_id)
        assert snapped.wait(2)
        assert worker.latest(long_id) is not None
        assert len(image_key(long_id)) <= 100
        assert store.runtime.status()["camera"]["latest"] == image_key(long_id)
        worker.clear(long_id)
        assert cleared.wait(2)
        assert worker.latest(long_id) is None
        assert worker._thread.is_alive()
    finally:
        worker.close()
        store.close()


def test_shutdown_reaps_active_camera_process_and_skips_other_due_sets(tmp_path, monkeypatch):
    store = Store(tmp_path)
    store.patch({"picture_sets": {key: picture_set(key, True) for key in ("a", "b", "c")}})
    worker = Worker(store)
    monkeypatch.setattr("visualz.camera.discover_devices", lambda: [])
    real_popen = subprocess.Popen
    spawned, processes = Event(), []

    def popen(command, **kwargs):
        process = real_popen([sys.executable, "-c", "import time; time.sleep(60)"], **kwargs)
        processes.append(process)
        spawned.set()
        return process

    monkeypatch.setattr("visualz.camera.subprocess.Popen", popen)
    worker.start()
    try:
        assert spawned.wait(2)
        worker.close()
        assert not worker._thread.is_alive()
        assert len(processes) == 1
        assert processes[0].poll() is not None
        assert all(not worker.photos(key) for key in ("a", "b", "c"))
    finally:
        worker.close()
        store.close()


async def test_backup_excludes_camera_photo_until_atomic_publication(api, monkeypatch):

    client, store = api
    ps = picture_set("crowd")
    ps["camera"]["save"] = True
    store.patch({"picture_sets": {"crowd": ps}})
    worker = Worker(store)
    monkeypatch.setattr(worker, "_capture", lambda config: Image.new("RGB", (32, 24), "red"))
    entered, release = Event(), Event()
    original_open = Path.open
    temporary_paths = []

    class PausedWriter:
        def __init__(self, file):
            self.file = file

        def __getattr__(self, name):
            return getattr(self.file, name)

        def write(self, content):
            split = len(content) // 2
            self.file.write(content[:split])
            self.file.flush()
            entered.set()
            assert release.wait(5)
            return split + self.file.write(content[split:])

    @contextmanager
    def paused_file(path, *args, **kwargs):
        with original_open(path, *args, **kwargs) as file:
            yield PausedWriter(file)

    def open_file(path, *args, **kwargs):
        if path.suffix == ".tmp" and args == ("xb",):
            temporary_paths.append(path)
            return paused_file(path, *args, **kwargs)
        return original_open(path, *args, **kwargs)

    monkeypatch.setattr(Path, "open", open_file)
    task = asyncio.create_task(asyncio.to_thread(worker._take, "crowd", ps["camera"]))
    try:
        assert await asyncio.to_thread(entered.wait, 5)
        directory = store.data_dir / "camera/crowd"
        assert not list(directory.glob("*.jpg"))
        assert temporary_paths[0].stat().st_size > 0
        response = await client.get("/control/backup.zip")
        assert response.status == 200
        with ZipFile(BytesIO(await response.read())) as archive:
            assert not any(name.startswith("camera/") for name in archive.namelist())
        release.set()
        await task
        photos = list(directory.glob("*.jpg"))
        assert len(photos) == 1
        assert not temporary_paths[0].exists()
        response = await client.get("/control/backup.zip")
        with ZipFile(BytesIO(await response.read())) as archive:
            content = archive.read(photos[0].relative_to(store.data_dir).as_posix())
            assert content == photos[0].read_bytes()
            with Image.open(BytesIO(content)) as photo:
                photo.load()
                assert photo.size == (32, 24)
    finally:
        release.set()
        await task
        worker.close()


def test_failed_camera_photo_publication_cleans_temporary_file(tmp_path, monkeypatch):

    store = Store(tmp_path)
    worker = Worker(store)
    config = dict(picture_set("crowd")["camera"], save=True)
    monkeypatch.setattr(worker, "_capture", lambda config: Image.new("RGB", (32, 24), "red"))
    original_replace = Path.replace

    def failed_replace(path, target):
        if path.parent == tmp_path / "camera/crowd" and path.suffix == ".tmp":
            assert path.is_file() and path.stat().st_size > 0
            assert not target.exists()
            raise OSError("camera publication failed")
        return original_replace(path, target)

    monkeypatch.setattr(Path, "replace", failed_replace)
    try:
        with pytest.raises(OSError, match="publication failed"):
            worker._take("crowd", config)
        assert not list((tmp_path / "camera/crowd").iterdir())
    finally:
        worker.close()
        store.close()


def test_failed_camera_photo_write_cleans_temporary_file(tmp_path, monkeypatch):

    store = Store(tmp_path)
    worker = Worker(store)
    config = dict(picture_set("crowd")["camera"], save=True)
    monkeypatch.setattr(worker, "_capture", lambda config: Image.new("RGB", (32, 24), "red"))
    original_open = Path.open

    class FailingWriter:
        def __init__(self, file):
            self.file = file

        def write(self, content):
            self.file.write(content[:10])
            self.file.flush()
            raise OSError("camera write failed")

    @contextmanager
    def failing_file(path, *args, **kwargs):
        with original_open(path, *args, **kwargs) as file:
            yield FailingWriter(file)

    def open_file(path, *args, **kwargs):
        if path.suffix == ".tmp" and args == ("xb",):
            return failing_file(path, *args, **kwargs)
        return original_open(path, *args, **kwargs)

    monkeypatch.setattr(Path, "open", open_file)
    try:
        with pytest.raises(OSError, match="write failed"):
            worker._take("crowd", config)
        assert not list((tmp_path / "camera/crowd").iterdir())
    finally:
        worker.close()
        store.close()
