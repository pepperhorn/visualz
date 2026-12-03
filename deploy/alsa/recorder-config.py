"""Validate and render the recorder's explicit hardware and USB configuration."""

import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys


def output(*args):
    return subprocess.check_output(args, text=True).strip()


MASKED_PATHS = tuple(map(Path, ("/home", "/root", "/run/user", "/tmp", "/var/tmp")))


def parameters(args):
    if not re.fullmatch(r"hw:[A-Za-z0-9_]+,[0-9]+", args.hardware):
        raise ValueError("hardware must be hw:CARD_ID,DEVICE (no plug/resampling)")
    if args.channels not in (18, 32) or args.rate not in (44100, 48000):
        raise ValueError("use full width: XR18=18 or X32=32, actual rate 44100 or 48000")
    if not 1024 <= args.port <= 65535 or args.port == 3502:
        raise ValueError("choose an unprivileged port other than Visualz's 3502")
    path = Path(args.record_dir)
    if (
        not re.fullmatch(r"/[A-Za-z0-9_./-]+", args.record_dir)
        or ".." in path.parts
        or path.resolve() != path
    ):
        raise ValueError(
            "record-dir must be an existing absolute directory without symlinks/spaces"
        )
    if any(path == masked or masked in path.parents for masked in MASKED_PATHS):
        raise ValueError("record-dir is masked by the service sandbox; use /mnt or /media")
    if not path.is_dir():
        raise ValueError("record-dir must be an existing directory")


def drive(record_dir, expected_uuid=None, expected_mount=None, expected_device=None):
    mounts = json.loads(
        output(
            "findmnt",
            "--json",
            "--list",
            "--mountpoint",
            record_dir,
            "--output",
            "TARGET,SOURCE,FSTYPE,UUID,OPTIONS,MAJ:MIN",
        )
    )["filesystems"]
    if len(mounts) != 1:
        raise ValueError("missing or stacked mounts at record-dir; refusing ambiguous volume")
    mount = mounts[0]
    target = mount["target"]
    if target == "/" or mount["fstype"] not in ("vfat", "exfat", "ext4", "xfs"):
        raise ValueError("record-dir must be on a mounted FAT32, exFAT, ext4 or XFS USB volume")
    if not mount.get("uuid") or "rw" not in mount["options"].split(","):
        raise ValueError("USB filesystem needs a UUID and a read/write mount")
    if not re.fullmatch(r"/[A-Za-z0-9_./-]+", target):
        raise ValueError("mount path must not contain spaces or shell/systemd metacharacters")
    if Path(record_dir) != Path(target):
        raise ValueError("record-dir must be the USB filesystem mount point itself")
    if not re.fullmatch(r"[A-Za-z0-9-]+", mount["uuid"]):
        raise ValueError("unsupported filesystem UUID")
    source = mount["source"]
    if not re.fullmatch(r"/dev/[A-Za-z0-9_./-]+", source):
        raise ValueError("destination must be a whole USB block filesystem, not a bind mount")
    directory = os.open(record_dir, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        device = os.fstat(directory).st_dev
        visible_device = f"{os.major(device)}:{os.minor(device)}"
        if (
            visible_device != mount["maj:min"]
            or os.stat(source).st_rdev != device
            or os.stat(record_dir).st_dev != device
        ):
            raise ValueError("visible destination does not match the selected USB block device")
    finally:
        os.close(directory)
    if expected_device and mount["maj:min"] != expected_device:
        raise ValueError("mounted USB backing device changed")
    if (
        "usb"
        not in output("lsblk", "--inverse", "--noheadings", "--output", "TRAN", source).split()
    ):
        raise ValueError("destination is not backed by a USB block device; no SD fallback")
    if expected_uuid and mount["uuid"] != expected_uuid:
        raise ValueError("mounted USB UUID changed")
    if expected_mount and target != expected_mount:
        raise ValueError("USB mount disappeared or changed")
    if not os.access(record_dir, os.W_OK | os.X_OK):
        raise ValueError("record-dir is not writable by the service user")
    return mount


def render(args, mount):
    root = Path(__file__).parent
    bindings = "\n".join(f"        {i} {i}" for i in range(args.channels))
    alsa = (root / "visualz_capture.conf.in").read_text()
    for key, value in {
        "HARDWARE": args.hardware,
        "CHANNELS": args.channels,
        "RATE": args.rate,
        "BINDINGS": bindings,
    }.items():
        alsa = alsa.replace(f"@{key}@", str(value))
    service = (root.parent / "visualz-recorder.service").read_text()
    mount_unit = output("systemd-escape", "--path", "--suffix=mount", mount["target"])
    for key, value in {
        "MOUNT": mount["target"],
        "MOUNT_UNIT": mount_unit,
        "UUID": mount["uuid"],
        "DEVICE": mount["maj:min"],
        "RECORD_DIR": args.record_dir,
        "HARDWARE": args.hardware,
        "CHANNELS": args.channels,
        "RATE": args.rate,
        "PORT": args.port,
    }.items():
        service = service.replace(f"@{key}@", str(value))
    destination = Path(args.render)
    destination.mkdir(parents=True, exist_ok=True)
    (destination / "visualz_capture.conf").write_text(alsa)
    (destination / "visualz-recorder.service").write_text(service)
    # verify cannot see transient mount units in the running manager.
    (destination / mount_unit).write_text(
        f"[Mount]\nWhat={mount['source']}\nWhere={mount['target']}\nType={mount['fstype']}\n"
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--hardware", required=True)
    parser.add_argument("--channels", type=int, required=True)
    parser.add_argument("--rate", type=int, required=True)
    parser.add_argument("--record-dir", required=True)
    parser.add_argument("--port", type=int, default=5212)
    parser.add_argument("--expected-uuid")
    parser.add_argument("--expected-mount")
    parser.add_argument("--expected-device")
    parser.add_argument(
        "--probe", action="store_true", help="negotiate native hardware without recording"
    )
    parser.add_argument("--render", help="render files after preflight; never installs them")
    args = parser.parse_args()
    try:
        parameters(args)
        mount = drive(
            args.record_dir, args.expected_uuid, args.expected_mount, args.expected_device
        )
        if args.probe:
            sys.path.insert(0, "/opt/visualz")
            from visualz.audio.device import NativePCM

            pcm = NativePCM(args.hardware, args.channels, args.rate, 10)  # ALSA S32_LE
            try:
                if pcm.info() != dict(channels=args.channels, rate=args.rate, format=10):
                    raise ValueError("hardware negotiated different channels/rate/format")
            finally:
                pcm.close()
        if args.render:
            render(args, mount)
    except (ValueError, OSError, subprocess.CalledProcessError, KeyError, IndexError) as exc:
        parser.exit(1, f"recorder preflight: {exc}\n")


if __name__ == "__main__":
    main()
