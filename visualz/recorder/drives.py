"""Pin an explicitly selected USB filesystem; never recreate its mount path."""

import os
from pathlib import Path
import re


def mounts():
    entries = []
    for line in Path("/proc/self/mountinfo").read_text().splitlines():
        fields, fs = line.split(" - ")
        parts = fields.split()
        path = re.sub(r"\\([0-7]{3})", lambda m: chr(int(m[1], 8)), parts[4])
        entries.append((parts[0], parts[2], Path(path), fs.split()[0]))
    return entries


def selected_mount(path):
    matches = [m for m in mounts() if path.is_relative_to(m[2])]
    if not matches:
        raise OSError("Recording directory has no mounted filesystem")
    mount = max(matches, key=lambda m: len(m[2].parts))
    device = Path("/sys/dev/block") / mount[1]
    if mount[3] not in {"vfat", "exfat", "ext4", "xfs"} or "usb" not in str(device.resolve()):
        raise OSError("Select a mounted USB filesystem (FAT32, exFAT, ext4 or XFS)")
    return mount


class USBDrive:
    def __init__(self, path):
        self.path = Path(path).resolve(strict=True)
        self.mount = selected_mount(self.path)
        self.fd = os.open(self.path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        self.identity = os.fstat(self.fd)
        try:
            self.check()
        except Exception:
            self.close()
            raise

    def check(self):
        if selected_mount(self.path) != self.mount:
            raise OSError("Selected USB mount was removed or replaced")
        current = self.path.stat()
        if (current.st_dev, current.st_ino) != (self.identity.st_dev, self.identity.st_ino):
            raise OSError("Recording directory was replaced")
        stats = os.fstatvfs(self.fd)
        free = stats.f_bavail * stats.f_frsize
        if free < 16 * 1024 * 1024:
            raise OSError("USB drive has less than 16 MiB free")
        return free

    def close(self):
        os.close(self.fd)
