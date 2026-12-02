"""Restore WAVs to the last atomic take.json checkpoint, with the recorder stopped."""

import argparse
import json
import os
from pathlib import Path

from .drives import USBDrive
from .writer import header


def recover(drive, name):
    if Path(name).name != name or name in (".", ".."):
        raise ValueError("Expected a take folder basename")
    drive.check()
    directory = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=drive.fd)
    try:
        fd = os.open("take.json", os.O_RDONLY | os.O_NOFOLLOW, dir_fd=directory)
        with os.fdopen(fd) as stream:
            metadata = json.load(stream)
        width = metadata["bit_depth"] // 8
        frames = metadata["frames"]
        files = []
        for index, segment in enumerate(metadata["segments"]):
            end = (
                metadata["segments"][index + 1]["start_frame"]
                if index + 1 < len(metadata["segments"])
                else frames
            )
            count = end - segment["start_frame"]
            if count < 0:
                raise ValueError("Invalid checkpoint segment boundary")
            suffix = "" if segment["segment"] == 1 else f"-part-{segment['segment']:04d}"
            for channel in metadata["channels"]:
                files.append((f"ch-{channel:02d}{suffix}.wav", count))
        # Verify every payload before modifying any header. Re-running recovery is safe.
        for filename, count in files:
            fd = os.open(filename, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=directory)
            try:
                if os.fstat(fd).st_size < 44 + count * width:
                    raise OSError(
                        "Checkpoint audio is truncated; preserve take for manual recovery"
                    )
            finally:
                os.close(fd)
        for filename, count in files:
            drive.check()
            fd = os.open(filename, os.O_WRONLY | os.O_NOFOLLOW, dir_fd=directory)
            try:
                os.pwrite(fd, header(count * width, metadata["rate"], width), 0)
                os.ftruncate(fd, 44 + count * width)
                os.fsync(fd)
            finally:
                os.close(fd)
        os.fsync(directory)
        return frames
    finally:
        os.close(directory)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("take_directory")
    args = parser.parse_args()
    path = Path(args.take_directory).absolute()
    drive = USBDrive(path.parent)
    try:
        print(f"Restored {recover(drive, path.name)} common frames from take.json")
    finally:
        drive.close()


if __name__ == "__main__":
    main()
