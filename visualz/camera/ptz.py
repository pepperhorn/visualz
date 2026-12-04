"""Standard UVC controls; no stream configuration or buffer ownership.

Use PTZController(device_path), or pass a borrowed V4L2 fd. Public commands
queue writes on a worker; status() reports worker errors. close() stops motion.
Stop writes bypass the 20 Hz limit so release never waits behind queued moves.
"""

from dataclasses import asdict, dataclass
import errno
import fcntl
import math
import os
import struct
from threading import Condition, Event, Thread
import time


VIDIOC_QUERYCTRL = 0xC0445624
VIDIOC_G_CTRL = 0xC008561B
VIDIOC_S_CTRL = 0xC008561C
DISABLED, READ_ONLY, WRITE_ONLY = 1, 4, 0x40
DEVICE_GONE = {errno.ENODEV, errno.ENXIO, errno.ESHUTDOWN, errno.EBADF}
QUERY = struct.Struct("=II32siiiiIII")
CONTROL_IDS = {
    "brightness": 0x980900,
    "contrast": 0x980901,
    "saturation": 0x980902,
    "white_balance_automatic": 0x98090C,
    "gain": 0x980913,
    "power_line_frequency": 0x980918,
    "white_balance_temperature": 0x98091A,
    "sharpness": 0x98091B,
    "backlight_compensation": 0x98091C,
    "exposure_auto": 0x9A0901,
    "exposure_absolute": 0x9A0902,
    "exposure_auto_priority": 0x9A0903,
    "pan_absolute": 0x9A0908,
    "tilt_absolute": 0x9A0909,
    "zoom_absolute": 0x9A090D,
    "zoom_continuous": 0x9A090F,
    "pan_speed": 0x9A0920,
    "tilt_speed": 0x9A0921,
}
POSITIONS = ("pan_absolute", "tilt_absolute", "zoom_absolute")
SPEEDS = ("pan_speed", "tilt_speed", "zoom_continuous")


@dataclass(frozen=True)
class Control:
    id: int
    name: str
    minimum: int
    maximum: int
    step: int
    default: int
    flags: int
    type: int

    @property
    def writable(self):
        return not self.flags & (DISABLED | READ_ONLY)

    @property
    def readable(self):
        return not self.flags & (DISABLED | WRITE_ONLY)

    def normalize(self, value):
        if not math.isfinite(value):
            raise ValueError("Control value must be finite")
        value = min(self.maximum, max(self.minimum, value))
        step = max(1, self.step)
        index = math.floor((value - self.minimum) / step + 0.5)
        index = min(index, (self.maximum - self.minimum) // step)
        return self.minimum + index * step


def discover_controls(fd, ioctl=fcntl.ioctl):
    """Query standard PTZ and image controls, including on a streaming fd."""
    result = {}
    for name, control_id in CONTROL_IDS.items():
        data = bytearray(QUERY.size)
        struct.pack_into("=I", data, 0, control_id)
        try:
            ioctl(fd, VIDIOC_QUERYCTRL, data)
        except OSError as exc:
            if exc.errno == errno.EINVAL:
                continue
            raise
        cid, kind, label, low, high, step, default, flags, _, _ = QUERY.unpack(data)
        if flags & DISABLED:
            continue
        result[name] = Control(
            cid,
            label.split(b"\0")[0].decode(errors="replace"),
            low,
            high,
            step,
            default,
            flags,
            kind,
        )
    return result


class HoldCancellation(Event):
    """Order disconnect against a speed's commit without waiting for device I/O."""

    def __init__(self):
        super().__init__()
        self.claim_condition = Condition()

    def set(self):
        with self.claim_condition:
            super().set()

    def claim(self, expires, clock):
        with self.claim_condition:
            committed = not self.is_set() and clock() < expires
            return committed  # A successful claim cannot be revoked by a later disconnect.


class PTZController:
    """Serialize commands at most once per 50 ms, retaining each latest value.

    An integer device is borrowed and never closed. A path opens a control-only
    handle; it does not request capture buffers or interrupt an existing stream.
    Tests may disable the worker and call tick() with an injected clock.
    """

    interval = 0.05

    def __init__(self, device, *, ioctl=fcntl.ioctl, clock=time.monotonic, autostart=True):
        self._owned = not isinstance(device, int)
        self.fd = os.open(device, os.O_RDWR | os.O_NONBLOCK) if self._owned else device
        self._ioctl, self._clock = ioctl, clock
        try:
            self.controls = discover_controls(self.fd, ioctl)
        except BaseException:
            if self._owned:
                os.close(self.fd)
            raise
        self._condition = Condition()
        self._pending = {}
        self._hold_guards = {}
        self._last_written = {}
        self._active_speeds = set()
        self._stop_pending = set()
        self._last_stop_attempt = -math.inf
        self._closing = False
        self._glide = None
        self._last_write = -math.inf
        self._closed = False
        self._gone = False
        self._error = None
        self._thread = None
        if autostart:
            self._thread = Thread(target=self._run, name="camera-ptz", daemon=True)
            self._thread.start()

    @property
    def has_ptz(self):
        return any(
            name in self.controls and self.controls[name].writable for name in POSITIONS + SPEEDS
        )

    def _check_open(self):
        if self._closed or self._closing:
            raise ValueError("PTZ controller is closed or closing")

    def _normalize(self, name, value):
        control = self.controls[name]
        if not control.writable:
            raise ValueError(f"{name} is read-only")
        return control.normalize(value)

    def _read(self, name):
        if not self.controls[name].readable:
            raise ValueError(f"{name} is write-only")
        data = bytearray(struct.pack("=Ii", self.controls[name].id, 0))
        try:
            self._ioctl(self.fd, VIDIOC_G_CTRL, data)
        except OSError as exc:
            self._motion_error(exc)
            raise
        return struct.unpack("=Ii", data)[1]

    def _write(self, name, value):
        data = bytearray(struct.pack("=Ii", self.controls[name].id, value))
        self._last_write = self._clock()
        if name in SPEEDS and value:
            self._active_speeds.add(name)  # A failed ioctl may still have reached the device.
        self._ioctl(self.fd, VIDIOC_S_CTRL, data)
        self._last_written[name] = value
        if name in SPEEDS and value == 0:
            self._active_speeds.discard(name)

    def get(self, name):
        with self._condition:
            self._check_open()
            return self._read(name)

    def status(self):
        with self._condition:
            return dict(
                ptz=self.has_ptz,
                message=None if self.has_ptz else "no PTZ",
                controls={name: {**asdict(c), "readable": c.readable, "writable": c.writable}
                          for name, c in self.controls.items()},
                last_written=dict(self._last_written),
                moving=None
                if self._gone
                else bool(self._glide or self._active_speeds or self._stop_pending),
                gone=self._gone,
                pending=bool(self._pending or self._stop_pending),
                stop_pending=sorted(self._stop_pending),
                closing=self._closing,
                error=self._error,
                closed=self._closed,
            )

    def set(self, **values):
        """Queue named controls atomically; return the clamped, snapped values."""
        with self._condition:
            self._check_open()
            values = {name: self._normalize(name, value) for name, value in values.items()}
            if self._stop_pending and any(n in POSITIONS + SPEEDS for n in values):
                raise ValueError("Stop pending; motion is blocked")
            if any(n in POSITIONS for n in values) and any(n in SPEEDS for n in values):
                raise ValueError("Use either absolute or speed controls in one command")
            if self._glide and any(name in POSITIONS + SPEEDS for name in values):
                self._cancel_motion()
            if any(name in POSITIONS for name in values):
                for name in SPEEDS:
                    self._pending.pop(name, None)
                if self._active_speeds:
                    self._request_stop()
                    self._check_open()
            elif any(name in SPEEDS for name in values):
                for name in POSITIONS:
                    self._pending.pop(name, None)
            for name in values:
                self._hold_guards.pop(name, None)
            self._pending.update(values)
            self._condition.notify()
            return values

    def _cancel_motion(self):
        self._glide = None
        self._hold_guards.clear()
        for name in POSITIONS + SPEEDS:
            self._pending.pop(name, None)

    def hold(self, *, _guard=None, **speeds):
        """Queue speeds; an optional nonblocking guard commits each write at dispatch."""
        if not speeds or any(name not in SPEEDS for name in speeds):
            raise ValueError("Hold requires speed controls")
        with self._condition:
            values = self.set(**speeds)
            for name in values:
                self._hold_guards[name] = _guard
            return values

    def _request_stop(self):
        self._cancel_motion()
        self._stop_pending.update(
            name for name in SPEEDS if name in self.controls and self.controls[name].writable
        )
        self._condition.notify()
        self._retry_stop()

    def _retry_stop(self):
        """One bounded pass; retain each axis until its zero write succeeds."""
        self._last_stop_attempt = self._clock()
        error = None
        for name in SPEEDS:
            if name not in self._stop_pending:
                continue
            try:
                self._write(name, 0)
            except OSError as exc:
                if exc.errno in DEVICE_GONE:
                    self._device_gone(exc)
                    return
                self._error = str(exc)
                error = error or exc
            else:
                self._stop_pending.remove(name)
        if error:
            raise error

    def _device_gone(self, exc):
        self._gone = True
        self._error = str(exc)
        self._cancel_motion()
        self._pending.clear()
        self._stop_pending.clear()
        self._active_speeds.clear()
        self._closing = False
        self._finish_close()

    def _motion_error(self, exc):
        if exc.errno in DEVICE_GONE:
            self._device_gone(exc)
            return
        self._error = str(exc)
        self._pending.clear()
        try:
            self._request_stop()
        except OSError:
            pass  # Failed axes remain stop-pending for the next retry pass.

    def stop(self):
        """Cancel motion, attempt all zeros now, and retain failed axes for retry."""
        with self._condition:
            self._check_open()
            self._request_stop()

    def glide(self, position, duration=1.0):
        """Interpolate a mapping of absolute control names over duration seconds.

        Targets are reached on the first available write slots after duration;
        three axes share the global 20 Hz write budget.
        """
        if not math.isfinite(duration) or duration < 0:
            raise ValueError("Glide duration must be finite and non-negative")
        if not position or any(name not in POSITIONS for name in position):
            raise ValueError("Glide requires absolute position controls")
        with self._condition:
            self._check_open()
            targets = {name: self._normalize(name, v) for name, v in position.items()}
            if self._stop_pending:
                raise ValueError("Stop pending; motion is blocked")
            self._cancel_motion()
            if self._active_speeds:
                self._request_stop()
                self._check_open()
            starts = {name: self._read(name) for name in targets}
            self._glide = (self._clock(), duration, starts, targets)
            self._condition.notify()
            return targets

    def tick(self):
        """Advance work; failed stops take priority over every ordinary write."""
        with self._condition:
            if self._closed:
                return
            try:
                now = self._clock()
                if self._stop_pending:
                    if now - self._last_stop_attempt >= self.interval:
                        self._retry_stop()
                    if self._stop_pending or self._closed:
                        return
                if self._closing:
                    self._finish_close()
                    return
                if self._glide:
                    start, duration, starts, targets = self._glide
                    fraction = min(1.0, (now - start) / duration) if duration else 1.0
                    for name, target in targets.items():
                        self._pending[name] = self._normalize(
                            name, starts[name] + (target - starts[name]) * fraction
                        )
                    if fraction >= 1:
                        self._glide = None
                if self._pending and now - self._last_write >= self.interval:
                    name = next(iter(self._pending))
                    value = self._pending.pop(name)
                    guard = self._hold_guards.pop(name, None)
                    # The guard commits this write; cancellation before it drops the speed.
                    if guard is None or guard():
                        self._write(name, value)
            except OSError as exc:
                if exc.errno in DEVICE_GONE:
                    self._device_gone(exc)
                    return
                if self._stop_pending:
                    self._cancel_motion()
                    self._pending.clear()
                else:
                    self._motion_error(exc)
                raise

    def _run(self):
        with self._condition:
            while not self._closed:
                try:
                    self.tick()
                except OSError:
                    pass  # tick retains failed stops and reports the device error.
                if not self._closed:
                    self._condition.wait(self.interval)

    def _finish_close(self):
        if self._owned:
            try:
                os.close(self.fd)
            except OSError as exc:
                if not (self._gone and exc.errno == errno.EBADF):
                    raise
        self._closed = True
        self._condition.notify_all()

    def close(self):
        """Try stopping three times before returning a shutdown error.

        On failure the descriptor remains open, status stays stop-pending, and
        the worker continues retrying until it can zero every axis and close.
        Device removal instead closes immediately; status reports gone=True
        and moving=None because the stop could not be confirmed.
        With autostart=False, call tick() or close() again to retry.
        """
        error = None
        with self._condition:
            if not self._closed:
                self._closing = True
                self._pending.clear()
                try:
                    self._request_stop()
                except OSError as exc:
                    error = exc
                for _ in range(2):
                    if not self._stop_pending or self._closed:
                        break
                    self._condition.wait(self.interval)
                    if self._closed:
                        break
                    try:
                        self._retry_stop()
                    except OSError as exc:
                        error = exc
                if not self._closed and not self._stop_pending:
                    self._finish_close()
                if self._stop_pending:
                    raise error
        if self._thread:
            self._thread.join()
