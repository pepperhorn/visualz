"""Final DMX safety policy, independent of operator control and route evaluation."""
from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Iterable, Protocol

from .profiles import Channel, Mode


def bounded(value: float, low: float, high: float) -> float:
    value = float(value)
    if not math.isfinite(value) or not low <= value <= high:
        raise ValueError(f'value must be finite and within {low}..{high}')
    return value


def maximum(channel: Channel) -> int:
    return (1 << (8 * (1 + len(channel.fine_offsets)))) - 1


def capability_range(channel: Channel, limits: tuple[int, int]) -> tuple[int, int]:
    """Expand capability ranges to the actual coarse/fine channel resolution."""
    bits = 8 * (1 + len(channel.fine_offsets))
    shift = bits - channel.resolution_bits
    lo, hi = limits
    if shift >= 0:
        return lo << shift, ((hi + 1) << shift) - 1
    return lo >> -shift, hi >> -shift


def read_value(frame: bytearray, base: int, channel: Channel) -> int:
    value = 0
    for offset in (channel.offset, *channel.fine_offsets):
        value = (value << 8) | frame[base + offset]
    return value


def write_value(frame: bytearray, base: int, channel: Channel, value: int) -> None:
    offsets = (channel.offset, *channel.fine_offsets)
    for offset in reversed(offsets):
        frame[base + offset] = value & 255
        value >>= 8


class PatchedFixture(Protocol):
    fixture_id: str
    start_address: int
    mode: Mode


@dataclass(frozen=True)
class SafetySettings:
    flash_cap_hz: float = 3.0
    smoke_max_burst: float = 5.0
    smoke_cooldown: float = 30.0

    def __post_init__(self):
        for value in (self.flash_cap_hz, self.smoke_max_burst):
            if not math.isfinite(value) or value <= 0:
                raise ValueError('cap and maximum burst must be positive and finite')
        bounded(self.smoke_cooldown, 0, float('inf'))


@dataclass
class _Fire:
    until: float
    value: int
    client: str | None


class Safety:
    """All fog state is ephemeral; only fire() can create a firing request.

    Callers supply monotonic seconds. Repeating a hold request does not extend
    its deadline. Rearm requires a returned off frame; cooldown begins at
    that frame. The caller must publish every returned frame to DMXOutput.
    Settings are supplied by the settings owner, never a route.
    """

    def __init__(self, settings: SafetySettings | None = None):
        self.settings = settings or SafetySettings()
        self.grand_master = 1.0
        self.blackout = False
        self._strobe_ranges: dict[tuple[str, str], tuple[int, int]] = {}
        self._program_ranges: dict[tuple[str, str], tuple[int, int]] = {}
        self._awaiting_off: set[str] = set()
        self._fires: dict[str, _Fire] = {}
        self._ready: dict[str, float] = {}
        self._last_flash = -math.inf
        self._now = -math.inf

    @staticmethod
    def _qualify(registry: dict[tuple[str, str], tuple[int, int]],
                 fixture_id: str, channel: str,
                 safe_range: tuple[int, int] | None) -> None:
        key = (fixture_id, channel)
        if safe_range is None:
            registry.pop(key, None)
            return
        low, high = safe_range
        if type(low) is not int or type(high) is not int:
            raise ValueError('safe DMX interval must use integers')
        bounded(low, 0, 255)
        bounded(high, low, 255)
        registry[key] = (low, high)

    def unlock_strobe(self, fixture_id: str, channel: str,
                      safe_range: tuple[int, int] | None) -> None:
        """Qualify a coarse-DMX interval after measuring its emitted flash rate."""
        self._qualify(self._strobe_ranges, fixture_id, channel, safe_range)

    def unlock_programs(self, fixture_id: str, channel: str,
                        safe_range: tuple[int, int] | None) -> None:
        """Qualify an autonomous program interval independently of strobe."""
        self._qualify(self._program_ranges, fixture_id, channel, safe_range)

    def _check_time(self, now: float) -> None:
        bounded(now, 0, float('inf'))
        if now < self._now:
            raise ValueError('safety clock must be monotonic')
        self._now = now

    def allow_flash(self, now: float) -> bool:
        self._check_time(now)
        if now - self._last_flash < 1 / self.settings.flash_cap_hz:
            return False
        self._last_flash = now
        return True

    def _expire(self, now: float) -> None:
        self._check_time(now)
        for fixture_id, fire in list(self._fires.items()):
            if now >= fire.until:
                self._awaiting_off.add(fixture_id)
                del self._fires[fixture_id]

    def fire(self, fixture_id: str, now: float, *, duration: float | None = None,
             value: int = 255, client: str | None = None) -> bool:
        if duration is None and (not isinstance(client, str) or not client.strip()):
            raise ValueError('hold-to-fire requires a client id')
        seconds = self.settings.smoke_max_burst if duration is None else bounded(
            duration, 0, self.settings.smoke_max_burst)
        value = int(bounded(value, 0, 255))
        self._expire(now)
        if (fixture_id in self._fires or fixture_id in self._awaiting_off
                or now < self._ready.get(fixture_id, -math.inf)):
            return False
        self._fires[fixture_id] = _Fire(now + seconds, value, client)
        return True

    def release(self, fixture_id: str, now: float) -> None:
        self._expire(now)
        if self._fires.pop(fixture_id, None) is not None:
            self._awaiting_off.add(fixture_id)

    def disconnect(self, client: str, now: float) -> None:
        for fixture_id, fire in list(self._fires.items()):
            if fire.client == client:
                self.release(fixture_id, now)

    def prepare(self, now: float) -> None:
        """Expire fog before route, palette or look evaluation can fail."""
        self._expire(now)

    def _off_emitted(self, fixture_id: str, now: float) -> None:
        if fixture_id in self._awaiting_off:
            self._awaiting_off.remove(fixture_id)
            self._ready[fixture_id] = now + self.settings.smoke_cooldown

    def zero_frame(self) -> bytes:
        """Cancel active fog and record the returned off boundary, even on error."""
        self._awaiting_off.update(self._fires)
        self._fires.clear()
        for fixture_id in tuple(self._awaiting_off):
            self._off_emitted(fixture_id, self._now)
        return bytes(512)

    def apply(self, frame: bytearray, patches: Iterable[PatchedFixture], now: float) -> bytes:
        self.prepare(now)
        if self.blackout:
            return self.zero_frame()
        master = bounded(self.grand_master, 0, 1)
        for patch in patches:
            base = patch.start_address - 1
            for channel in patch.mode.channels:
                value = read_value(frame, base, channel)
                if channel.hazard == 'fog':
                    fire = self._fires.get(patch.fixture_id)
                    value = 0 if fire is None else round(fire.value / 255 * maximum(channel))
                    if value == 0:
                        self._off_emitted(patch.fixture_id, now)
                else:
                    for cap in channel.capabilities:
                        lo, hi = capability_range(channel, cap.dmx_range)
                        if not lo <= value <= hi:
                            continue
                        effect = cap.parameters.get('shutterEffect')
                        registry = None
                        if cap.kind == 'strobe' and effect not in ('Open', 'Closed'):
                            registry = self._strobe_ranges
                        elif cap.kind == 'program' or cap.parameters.get('soundControlled'):
                            registry = self._program_ranges
                        # Preserve the zero startup/off fallback where the manual
                        # gives no explicit off range.
                        if registry is not None and value != 0:
                            interval = registry.get((patch.fixture_id, channel.key))
                            if interval is not None:
                                shift = 8 * len(channel.fine_offsets)
                                low = interval[0] << shift
                                high = ((interval[1] + 1) << shift) - 1
                            # Qualification must fit the selected capability;
                            # an interval on another range never unlocks this one.
                            if interval is None or not lo <= low <= high <= hi:
                                value = self._no_strobe(channel)
                            else:
                                value = max(low, min(value, high))
                        elif cap.kind == 'intensity':
                            value = 0 if master == 0 else round(lo + (value - lo) * master)
                        break
                write_value(frame, base, channel, value)
        return bytes(frame)

    @staticmethod
    def _no_strobe(channel: Channel) -> int:
        for cap in channel.capabilities:
            if cap.type == 'NoFunction' or cap.parameters.get('shutterEffect') == 'Closed':
                return capability_range(channel, cap.dmx_range)[0]
        # Some manuals document no off range. Zero is the conservative fallback;
        # no DMX-to-Hz calibration is inferred from their ranges.
        return 0
