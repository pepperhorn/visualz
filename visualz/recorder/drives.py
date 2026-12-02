"""Pin an explicitly selected USB filesystem; never recreate its mount path."""

import os
from pathlib import Path
import re
import stat


def mounts():
    entries = []
    for line in Path("/proc/self/mountinfo").read_text().splitlines():
        fields, fs = line.split(" - ")
        parts = fields.split()
        path = re.sub(r"\\([0-7]{3})", lambda m: chr(int(m[1], 8)), parts[4])
        entries.append((parts[0], parts[2], Path(path), fs.split()[0]))
    return entries


def mount_id(fd):
    for line in Path(f"/proc/self/fdinfo/{fd}").read_text().splitlines():
        if line.startswith("mnt_id:"):
            return line.split()[1]
    raise OSError("Kernel did not report the directory mount ID")


def selected_mount(fd):
    identity = os.fstat(fd)
    device_number = f"{os.major(identity.st_dev)}:{os.minor(identity.st_dev)}"
    identifier = mount_id(fd)
    matches = [m for m in mounts() if m[0] == identifier and m[1] == device_number]
    if len(matches) != 1:
        raise OSError("Opened directory mount is absent or has a different device")
    mount = matches[0]
    device = Path("/sys/dev/block") / mount[1]
    if mount[3] not in {"vfat", "exfat", "ext4", "xfs"} or "usb" not in str(device.resolve()):
        raise OSError("Select a mounted USB filesystem (FAT32, exFAT, ext4 or XFS)")
    return mount


def uuid_device(uuid):
    if not re.fullmatch(r"[A-Za-z0-9-]+", uuid):
        raise ValueError("Invalid expected USB filesystem UUID")
    device = (Path("/dev/disk/by-uuid") / uuid).stat()
    if not stat.S_ISBLK(device.st_mode):
        raise OSError("Expected UUID does not identify a block device")
    return f"{os.major(device.st_rdev)}:{os.minor(device.st_rdev)}"


class USBDrive:
    def __init__(self, path, expected_uuid=None):
        self.expected_uuid = expected_uuid
        self.path = Path(path).resolve(strict=True)
        self.fd = os.open(self.path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        self.identity = os.fstat(self.fd)
        try:
            self.mount = selected_mount(self.fd)
            self.check()
        except Exception:
            self.close()
            raise

    def check(self):
        if self.expected_uuid is not None and uuid_device(self.expected_uuid) != self.mount[1]:
            raise OSError("Selected USB device does not match expected UUID")
        if selected_mount(self.fd) != self.mount:
            raise OSError("Selected USB mount was removed or replaced")
        fd = os.open(self.path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            current = os.fstat(fd)
            if mount_id(fd) != self.mount[0] or (current.st_dev, current.st_ino) != (
                self.identity.st_dev,
                self.identity.st_ino,
            ):
                raise OSError("Recording directory or mount was replaced")
        finally:
            os.close(fd)

    def check_space(self, required_bytes=0):
        self.check()
        stats = os.fstatvfs(self.fd)
        free = stats.f_bavail * stats.f_frsize
        if free - required_bytes < 16 * 1024 * 1024:
            raise OSError("USB drive has less than 16 MiB free")
        return free

    def close(self):
        os.close(self.fd)


def validate_descriptor(drive, fd, *, directory=False):
    """Authorize the exact descriptor, including descendant and file bind mounts."""
    drive.check()
    identity = os.fstat(fd)
    if mount_id(fd) != mount_id(drive.fd) or identity.st_dev != os.fstat(drive.fd).st_dev:
        raise OSError("Take artifact is outside the authorized USB mount")
    valid_type = stat.S_ISDIR if directory else stat.S_ISREG
    if not valid_type(identity.st_mode):
        raise OSError("Expected a take directory" if directory else "Expected a regular take file")
    return identity
