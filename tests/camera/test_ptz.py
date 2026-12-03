"""PTZ tests use the kernel ABI with a fake device, never a real camera."""

import errno
import struct
import time

import pytest

from visualz.camera import ptz


class FakeV4L2:
    def __init__(self, specs=None):
        self.specs = (
            specs
            if specs is not None
            else {
                "pan_absolute": (-468000, 468000, 3600),
                "tilt_absolute": (-324000, 324000, 7200),
                "zoom_absolute": (0, 100, 1),
                "pan_speed": (-160, 160, 1),
                "tilt_speed": (-120, 120, 1),
                "zoom_continuous": (-100, 100, 1),
                "brightness": (0, 255, 1),
            }
        )
        self.names = {ptz.CONTROL_IDS[n]: n for n in self.specs}
        self.values = dict.fromkeys(self.specs, 0)
        self.writes = []
        self.now = 0.0
        self.fail = set()
        self.flags = {}

    def __call__(self, fd, request, data):
        assert fd == 12  # Borrowed streaming descriptor; no open/configure calls.
        cid = struct.unpack_from("=I", data)[0]
        if cid not in self.names:
            raise OSError(errno.EINVAL, "Unsupported control")
        name = self.names[cid]
        if request == ptz.VIDIOC_QUERYCTRL:
            low, high, step = self.specs[name]
            data[:] = ptz.QUERY.pack(
                cid, 1, name.encode(), low, high, step, 0, self.flags.get(name, 0), 0, 0
            )
        elif request == ptz.VIDIOC_G_CTRL:
            struct.pack_into("=i", data, 4, self.values[name])
        else:
            assert request == ptz.VIDIOC_S_CTRL
            if name in self.fail:
                raise OSError(errno.EIO, "Device error")
            value = struct.unpack_from("=i", data, 4)[0]
            self.values[name] = value
            self.writes.append((self.now, name, value))

    def controller(self, **kwargs):
        return ptz.PTZController(12, ioctl=self, clock=lambda: self.now, autostart=False, **kwargs)

    def advance(self, controller, seconds=0.051):
        self.now += seconds
        controller.tick()


def test_discovery_ranges_image_controls_and_borrowed_stream_fd(monkeypatch):
    fake = FakeV4L2({name: (0, 100, 1) for name in ptz.CONTROL_IDS})
    monkeypatch.setattr(ptz.os, "open", lambda *a: pytest.fail("Must borrow fd"))
    monkeypatch.setattr(ptz.os, "close", lambda *a: pytest.fail("Must not close borrowed fd"))
    camera = fake.controller()
    assert set(camera.controls) == set(ptz.CONTROL_IDS)
    assert camera.has_ptz
    assert camera.controls["brightness"].step == 1
    assert camera.get("brightness") == 0
    assert camera.status()["controls"]["pan_absolute"]["maximum"] == 100
    camera.close()
    camera.close()
    with pytest.raises(ValueError, match="closed"):
        camera.set(brightness=1)


def test_no_ptz_and_disabled_or_read_only():
    fake = FakeV4L2({"brightness": (0, 100, 1), "pan_absolute": (0, 100, 1)})
    fake.flags["pan_absolute"] = ptz.DISABLED
    fake.flags["brightness"] = ptz.READ_ONLY
    camera = fake.controller()
    assert camera.status()["message"] == "no PTZ"
    assert "pan_absolute" not in camera.controls
    with pytest.raises(ValueError, match="read-only"):
        camera.set(brightness=3)
    assert not FakeV4L2({}).controller().has_ptz


def test_clamp_snap_and_reject_invalid_commands_atomically():
    fake = FakeV4L2()
    camera = fake.controller()
    assert camera.set(pan_absolute=999999, tilt_absolute=-999999, zoom_absolute=18.8) == {
        "pan_absolute": 468000,
        "tilt_absolute": -324000,
        "zoom_absolute": 19,
    }
    assert camera.set(pan_absolute=5401)["pan_absolute"] == 7200
    assert camera.set(tilt_absolute=-4000)["tilt_absolute"] == -7200
    for value in (float("nan"), float("inf")):
        with pytest.raises(ValueError, match="finite"):
            camera.set(brightness=90, zoom_absolute=value)
    with pytest.raises(KeyError):
        camera.set(unknown=1)
    for _ in range(4):
        fake.advance(camera)
    assert not any(name == "brightness" for _, name, _ in fake.writes)


def test_global_rate_limit_coalesces_latest_and_preserves_other_axes():
    fake = FakeV4L2()
    camera = fake.controller()
    camera.set(pan_absolute=3600, tilt_absolute=7200)
    camera.tick()
    for value in range(100):
        camera.set(zoom_absolute=value)
        camera.tick()
    camera.set(tilt_absolute=14400)
    assert len(fake.writes) == 1
    fake.advance(camera, 0.049)
    assert len(fake.writes) == 1
    fake.advance(camera, 0.002)
    fake.advance(camera)
    assert [entry[1:] for entry in fake.writes] == [
        ("pan_absolute", 3600),
        ("tilt_absolute", 14400),
        ("zoom_absolute", 99),
    ]
    assert all(b[0] - a[0] >= 0.05 for a, b in zip(fake.writes, fake.writes[1:]))


def test_stop_bypasses_rate_limit_clears_queued_motion_but_keeps_image_controls():
    fake = FakeV4L2()
    camera = fake.controller()
    camera.hold(pan_speed=500, tilt_speed=-500, zoom_continuous=50)
    camera.tick()
    assert fake.values["pan_speed"] == 160
    camera.set(brightness=45)
    camera.stop()
    assert fake.writes[-3:] == [(0, name, 0) for name in ptz.SPEEDS]
    for _ in range(5):
        fake.advance(camera)
    assert all(fake.values[name] == 0 for name in ptz.SPEEDS)
    assert fake.values["brightness"] == 45
    with pytest.raises(ValueError):
        camera.hold(zoom_absolute=4)


def test_stop_attempts_all_axes_even_if_one_fails():
    fake = FakeV4L2()
    camera = fake.controller()
    fake.fail.add("pan_speed")
    with pytest.raises(OSError):
        camera.stop()
    assert [n for _, n, _ in fake.writes] == ["tilt_speed", "zoom_continuous"]


def test_glide_interpolates_and_reaches_all_targets_without_speeds():
    fake = FakeV4L2(
        {name: limits for name, limits in FakeV4L2().specs.items() if name not in ptz.SPEEDS}
    )
    camera = fake.controller()
    target = {"pan_absolute": 36000, "tilt_absolute": -72000, "zoom_absolute": 100}
    camera.glide(target, duration=1)
    for _ in range(25):
        fake.advance(camera)
    assert {n: fake.values[n] for n in target} == target
    assert any(0 < value < 36000 for _, n, value in fake.writes if n == "pan_absolute")
    assert any(-72000 < value < 0 for _, n, value in fake.writes if n == "tilt_absolute")
    assert all(b[0] - a[0] >= 0.05 for a, b in zip(fake.writes, fake.writes[1:]))
    assert not camera.status()["moving"]
    assert not camera.status()["pending"]


def test_glide_stops_hold_and_can_be_cancelled_or_replaced():
    fake = FakeV4L2()
    camera = fake.controller()
    camera.hold(pan_speed=100)
    camera.tick()
    camera.glide({"pan_absolute": 36000}, duration=1)
    assert fake.values["pan_speed"] == 0
    fake.advance(camera, 0.5)
    assert fake.values["pan_absolute"] == 18000
    camera.stop()
    fake.advance(camera, 1)
    assert fake.values["pan_absolute"] == 18000
    camera.glide({"pan_absolute": -36000}, duration=0)
    fake.advance(camera)
    assert fake.values["pan_absolute"] == -36000
    camera.glide({"pan_absolute": 36000})
    camera.set(pan_absolute=0)
    for _ in range(25):
        fake.advance(camera)
    assert fake.values["pan_absolute"] == 0
    for duration in (-1, float("nan")):
        with pytest.raises(ValueError):
            camera.glide({"pan_absolute": 0}, duration)
    with pytest.raises(ValueError):
        camera.glide({"brightness": 0})


def test_owned_descriptor_is_closed_on_discovery_error(monkeypatch):
    monkeypatch.setattr(ptz.os, "open", lambda *a: 12)
    closed = []
    monkeypatch.setattr(ptz.os, "close", closed.append)

    def broken(*args):
        raise OSError(errno.EIO, "Disconnected")

    with pytest.raises(OSError):
        ptz.PTZController("/dev/video0", ioctl=broken)
    assert closed == [12]


def test_worker_writes_and_reports_device_errors_then_closes():
    fake = FakeV4L2()
    camera = ptz.PTZController(12, ioctl=fake)
    try:
        fake.fail.add("pan_absolute")
        camera.set(pan_absolute=10000)
        deadline = time.monotonic() + 2
        while not camera.status()["error"] and time.monotonic() < deadline:
            time.sleep(0.01)
        assert "Device error" in camera.status()["error"]
        assert all(fake.values[name] == 0 for name in ptz.SPEEDS)
        fake.fail.clear()
        camera.set(brightness=22)
        deadline = time.monotonic() + 2
        while fake.values["brightness"] != 22 and time.monotonic() < deadline:
            time.sleep(0.01)
        assert fake.values["brightness"] == 22
    finally:
        camera.close()
    assert not camera._thread.is_alive()


def test_absolute_move_stops_hold_and_hold_discards_queued_absolute():
    fake = FakeV4L2()
    camera = fake.controller()
    camera.hold(pan_speed=100)
    camera.tick()
    camera.set(pan_absolute=36000)
    assert fake.values["pan_speed"] == 0
    fake.advance(camera)
    assert fake.values["pan_absolute"] == 36000
    camera.set(tilt_absolute=7200)
    camera.hold(tilt_speed=50)
    fake.advance(camera)
    assert fake.values["tilt_absolute"] == 0
    assert fake.values["tilt_speed"] == 50
    with pytest.raises(ValueError, match="either"):
        camera.set(pan_absolute=0, pan_speed=100)


def test_close_joins_worker_and_closes_owned_fd_even_if_stop_fails(monkeypatch):
    fake = FakeV4L2()
    monkeypatch.setattr(ptz.os, "open", lambda *a: 12)
    closed = []
    monkeypatch.setattr(ptz.os, "close", closed.append)
    camera = ptz.PTZController("/dev/video0", ioctl=fake)
    fake.fail.add("pan_speed")
    with pytest.raises(OSError):
        camera.close()
    assert closed == [12]
    assert not camera._thread.is_alive()
    assert camera.status()["closed"]
