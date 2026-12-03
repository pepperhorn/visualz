import threading
import time

import pytest

from visualz.dmx.output import DMXOutput, OpenDMXBackend, ProBackend, detect_pro


class Serial:
    def __init__(self, reply=b"", **settings):
        self.__dict__.update(settings)
        self.reply = bytearray(reply)
        self.writes = []
        self.events = []
        self.closed = False
        self.unplugged = False
        self.out_waiting = 0
        self.rts = True

    def reset_input_buffer(self):
        pass

    def write(self, data):
        if self.unplugged:
            raise OSError("unplugged")
        if getattr(self, "stopbits", None) == 2:
            assert self.rts is False, "Open DMX transmitter is disabled"
        self.writes.append((time.monotonic(), data))
        self.events.append(data)
        return len(data)

    def read(self, count):
        if not self.reply:
            time.sleep(0.001)
            return b""
        value = self.reply[:count]
        del self.reply[:count]
        return value

    @property
    def break_condition(self):
        return False

    @break_condition.setter
    def break_condition(self, value):
        self.events.append(value)

    def close(self):
        self.closed = True


def wait_for(predicate):
    deadline = time.monotonic() + 2
    while not predicate():
        assert time.monotonic() < deadline
        time.sleep(0.005)


def test_pro_packet():
    serial = Serial()
    backend = ProBackend(serial)
    frame = bytes(range(256)) * 2
    backend.send_frame(frame)
    assert serial.writes[0][1] == b"\x7e\x06\x01\x02\x00" + frame + b"\xe7"
    assert (serial.baudrate, serial.bytesize, serial.parity, serial.stopbits) == (57600, 8, "N", 1)
    backend.close()
    assert serial.closed


def test_open_packet_and_break(monkeypatch):
    serial = Serial()
    sleeps = []
    monkeypatch.setattr("visualz.dmx.output.time.sleep", sleeps.append)
    backend = OpenDMXBackend(serial)
    frame = bytes(range(256)) * 2
    backend.send_frame(frame)
    assert serial.events == [True, False, b"\x00" + frame]
    assert sleeps == [0.00015, 0.000012]
    assert (serial.baudrate, serial.bytesize, serial.parity, serial.stopbits) == (250000, 8, "N", 2)
    backend.close()
    assert serial.closed


@pytest.mark.parametrize(
    "reply,expected",
    [
        (b"noise\x7e\x03\x05\x00\x01\x02\x09\x01\x28\xe7", True),
        (b"\x7e\x03\x05\x00\x01\x02\x09\x01\x28\x00", False),
        (b"\x7e\x03\x01\x00\x01\xe7", False),
        (b"", False),
    ],
)
def test_probe(reply, expected):
    serial = Serial(reply)
    assert detect_pro(serial, timeout=0.02) is expected
    assert serial.writes[0][1] == b"\x7e\x03\x02\x00\x00\x00\xe7"


@pytest.mark.parametrize(
    "protocol,reply,chosen",
    [
        ("auto", b"\x7e\x03\x05\x00\x01\x02\x09\x01\x28\xe7", "pro"),
        ("auto", b"", "open"),
        ("pro", b"", "pro"),
        ("open", b"", "open"),
    ],
)
def test_selection(protocol, reply, chosen):
    serial = Serial(reply)
    output = DMXOutput(protocol=protocol, serial_factory=lambda **kwargs: serial)
    try:
        wait_for(lambda: output.status()["frames"] >= 1)
        assert output.status()["protocol"] == chosen
        assert serial.rts is (chosen != "open")
        if protocol != "auto":
            assert serial.writes[0][1] != b"\x7e\x03\x02\x00\x00\x00\xe7"
    finally:
        output.close()
    assert serial.closed
    assert not output.status()["connected"]


def test_sender_rate_zero_start_update_and_close():
    serial = Serial()
    settings = []

    def factory(**kwargs):
        settings.append(kwargs)
        return serial

    output = DMXOutput(serial_factory=factory)
    try:
        wait_for(lambda: len(serial.writes) >= 1)
        assert serial.writes[0][1][5:-1] == bytes(512)
        frame = bytes([123]) * 512
        output.set_frame(frame)
        # The caller stalls; output continues independently.
        threading.Event().wait(0.65)
        status = output.status()
        assert 30 <= status["fps"] <= 40
        assert 19 <= status["frames"] <= 28
        assert serial.writes[-1][1][5:-1] == bytes(512)
        assert settings[0]["write_timeout"] == 0.1
        assert settings[0]["timeout"] == 0.02
    finally:
        output.close()
    assert serial.writes[-1][1][5:-1] == bytes(512)
    output.close()  # Idempotent.


def test_unplug_replug_and_initial_absence():
    first, second = Serial(), Serial()
    ports = iter([None, first, second])

    def factory(**kwargs):
        port = next(ports)
        if port is None:
            raise OSError("absent")
        return port

    output = DMXOutput(serial_factory=factory, reconnect_interval=0.02)
    try:
        wait_for(lambda: bool(first.writes))
        first.unplugged = True
        wait_for(lambda: bool(second.writes))
        assert first.closed
        status = output.status()
        assert status["connected"]
        assert status["errors"] == 2
        assert status["last_error"] is None
    finally:
        output.close()
    assert second.closed


def test_short_write_reconnects():
    first, second = Serial(), Serial()
    first.write = lambda data: 1
    ports = iter([first, second])
    output = DMXOutput(serial_factory=lambda **kwargs: next(ports), reconnect_interval=0.01)
    try:
        wait_for(lambda: bool(second.writes))
        assert first.closed
        assert output.status()["errors"] == 1
    finally:
        output.close()


def test_invalid_inputs():
    for kwargs in ({"fps": 29}, {"fps": 41}, {"protocol": "bad"}, {"reconnect_interval": 0}):
        with pytest.raises(ValueError):
            DMXOutput(**kwargs)
    serial = Serial()
    output = DMXOutput(serial_factory=lambda **kwargs: serial)
    try:
        for frame in (b"", bytes(513), bytearray(512), [0] * 512):
            with pytest.raises(ValueError):
                output.set_frame(frame)
    finally:
        output.close()


def test_open_stuck_queue_has_bounded_wait(monkeypatch):
    serial = Serial()
    serial.out_waiting = 1
    ticks = iter([0.0, 0.2])
    monkeypatch.setattr("visualz.dmx.output.time.monotonic", lambda: next(ticks))
    with pytest.raises(OSError, match="did not drain"):
        OpenDMXBackend(serial).send_frame(bytes(512))
    assert not serial.events


def test_failed_probe_closes_port():
    first, second = Serial(), Serial()
    first.read = lambda size: (_ for _ in ()).throw(OSError("unplugged during probe"))
    ports = iter([first, second])
    output = DMXOutput(
        protocol="auto", serial_factory=lambda **kwargs: next(ports), reconnect_interval=0.01
    )
    try:
        wait_for(lambda: bool(output.status()["frames"]))
        assert first.closed
        assert output.status()["errors"] == 1
    finally:
        output.close()


@pytest.mark.parametrize("protocol", ["pro", "open", "auto"])
def test_first_send_is_zero_even_with_pending_frame(protocol):
    serial = Serial(b"\x7e\x03\x05\x00\x01\x02\x09\x01\x28\xe7")
    opening = threading.Event()
    release = threading.Event()

    def factory(**kwargs):
        opening.set()
        assert release.wait(2)
        return serial

    output = DMXOutput(protocol=protocol, serial_factory=factory)
    try:
        assert opening.wait(2)
        frame = bytes([123]) * 512
        output.set_frame(frame)
        release.set()
        wait_for(lambda: output.status()["frames"] >= 2)
        packets = [data for _, data in serial.writes if len(data) > 512]
        payloads = [data[1:] if protocol == "open" else data[5:-1] for data in packets]
        assert payloads[0] == bytes(512)
        assert payloads[1] == frame
    finally:
        release.set()
        output.close()


@pytest.mark.parametrize(
    "prefix",
    [
        b"\x7e\x04\x00\x01",  # Unrelated header advertises a missing 256-byte payload.
        b"noise\x7e\x03\x05\x00\x01",  # Truncated expected reply.
        b"\x7e\x7e\x03",  # Incomplete header containing another start byte.
    ],
)
def test_probe_resynchronizes_after_truncated_header(prefix):
    reply = b"\x7e\x03\x05\x00\x01\x02\x09\x01\x28\xe7"
    serial = Serial(prefix + reply)
    # Serial.read returns one byte each time, splitting both header and payload.
    assert detect_pro(serial, timeout=0.02)


def test_probe_handles_pauses_between_reply_bytes():
    serial = Serial()
    pieces = iter(
        [
            b"\x7e",
            b"",
            b"\x03",
            b"\x05",
            b"\x00",
            b"",
            b"\x01",
            b"\x02",
            b"\x09",
            b"\x01",
            b"\x28",
            b"\xe7",
        ]
    )
    serial.read = lambda count: next(pieces)
    assert detect_pro(serial, timeout=0.02)


def test_probe_timeout_with_incomplete_reply_is_bounded(monkeypatch):
    now = [0.0]
    serial = Serial(b"\x7e\x03\x05\x00\x01")
    read = serial.read

    def timed_read(count):
        now[0] += 0.01
        return read(count)

    serial.read = timed_read
    monkeypatch.setattr("visualz.dmx.output.time.monotonic", lambda: now[0])
    assert not detect_pro(serial, timeout=0.1)
    assert 0.1 <= now[0] <= 0.12


@pytest.mark.parametrize("stage", ["open", "reset", "write", "read"])
def test_posix_probe_errors_back_off_and_reopen(stage):
    import termios

    attempts = []
    failed_ports = []
    recovered = Serial(b"\x7e\x03\x05\x00\x01\x02\x09\x01\x28\xe7")
    retry = 0.03

    def disconnected(*args):
        raise termios.error(5, "Input/output error")

    def factory(**kwargs):
        attempts.append(time.monotonic())
        if len(attempts) > 2:
            return recovered
        if stage == "open":
            disconnected()
        port = Serial()
        failed_ports.append(port)
        method = {"reset": "reset_input_buffer", "write": "write", "read": "read"}[stage]
        setattr(port, method, disconnected)
        return port

    output = DMXOutput(protocol="auto", serial_factory=factory, reconnect_interval=retry)
    try:
        wait_for(lambda: output.status()["frames"] >= 2)
        assert len(attempts) == 3
        assert all(later - earlier >= retry for earlier, later in zip(attempts, attempts[1:]))
        assert all(port.closed for port in failed_ports)
        status = output.status()
        assert status["connected"]
        assert status["protocol"] == "pro"
        assert status["errors"] == 2
        assert status["last_error"] is None
        assert recovered.writes[1][1][5:-1] == bytes(512)
    finally:
        output.close()
    assert recovered.closed


@pytest.mark.parametrize('protocol', ['pro', 'open'])
def test_stale_frame_watchdog_and_refresh(protocol):
    serial = Serial()
    timeout = 0.08
    output = DMXOutput(protocol=protocol, serial_factory=lambda **kwargs: serial,
                       stale_timeout=timeout)

    def payload(data):
        return data[5:-1] if protocol == 'pro' else data[1:]

    try:
        wait_for(lambda: bool(serial.writes))
        frame = bytes([255]) + bytes(511)  # A fog-on frame.
        output.set_frame(frame)
        wait_for(lambda: payload(serial.writes[-1][1]) == frame)
        # Producer stops; the independent sender replaces its cached frame.
        wait_for(lambda: payload(serial.writes[-1][1]) == bytes(512))
        count = len(serial.writes)
        wait_for(lambda: len(serial.writes) >= count + 3)
        assert all(payload(data) == bytes(512) for _, data in serial.writes[count:])
        output.set_frame(frame)
        wait_for(lambda: payload(serial.writes[-1][1]) == frame)
    finally:
        output.close()


@pytest.mark.parametrize('timeout', [0, -1, float('nan'), float('inf')])
def test_stale_frame_timeout_validation(timeout):
    with pytest.raises(ValueError, match='stale_timeout'):
        DMXOutput(stale_timeout=timeout)


def test_fog_off_rearm_and_hard_expiry_across_stalled_producer():
    from visualz.dmx.engine import Engine, Patch
    from visualz.dmx.profiles import load_builtin_profiles
    from visualz.dmx.safety import SafetySettings

    profile = load_builtin_profiles()['f2-beamz-rage1500']
    engine = Engine([Patch('fog', profile, '6ch', 1)], settings=SafetySettings(
        smoke_max_burst=0.2, smoke_cooldown=0))
    engine.safety.qualify_channel('fog', 'Strobe', (0, 255))
    assert engine.safety.settings.smoke_cooldown == 1
    serial = Serial()
    output = DMXOutput(serial_factory=lambda **kwargs: serial, stale_timeout=2)

    def publish(now):
        frame = engine.tick(now)
        output.set_frame(frame, expires_at=engine.frame_expires_at)
        return frame

    try:
        wait_for(lambda: bool(serial.writes))
        engine.fire('fog', now=time.monotonic(), client='phone')
        publish(time.monotonic())
        wait_for(lambda: serial.writes[-1][1][5] == 255)
        now = time.monotonic()
        engine.release('fog', now=now)
        assert publish(now)[0] == 0
        # Both publications can occur before a sender tick, but rearm cannot
        # replace the off frame because the one-second floor is enforced.
        assert not engine.fire('fog', now=now, client='phone')
        assert publish(now)[0] == 0
        wait_for(lambda: serial.writes[-1][1][5] == 0)
        wait_for(lambda: time.monotonic() >= now + 1)
        assert engine.fire('fog', now=time.monotonic(), client='phone')
        publish(time.monotonic())
        deadline = engine.frame_expires_at
        wait_for(lambda: serial.writes[-1][1][5] == 255)
        wait_for(lambda: time.monotonic() >= deadline - 0.02)
        publish(time.monotonic())  # Freshness extends beyond the fire deadline.
        wait_for(lambda: serial.writes[-1][1][5] == 0)
        stamp, _ = serial.writes[-1]
        assert deadline <= stamp <= deadline + 0.07
        assert all(data[5] == 0 for stamp, data in serial.writes if stamp >= deadline)
    finally:
        output.close()


def test_reconnect_never_replays_fresh_cached_frame():
    first, second = Serial(), Serial()
    ports = iter([first, second])
    output = DMXOutput(serial_factory=lambda **kwargs: next(ports),
                       reconnect_interval=0.01, stale_timeout=2)
    frame = bytes([255]) + bytes(511)
    try:
        wait_for(lambda: bool(first.writes))
        output.set_frame(frame)
        wait_for(lambda: first.writes[-1][1][5:-1] == frame)
        first.unplugged = True
        wait_for(lambda: len(second.writes) >= 3)
        assert all(data[5:-1] == bytes(512) for _, data in second.writes)
        output.set_frame(frame)
        wait_for(lambda: second.writes[-1][1][5:-1] == frame)
    finally:
        output.close()


@pytest.mark.parametrize('deadline', [float('nan'), float('inf')])
def test_frame_deadline_must_be_finite(deadline):
    serial = Serial()
    output = DMXOutput(serial_factory=lambda **kwargs: serial)
    try:
        with pytest.raises(ValueError, match='expires_at'):
            output.set_frame(bytes(512), expires_at=deadline)
    finally:
        output.close()


@pytest.mark.parametrize('stage', ['drain', 'break', 'mark'])
def test_open_rechecks_deadline_after_serial_waits(monkeypatch, stage):
    from types import SimpleNamespace

    clock = [0.0]

    class PausingSerial(Serial):
        @property
        def out_waiting(self):
            if stage == 'drain' and not getattr(self, 'drained', False):
                self.drained = True
                return 1
            return 0

        @out_waiting.setter
        def out_waiting(self, value):
            pass

        @Serial.break_condition.setter
        def break_condition(self, value):
            self.events.append(value)
            if value and stage == 'break':
                clock[0] += 0.2

    def sleep(seconds):
        clock[0] += 0.2 if stage == 'drain' or (stage == 'mark' and seconds == 0.000012) else seconds

    monkeypatch.setattr('visualz.dmx.output.time', SimpleNamespace(
        monotonic=lambda: clock[0], sleep=sleep))
    serial = PausingSerial()
    OpenDMXBackend(serial).send_frame(bytes([255]) + bytes(511), expires_at=0.1)
    assert clock[0] >= 0.1
    assert serial.writes[0][1] == bytes(513)


def test_pro_rechecks_deadline_after_packet_encoding(monkeypatch):
    from types import SimpleNamespace
    from visualz.dmx import output as module

    clock = [0.0]
    packet = module._packet

    def stalled_packet(label, payload):
        clock[0] += 0.2
        return packet(label, payload)

    monkeypatch.setattr(module, '_packet', stalled_packet)
    monkeypatch.setattr(module, 'time', SimpleNamespace(monotonic=lambda: clock[0]))
    serial = Serial()
    ProBackend(serial).send_frame(bytes([255]) + bytes(511), expires_at=0.1)
    assert serial.writes[0][1][5:-1] == bytes(512)


def test_sender_passes_deadline_through_open_break_stall():
    class PausingSerial(Serial):
        pause = False

        @Serial.break_condition.setter
        def break_condition(self, value):
            self.events.append(value)
            if value and self.pause:
                self.pause = False
                time.sleep(0.15)
                self.paused = True

    serial = PausingSerial()
    output = DMXOutput(protocol='open', serial_factory=lambda **kwargs: serial, stale_timeout=2)
    try:
        wait_for(lambda: bool(serial.writes))
        deadline = time.monotonic() + 0.1
        serial.pause = True
        output.set_frame(bytes([255]) + bytes(511), expires_at=deadline)
        wait_for(lambda: getattr(serial, 'paused', False) and len(serial.writes) >= 2)
        assert all(data[1:] == bytes(512) for _, data in serial.writes)
        assert serial.writes[-1][0] >= deadline
    finally:
        output.close()
