"""Off-device checks for boot edits; no root privileges or device access."""

import importlib.util
import errno
import os
import subprocess

import pytest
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
    assert "\n[all]\ngpu_mem=128\ninclude visualz-config.txt\n" in edited
    assert "gpu_mem=" not in (tmp_path / "visualz-config.txt").read_text()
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


@pytest.mark.parametrize("failure_at", range(1, 6))
def test_flush_failure_preserves_all_live_boot_files(tmp_path, monkeypatch, failure_at):
    originals = {
        "config.txt": "# original\n[all]\ngpu_mem=64\n",
        "cmdline.txt": "root=PARTUUID=abc rootwait\n",
        "visualz-config.txt": "# previous include\n",
    }
    for name, text in originals.items():
        (tmp_path / name).write_text(text)
    real_fsync = os.fsync
    calls = 0

    def fail_flush(fd):
        nonlocal calls
        calls += 1
        if calls == failure_at:
            raise OSError(errno.ENOSPC, "injected full disk")
        real_fsync(fd)

    monkeypatch.setattr(module.os, "fsync", fail_flush)
    with pytest.raises(OSError, match="injected full disk"):
        module.configure(tmp_path)
    assert {path.name: path.read_text() for path in tmp_path.iterdir()} == originals


def test_short_write_preserves_originals(tmp_path):
    (tmp_path / "config.txt").write_text("# long original\n" * 10)
    (tmp_path / "cmdline.txt").write_text("root=PARTUUID=abc rootwait\n")
    originals = {path.name: path.read_bytes() for path in tmp_path.iterdir()}
    script = """
import resource, runpy, signal, sys
signal.signal(signal.SIGXFSZ, signal.SIG_IGN)
resource.setrlimit(resource.RLIMIT_FSIZE, (40, 40))
sys.argv = [sys.argv[1], sys.argv[2]]
runpy.run_path(sys.argv[0], run_name="__main__")
"""
    result = subprocess.run(
        [os.sys.executable, "-c", script, str(Path(module.__file__)), str(tmp_path)],
        capture_output=True,
        text=True,
    )
    assert result.returncode != 0
    assert "File too large" in result.stderr
    assert {path.name: path.read_bytes() for path in tmp_path.iterdir()} == originals


def test_all_staged_files_are_flushed_before_atomic_replacement(tmp_path, monkeypatch):
    (tmp_path / "config.txt").write_text("# original\n")
    (tmp_path / "cmdline.txt").write_text("root=PARTUUID=abc\n")
    real_replace, real_fsync = os.replace, os.fsync
    flushed = 0
    replacements = []

    def flush(fd):
        nonlocal flushed
        real_fsync(fd)
        flushed += 1

    def replace(source, destination):
        assert flushed == 5
        assert source.parent == destination.parent == tmp_path
        replacements.append(destination.name)
        real_replace(source, destination)

    monkeypatch.setattr(module.os, "replace", replace)
    monkeypatch.setattr(module.os, "fsync", flush)
    module.configure(tmp_path)
    assert replacements[-1] == "config.txt"
    assert flushed == 6  # Includes directory metadata after the renames.
    assert not list(tmp_path.glob(".*"))


@pytest.mark.parametrize(
    "text, expected",
    [
        (
            'root=x  label="two  spaces" video=HDMI-A-1:old\n',
            'root=x  label="two  spaces" video=HDMI-A-1:1280x720@60D\n',
        ),
        (
            'root=x  label="two  spaces" -- init="keep  this" video=HDMI-A-1:init\n',
            'root=x  label="two  spaces" video=HDMI-A-1:1280x720@60D -- init="keep  this" video=HDMI-A-1:init\n',
        ),
        (
            "root=x video=HDMI-A-1:old video=HDMI-A-2:keep -- init\n",
            "root=x video=HDMI-A-1:1280x720@60D video=HDMI-A-2:keep -- init\n",
        ),
        ("root=x\n", "root=x video=HDMI-A-1:1280x720@60D\n"),
    ],
)
def test_cmdline_preserves_unrelated_text_and_init_boundary(text, expected):
    assert module.hdmi_cmdline(text) == expected
    assert module.hdmi_cmdline(expected) == expected
