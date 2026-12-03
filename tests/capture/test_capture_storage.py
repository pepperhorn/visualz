import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from visualz.capture.storage import RecordingDrive


@pytest.fixture
def mount(tmp_path, monkeypatch):
    import visualz.capture.storage as storage
    import visualz.recorder.drives as recorder

    original_open, original_stat = os.open, Path.stat

    def open_mount(path, flags, *args, **kwargs):
        if path == Path("/srv/visualz-recordings"):
            path = tmp_path
        return original_open(path, flags, *args, **kwargs)

    def stat_label(path, *args, **kwargs):
        if str(path) == "/dev/disk/by-label/VZREC":
            return SimpleNamespace(st_mode=0o60660, st_rdev=os.makedev(8, 16))
        return original_stat(path, *args, **kwargs)

    monkeypatch.setattr(os, "open", open_mount)
    monkeypatch.setattr(Path, "stat", stat_label)
    monkeypatch.setattr(storage, "uuid_device", lambda uuid: "8:16")
    monkeypatch.setattr(storage, "mount_id", lambda fd: "123")
    monkeypatch.setattr(recorder, "mount_id", lambda fd: "123")
    entries = [("123", "8:16", Path("/srv/visualz-recordings"), "ext4")]
    monkeypatch.setattr(storage, "mounts", lambda: entries)
    return entries, tmp_path


def test_vzrec_pinning_creation_collision_and_space(mount):
    _, directory = mount
    drive = RecordingDrive("uuid")
    try:
        assert drive.check_space(1) > 0
        fd = drive.create("take.mp4")
        os.write(fd, b"video")
        os.close(fd)
        assert (directory / "take.mp4").read_bytes() == b"video"
        with pytest.raises(FileExistsError):
            drive.create("take.mp4")
        with pytest.raises(OSError, match="reserve"):
            drive.check_space(2**64)
    finally:
        drive.close()


@pytest.mark.parametrize(
    "entry",
    [
        ("123", "8:16", Path("/srv/visualz-recordings"), "xfs"),
        ("123", "8:17", Path("/srv/visualz-recordings"), "ext4"),
        ("123", "8:16", Path("/"), "ext4"),
        ("999", "8:16", Path("/srv/visualz-recordings"), "ext4"),
    ],
)
def test_refuses_wrong_filesystem_or_mount(mount, entry):
    entries, _ = mount
    entries[:] = [entry]
    with pytest.raises(OSError, match="mounted ext4"):
        RecordingDrive("uuid")


def test_rechecks_mount_before_writes(mount):
    entries, _ = mount
    drive = RecordingDrive("uuid")
    entries.clear()
    try:
        with pytest.raises(OSError, match="mounted ext4"):
            drive.create("unsafe.mp4")
    finally:
        drive.close()


def test_refuses_uuid_label_mismatch(mount, monkeypatch):
    monkeypatch.setattr("visualz.capture.storage.uuid_device", lambda uuid: "8:99")
    with pytest.raises(OSError, match="does not match"):
        RecordingDrive("wrong-uuid")


def test_creation_syncs_directory_entry(mount, monkeypatch):
    synced = []
    original = os.fsync

    def sync(fd):
        synced.append(fd)
        original(fd)

    monkeypatch.setattr(os, "fsync", sync)
    drive = RecordingDrive("uuid")
    try:
        fd = drive.create("durable.mp4")
        os.close(fd)
        assert synced == [drive.fd]
    finally:
        drive.close()


def test_discard_setup_file_uses_pinned_directory_and_checks_identity(mount):
    _, path = mount
    drive = RecordingDrive("uuid")
    fd = drive.create("setup.mp4")
    try:
        drive.discard("setup.mp4", fd)
        assert not (path / "setup.mp4").exists()
    finally:
        os.close(fd)
    fd = drive.create("replacement.mp4")
    try:
        (path / "replacement.mp4").unlink()
        (path / "replacement.mp4").write_bytes(b"another file")
        with pytest.raises(OSError, match="replaced"):
            drive.discard("replacement.mp4", fd)
        assert (path / "replacement.mp4").read_bytes() == b"another file"
    finally:
        os.close(fd)
        drive.close()


@pytest.mark.parametrize("failure_stage", ["validation", "sync"])
def test_create_failure_removes_own_file_and_allows_same_name_retry(
    mount, monkeypatch, failure_stage
):
    _, path = mount
    drive = RecordingDrive("uuid")
    failure = OSError("injected setup failure")

    def fail(*args):
        raise failure

    try:
        with monkeypatch.context() as fault:
            if failure_stage == "validation":
                fault.setattr("visualz.capture.storage.validate_descriptor", fail)
            else:
                fault.setattr(os, "fsync", fail)
            with pytest.raises(OSError) as caught:
                drive.create("same-take.mp4")
            assert caught.value is failure
            assert not (path / "same-take.mp4").exists()
        fd = drive.create("same-take.mp4")
        os.close(fd)
    finally:
        drive.close()


def test_create_rollback_preserves_replacement_and_original_error(mount, monkeypatch):
    _, path = mount
    drive = RecordingDrive("uuid")
    failure = OSError("directory sync failed")

    def replace_then_fail(fd):
        (path / "take.mp4").unlink()
        (path / "take.mp4").write_bytes(b"replacement")
        raise failure

    monkeypatch.setattr(os, "fsync", replace_then_fail)
    try:
        with pytest.raises(OSError) as caught:
            drive.create("take.mp4")
        assert caught.value is failure
        assert (path / "take.mp4").read_bytes() == b"replacement"
        assert any("replaced" in note for note in failure.__notes__)
    finally:
        drive.close()
