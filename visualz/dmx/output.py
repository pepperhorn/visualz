"""One universe over Enttec Pro or FTDI Open DMX, with a dedicated sender.

Install pyserial (apt python3-serial; pip pyserial for development). A Pro
widget generates its own timing; Open DMX timing depends on host scheduling.
close() attempts a zero frame. After a crash the dongle may hold its last frame.
This transport has no fixture knowledge: the engine must enforce fog/strobe safety.
"""

import math
import termios
import threading
import time
from typing import Protocol


SLOTS = 512
ZERO_FRAME = bytes(SLOTS)
# pySerial POSIX operations can raise termios.error, which is not an OSError.
SERIAL_ERRORS = (OSError, ValueError, termios.error)


class Backend(Protocol):
    def send_frame(self, frame: bytes, expires_at: float | None = None) -> None: ...
    def close(self) -> None: ...


def _packet(label, payload):
    return b"\x7e" + bytes([label]) + len(payload).to_bytes(2, "little") + payload + b"\xe7"


def _write(port, payload, *, expires_at=None, zero_payload=None):
    if expires_at is not None and time.monotonic() >= expires_at:
        payload = zero_payload
    if port.write(payload) != len(payload):
        raise OSError("incomplete DMX serial write")


class ProBackend:
    """ENTTEC API v1.44: label 6, zero start code, all 512 slots."""

    def __init__(self, port):
        self.port = port
        port.baudrate = 57600
        port.bytesize, port.parity, port.stopbits = 8, "N", 1

    def send_frame(self, frame: bytes, expires_at: float | None = None) -> None:
        _write(self.port, _packet(6, b"\x00" + frame), expires_at=expires_at,
               zero_payload=_packet(6, b"\x00" + ZERO_FRAME))

    def close(self) -> None:
        self.port.close()


class OpenDMXBackend:
    """Raw 250 kbaud 8N2, with bounded drain before break and after writing."""

    def __init__(self, port):
        self.port = port
        port.baudrate = 250000
        port.bytesize, port.parity, port.stopbits = 8, "N", 2
        port.rts = False  # Open DMX uses RTS for transmitter direction.

    def _drain(self):
        deadline = time.monotonic() + 0.1
        while self.port.out_waiting:
            if time.monotonic() >= deadline:
                raise OSError("DMX serial output did not drain")
            time.sleep(0.001)

    def send_frame(self, frame: bytes, expires_at: float | None = None) -> None:
        self._drain()
        self.port.break_condition = True
        try:
            time.sleep(0.00015)
        finally:
            self.port.break_condition = False
        time.sleep(0.000012)  # Mark after break, at least 8 microseconds.
        _write(self.port, b"\x00" + frame, expires_at=expires_at,
               zero_payload=b"\x00" + ZERO_FRAME)
        self._drain()

    def close(self) -> None:
        self.port.close()


def detect_pro(port, timeout=0.3):
    """Probe label 3; accept a complete parameters reply, including fragments.

    ENTTEC: https://cdn.enttec.com/pdf/assets/70304/70304_DMX_USB_PRO_API.pdf
    The port must have a short read timeout. Noise and unrelated packets are ignored.
    """
    port.reset_input_buffer()
    _write(port, _packet(3, b"\x00\x00"))
    deadline = time.monotonic() + timeout
    data = bytearray()
    while time.monotonic() < deadline:
        data.extend(port.read(1))
        # A zero-length configuration request has a five-byte reply payload.
        # Slide past noise/truncated headers rather than trusting their lengths.
        while len(data) >= 4:
            if data[:4] != b"\x7e\x03\x05\x00":
                del data[0]
                continue
            if len(data) < 10:
                break
            if data[9] == 0xE7:
                return True
            del data[0]
    return False


def _serial_port(**kwargs):
    try:
        from serial import Serial
    except ImportError as exc:
        raise OSError("DMX needs python3-serial (development: pip install pyserial)") from exc
    return Serial(**kwargs)


class DMXOutput:
    """Starts sending zero frames immediately; set_frame accepts exactly 512 bytes.

    protocol defaults to 'pro' for DMXking; 'auto' probes Pro before Open DMX.
    status() returns connected, port,
    protocol (detected or None), fps (measured over the past second), frames,
    errors, and last_error. Reconnect retries the same stable device path.
    A stale frame is replaced with zeros after stale_timeout seconds (default
    0.5); the producer must keep calling set_frame even for an unchanged look.
    expires_at is an optional hard deadline in the same time.monotonic clock;
    the sender sends zeros at and after it until another frame is published.
    Backends recheck that deadline immediately before starting a payload write,
    after any queue drain, break, or wait. Reconnection discards cached frames
    and requires a new set_frame call.
    All serial I/O belongs to the worker; callers only swap an immutable buffer.
    """

    def __init__(
        self,
        port="/dev/visualz-dmx",
        protocol="pro",
        *,
        fps=35,
        reconnect_interval=1.0,
        stale_timeout=0.5,
        serial_factory=None,
    ):
        if protocol not in {"auto", "pro", "open"}:
            raise ValueError("protocol must be auto, pro or open")
        if not 30 <= fps <= 40:
            raise ValueError("fps must be between 30 and 40")
        if reconnect_interval <= 0:
            raise ValueError("reconnect_interval must be positive")
        if not math.isfinite(stale_timeout) or stale_timeout <= 0:
            raise ValueError("stale_timeout must be positive and finite")
        self._stale_timeout = stale_timeout
        self._updated = -math.inf
        self._expires_at = None
        self._has_connected = False
        self._port = port
        self._protocol = protocol
        self._interval = 1 / fps
        self._retry = reconnect_interval
        self._factory = serial_factory or _serial_port
        self._frame = ZERO_FRAME
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._state = dict(
            connected=False, port=port, protocol=None, frames=0, errors=0, last_error=None
        )
        self._sent = []
        self._thread = threading.Thread(target=self._run, name="visualz-dmx", daemon=True)
        self._thread.start()

    def set_frame(self, frame: bytes, expires_at: float | None = None) -> None:
        if not isinstance(frame, bytes) or len(frame) != SLOTS:
            raise ValueError("DMX frame must be exactly 512 bytes, without start code")
        if expires_at is not None and not math.isfinite(expires_at):
            raise ValueError("expires_at must be a finite monotonic deadline")
        with self._lock:
            self._expires_at = expires_at
            self._frame = frame
            self._updated = time.monotonic()

    def status(self) -> dict:
        with self._lock:
            state = self._state.copy()
            times = [stamp for stamp in self._sent if stamp > time.monotonic() - 1]
            state["fps"] = (
                (len(times) - 1) / (times[-1] - times[0])
                if len(times) > 1 and state["connected"]
                else 0.0
            )
            return state

    def close(self) -> None:
        self._stop.set()
        self._thread.join()

    def _connect(self):
        port = self._factory(
            port=self._port,
            baudrate=57600,
            bytesize=8,
            parity="N",
            stopbits=1,
            timeout=0.02,
            write_timeout=0.1,
            xonxoff=False,
            rtscts=False,
            dsrdtr=False,
        )
        try:
            protocol = self._protocol
            if protocol == "auto":
                protocol = "pro" if detect_pro(port) else "open"
            backend = ProBackend(port) if protocol == "pro" else OpenDMXBackend(port)
        except Exception:
            port.close()
            raise
        with self._lock:
            if self._has_connected:
                self._frame = ZERO_FRAME
                self._updated = -math.inf
                self._expires_at = None
            self._has_connected = True
            self._state.update(connected=True, protocol=protocol, last_error=None)
        return backend

    def _error(self, exc):
        with self._lock:
            self._state.update(connected=False, protocol=None, last_error=str(exc))
            self._state["errors"] += 1
            self._sent.clear()

    def _run(self):
        backend: Backend | None = None
        deadline = time.monotonic()
        first_frame = True
        try:
            while not self._stop.is_set():
                try:
                    if backend is None:
                        backend = self._connect()
                        deadline = time.monotonic()
                    with self._lock:
                        now = time.monotonic()
                        stale = now - self._updated >= self._stale_timeout
                        expired = self._expires_at is not None and now >= self._expires_at
                        frame = ZERO_FRAME if first_frame or stale or expired else self._frame
                        expires_at = min(self._updated + self._stale_timeout,
                                         self._expires_at if self._expires_at is not None else math.inf)
                    backend.send_frame(frame, expires_at=expires_at)
                    first_frame = False
                    now = time.monotonic()
                    with self._lock:
                        self._state["frames"] += 1
                        self._sent = [stamp for stamp in self._sent if stamp > now - 1]
                        self._sent.append(now)
                except SERIAL_ERRORS as exc:
                    self._error(exc)
                    if backend is not None:
                        try:
                            backend.close()
                        except SERIAL_ERRORS:
                            pass
                        backend = None
                    self._stop.wait(self._retry)
                    continue
                deadline += self._interval
                now = time.monotonic()
                if deadline < now:
                    deadline = now + self._interval  # Never burst to catch up.
                self._stop.wait(deadline - now)
        finally:
            if backend is not None:
                try:
                    backend.send_frame(ZERO_FRAME)
                except SERIAL_ERRORS:
                    pass
                finally:
                    backend.close()
            with self._lock:
                self._state["connected"] = False
