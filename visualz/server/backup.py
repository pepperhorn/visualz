"""Full-show backups from committed state and explicitly selected media."""

import asyncio
from concurrent.futures import CancelledError
from contextlib import contextmanager
from datetime import datetime, timezone
import json
import os
from pathlib import PurePosixPath
import stat
from tempfile import TemporaryFile
from threading import Event
from zipfile import ZipFile, ZIP_STORED

from aiohttp import web

from visualz.media.archive import loop_manifest, references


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


def build_archive(root, snapshot, captured_at, stopped):
    """Return a seekable temporary ZIP; the caller owns and closes it."""
    output = TemporaryFile(prefix="visualz-backup-", suffix=".zip")
    try:
        root_fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            names = references(snapshot)
            for asset in snapshot["assets"].values():
                names.add(asset["path"])
                if asset["original"]:
                    names.add(asset["original"])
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
                            f"camera/{key}/{name}"
                            for name in os.listdir(fd)
                            if name.endswith(".jpg")
                        )
                except FileNotFoundError:
                    pass  # Camera sets need not have saved any photos yet.
            with ZipFile(output, "w", compression=ZIP_STORED, allowZip64=True) as archive:
                archive.writestr("state.json", json.dumps(snapshot, allow_nan=False))
                archive.writestr(
                    "backup-manifest.json",
                    json.dumps(
                        {
                            "format": "visualz-backup",
                            "version": 1,
                            "captured_at": captured_at,
                            "schema_version": snapshot["schema_version"],
                        }
                    ),
                )
                archive.writestr(
                    "RESTORE.txt",
                    (
                        "Stop Visualz. Extract state.json and the assets/ and camera/ directories "
                        "into an empty data directory on a compatible Visualz installation. "
                        "Start Visualz using that data directory. Keep the original backup.\n"
                    ),
                )
                for name in sorted(names):
                    if stopped.is_set():
                        raise CancelledError()
                    with open_entry(root_fd, name) as fd:
                        before = os.fstat(fd)
                        with archive.open(name, "w", force_zip64=True) as target:
                            if name in manifests:
                                target.write(manifests[name])
                            else:
                                with os.fdopen(os.dup(fd), "rb") as source:
                                    while chunk := source.read(CHUNK_SIZE):
                                        if stopped.is_set():
                                            raise CancelledError()
                                        target.write(chunk)
                        after = os.fstat(fd)
                        if (before.st_size, before.st_mtime_ns) != (
                            after.st_size,
                            after.st_mtime_ns,
                        ):
                            raise ValueError("Media changed during backup; retry the download")
        finally:
            os.close(root_fd)
        output.seek(0)
        return output
    except BaseException:
        output.close()
        raise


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
