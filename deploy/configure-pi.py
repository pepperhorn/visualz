#!/usr/bin/python3
"""Apply the Pi 2/3 display settings to a supplied boot directory."""

import argparse
import re
from pathlib import Path


def configure(boot):
    config, cmdline = boot / "config.txt", boot / "cmdline.txt"
    original_config, original_cmdline = config.read_text(), cmdline.read_text()
    # Keep the original image's settings for manual rollback, including on reruns.
    for path in (config, cmdline):
        backup = path.with_name(path.name + ".visualz.bak")
        if not backup.exists():
            backup.write_bytes(path.read_bytes())
    unmanaged = re.sub(
        r"\n?# visualz:begin\n.*?# visualz:end\n?", "\n", original_config, flags=re.S
    )
    lines = unmanaged.splitlines()
    replaced_setting = re.compile(
        r"\s*(dtoverlay\s*=\s*vc4-(?:f)?kms-v3d(?:,.*)?(?:\s*#.*)?"
        r"|gpu_mem\s*=.*|disable_fw_kms_setup\s*=.*)\s*$"
    )
    lines = [
        "# visualz replaced: " + line if replaced_setting.fullmatch(line) else line
        for line in lines
        if line.strip() != "include visualz-config.txt"
    ]
    # An explicit [all] prevents an image's final board filter hiding the include.
    config.write_text(
        "\n".join(lines).rstrip()
        + "\n# visualz:begin\n[all]\ninclude visualz-config.txt\n# visualz:end\n"
    )
    tokens = original_cmdline.split()
    tokens = [token for token in tokens if not token.startswith("video=HDMI-A-1:")]
    tokens.append("video=HDMI-A-1:1280x720@60D")
    cmdline.write_text(" ".join(tokens) + "\n")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("boot", type=Path)
    configure(parser.parse_args().boot)
