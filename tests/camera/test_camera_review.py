from threading import Event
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
