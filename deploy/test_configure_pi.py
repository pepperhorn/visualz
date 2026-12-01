"""Off-device checks for boot edits; no root privileges or device access."""

import importlib.util
from pathlib import Path

spec = importlib.util.spec_from_file_location(
    "configure_pi", Path(__file__).with_name("configure-pi.py")
)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def test_boot_edits_preserve_settings_and_original_backups(tmp_path):
    config = "# image\n[all]\ndtoverlay=vc4-fkms-v3d\ngpu_mem=64\ndtoverlay=vc4-kms-v3d # image default\n[pi4]\narm_boost=1\n"
    cmdline = "console=serial0,115200 root=PARTUUID=abc rootwait video=HDMI-A-1:1920x1080@60\n"
    (tmp_path / "config.txt").write_text(config)
    (tmp_path / "cmdline.txt").write_text(cmdline)
    module.configure(tmp_path)
    edited = (tmp_path / "config.txt").read_text()
    assert "arm_boost=1" in edited
    assert "\n[all]\ninclude visualz-config.txt\n" in edited
    assert "\ndtoverlay=vc4-fkms-v3d\n" not in edited
    assert "\ndtoverlay=vc4-kms-v3d # image default\n" not in edited
    tokens = (tmp_path / "cmdline.txt").read_text().split()
    assert tokens == [
        "console=serial0,115200",
        "root=PARTUUID=abc",
        "rootwait",
        "video=HDMI-A-1:1280x720@60D",
    ]
    module.configure(tmp_path)
    assert (tmp_path / "config.txt").read_text() == edited
    assert (tmp_path / "cmdline.txt").read_text().split() == tokens
    assert (tmp_path / "config.txt.visualz.bak").read_text() == config
    assert (tmp_path / "cmdline.txt.visualz.bak").read_text() == cmdline
