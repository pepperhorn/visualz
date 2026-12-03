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
from threading import Condition, Thread
import time


VIDIOC_QUERYCTRL = 0xC0445624
VIDIOC_G_CTRL = 0xC008561B
VIDIOC_S_CTRL = 0xC008561C
DISABLED, READ_ONLY = 1, 4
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
        self._active_speeds = set()
        self._glide = None
        self._last_write = -math.inf
        self._closed = False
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
        if self._closed:
            raise ValueError("PTZ controller is closed")

    def _normalize(self, name, value):
        control = self.controls[name]
        if not control.writable:
            raise ValueError(f"{name} is read-only")
        return control.normalize(value)

    def _read(self, name):
        data = bytearray(struct.pack("=Ii", self.controls[name].id, 0))
        self._ioctl(self.fd, VIDIOC_G_CTRL, data)
        return struct.unpack("=Ii", data)[1]

    def _write(self, name, value):
        data = bytearray(struct.pack("=Ii", self.controls[name].id, value))
        self._ioctl(self.fd, VIDIOC_S_CTRL, data)
        self._last_write = self._clock()
        if name in SPEEDS:
            if value:
                self._active_speeds.add(name)
            else:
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
                controls={name: asdict(c) for name, c in self.controls.items()},
                moving=self._glide is not None,
                pending=bool(self._pending),
                error=self._error,
                closed=self._closed,
            )

    def set(self, **values):
        """Queue named controls atomically; return the clamped, snapped values."""
        with self._condition:
            self._check_open()
            values = {name: self._normalize(name, value) for name, value in values.items()}
            if any(n in POSITIONS for n in values) and any(n in SPEEDS for n in values):
                raise ValueError("Use either absolute or speed controls in one command")
            if self._glide and any(name in POSITIONS + SPEEDS for name in values):
                self._cancel_motion()
            if any(name in POSITIONS for name in values):
                for name in SPEEDS:
                    self._pending.pop(name, None)
                if self._active_speeds:
                    self._stop_speeds()
            elif any(name in SPEEDS for name in values):
                for name in POSITIONS:
                    self._pending.pop(name, None)
            self._pending.update(values)
            self._condition.notify()
            return values

    def _cancel_motion(self):
        self._glide = None
        for name in POSITIONS + SPEEDS:
            self._pending.pop(name, None)

    def hold(self, **speeds):
        """Start hold-to-move using pan_speed, tilt_speed or zoom_continuous."""
        if not speeds or any(name not in SPEEDS for name in speeds):
            raise ValueError("Hold requires speed controls")
        return self.set(**speeds)

    def _stop_speeds(self):
        error = None
        for name in SPEEDS:
            if name in self.controls and self.controls[name].writable:
                try:
                    self._write(name, 0)
                except OSError as exc:
                    error = error or exc
        if error:
            raise error

    def stop(self):
        """Cancel queued motion and immediately zero every available speed."""
        with self._condition:
            self._check_open()
            self._cancel_motion()
            self._stop_speeds()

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
            self._cancel_motion()
            self._stop_speeds()
            starts = {name: self._read(name) for name in targets}
            self._glide = (self._clock(), duration, starts, targets)
            self._condition.notify()
            return targets

    def tick(self):
        """Advance scheduled work; the worker calls this automatically."""
        with self._condition:
            self._check_open()
            now = self._clock()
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
                self._write(name, value)

    def _run(self):
        with self._condition:
            while not self._closed:
                try:
                    self.tick()
                except OSError as exc:
                    self._error = str(exc)
                    self._pending.clear()
                    self._glide = None
                    try:
                        self._stop_speeds()
                    except OSError:
                        pass  # Device loss may prevent even the emergency stop.
                self._condition.wait(self.interval)

    def close(self):
        try:
            with self._condition:
                if self._closed:
                    return
                self._cancel_motion()
                try:
                    self._stop_speeds()
                finally:
                    self._closed = True
                    self._condition.notify()
                    if self._owned:
                        os.close(self.fd)
        finally:
            if self._thread:
                self._thread.join()
