"""Full-show backups from committed state and explicitly selected media."""

import asyncio
from concurrent.futures import CancelledError
from contextlib import contextmanager
from datetime import datetime, timezone
from errno import EDQUOT, ENOSPC
import json
import os
from pathlib import PurePosixPath
import stat
import struct
from tempfile import TemporaryFile
from threading import Event
from zipfile import ZipFile, ZipInfo, ZIP_STORED

from aiohttp import web

from visualz.media.archive import loop_manifest
from visualz.schema import scene_asset_paths


CHUNK_SIZE = 256 * 1024


@contextmanager
def open_entry(root_fd, name, directory=False):
    """Walk relative to an open root, refusing symlinks at every component."""
    parts = PurePosixPath(name).parts
    if (
        not parts
        or PurePosixPath(name).is_absolute()
        or ".." in parts
        or "\\" in name
        or parts[0] not in ("assets", "camera")
    ):
        raise ValueError("Unsafe backup media path")
    parent = os.dup(root_fd)
    try:
        for part in parts[:-1]:
            child = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
            os.close(parent)
            parent = child
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
        fd = os.open(parts[-1], flags | (os.O_DIRECTORY if directory else 0), dir_fd=parent)
        try:
            mode = os.fstat(fd).st_mode
            if not (stat.S_ISDIR(mode) if directory else stat.S_ISREG(mode)):
                raise ValueError("Backup media must be regular files")
            yield fd
        finally:
            os.close(fd)
    finally:
        os.close(parent)


RESERVE_BYTES = 64 * 1024 * 1024
RESTORE_TEXT = """Stop Visualz. Use an empty data directory on a compatible installation.
Extract the ZIP and preserve saved camera photo timestamps with this command
(Python's extractall alone does not preserve timestamps):

python3 - /path/to/visualz-backup.zip /path/to/empty-data <<'PYRESTORE'
import json, os, pathlib, sys, zipfile
root = pathlib.Path(sys.argv[2])
with zipfile.ZipFile(sys.argv[1]) as archive:
    archive.extractall(root)
manifest = json.loads((root / 'backup-manifest.json').read_text())
for name, ns in manifest['camera_mtime_ns'].items():
    os.utime(root / name, ns=(ns, ns))
PYRESTORE

Start Visualz using that data directory. Keep the original backup.
If moving the extracted data directory, preserve timestamps (for example cp -a).
"""


class LowBackupSpace(OSError):
    pass


def spool_io(operation, *args, **kwargs):
    try:
        return operation(*args, **kwargs)
    except OSError as exc:
        if exc.errno in (ENOSPC, EDQUOT):
            raise LowBackupSpace(exc.errno, exc.strerror) from exc
        raise


def require_space(fd, amount):
    usage = os.fstatvfs(fd)
    allocated = ((amount + usage.f_frsize - 1) // usage.f_frsize) * usage.f_frsize
    if usage.f_bavail * usage.f_frsize - allocated < RESERVE_BYTES:
        raise LowBackupSpace("Backup needs more free data storage")


class ReservedWriter:
    """Guard every ZIP write, including headers and the central directory."""

    def __init__(self, file, stopped):
        self.file, self.stopped = file, stopped

    def __getattr__(self, name):
        return getattr(self.file, name)

    def write(self, data):
        remaining = memoryview(data)
        while remaining:
            if self.stopped.is_set():
                raise CancelledError()
            require_space(self.file.fileno(), len(remaining))
            written = spool_io(self.file.write, remaining)
            if not written:
                raise OSError("Backup spool write made no progress")
            remaining = remaining[written:]
        return len(data)


def media_names(snapshot):
    names = set()
    for scene in (snapshot.get("live_scene", {}), *snapshot["scenes"].values()):
        names.update(scene_asset_paths(scene))
    for asset in snapshot["assets"].values():
        names.update(path for path in (asset["path"], asset["original"]) if path)
    for source in (snapshot["settings"], *snapshot["scenes"].values()):
        if source.get("source_asset"):
            names.add(source["source_asset"])
    for overlay in snapshot["overlays"].values():
        if overlay["logo"]:
            names.add(overlay["logo"]["asset"])
        names.update(text["font_asset"] for text in overlay["texts"] if text.get("font_asset"))
    for picture_set in snapshot["picture_sets"].values():
        names.update(item["asset"] for item in picture_set["items"])
    return names


def media_info(name, info):
    # DOS timestamps have two-second resolution; NTFS stores 100 ns ticks.
    modified = datetime.fromtimestamp(info.st_mtime, timezone.utc)
    date = modified.timetuple()[:6] if 1980 <= modified.year <= 2107 else (1980, 1, 1, 0, 0, 0)
    entry = ZipInfo(name, date_time=date)
    entry.compress_type = ZIP_STORED
    ticks = info.st_mtime_ns // 100 + 116444736000000000
    entry.extra = struct.pack("<HHIHHQQQ", 0x000A, 32, 0, 1, 24, ticks, ticks, ticks)
    entry.external_attr = (stat.S_IFREG | 0o600) << 16
    return entry


def build_archive(root, snapshot, captured_at, stopped):
    """Return a seekable temporary ZIP; the caller owns and closes it."""
    root_fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    output = None
    try:
        require_space(root_fd, 4096)
        try:
            spool_io(os.mkdir, ".backup-spool", mode=0o700, dir_fd=root_fd)
        except FileExistsError:
            pass
        spool_fd = os.open(
            ".backup-spool", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=root_fd
        )
        try:
            require_space(spool_fd, 0)
            output = spool_io(
                TemporaryFile,
                prefix="visualz-backup-",
                suffix=".zip",
                buffering=0,
                dir=f"/proc/self/fd/{spool_fd}",
            )
        finally:
            os.close(spool_fd)
        names = media_names(snapshot)
        manifests = {}
        for name in sorted(names):
            if PurePosixPath(name).name == "manifest.json":
                with open_entry(root_fd, name) as fd:
                    with os.fdopen(os.dup(fd), "rb") as source:
                        content = source.read(1024 * 1024 + 1)
                if len(content) > 1024 * 1024:
                    raise ValueError("Animation manifest is too large")
                manifest = loop_manifest(content)
                manifests[name] = content
                names.update(str(PurePosixPath(name).parent / f) for f in manifest["frames"])
        for key in snapshot["picture_sets"]:
            try:
                with open_entry(root_fd, f"camera/{key}", directory=True) as fd:
                    names.update(
                        f"camera/{key}/{name}" for name in os.listdir(fd) if name.endswith(".jpg")
                    )
            except FileNotFoundError:
                pass  # Camera sets need not have saved any photos yet.
        state_json = json.dumps(snapshot, allow_nan=False).encode()
        # Allow for ZIP64 headers, duplicate filenames and timestamp manifest entries.
        estimated = len(state_json) + len(RESTORE_TEXT.encode()) + 4096
        for name in names:
            with open_entry(root_fd, name) as fd:
                estimated += os.fstat(fd).st_size + 1024 + 4 * len(name.encode())
        require_space(output.fileno(), estimated)
        camera_times = {}
        with ZipFile(
            ReservedWriter(output, stopped), "w", compression=ZIP_STORED, allowZip64=True
        ) as archive:
            archive.writestr("state.json", state_json)
            archive.writestr("RESTORE.txt", RESTORE_TEXT)
            for name in sorted(names):
                if stopped.is_set():
                    raise CancelledError()
                with open_entry(root_fd, name) as fd:
                    before = os.fstat(fd)
                    if name.startswith("camera/"):
                        camera_times[name] = before.st_mtime_ns
                    with archive.open(media_info(name, before), "w", force_zip64=True) as target:
                        if name in manifests:
                            target.write(manifests[name])
                        else:
                            with os.fdopen(os.dup(fd), "rb") as source:
                                while chunk := source.read(CHUNK_SIZE):
                                    if stopped.is_set():
                                        raise CancelledError()
                                    target.write(chunk)
                    after = os.fstat(fd)
                    if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
                        raise ValueError("Media changed during backup; retry the download")
            archive.writestr(
                "backup-manifest.json",
                json.dumps(
                    {
                        "format": "visualz-backup",
                        "version": 1,
                        "captured_at": captured_at,
                        "schema_version": snapshot["schema_version"],
                        "camera_mtime_ns": camera_times,
                    }
                ),
            )
        output.seek(0)
        return output
    except BaseException:
        if output is not None:
            output.close()
        raise
    finally:
        os.close(root_fd)


async def finish_worker(task):
    # Threads cannot be cancelled: keep ownership until their file I/O has ended.
    while not task.done():
        try:
            await asyncio.shield(task)
        except asyncio.CancelledError:
            continue
        except Exception:
            break


async def file_io(function, *args):
    task = asyncio.create_task(asyncio.to_thread(function, *args))
    try:
        return await asyncio.shield(task)
    finally:
        await finish_worker(task)


def download_handler(store):
    busy = False

    async def download(request):
        nonlocal busy
        headers = {"Cache-Control": "no-store"}
        if busy:
            return web.json_response(
                {"error": "A backup download is already in progress"}, status=409, headers=headers
            )
        busy = True
        stopped = Event()
        worker = None
        output = None
        try:
            captured = datetime.now(timezone.utc)
            snapshot = store.get()
            worker = asyncio.create_task(
                asyncio.to_thread(
                    build_archive,
                    store.data_dir,
                    snapshot,
                    captured.isoformat(),
                    stopped,
                )
            )
            while not worker.done():
                await asyncio.wait({worker}, timeout=0.1)
                if request.transport is None or request.transport.is_closing():
                    raise asyncio.CancelledError()
            try:
                output = worker.result()
            except LowBackupSpace:
                return web.json_response(
                    {"error": "Backup needs more free data storage (64 MiB reserve required)"},
                    status=507,
                    headers=headers,
                )
            except (OSError, ValueError, KeyError, TypeError):
                return web.json_response(
                    {
                        "error": "Backup failed: media is missing, unsafe, "
                        "unreadable, or temporary storage is unavailable"
                    },
                    status=500,
                    headers=headers,
                )
            size = await file_io(output.seek, 0, os.SEEK_END)
            await file_io(output.seek, 0)
            headers["Content-Disposition"] = (
                f'attachment; filename="visualz-backup-{captured:%Y%m%dT%H%M%S%fZ}.zip"'
            )
            response = web.StreamResponse(headers=headers)
            response.content_type = "application/zip"
            response.content_length = size
            await response.prepare(request)
            while True:
                chunk = await file_io(output.read, CHUNK_SIZE)
                if not chunk:
                    break
                await response.write(chunk)
            await response.write_eof()
            return response
        finally:
            stopped.set()
            if worker is not None:
                await finish_worker(worker)
                if not worker.cancelled() and worker.exception() is None:
                    output = worker.result()
            try:
                if output is not None:
                    closer = asyncio.create_task(asyncio.to_thread(output.close))
                    await finish_worker(closer)
                    closer.result()
            finally:
                busy = False

    return download
