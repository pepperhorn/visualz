import asyncio
from concurrent.futures import CancelledError
from errno import EDQUOT, EIO, ENOSPC
from io import BytesIO
import json
import os
import struct
import subprocess
import sys
from threading import Event
from types import SimpleNamespace
from zipfile import ZipFile, ZIP_STORED

import pytest
from PIL import Image

from visualz.server import backup
from visualz.camera import Worker
from visualz.schema import defaults
from visualz.state import Store


def add_asset(store, key, path, content=b"media", original=None, kind="image"):
    root = store.data_dir
    target = root / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(content)
    store.patch(
        {
            "assets": {
                key: dict(id=key, path=path, original=original, kind=kind, name=key, warnings=[])
            }
        }
    )


def picture_set():
    return dict(
        id="crowd",
        name="Crowd",
        items=[],
        order="sequential",
        fit="fill",
        transition="random",
        trigger="seconds",
        interval=10,
        amount=0.5,
        camera=dict(
            enabled=True,
            device=None,
            interval=30,
            keep_count=10,
            save=True,
            mirror=False,
            rotation=0,
            brightness=0,
        ),
    )


async def test_current_snapshot_round_trip_and_selected_media(api, tmp_path, monkeypatch):
    client, store = api
    store.debounce = 3600
    store.flush()
    disk_state = (store.data_dir / "state.json").read_bytes()
    png = BytesIO()
    Image.new("RGB", (4, 4), "red").save(png, "PNG")
    add_asset(
        store,
        "image",
        "assets/image/converted.png",
        png.getvalue(),
        original="assets/image/original.png",
    )
    (store.data_dir / "assets/image/original.png").write_bytes(png.getvalue())
    add_asset(store, "font", "assets/font/font.ttf", kind="font")
    add_asset(store, "clip", "assets/clip/movie.mp4", b"clip" * 100000, kind="clip")
    add_asset(
        store,
        "loop",
        "assets/loop/manifest.json",
        json.dumps(dict(fps=1, duration=1, frames=["frame.png"])).encode(),
        original="assets/loop/original.gif",
        kind="logo",
    )
    (store.data_dir / "assets/loop/original.gif").write_bytes(b"original")
    (store.data_dir / "assets/loop/frame.png").write_bytes(png.getvalue())
    store.patch(
        {"picture_sets": {"crowd": picture_set()}, "now_playing": {"song": "Unflushed edit"}}
    )
    for name in (
        "camera/crowd/photo.jpg",
        "camera/deleted/photo.jpg",
        "camera/crowd/scratch.tmp",
        "assets/image/scratch.png",
        "recordings/gig.wav",
        "private.env",
    ):
        target = store.data_dir / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"saved")
    store.patch(
        {
            "picture_sets": {
                "crowd": {"items": [{"asset": "assets/image/converted.png", "type": "picture"}]}
            }
        }
    )
    expected = store.get()
    calls = []
    original_get = store.get

    def counted_get():
        calls.append(True)
        return original_get()

    monkeypatch.setattr(store, "get", counted_get)
    response = await client.get("/control/backup.zip")
    assert response.status == 200
    assert response.headers["Cache-Control"] == "no-store"
    assert response.headers["Content-Type"] == "application/zip"
    assert 'attachment; filename="visualz-backup-' in response.headers["Content-Disposition"]
    body = await response.read()
    assert len(body) == int(response.headers["Content-Length"])
    assert len(calls) == 1
    assert (store.data_dir / "state.json").read_bytes() == disk_state
    with ZipFile(BytesIO(body)) as archive:
        assert all(entry.compress_type == ZIP_STORED for entry in archive.infolist())
        assert set(archive.namelist()) == {
            "state.json",
            "backup-manifest.json",
            "RESTORE.txt",
            "camera/crowd/photo.jpg",
            "assets/image/converted.png",
            "assets/image/original.png",
            "assets/font/font.ttf",
            "assets/clip/movie.mp4",
            "assets/loop/manifest.json",
            "assets/loop/frame.png",
            "assets/loop/original.gif",
        }
        assert json.loads(archive.read("state.json")) == expected
        manifest = json.loads(archive.read("backup-manifest.json"))
        assert manifest["format"] == "visualz-backup" and manifest["version"] == 1
        assert manifest["captured_at"]
        restored_dir = tmp_path / "restored"
        archive.extractall(restored_dir)
    restored = Store(restored_dir)
    try:
        assert restored.get() == expected
        for asset in restored.get()["assets"].values():
            assert (restored_dir / asset["path"]).is_file()
            if asset["original"]:
                assert (restored_dir / asset["original"]).is_file()
        with Image.open(restored_dir / "assets/loop/frame.png") as frame:
            assert frame.size == (4, 4)
    finally:
        restored.close()


@pytest.mark.parametrize(
    "problem",
    [
        "missing",
        "missing-original",
        "missing-frame",
        "symlink",
        "parent-symlink",
        "fifo",
        "bad-manifest",
    ],
)
async def test_required_media_failure_is_json_and_releases_slot(
    api, tmp_path, problem, monkeypatch
):
    client, store = api
    add_asset(store, "image", "assets/image/file.png")
    path = store.data_dir / "assets/image/file.png"
    if problem == "missing":
        path.unlink()
    elif problem == "missing-original":
        store.patch({"assets": {"image": {"original": "assets/image/missing.png"}}})
    elif problem in ("missing-frame", "bad-manifest"):
        add_asset(
            store,
            "loop",
            "assets/loop/manifest.json",
            b"{}"
            if problem == "bad-manifest"
            else json.dumps(dict(fps=1, duration=1, frames=["missing.png"])).encode(),
        )
    elif problem == "symlink":
        path.unlink()
        path.symlink_to(tmp_path / "state.json")
    elif problem == "parent-symlink":
        path.unlink()
        path.parent.rmdir()
        path.parent.symlink_to(tmp_path, target_is_directory=True)
    elif problem == "fifo":
        path.unlink()
        os.mkfifo(path)
    files = track_temporary_files(monkeypatch)
    for _ in range(2):
        response = await client.get("/control/backup.zip")
        assert response.status == 500
        assert "error" in await response.json()
        assert response.headers["Cache-Control"] == "no-store"
        assert "Content-Disposition" not in response.headers
    assert len(files) == 2 and all(file.closed for file in files)


def track_temporary_files(monkeypatch):
    files = []
    original = backup.TemporaryFile

    def temporary(*args, **kwargs):
        file = original(*args, **kwargs)
        files.append(file)
        return file

    monkeypatch.setattr(backup, "TemporaryFile", temporary)
    return files


@pytest.mark.parametrize(
    "name",
    [
        "../private.env",
        "/etc/passwd",
        "assets/../../private.env",
        "assets/a\\b",
        "camera/../private.env",
    ],
)
def test_escape_paths_rejected(tmp_path, name):
    fd = os.open(tmp_path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        with pytest.raises(ValueError), backup.open_entry(fd, name):
            pytest.fail("Unsafe entry opened")
    finally:
        os.close(fd)


async def test_worker_does_not_block_loop_and_overlap_rejected(api, monkeypatch):
    client, store = api
    entered, release = Event(), Event()
    original = backup.build_archive
    files = track_temporary_files(monkeypatch)

    def paused(*args):
        entered.set()
        assert release.wait(5)
        return original(*args)

    monkeypatch.setattr(backup, "build_archive", paused)
    first = asyncio.create_task(client.get("/control/backup.zip"))
    try:
        assert await asyncio.to_thread(entered.wait, 5)
        second = await asyncio.wait_for(client.get("/control/backup.zip"), 1)
        assert second.status == 409
        assert "error" in await second.json()
        assert (await asyncio.wait_for(client.get("/api/state"), 1)).status == 200
    finally:
        release.set()
    response = await first
    assert response.status == 200
    await response.read()
    for _ in range(50):
        if files and files[0].closed:
            break
        await asyncio.sleep(0.01)
    assert files[0].closed


async def test_cancel_during_build_cleans_output_and_keeps_slot_until_worker_finishes(
    tmp_path, monkeypatch
):
    store = Store(tmp_path)
    entered, release = Event(), Event()
    files = track_temporary_files(monkeypatch)
    original = backup.build_archive

    def paused(*args):
        result = original(*args)
        entered.set()
        assert release.wait(5)
        return result

    monkeypatch.setattr(backup, "build_archive", paused)
    handler = backup.download_handler(store)
    request = SimpleNamespace(transport=SimpleNamespace(is_closing=lambda: False))
    task = asyncio.create_task(handler(request))
    try:
        assert await asyncio.to_thread(entered.wait, 5)
        task.cancel()
        await asyncio.sleep(0)
        assert (await handler(request)).status == 409
        release.set()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert files[0].closed
        # A subsequent build failure proves that the slot was released.
        add_asset(store, "bad", "assets/bad/file.png")
        (tmp_path / "assets/bad/file.png").unlink()
        assert (await handler(request)).status == 500
    finally:
        release.set()
        store.close()


def test_stopped_builder_and_storage_failure_close_temporary_file(tmp_path, monkeypatch):
    store = Store(tmp_path)
    try:
        add_asset(store, "image", "assets/image/file.png", b"x" * (backup.CHUNK_SIZE * 2))
        files = track_temporary_files(monkeypatch)
        stopped = Event()
        stopped.set()
        with pytest.raises(CancelledError):
            backup.build_archive(tmp_path, store.get(), "now", stopped)
        assert files[0].closed
        original = backup.ZipFile

        def no_space(*args, **kwargs):
            raise OSError(28, "No space left on device")

        monkeypatch.setattr(backup, "ZipFile", no_space)
        with pytest.raises(OSError):
            backup.build_archive(tmp_path, store.get(), "now", Event())
        assert files[1].closed
        monkeypatch.setattr(backup, "ZipFile", original)
    finally:
        store.close()


async def test_stream_cancellation_and_bounded_reads(tmp_path, monkeypatch):
    store = Store(tmp_path)
    files = track_temporary_files(monkeypatch)
    entered = asyncio.Event()
    sizes = []
    original = backup.build_archive

    class Tracked:
        def __init__(self, file):
            self.file = file

        def seek(self, *args):
            return self.file.seek(*args)

        def read(self, size):
            sizes.append(size)
            return self.file.read(size)

        def close(self):
            self.file.close()

    def tracked_build(*args):
        return Tracked(original(*args))

    class Response:
        def __init__(self, **kwargs):
            self.headers = kwargs["headers"]

        async def prepare(self, request):
            pass

        async def write(self, chunk):
            assert len(chunk) <= backup.CHUNK_SIZE
            entered.set()
            await asyncio.Event().wait()

    monkeypatch.setattr(backup, "build_archive", tracked_build)
    monkeypatch.setattr(backup.web, "StreamResponse", Response)
    handler = backup.download_handler(store)
    request = SimpleNamespace(transport=SimpleNamespace(is_closing=lambda: False))
    add_asset(store, "large", "assets/large/clip.mp4", b"x" * (backup.CHUNK_SIZE * 8), kind="clip")
    task = asyncio.create_task(handler(request))
    try:
        await asyncio.wait_for(entered.wait(), 5)
        assert (await handler(request)).status == 409
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert files[0].closed
        assert sizes == [backup.CHUNK_SIZE]
        (tmp_path / "assets/large/clip.mp4").unlink()
        assert (await handler(request)).status == 500
    finally:
        store.close()


async def test_disconnect_during_build_stops_worker(tmp_path, monkeypatch):
    store = Store(tmp_path)
    entered = Event()
    files = track_temporary_files(monkeypatch)
    original = backup.build_archive

    def paused(root, snapshot, captured, stopped):
        entered.set()
        assert stopped.wait(5)
        return original(root, snapshot, captured, stopped)

    monkeypatch.setattr(backup, "build_archive", paused)
    handler = backup.download_handler(store)
    request = SimpleNamespace(transport=SimpleNamespace(is_closing=lambda: True))
    add_asset(store, "image", "assets/image/file.png")
    try:
        with pytest.raises(asyncio.CancelledError):
            await handler(request)
        assert entered.is_set()
        assert files[0].closed
    finally:
        store.close()


@pytest.mark.parametrize("component", ["camera", "camera/crowd", "camera/crowd/photo.jpg"])
async def test_camera_symlinks_fail_backup(api, tmp_path, component):
    client, store = api
    store.patch({"picture_sets": {"crowd": picture_set()}})
    external = tmp_path / "external"
    external.mkdir()
    (external / "photo.jpg").write_bytes(b"photo")
    target = store.data_dir / component
    target.parent.mkdir(parents=True, exist_ok=True)
    target.symlink_to(external / "photo.jpg" if component.endswith(".jpg") else external)
    response = await client.get("/control/backup.zip")
    assert response.status == 500
    assert "error" in await response.json()


async def test_only_declared_media_fields_are_followed(api):
    client, store = api
    root = store.data_dir
    for name in ("assets/logo/logo.png", "assets/font/font.ttf", "assets/gallery/photo.jpg"):
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"media")
    overlay = store.get()["overlays"]["title-card"]
    overlay["name"] = "assets/overlay name"
    overlay["variables"] = {"intro": "assets/free-text-variable"}
    overlay["logo"] = dict(
        asset="assets/logo/logo.png", corner="top-left", size=32, margin=1, opacity=1
    )
    overlay["texts"][0].update(
        text="assets/live intro", font="assets/font name", font_asset="assets/font/font.ttf"
    )
    ps = picture_set()
    ps.update(
        name="assets/gallery name", items=[dict(asset="assets/gallery/photo.jpg", type="picture")]
    )
    store.patch(
        {
            "now_playing": {"song": "assets/live intro", "artist": "assets/artist"},
            "picture_sets": {"crowd": ps},
            "overlays": {"title-card": overlay},
        }
    )
    response = await client.get("/control/backup.zip")
    assert response.status == 200
    with ZipFile(BytesIO(await response.read())) as archive:
        assert set(archive.namelist()) == {
            "state.json",
            "RESTORE.txt",
            "backup-manifest.json",
            "assets/logo/logo.png",
            "assets/font/font.ttf",
            "assets/gallery/photo.jpg",
        }
        state = json.loads(archive.read("state.json"))
        assert state["now_playing"]["song"] == "assets/live intro"
        assert state["overlays"]["title-card"] == overlay
    # Unregistered declared media is required, unlike free text.
    (root / "assets/font/font.ttf").unlink()
    assert (await client.get("/control/backup.zip")).status == 500


def test_declared_source_assets_in_settings_and_scenes():

    snapshot = defaults()
    snapshot["settings"]["source_asset"] = "assets/settings/file.mp4"
    snapshot["scenes"]["scene"] = {"source_asset": "assets/scene/file.mp4"}
    assert backup.media_names(snapshot) == {"assets/settings/file.mp4", "assets/scene/file.mp4"}


@pytest.mark.parametrize("stage", ["before", "media", "central-directory"])
async def test_low_or_changing_space_fails_before_consuming_reserve(api, monkeypatch, stage):
    client, store = api
    add_asset(store, "large", "assets/large/clip.mp4", b"m" * (backup.CHUNK_SIZE * 4), kind="clip")
    files = track_temporary_files(monkeypatch)
    active = {"low": stage == "before", "blocked_write": None}
    original_write = backup.ReservedWriter.write

    def usage(fd):
        return SimpleNamespace(
            f_frsize=4096,
            f_bavail=(backup.RESERVE_BYTES + (4096 if active["low"] else 10000000)) // 4096,
        )

    def write(writer, data):
        if (stage == "media" and len(data) == backup.CHUNK_SIZE) or (
            stage == "central-directory" and data.startswith(b"PK\x01\x02")
        ):
            active["low"] = True
            # For metadata, even one byte must be rejected at the reserve.
            if stage == "central-directory":
                monkeypatch.setattr(
                    backup.os,
                    "fstatvfs",
                    lambda fd: SimpleNamespace(
                        f_frsize=4096, f_bavail=backup.RESERVE_BYTES // 4096
                    ),
                )
        position = writer.tell()
        try:
            return original_write(writer, data)
        except backup.LowBackupSpace:
            active["blocked_write"] = True
            assert writer.tell() == position
            raise

    monkeypatch.setattr(backup.os, "fstatvfs", usage)
    monkeypatch.setattr(backup.ReservedWriter, "write", write)
    response = await client.get("/control/backup.zip")
    assert response.status == 507
    assert await response.json() == {
        "error": "Backup needs more free data storage (64 MiB reserve required)"
    }
    assert response.headers["Cache-Control"] == "no-store"
    assert "Content-Disposition" not in response.headers
    assert all(file.closed for file in files)
    assert not list((store.data_dir / ".backup-spool").iterdir())
    if stage != "before":
        assert active["blocked_write"]
    # The failure releases the busy slot.
    monkeypatch.setattr(
        backup.os,
        "fstatvfs",
        lambda fd: SimpleNamespace(
            f_frsize=4096, f_bavail=(backup.RESERVE_BYTES + 10000000) // 4096
        ),
    )
    monkeypatch.setattr(backup.ReservedWriter, "write", original_write)
    response = await client.get("/control/backup.zip")
    assert response.status == 200
    await response.read()


@pytest.mark.parametrize("stage", ["create", "write"])
@pytest.mark.parametrize("code, status", [(ENOSPC, 507), (EDQUOT, 507), (EIO, 500)])
async def test_spool_allocation_failure_returns_matching_error(api, monkeypatch, stage, code, status):
    client, store = api
    original = backup.TemporaryFile
    files = []

    class FailingSpool:
        def __init__(self, file):
            self.file = file

        def __getattr__(self, name):
            return getattr(self.file, name)

        def write(self, data):
            raise OSError(code, os.strerror(code))

    def temporary(**kwargs):
        if stage == "create":
            raise OSError(code, os.strerror(code))
        file = original(**kwargs)
        files.append(file)
        return FailingSpool(file)

    monkeypatch.setattr(
        backup.os,
        "fstatvfs",
        lambda _: SimpleNamespace(f_frsize=4096, f_bavail=2 * backup.RESERVE_BYTES // 4096),
    )
    monkeypatch.setattr(backup, "TemporaryFile", temporary)
    response = await client.get("/control/backup.zip")
    assert response.status == status
    assert "Content-Disposition" not in response.headers
    message = (await response.json())["error"]
    assert ("more free data storage" in message) == (status == 507)
    assert len(files) == (stage == "write")
    assert all(file.closed for file in files)
    assert not list((store.data_dir / ".backup-spool").iterdir())

    monkeypatch.setattr(backup, "TemporaryFile", original)
    response = await client.get("/control/backup.zip")
    assert response.status == 200
    await response.read()


@pytest.mark.parametrize("outcome, status", [("finish", 200), ("full", 507), ("zero", 500)])
async def test_spool_retries_remaining_bytes_after_short_write(api, monkeypatch, outcome, status):
    client, store = api
    original = backup.TemporaryFile
    files = []
    loop = asyncio.get_running_loop()
    closed = asyncio.Event()
    tail = None
    attempts = 0

    class ShortSpool:
        def __init__(self, file):
            self.file = file

        def __getattr__(self, name):
            return getattr(self.file, name)

        def close(self):
            self.file.close()
            loop.call_soon_threadsafe(closed.set)

        def write(self, data):
            nonlocal tail, attempts
            if tail is not None:
                assert bytes(data) == tail
                tail = None
                attempts += 1
                if outcome == "full":
                    raise OSError(ENOSPC, os.strerror(ENOSPC))
                if outcome == "zero":
                    return 0
            elif bytes(data[:4]) == b"PK\x05\x06":
                tail = bytes(data[5:])
                return self.file.write(data[:5])
            return self.file.write(data)

    def temporary(**kwargs):
        file = original(**kwargs)
        files.append(file)
        return ShortSpool(file)

    monkeypatch.setattr(
        backup.os,
        "fstatvfs",
        lambda _: SimpleNamespace(f_frsize=4096, f_bavail=2 * backup.RESERVE_BYTES // 4096),
    )
    monkeypatch.setattr(backup, "TemporaryFile", temporary)
    response = await client.get("/control/backup.zip")
    assert response.status == status
    assert attempts == 1
    if status == 200:
        with ZipFile(BytesIO(await response.read())) as archive:
            assert archive.testzip() is None
    else:
        assert "Content-Disposition" not in response.headers
        await response.json()
        monkeypatch.setattr(backup, "TemporaryFile", original)
        response = await client.get("/control/backup.zip")
        assert response.status == 200
        await response.read()
    await asyncio.wait_for(closed.wait(), timeout=3)
    assert files[0].closed
    assert not list((store.data_dir / ".backup-spool").iterdir())


async def test_spool_uses_data_filesystem_not_default_temp(api, monkeypatch):
    client, store = api
    original = backup.TemporaryFile
    locations = []

    def temporary(**kwargs):
        location = os.path.realpath(kwargs["dir"])
        locations.append(location)
        assert location == str(store.data_dir / ".backup-spool")
        assert kwargs["buffering"] == 0
        return original(**kwargs)

    monkeypatch.setattr(backup, "TemporaryFile", temporary)
    response = await client.get("/control/backup.zip")
    assert response.status == 200
    await response.read()
    assert len(locations) == 1


async def test_camera_chronology_round_trip_uses_nanoseconds(api, tmp_path):

    client, store = api
    ps = picture_set()
    ps["camera"]["keep_count"] = 2
    store.patch({"picture_sets": {"crowd": ps}})
    # All times lie inside one DOS ZIP timestamp tick, with reversed filename order.
    times = {
        "z-old": 1800000000123000100,
        "y-middle": 1800000000123000200,
        "a-new": 1800000000123000300,
    }
    directory = store.data_dir / "camera/crowd"
    directory.mkdir(parents=True)
    for key, ns in times.items():
        path = directory / f"{key}.jpg"
        Image.new("RGB", (5, 4), "red").save(path)
        os.utime(path, ns=(ns, ns))
    response = await client.get("/control/backup.zip")
    assert response.status == 200
    restored_root = tmp_path / "restored"
    with ZipFile(BytesIO(await response.read())) as archive:
        manifest = json.loads(archive.read("backup-manifest.json"))
        expected = {f"camera/crowd/{key}.jpg": ns for key, ns in times.items()}
        assert manifest["camera_mtime_ns"] == expected

        for name, ns in expected.items():
            info = archive.getinfo(name)
            assert info.date_time[0] != 1980
            tag, size, _, attr, attr_size, mtime, _, _ = struct.unpack("<HHIHHQQQ", info.extra[:36])
            assert (tag, size, attr, attr_size) == (0x000A, 32, 1, 24)
            assert mtime == ns // 100 + 116444736000000000
        # Execute the extraction command shipped inside RESTORE.txt.
        instructions = archive.read("RESTORE.txt").decode()
        script = instructions.split("<<'PYRESTORE'\n", 1)[1].split("\nPYRESTORE", 1)[0]
        payload = tmp_path / "backup.zip"
        payload.write_bytes(await response.read())

    subprocess.run(
        [sys.executable, "-", str(payload), str(restored_root)], input=script, text=True, check=True
    )
    restored = Store(restored_root)
    worker = Worker(restored)
    try:
        worker._restore("crowd", ps["camera"])
        assert [key for key, _ in worker.photos("crowd")] == ["y-middle", "a-new"]
        for key, ns in times.items():
            assert (restored_root / f"camera/crowd/{key}.jpg").stat().st_mtime_ns == ns
        assert worker.latest("crowd") is not None
    finally:
        worker.close()
        restored.close()
