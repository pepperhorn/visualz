"""Restore WAVs to the last atomic take.json checkpoint, with the recorder stopped."""

import argparse
from contextlib import ExitStack
import json
import os
from pathlib import Path

from .drives import USBDrive, validate_descriptor
from .writer import header, write_header


def checkpoint_files(metadata):
    """Validate the entire checkpoint before deriving any mutation targets."""

    def integer(value, minimum, maximum):
        return type(value) is int and minimum <= value <= maximum

    if not isinstance(metadata, dict):
        raise ValueError("Checkpoint must be an object")
    depth, rate, frames = (metadata.get(key) for key in ("bit_depth", "rate", "frames"))
    if type(depth) is not int or depth not in (16, 24):
        raise ValueError("Unsupported checkpoint bit depth")
    if not integer(rate, 1, 384000) or not integer(frames, 0, 2**63 - 1):
        raise ValueError("Invalid checkpoint rate or frame count")
    channels = metadata.get("channels")
    if (
        not isinstance(channels, list)
        or not channels
        or any(not integer(channel, 1, 256) for channel in channels)
        or len(set(channels)) != len(channels)
    ):
        raise ValueError("Invalid checkpoint channels")
    segments = metadata.get("segments")
    if not isinstance(segments, list) or not segments:
        raise ValueError("Checkpoint must have segments")
    previous = -1
    for index, segment in enumerate(segments):
        if not isinstance(segment, dict):
            raise ValueError("Invalid checkpoint segment")
        number, start = segment.get("segment"), segment.get("start_frame")
        if (
            not integer(number, 1, len(segments))
            or number != index + 1
            or not integer(start, 0, frames)
            or start <= previous
            or (index == 0 and start != 0)
        ):
            raise ValueError("Invalid checkpoint segment sequence or offsets")
        previous = start
    width = depth // 8
    files = []
    for index, segment in enumerate(segments):
        end = segments[index + 1]["start_frame"] if index + 1 < len(segments) else frames
        count = end - segment["start_frame"]
        if count * width > 1_000_000_000:
            raise ValueError("Checkpoint segment exceeds the recorder WAV size limit")
        suffix = "" if segment["segment"] == 1 else f"-part-{segment['segment']:04d}"
        for channel in channels:
            files.append((f"ch-{channel:02d}{suffix}.wav", count))
    return files


def recover(drive, name):
    if Path(name).name != name or name in (".", ".."):
        raise ValueError("Expected a take folder basename")
    drive.check()
    with ExitStack() as opened:
        directory = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=drive.fd)
        opened.callback(os.close, directory)
        validate_descriptor(drive, directory, directory=True)
        fd = os.open("take.json", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
        with os.fdopen(fd) as stream:
            validate_descriptor(drive, stream.fileno())
            metadata = json.load(stream)
        files = checkpoint_files(metadata)
        width, frames = metadata["bit_depth"] // 8, metadata["frames"]
        targets = []
        identities = set()
        # Keep the validated descriptors open so mutation cannot reopen a replacement file.
        for filename, count in files:
            fd = os.open(filename, os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
            opened.callback(os.close, fd)
            identity = validate_descriptor(drive, fd)
            file_identity = (identity.st_dev, identity.st_ino)
            if file_identity in identities or identity.st_nlink != 1:
                raise OSError(
                    "Aliased or hardlinked checkpoint WAV; preserve take for manual recovery"
                )
            identities.add(file_identity)
            if identity.st_size < 44 + count * width:
                raise OSError("Checkpoint audio is truncated; preserve take for manual recovery")
            targets.append((fd, count))
        for fd, count in targets:
            validate_descriptor(drive, fd)
            write_header(fd, header(count * width, metadata["rate"], width))
            os.ftruncate(fd, 44 + count * width)
            os.fsync(fd)
        os.fsync(directory)
        return frames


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
