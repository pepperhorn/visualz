"""Authorize a pinned VZREC mount without ever creating its mountpoint."""

import os
from pathlib import Path
import stat

from visualz.recorder.drives import mount_id, mounts, uuid_device, validate_descriptor


class RecordingDrive:
    def __init__(self, expected_uuid, path="/srv/visualz-recordings"):
        self.expected_uuid = expected_uuid
        self.path = Path(path)
        if self.path != Path("/srv/visualz-recordings"):
            raise ValueError("Capture recordings require /srv/visualz-recordings")
        self.fd = os.open(self.path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        self.identity = os.fstat(self.fd)
        try:
            self.mount = self._mount()
            self.check()
        except Exception:
            self.close()
            raise

    def _mount(self):
        device = uuid_device(self.expected_uuid)
        label = Path("/dev/disk/by-label/VZREC").stat()
        if not stat.S_ISBLK(label.st_mode) or device != (
            f"{os.major(label.st_rdev)}:{os.minor(label.st_rdev)}"
        ):
            raise OSError("Recording UUID does not match VZREC")
        matches = [m for m in mounts() if m[0] == mount_id(self.fd)]
        if len(matches) != 1 or matches[0][1:] != (device, self.path, "ext4"):
            raise OSError("VZREC must be a mounted ext4 filesystem")
        return matches[0]

    def check(self):
        if self._mount() != self.mount:
            raise OSError("VZREC mount changed")
        fd = os.open(self.path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            identity = os.fstat(fd)
            if mount_id(fd) != self.mount[0] or (identity.st_dev, identity.st_ino) != (
                self.identity.st_dev,
                self.identity.st_ino,
            ):
                raise OSError("VZREC directory was replaced")
        finally:
            os.close(fd)

    def check_space(self, minimum_bytes):
        self.check()
        stats = os.fstatvfs(self.fd)
        free = stats.f_bavail * stats.f_frsize
        if free < minimum_bytes:
            raise OSError("VZREC free space is below the recording reserve")
        return free

    def create(self, name):
        self.check()
        fd = os.open(
            name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o640, dir_fd=self.fd
        )
        try:
            validate_descriptor(self, fd)
            os.fsync(self.fd)
        except Exception as error:
            try:
                self.discard(name, fd)
            except OSError as cleanup_error:
                error.add_note(f"Recording setup cleanup: {cleanup_error}")
            finally:
                os.close(fd)
            raise
        return fd

    def discard(self, name, fd):
        identity = os.fstat(fd)
        current = os.stat(name, dir_fd=self.fd, follow_symlinks=False)
        if (current.st_dev, current.st_ino) != (identity.st_dev, identity.st_ino):
            raise OSError("Recording file was replaced during setup")
        os.unlink(name, dir_fd=self.fd)
        os.fsync(self.fd)

    def close(self):
        os.close(self.fd)
