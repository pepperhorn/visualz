"""Check the device setup in isolation, without changing host udev or users."""

from pathlib import Path
import subprocess


DEPLOY = Path(__file__).parent


def test_dmx_install_commands():
    script = (DEPLOY / "install.sh").read_text()
    start = script.index("    for group in video")
    end = script.index("    # Stop before replacing code;")
    body = script[start:end]
    result = subprocess.run(
        [
            "bash",
            "-eu",
            "-c",
            """
source_dir=$1
getent() { return 0; }
id() { return 0; }
usermod() { printf 'usermod %s\\n' "$*"; }
install() { printf 'install %s\\n' "$*"; }
udevadm() { printf 'udevadm %s\\n' "$*"; }
"""
            + body,
            "fixture",
            str(DEPLOY.parent),
        ],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    assert "usermod -a -G video,render,audio,input,dialout visualz" in result.stdout
    assert (
        f"install -m 0644 {DEPLOY}/udev/99-visualz-dmx.rules /etc/udev/rules.d/99-visualz-dmx.rules"
        in result.stdout
    )
    assert "udevadm control --reload-rules" in result.stdout
    assert "udevadm trigger --subsystem-match=tty" in result.stdout
    assert (
        "python3-serial"
        in script[script.index("install_packages()") : script.index("configure_pi()")]
    )


def test_dmx_udev_rule():
    rule = (DEPLOY / "udev/99-visualz-dmx.rules").read_text()
    assert 'SUBSYSTEM=="tty"' in rule
    assert 'ATTRS{idVendor}=="0403"' in rule
    assert 'ATTRS{idProduct}=="6001"' in rule
    assert 'SYMLINK+="visualz-dmx"' in rule
    assert 'GROUP="dialout", MODE="0660"' in rule
