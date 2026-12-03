"""Off-device checks: all mount, USB and hardware commands are faked."""

import argparse
import ctypes
import ctypes.util
import importlib.util
import json
import os
import types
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
        **{"maj:min": f"{os.major(path.stat().st_dev)}:{os.minor(path.stat().st_dev)}"},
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
    original_stat = os.stat
    monkeypatch.setattr(
        config.os,
        "stat",
        lambda path, *args, **kwargs: (
            types.SimpleNamespace(st_rdev=original_stat(volume["target"]).st_dev)
            if str(path) == "/dev/sdz1"
            else original_stat(path, *args, **kwargs)
        ),
    )


@pytest.mark.parametrize(
    "channels,rate,hardware",
    [
        (32, 44100, "hw:XUSB,0"),
        (32, 48000, "hw:XUSB,0"),
        (18, 44100, "hw:XR18,0"),
        (18, 48000, "hw:XR18,0"),
    ],
)
def test_native_profiles(tmp_path, monkeypatch, channels, rate, hardware):
    monkeypatch.setattr(config, "MASKED_PATHS", ())  # Profile fixture is under /tmp.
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
        dict(port=3502),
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
    with pytest.raises(ValueError, match="missing or stacked"):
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
    command = next(line for line in text.splitlines() if line.startswith("ExecStart="))
    assert "--expected-uuid 1234-ABCD" in command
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

    monkeypatch.setattr(config, "MASKED_PATHS", ())  # Probe fixture is under /tmp.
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


@pytest.mark.parametrize("hidden_first", [True, False])
def test_stacked_mounts_refused(tmp_path, monkeypatch, hidden_first):
    hidden = mount(tmp_path)
    visible = mount(tmp_path, source="/dev/mmcblk0p2", uuid="SD-REPLACEMENT", fstype="ext4")
    rows = [hidden, visible] if hidden_first else [visible, hidden]
    calls = []

    def output(*args):
        calls.append(args)
        assert args[0] == "findmnt"
        assert "--list" in args and "--mountpoint" in args
        return json.dumps({"filesystems": rows})

    monkeypatch.setattr(config, "output", output)
    with pytest.raises(ValueError, match="stacked"):
        config.drive(str(tmp_path), expected_uuid=hidden["uuid"])
    assert len(calls) == 1
    assert not list(tmp_path.iterdir())


def test_visible_volume_mismatch_and_backing_device_pin(tmp_path, monkeypatch):
    volume = mount(tmp_path)
    volume["maj:min"] = "123:456"
    fake_drive(monkeypatch, volume)
    with pytest.raises(ValueError, match="visible destination"):
        config.drive(str(tmp_path))
    volume["maj:min"] = mount(tmp_path)["maj:min"]
    with pytest.raises(ValueError, match="backing device changed"):
        config.drive(str(tmp_path), expected_device="123:456")


@pytest.mark.parametrize("base", ["/home", "/root", "/run/user", "/tmp", "/var/tmp"])
@pytest.mark.parametrize("suffix", ["", "/takes", "/nested/takes"])
def test_sandbox_masks_rejected(base, suffix):
    with pytest.raises(ValueError, match="masked by the service sandbox"):
        config.parameters(settings(Path(base + suffix)))


@pytest.mark.parametrize(
    "base",
    ["/homework", "/rooted", "/run/users", "/tmp2", "/var/tmp2", "/mnt/takes", "/media/takes"],
)
def test_sandbox_path_boundaries(base, monkeypatch):
    monkeypatch.setattr(config.Path, "is_dir", lambda path: True)
    config.parameters(settings(Path(base)))


@pytest.fixture
def package_paths(tmp_path):
    source, destination = tmp_path / "source", tmp_path / "installed"
    for tree in ("visualz", "web"):
        (source / tree / "recorder").mkdir(parents=True)
        (destination / tree).mkdir(parents=True)
    for name in ("__init__", "__main__", "api", "capture", "drives", "recover", "service", "sim", "writer"):
        (source / "visualz/recorder" / f"{name}.py").write_text(f"# {name} fixture\n")
    (source / "visualz/__init__.py").write_text("")
    (source / "visualz/recorder/__main__.py").write_text(
        "import argparse\nparser = argparse.ArgumentParser()\n"
        "parser.add_argument('--expected-uuid')\nparser.parse_args()\n"
    )
    for name in ("index.html", "recorder.css", "recorder.js"):
        (source / "web/recorder" / name).write_text(f"{name} fixture\n")
    sentinel = destination / "web/index.html"
    sentinel.write_text("existing Visualz UI")
    return source, destination


def package_command(source, destination, install=False):
    return subprocess.run(
        [
            "bash",
            "-eu",
            "-c",
            'source "$1"; check_recorder_paths "$2" "$3"; check_recorder_cli "$2"; '
            + ('chown() { :; }; install_recorder_trees "$2" "$3"' if install else ":"),
            "fixture",
            str(DEPLOY / "alsa/install-paths.sh"),
            str(source),
            str(destination),
        ],
        capture_output=True,
        text=True,
    )


def test_package_python_and_web_together(package_paths):
    source, destination = package_paths
    result = package_command(source, destination, install=True)
    assert result.returncode == 0, result.stderr
    for tree in ("visualz", "web"):
        for file in (source / tree / "recorder").iterdir():
            assert (destination / tree / "recorder" / file.name).read_bytes() == file.read_bytes()
    assert (destination / "web/index.html").read_text() == "existing Visualz UI"


@pytest.mark.parametrize(
    "path",
    [
        "visualz/recorder/__main__.py",
        "visualz/recorder/drives.py",
        "visualz/recorder/recover.py",
        "web/recorder/index.html",
        "web/recorder/recorder.js",
        "web/recorder/recorder.css",
    ],
)
@pytest.mark.parametrize("replacement", ["missing", "directory"])
def test_partial_checkout_never_copies(package_paths, path, replacement):
    source, destination = package_paths
    (source / path).unlink()
    if replacement == "directory":
        (source / path).mkdir()
    result = package_command(source, destination, install=True)
    assert result.returncode != 0
    assert "incomplete recorder checkout" in result.stderr
    assert not (destination / "visualz/recorder").exists()
    assert not (destination / "web/recorder").exists()


def test_old_backend_never_copies(package_paths):
    source, destination = package_paths
    (source / "visualz/recorder/__main__.py").write_text(
        "import argparse\nargparse.ArgumentParser().parse_args()\n"
    )
    result = package_command(source, destination, install=True)
    assert result.returncode != 0
    assert "does not support required --expected-uuid" in result.stderr
    assert not (destination / "visualz/recorder").exists()
    assert not (destination / "web/recorder").exists()


@pytest.mark.parametrize("tree", ["visualz", "web"])
@pytest.mark.parametrize(
    "kind", ["symlink_source", "symlink_parent", "source_parent", "existing", "dangling"]
)
def test_package_refuses_alias_or_overwrite(package_paths, tree, kind):
    source, destination = package_paths
    if kind == "symlink_source":
        (source / tree / "recorder/alias").symlink_to(destination / "web/index.html")
    elif kind == "symlink_parent":
        (destination / tree).rename(destination / f"{tree}-original")
        (destination / tree).symlink_to(destination / f"{tree}-original")
    elif kind == "source_parent":
        (source / tree).rename(source / f"{tree}-original")
        (source / tree).symlink_to(source / f"{tree}-original")
    elif kind == "existing":
        (destination / tree / "recorder").mkdir()
    else:
        (destination / tree / "recorder").symlink_to(destination / "missing")
    result = package_command(source, destination, install=True)
    assert result.returncode != 0
    assert "refusing" in result.stderr
    assert (destination / "web/index.html").read_text() == "existing Visualz UI"


@pytest.mark.parametrize(
    "recorder,listener,visualz_pid,conflict",
    [
        ("LoadState=not-found\n", "", "0", None),
        ("LoadState=loaded\nExecStart=python3 -m visualz.recorder --port 5212\n", "", "0", None),
        ("LoadState=loaded\nExecStart=python3 -m visualz.recorder --port 3502\n", "", "0", "configured"),
        ("LoadState=loaded\nExecStart={ argv[]=python3 -m visualz.recorder --port=3502 ; }\n", "", "0", "configured"),
        ("LoadState=not-found\n", 'LISTEN 0 128 *:3502 *:* users:(("python3",pid=123,fd=7))', "123", None),
        ("LoadState=not-found\n", 'LISTEN 0 128 *:3502 *:* users:(("python3",pid=456,fd=7))', "123", "listener"),
        ("LoadState=not-found\n", "LISTEN 0 128 *:3502 *:*", "123", "listener"),
    ],
)
def test_control_port_upgrade_preflight(tmp_path, recorder, listener, visualz_pid, conflict):
    installer = (DEPLOY / "install.sh").read_text()
    function = installer.split("check_control_port() {\n", 1)[1].split("\ninstall_packages()", 1)[0]
    # Execute the production preflight and upgrade sequence with all mutations faked.
    upgrade = installer.split("# Run read-only preflights", 1)[1].split('if [[ -n $wifi_ssid ]]', 1)[0]
    upgrade = upgrade[upgrade.index("check_control_port\n"):]
    commands = tmp_path / "bin"
    commands.mkdir()
    for name, body in {
        "systemctl": 'case "$2" in visualz-recorder.service) printf "%s" "$RECORDER";; *) printf "LoadState=loaded\\nMainPID=%s\\n" "$VISUALZ_PID";; esac',
        "ss": 'printf "%s" "$LISTENER"',
    }.items():
        command = commands / name
        command.write_text("#!/bin/bash\n" + body + "\n")
        command.chmod(0o755)
    changed = tmp_path / "changed"
    result = subprocess.run(
        [
            "bash", "-euc",
            "check_control_port() {\n" + function
            + '\ninstall_packages() { echo packages >> "$CHANGED"; }'
            + '\ninstall_service() { echo service >> "$CHANGED"; }'
            + '\nplatform=ubuntu\n' + upgrade,
        ],
        env={**os.environ, "PATH": f"{commands}:{os.environ['PATH']}", "RECORDER": recorder,
             "LISTENER": listener, "VISUALZ_PID": visualz_pid, "CHANGED": str(changed)},
        capture_output=True, text=True,
    )
    if conflict:
        assert result.returncode != 0
        assert conflict in result.stderr
        assert "deploy/recorder-install.sh" in result.stderr
        assert "--port <other>" in result.stderr
        assert not changed.exists()
    else:
        assert result.returncode == 0, result.stderr
        assert changed.read_text() == "packages\nservice\n"
