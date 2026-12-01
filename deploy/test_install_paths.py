"""Exercise the installer's path preflight without touching system directories."""

import subprocess
from pathlib import Path

import pytest

HELPER = Path(__file__).with_name("install-paths.sh")


def check(destination, source):
    return subprocess.run(
        [
            "bash",
            "-c",
            'source "$1"; check_install_paths "$2" "$3"',
            "preflight",
            str(HELPER),
            str(destination),
            str(source),
        ],
        capture_output=True,
        text=True,
    )


@pytest.mark.parametrize("name", [".", "visualz", "web", "tools"])
@pytest.mark.parametrize("kind", ["symlink", "file", "dangling"])
def test_refuse_unsafe_destinations(tmp_path, name, kind):
    destination = tmp_path / "install"
    unrelated = tmp_path / "unrelated"
    unrelated.mkdir()
    sentinel = unrelated / "keep.txt"
    sentinel.write_text("do not delete")
    if name != ".":
        destination.mkdir()
    target = destination / name
    if kind == "file":
        target.write_text("unexpected file")
    else:
        target.symlink_to(unrelated if kind == "symlink" else tmp_path / "missing")
    result = check(destination, tmp_path / "source")
    assert result.returncode != 0
    assert "refusing" in result.stderr
    assert sentinel.read_text() == "do not delete"


def test_refuse_aliased_or_nested_source(tmp_path):
    destination = tmp_path / "install"
    destination.mkdir()
    alias = tmp_path / "alias"
    alias.symlink_to(destination)
    assert check(destination, alias).returncode != 0
    assert check(destination, destination / "web" / "checkout").returncode != 0


def test_refuse_symlink_ancestor(tmp_path):
    real = tmp_path / "real"
    real.mkdir()
    alias = tmp_path / "alias"
    alias.symlink_to(real)
    assert check(alias / "install", tmp_path / "source").returncode != 0


def test_accept_missing_or_real_destinations(tmp_path):
    destination = tmp_path / "install"
    assert check(destination, tmp_path / "source").returncode == 0
    destination.mkdir()
    for name in ("visualz", "web", "tools"):
        (destination / name).mkdir()
    assert check(destination, tmp_path / "source").returncode == 0


def test_service_uses_saved_resolution():
    service = Path(__file__).with_name("visualz.service").read_text()
    command = next(line for line in service.splitlines() if line.startswith("ExecStart="))
    assert "--size" not in command
