#!/usr/bin/python3
"""Apply the Pi 2/3 display settings to a supplied boot directory."""

import argparse
import os
import re
import tempfile
from pathlib import Path


HDMI_MODE = "video=HDMI-A-1:1280x720@60D"


def hdmi_cmdline(text):
    """Edit only HDMI kernel tokens, preserving quoted values and init arguments."""
    edits = []
    boundary = None
    for match in re.finditer(r'(?:[^\s"]+|"[^"]*")+', text):
        token = match.group().replace('"', "")
        if token == "--":
            boundary = match.start()
            break
        if token.startswith("video=HDMI-A-1:"):
            edits.append((match.start(), match.end(), HDMI_MODE if not edits else ""))
    if not edits:
        position = boundary if boundary is not None else len(text.rstrip())
        replacement = HDMI_MODE + " " if boundary is not None else " " + HDMI_MODE
        edits.append((position, position, replacement))
    for start, end, replacement in reversed(edits):
        text = text[:start] + replacement + text[end:]
    return text


def stage_file(path, contents):
    """Write and flush beside the destination; leave the active file untouched."""
    fd, name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    staged = Path(name)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(contents)
            stream.flush()
            os.fchmod(stream.fileno(), 0o644)
            os.fsync(stream.fileno())
    except BaseException:
        staged.unlink()
        raise
    return staged


def boot_inputs(boot):
    """Refuse boot-file selection that requires interpreting firmware filters."""
    original_config = (boot / "config.txt").read_text()
    for number, line in enumerate(original_config.splitlines(), 1):
        directive = line.split("#", 1)[0].strip()
        key, separator, value = directive.partition("=")
        key = key.strip()
        if separator and key in {"cmdline", "os_prefix"}:
            expected = "cmdline.txt" if key == "cmdline" else ""
            if value.strip() != expected:
                raise ValueError(
                    f"config.txt:{number}: unsupported {directive!r}; "
                    "use the default cmdline.txt with no os_prefix before installing"
                )
        if separator and key == "upstream_kernel" and value.strip() != "0":
            raise ValueError(
                f"config.txt:{number}: unsupported {directive!r}; "
                "disable upstream_kernel before installing; it can select upstream/cmdline.txt"
            )
        include = re.fullmatch(r"include\s+(.+)", directive)
        if include and include[1] != "visualz-config.txt":
            raise ValueError(
                f"config.txt:{number}: unsupported custom include {include[1]!r}; "
                "boot-file selection cannot be verified; review and consolidate "
                "the boot configuration before installing"
            )
    return original_config, (boot / "cmdline.txt").read_text()


def configure(boot):
    original_config, original_cmdline = boot_inputs(boot)
    config, cmdline = boot / "config.txt", boot / "cmdline.txt"
    unmanaged = re.sub(
        r"\n?# visualz:begin\n.*?# visualz:end\n?", "\n", original_config, flags=re.S
    )
    lines = unmanaged.splitlines()
    replaced_setting = re.compile(
        r"\s*(dtoverlay\s*=\s*vc4-(?:f)?kms-v3d(?:,.*)?(?:\s*#.*)?"
        r"|gpu_mem(?:_256|_512|_1024)?\s*=.*|disable_fw_kms_setup\s*=.*)\s*$"
    )
    lines = [
        "# visualz replaced: " + line if replaced_setting.fullmatch(line) else line
        for line in lines
        if line.split("#", 1)[0].strip() != "include visualz-config.txt"
    ]
    # Firmware requires gpu_mem in the main file, outside any board filter.
    new_config = (
        "\n".join(lines).rstrip()
        + "\n# visualz:begin\n[all]\ngpu_mem=128\ninclude visualz-config.txt\n# visualz:end\n"
    )
    replacements = {
        boot / "visualz-config.txt": Path(__file__).with_name("pi-config.txt").read_bytes(),
        cmdline: hdmi_cmdline(original_cmdline).encode(),
        config: new_config.encode(),
    }
    # Keep first-install originals for rollback. Stage backups and all new files
    # before replacing anything, so a short write or full disk cannot truncate boot.
    backups = {
        path.with_name(path.name + ".visualz.bak"): path.read_bytes()
        for path in (config, cmdline)
        if not path.with_name(path.name + ".visualz.bak").exists()
    }
    staged = {}
    try:
        for path, contents in (backups | replacements).items():
            staged[path] = stage_file(path, contents)
        for path, temporary in staged.items():
            os.replace(temporary, path)
        directory_fd = os.open(boot, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
    finally:
        for temporary in staged.values():
            temporary.unlink(missing_ok=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("boot", type=Path)
    parser.add_argument("--check", action="store_true", help="Validate boot inputs without writing")
    args = parser.parse_args()
    try:
        if args.check:
            boot_inputs(args.boot)
        else:
            configure(args.boot)
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
