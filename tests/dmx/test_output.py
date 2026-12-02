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

    def reset_input_buffer(self):
        pass

    def write(self, data):
        if self.unplugged:
            raise OSError("unplugged")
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
        assert serial.writes[-1][1][5:-1] == frame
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
