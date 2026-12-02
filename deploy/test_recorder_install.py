"""Off-device checks: all mount, USB and hardware commands are faked."""

import argparse
import ctypes
import ctypes.util
import importlib.util
import json
from pathlib import Path
import shutil
import subprocess

import pytest

DEPLOY = Path(__file__).parent
spec = importlib.util.spec_from_file_location("recorder_config", DEPLOY / "alsa/recorder-config.py")
config = importlib.util.module_from_spec(spec)
spec.loader.exec_module(config)


def settings(path, **overrides):
    values = dict(
        hardware="hw:XUSB,0",
        channels=32,
        rate=44100,
        port=5212,
        record_dir=str(path),
        render=str(path / "render"),
    )
    values.update(overrides)
    return argparse.Namespace(**values)


def mount(path, **overrides):
    values = dict(
        target=str(path),
        source="/dev/sdz1",
        fstype="vfat",
        uuid="1234-ABCD",
        options="rw,nosuid,nodev",
    )
    values.update(overrides)
    return values


def fake_drive(monkeypatch, volume, transport="usb"):
    def output(*args):
        if args[0] == "findmnt":
            return json.dumps({"filesystems": [volume]})
        assert args == ("lsblk", "--inverse", "--noheadings", "--output", "TRAN", "/dev/sdz1")
        return transport

    monkeypatch.setattr(config, "output", output)


@pytest.mark.parametrize(
    "channels,rate,hardware",
    [
        (32, 44100, "hw:XUSB,0"),
        (32, 48000, "hw:XUSB,0"),
        (18, 44100, "hw:XR18,0"),
        (18, 48000, "hw:XR18,0"),
    ],
)
def test_native_profiles(tmp_path, channels, rate, hardware):
    config.parameters(settings(tmp_path, channels=channels, rate=rate, hardware=hardware))


@pytest.mark.parametrize(
    "changes",
    [
        dict(channels=2),
        dict(channels=0),
        dict(rate=96000),
        dict(rate=0),
        dict(hardware="plughw:XUSB,0"),
        dict(hardware='hw:X"USB,0'),
        dict(port=5211),
        dict(port=80),
        dict(port=65536),
        dict(record_dir="relative"),
        dict(record_dir="/missing/usb"),
    ],
)
def test_invalid_parameters(tmp_path, changes):
    with pytest.raises(ValueError):
        config.parameters(settings(tmp_path, **changes))


def test_symlink_destination_refused(tmp_path):
    alias = tmp_path / "alias"
    alias.symlink_to(tmp_path, target_is_directory=True)
    with pytest.raises(ValueError, match="symlinks"):
        config.parameters(settings(alias))


@pytest.mark.parametrize(
    "changes,transport",
    [
        (dict(target="/", fstype="ext4"), ""),
        (dict(fstype="tmpfs"), "usb"),
        (dict(uuid=None), "usb"),
        (dict(options="ro"), "usb"),
        ({}, "mmc"),
        ({}, "sata"),
    ],
)
def test_no_sd_or_other_fallback(tmp_path, monkeypatch, changes, transport):
    sentinel = tmp_path / "existing-take.wav"
    sentinel.write_bytes(b"untouched")
    fake_drive(monkeypatch, mount(tmp_path, **changes), transport)
    with pytest.raises(ValueError):
        config.drive(str(tmp_path))
    assert sentinel.read_bytes() == b"untouched"
    assert list(tmp_path.iterdir()) == [sentinel]


def test_absent_mount_and_changed_identity(tmp_path, monkeypatch):
    fake_drive(monkeypatch, mount(tmp_path))
    with pytest.raises(ValueError, match="UUID changed"):
        config.drive(str(tmp_path), expected_uuid="other")
    with pytest.raises(ValueError, match="mount disappeared"):
        config.drive(str(tmp_path), expected_mount="/missing/usb")
    monkeypatch.setattr(config, "output", lambda *args: '{"filesystems": []}')
    with pytest.raises(IndexError):
        config.drive(str(tmp_path))


def test_not_writable(tmp_path, monkeypatch):
    fake_drive(monkeypatch, mount(tmp_path))
    monkeypatch.setattr(config.os, "access", lambda *args: False)
    with pytest.raises(ValueError, match="not writable"):
        config.drive(str(tmp_path))


@pytest.mark.parametrize("channels,rate", [(32, 44100), (18, 48000)])
def test_render_and_systemd_syntax(tmp_path, channels, rate):
    args = settings(tmp_path, channels=channels, rate=rate)
    config.render(args, mount(tmp_path))
    rendered = Path(args.render)
    alsa = (rendered / "visualz_capture.conf").read_text()
    unit = rendered / "visualz-recorder.service"
    text = unit.read_text()
    assert f"channels {channels}" in alsa and f"rate {rate}" in alsa
    assert f"{channels - 1} {channels - 1}" in alsa
    lib = ctypes.CDLL(ctypes.util.find_library("asound"))
    tree, stream = ctypes.c_void_p(), ctypes.c_void_p()
    lib.snd_input_buffer_open.argtypes = [
        ctypes.POINTER(ctypes.c_void_p),
        ctypes.c_char_p,
        ctypes.c_ssize_t,
    ]
    assert lib.snd_config_top(ctypes.byref(tree)) == 0
    data = alsa.encode()
    assert lib.snd_input_buffer_open(ctypes.byref(stream), data, len(data)) == 0
    try:
        assert lib.snd_config_load(tree, stream) == 0
    finally:
        lib.snd_input_close(stream)
        lib.snd_config_delete(tree)
    assert "type dsnoop" in alsa and "type plug" not in alsa
    assert "ipc_perm 0600" in alsa and "ipc_key_add_uid false" in alsa
    assert "@" not in text
    assert "User=visualz" in text and "PrivateIPC=no" in text
    assert "--device visualz_capture" in text
    assert "--expected-uuid 1234-ABCD" in text
    assert f"ReadWritePaths={tmp_path}" in text
    assert "BindsTo=" in text and "ConditionPathIsMountPoint=" in text
    assert "--host 0.0.0.0 --port 5212" in text
    result = subprocess.run(
        ["systemd-analyze", "verify", str(unit)], capture_output=True, text=True
    )
    assert result.returncode == 0, result.stderr


def test_shell_and_help():
    subprocess.run(["bash", "-n", str(DEPLOY / "recorder-install.sh")], check=True)
    if shutil.which("shellcheck"):
        subprocess.run(["shellcheck", str(DEPLOY / "recorder-install.sh")], check=True)
    result = subprocess.run(
        ["bash", str(DEPLOY / "recorder-install.sh"), "--help"],
        capture_output=True,
        text=True,
        check=True,
    )
    assert "Does not start services" in result.stdout


@pytest.mark.parametrize("applied_rate,success", [(44100, True), (48000, False)])
def test_probe_rejects_negotiated_rate_change(tmp_path, monkeypatch, capsys, applied_rate, success):
    import sys
    import types

    closed = []

    class PCM:
        def __init__(self, hardware, channels, rate, fmt):
            assert (hardware, channels, rate, fmt) == ("hw:XUSB,0", 32, 44100, 10)

        def info(self):
            return dict(channels=32, rate=applied_rate, format=10)

        def close(self):
            closed.append(True)

    monkeypatch.setitem(sys.modules, "visualz.audio.device", types.SimpleNamespace(NativePCM=PCM))
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "preflight",
            "--hardware",
            "hw:XUSB,0",
            "--channels",
            "32",
            "--rate",
            "44100",
            "--record-dir",
            str(tmp_path),
            "--probe",
        ],
    )
    fake_drive(monkeypatch, mount(tmp_path))
    if success:
        config.main()
    else:
        with pytest.raises(SystemExit) as error:
            config.main()
        assert error.value.code == 1
        assert "negotiated different" in capsys.readouterr().err
    assert closed == [True]
    assert not list(tmp_path.iterdir())


def test_subdirectory_is_not_a_mount(tmp_path, monkeypatch):
    subdirectory = tmp_path / "takes"
    subdirectory.mkdir()
    fake_drive(monkeypatch, mount(tmp_path))
    with pytest.raises(ValueError, match="mount point itself"):
        config.drive(str(subdirectory))
