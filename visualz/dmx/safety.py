"""Final DMX safety policy, independent of operator control and route evaluation."""
from __future__ import annotations

from dataclasses import dataclass
import math
import re
from typing import Iterable, Mapping, Protocol

from .profiles import Capability, Channel, Mode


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
        object.__setattr__(self, 'smoke_cooldown', max(1.0, self.smoke_cooldown))


@dataclass
class _Fire:
    until: float
    value: int
    client: str | None


@dataclass(frozen=True)
class _ModePolicy:
    mode: Mode
    coupled: set[str]
    guarded: set[str]
    static: dict[str, tuple[tuple[int, int], ...]]
    dynamic: dict[str, tuple[Capability, ...]]
    fallback: dict[str, int | None]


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
        self._qualified_ranges: dict[tuple[str, str], tuple[int, int]] = {}
        self._joint_ranges: dict[str, tuple[Mode, dict[str, tuple[int, int]]]] = {}
        self.output_enabled = False
        self._policies: dict[int, _ModePolicy] = {}
        self._awaiting_off: set[str] = set()
        self._fires: dict[str, _Fire] = {}
        self._ready: dict[str, float] = {}
        self._last_flash = -math.inf
        self._now = -math.inf
        self.frame_expires_at: float | None = None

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
        self.qualify_channel(fixture_id, channel, safe_range)

    def unlock_programs(self, fixture_id: str, channel: str,
                        safe_range: tuple[int, int] | None) -> None:
        """Qualify an autonomous program interval independently of strobe."""
        self.qualify_channel(fixture_id, channel, safe_range)

    def qualify_channel(self, fixture_id: str, channel: str,
                        safe_range: tuple[int, int] | None) -> None:
        """Settings-only measured interval, including standalone speed channels."""
        self._qualify(self._qualified_ranges, fixture_id, channel, safe_range)
        joint = self._joint_ranges.get(fixture_id)
        if joint is not None and channel in joint[1]:
            del self._joint_ranges[fixture_id]

    def qualify_joint(self, fixture_id: str, mode: Mode,
                      safe_ranges: Mapping[str, tuple[int, int]] | None) -> None:
        """Settings measurement of the whole speed/program set as one combination.

        All emitted values must remain inside this measured combination. Separate
        qualify_channel calls never assemble a joint qualification and invalidate
        an existing joint measurement when they change one of its members.
        """
        if safe_ranges is None:
            self._joint_ranges.pop(fixture_id, None)
            return
        if not self._policy(mode).coupled or set(safe_ranges) != self._policy(mode).coupled:
            raise ValueError('joint qualification must cover the whole coupled set')
        checked = {}
        for channel, interval in safe_ranges.items():
            if interval is None:
                raise ValueError('every joint member needs a measured interval')
            self._qualify(checked, fixture_id, channel, interval)
        self._joint_ranges[fixture_id] = (mode, {key[1]: value for key, value in checked.items()})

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

    def zero_frame(self, *, credit_cooldown: bool = True) -> bytes:
        """Cancel active fog and record the returned off boundary, even on error."""
        self._awaiting_off.update(self._fires)
        self._fires.clear()
        self.frame_expires_at = None
        if credit_cooldown:
            for fixture_id in tuple(self._awaiting_off):
                self._off_emitted(fixture_id, self._now)
        return bytes(512)

    @staticmethod
    def _words(text: str) -> set[str]:
        text = re.sub(r'([a-z])([A-Z])', r'\1 \2', text)
        return {word.removesuffix('s') for word in re.findall(r'[a-z0-9]+', text.casefold())}

    @staticmethod
    def _guarded(channel: Channel) -> bool:
        return (bool(Safety._words(channel.key) & {'strobe', 'program', 'macro', 'effect', 'speed', 'rate'})
                or any(cap.kind in {'strobe', 'program', 'macro'}
                       or 'Speed' in cap.type or 'Effect' in cap.type
                       or cap.parameters.get('soundControlled') for cap in channel.capabilities))

    @classmethod
    def _coupled(cls, mode: Mode) -> set[str]:
        rates = {ch.key for ch in mode.channels if cls._words(ch.key) & {'speed', 'rate'}
                 or any('Speed' in cap.type for cap in ch.capabilities)}
        programs = {ch.key for ch in mode.channels if ch.key not in rates and (
            cls._words(ch.key) & {'program', 'macro', 'effect'} or any(
                cap.kind in {'program', 'macro'} or 'Effect' in cap.type for cap in ch.capabilities))}
        return rates | programs if rates and programs else set()

    @classmethod
    def _static(cls, channel: Channel, cap: Capability, coupled: set[str]) -> bool:
        if cap.parameters.get('soundControlled'):
            return False
        if cap.type == 'NoFunction' or cap.parameters.get('shutterEffect') in {'Open', 'Closed'}:
            return True
        if cap.kind in {'program', 'macro'} and channel.key in coupled:
            return False
        if cap.kind in {'intensity', 'colour', 'wheel', 'macro', 'pan', 'tilt'}:
            return True
        # A declared emitter-selection label is static; unknown effects are not.
        labels = cls._words(str(cap.parameters.get('effectName', '')))
        return (cap.type == 'Effect' and 'selection' in cls._words(channel.key)
                and bool(labels) and labels <= {'all', 'uv', 'white', 'derby'}
                and not any(key in cap.parameters for key in ('speedStart', 'speedEnd')))

    @staticmethod
    def _subtract(ranges, denied):
        for lo, hi in denied:
            ranges = [(a, b) for start, end in ranges for a, b in
                      ((start, min(end, lo - 1)), (max(start, hi + 1), end)) if a <= b]
        return tuple(ranges)

    def _policy(self, mode: Mode) -> _ModePolicy:
        """Compile proof at emitted resolution; ambiguous values are autonomous."""
        if id(mode) not in self._policies:
            coupled = self._coupled(mode)
            static, dynamic, fallback = {}, {}, {}
            for ch in mode.channels:
                safe = [cap for cap in ch.capabilities if self._static(ch, cap, coupled)]
                dynamic[ch.key] = tuple(cap for cap in ch.capabilities if cap not in safe)
                denied = [capability_range(ch, cap.dmx_range) for cap in dynamic[ch.key]]
                static[ch.key] = self._subtract([capability_range(ch, cap.dmx_range) for cap in safe], denied)
                # Prefer off, but only where its emitted range is unambiguous.
                ordered = sorted(safe, key=lambda cap: not (cap.type == 'NoFunction'
                                 or cap.parameters.get('shutterEffect') == 'Closed'))
                choices = self._subtract([capability_range(ch, cap.dmx_range) for cap in ordered], denied)
                fallback[ch.key] = choices[0][0] if choices else None
            self._policies[id(mode)] = _ModePolicy(mode, coupled,
                {ch.key for ch in mode.channels if self._guarded(ch)}, static, dynamic, fallback)
        return self._policies[id(mode)]

    @staticmethod
    def _qualified(channel: Channel, cap: Capability, interval: tuple[int, int] | None,
                   value: int) -> int | None:
        if interval is None:
            return None
        shift = 8 * len(channel.fine_offsets)
        low, high = interval[0] << shift, ((interval[1] + 1) << shift) - 1
        lo, hi = capability_range(channel, cap.dmx_range)
        return max(low, min(value, high)) if lo <= low <= high <= hi else None

    def _joint_values(self, patch: PatchedFixture, policy: _ModePolicy, frame: bytearray) -> dict[str, int]:
        qualification = self._joint_ranges.get(patch.fixture_id)
        if qualification is None or qualification[0] is not patch.mode:
            return {}
        ranges = qualification[1]
        values = {}
        for channel in patch.mode.channels:
            if channel.key not in policy.coupled:
                continue
            value = read_value(frame, patch.start_address - 1, channel)
            shift = 8 * len(channel.fine_offsets)
            low, high = ranges[channel.key]
            emitted_low, emitted_high = low << shift, ((high + 1) << shift) - 1
            if not emitted_low <= value <= emitted_high:
                return {}
            candidates = (channel.capabilities if any(lo <= value <= hi for lo, hi
                          in policy.static[channel.key]) else policy.dynamic[channel.key])
            if not any(self._qualified(channel, cap, ranges[channel.key], value) == value
                       for cap in candidates):
                return {}
            values[channel.key] = value
        return values

    def _safe_value(self, fixture_id: str, channel: Channel, value: int,
                    policy: _ModePolicy, joint: dict[str, int]) -> int | None:
        if any(lo <= value <= hi for lo, hi in policy.static[channel.key]):
            return value
        if channel.key in policy.coupled:
            return joint.get(channel.key, policy.fallback[channel.key])
        interval = self._qualified_ranges.get((fixture_id, channel.key))
        for cap in policy.dynamic[channel.key]:
            lo, hi = capability_range(channel, cap.dmx_range)
            if lo <= value <= hi:
                qualified = self._qualified(channel, cap, interval, value)
                if qualified is not None:
                    return qualified
        return policy.fallback[channel.key]

    def apply(self, frame: bytearray, patches: Iterable[PatchedFixture], now: float) -> bytes:
        self.prepare(now)
        if self.blackout or not self.output_enabled:
            return self.zero_frame()
        master = bounded(self.grand_master, 0, 1)
        if master == 0:
            return self.zero_frame()
        patches = tuple(patches)
        for patch in patches:
            base = patch.start_address - 1
            policy = self._policy(patch.mode)
            # Scale before checking the entire measured combination.
            for channel in patch.mode.channels:
                value = read_value(frame, base, channel)
                for cap in channel.capabilities:
                    lo, hi = capability_range(channel, cap.dmx_range)
                    if lo <= value <= hi:
                        if cap.kind == 'intensity':
                            write_value(frame, base, channel, round(lo + (value - lo) * master))
                        break
            joint = self._joint_values(patch, policy, frame)
            for channel in patch.mode.channels:
                value = read_value(frame, base, channel)
                if channel.hazard == 'fog':
                    fire = self._fires.get(patch.fixture_id)
                    value = 0 if fire is None else round(fire.value / 255 * maximum(channel))
                else:
                    if channel.key in policy.guarded:
                        value = self._safe_value(patch.fixture_id, channel, value, policy, joint)
                        if value is None:
                            frame[base:base + patch.mode.channel_count] = bytes(patch.mode.channel_count)
                            break
                write_value(frame, base, channel, value)
        self.frame_expires_at = None
        for patch in patches:
            for channel in patch.mode.channels:
                if channel.hazard != 'fog':
                    continue
                if read_value(frame, patch.start_address - 1, channel) == 0:
                    self._off_emitted(patch.fixture_id, now)
                else:
                    until = self._fires[patch.fixture_id].until
                    if self.frame_expires_at is None or until < self.frame_expires_at:
                        self.frame_expires_at = until
        return bytes(frame)
