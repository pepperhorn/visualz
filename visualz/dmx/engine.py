"""Deterministic one-universe lighting engine, with no I/O or persistence.

Continuous controls use 0..1; raw controls use the channel's integer DMX range.
Slot controls use a zero-based index among capabilities of that kind. Channel
keys disambiguate repeated controls. RGB picker/palette inputs use 0..255 tuples.
Call tick with monotonic seconds; pass its result to DMXOutput.set_frame().
"""
from __future__ import annotations

from dataclasses import dataclass, field
import math
from typing import Mapping, Sequence

from .profiles import Mode, Profile
from .safety import Safety, SafetySettings, bounded, capability_range, maximum, write_value

SLOTS = {'wheel', 'macro', 'program'}
FEATURES = {'level', 'bass', 'mid', 'treble', 'left', 'right', 'beat'}


@dataclass(frozen=True)
class Patch:
    fixture_id: str
    profile: Profile
    mode: Mode | str
    start_address: int
    name: str = ''

    def __post_init__(self):
        mode = self.mode
        if isinstance(mode, str):
            mode = next((m for m in self.profile.modes if mode in (m.name, m.short_name)), None)
        if mode is None or mode not in self.profile.modes:
            raise ValueError('unknown fixture mode')
        if not self.fixture_id:
            raise ValueError('fixture id is required')
        if (type(self.start_address) is not int or self.start_address < 1
                or self.start_address + mode.channel_count - 1 > 512):
            raise ValueError('fixture footprint must fit addresses 1..512')
        object.__setattr__(self, 'mode', mode)


@dataclass(frozen=True)
class Route:
    target: str
    feature: str
    kind: str = 'intensity'
    channel: str | None = None
    depth: float = 1.0
    minimum: float = 0.0
    maximum: float = 1.0
    attack: float = 0.0
    release: float = 0.0
    action: str = 'continuous'
    flash_duration: float = 0.1
    steps: tuple[Mapping[str, float], ...] = ()

    def __post_init__(self):
        if self.feature not in FEATURES or self.action not in {'continuous', 'flash', 'chase'}:
            raise ValueError('unknown route feature or action')
        for value in (self.depth, self.minimum, self.maximum):
            bounded(value, 0, 1)
        if self.minimum > self.maximum:
            raise ValueError('route minimum exceeds maximum')
        for value in (self.attack, self.release, self.flash_duration):
            bounded(value, 0, float('inf'))
        if self.feature == 'beat' and self.action == 'continuous':
            raise ValueError('beat routes require a capped flash or chase action')
        if self.action != 'continuous' and self.feature != 'beat':
            raise ValueError('flash/chase routes require beat')
        if self.action == 'chase' and not self.steps:
            raise ValueError('chase requires steps')


@dataclass
class _RouteState:
    route: Route
    value: float = 0.0
    step: int = -1
    until: float = -math.inf


@dataclass
class _Fade:
    start: float
    duration: float
    source: dict[str, dict[str, int]]
    destination: dict[str, dict[str, int]]


@dataclass
class Look:
    name: str
    values: dict[str, dict[str, int]] = field(default_factory=dict)


class Engine:
    def __init__(self, patches: Sequence[Patch] = (), *, settings: SafetySettings | None = None):
        self.patches: dict[str, Patch] = {}
        self.groups: dict[str, tuple[str, ...]] = {}
        self.looks: dict[str, Look] = {}
        self.safety = Safety(settings)
        self._values: dict[str, dict[str, int]] = {}
        self._routes: list[_RouteState] = []
        self._palette: dict[str, int] = {}
        self._fade: _Fade | None = None
        self._last_tick: float | None = None
        self._beat_sequence: int | None = None
        self._beat_high = False
        self.last_error: str | None = None
        for patch in patches:
            self.add_patch(patch)

    def add_patch(self, patch: Patch) -> None:
        if patch.fixture_id in self.patches or patch.fixture_id in self.groups:
            raise ValueError('duplicate fixture id')
        start = patch.start_address
        end = start + patch.mode.channel_count
        for other in self.patches.values():
            if start < other.start_address + other.mode.channel_count and other.start_address < end:
                raise ValueError(f'patch overlaps {other.fixture_id}')
        self.patches[patch.fixture_id] = patch
        self._values[patch.fixture_id] = {}

    def set_group(self, name: str, fixture_ids: Sequence[str]) -> None:
        if name in self.patches or any(f not in self.patches for f in fixture_ids):
            raise ValueError('group must contain existing fixtures and have a distinct name')
        groups = {**self.groups, name: tuple(dict.fromkeys(fixture_ids))}
        self._check_flash_ownership(self._routes, groups)
        self.groups[name] = groups[name]

    def _targets(self, target: str) -> tuple[str, ...]:
        if target in self.patches:
            return (target,)
        if target in self.groups:
            return self.groups[target]
        raise ValueError(f'unknown target: {target}')

    def _control(self, values: dict[str, dict[str, int]], target: str, kind: str,
                 value: float, channel: str | None = None, *, normalized: bool = False) -> None:
        for fixture_id in self._targets(target):
            patch = self.patches[fixture_id]
            for ch in patch.mode.channels:
                if ch.hazard == 'fog' or (channel is not None and ch.key != channel):
                    continue
                caps = [cap for cap in ch.capabilities if cap.kind == kind
                        and (kind != 'strobe' or cap.parameters.get('shutterEffect')
                             not in ('Open', 'Closed'))]
                if kind == 'raw':
                    if channel is None:
                        raise ValueError('raw controls require a channel key')
                    encoded = (round(bounded(value, 0, 1) * maximum(ch)) if normalized
                               else int(bounded(value, 0, maximum(ch))))
                elif not caps:
                    continue
                elif kind in SLOTS:
                    index = (round(bounded(value, 0, 1) * (len(caps) - 1)) if normalized
                             else int(bounded(value, 0, len(caps) - 1)))
                    encoded = capability_range(ch, caps[index].dmx_range)[0]
                else:
                    amount = bounded(value, 0, 1)
                    lo, hi = capability_range(ch, caps[0].dmx_range)
                    off = next((cap for cap in ch.capabilities if cap.type == 'NoFunction'), None)
                    encoded = (capability_range(ch, off.dmx_range)[0]
                               if amount == 0 and kind == 'colour' and off is not None
                               else round(lo + amount * (hi - lo)))
                values[fixture_id][ch.key] = encoded

    def set_control(self, target: str, kind: str, value: float, *, channel: str | None = None) -> None:
        self._fade = None
        self._control(self._values, target, kind, value, channel)
        self.safety.output_enabled = True

    def _colour(self, values: dict[str, dict[str, int]], target: str,
                rgb: Sequence[float]) -> None:
        if len(rgb) != 3:
            raise ValueError('colour requires an RGB triple')
        r, g, b = (bounded(c, 0, 255) for c in rgb)
        # Additive emitters: RGB reproduces the picker colour; supplemental
        # emitters remain zero and can be adjusted explicitly by channel key.
        components = {'Red': r, 'Green': g, 'Blue': b}
        for fixture_id in self._targets(target):
            channels = self.patches[fixture_id].mode.channels
            emitters = {cap.parameters.get('color') for ch in channels
                        for cap in ch.capabilities if cap.kind == 'colour'}
            if not {'Red', 'Green', 'Blue'} <= emitters:
                continue
            for ch in channels:
                for cap in ch.capabilities:
                    if cap.kind == 'colour':
                        self._control(values, fixture_id, 'colour',
                                      components.get(cap.parameters.get('color'), 0) / 255, ch.key)

    def set_colour(self, target: str, rgb: Sequence[float]) -> None:
        self._fade = None
        self._colour(self._values, target, rgb)
        self.safety.output_enabled = True

    def snapshot(self, name: str) -> Look:
        look = Look(name, {f: dict(v) for f, v in self._values.items()})
        self.looks[name] = look
        return Look(name, {f: dict(v) for f, v in look.values.items()})

    def recall(self, name: str, *, now: float, fade: float = 0) -> None:
        bounded(fade, 0, float('inf'))
        self._advance_fade(now)
        destination = {f: dict(self.looks[name].values.get(f, {})) for f in self.patches}
        if fade == 0:
            self._values = destination
            self._fade = None
        else:
            self._fade = _Fade(now, fade, {f: dict(v) for f, v in self._values.items()}, destination)
            self._advance_fade(now)
        self.safety.output_enabled = True

    def _advance_fade(self, now: float) -> None:
        fade = self._fade
        if fade is None:
            return
        fraction = max(0, min(1, (now - fade.start) / fade.duration))
        for fixture_id, patch in self.patches.items():
            if fixture_id not in fade.source or fixture_id not in fade.destination:
                continue
            for ch in patch.mode.channels:
                dest = fade.destination[fixture_id].get(ch.key, 0)
                source = fade.source[fixture_id].get(ch.key, 0)
                # Only interpolate within a continuous capability range. Crossing
                # ranges could select programs or accidentally enter a strobe.
                continuous = any(
                    cap.kind in {'intensity', 'colour', 'pan', 'tilt'}
                    and all(capability_range(ch, cap.dmx_range)[0] <= v
                            <= capability_range(ch, cap.dmx_range)[1] for v in (source, dest))
                    for cap in ch.capabilities)
                self._values[fixture_id][ch.key] = (
                    round(source + (dest - source) * fraction) if continuous else dest)
        if fraction == 1:
            self._fade = None

    def add_route(self, route: Route) -> None:
        targets = self._targets(route.target)
        controls = ([(kind, value) for step in route.steps for kind, value in step.items()]
                    if route.action == 'chase' else [(route.kind, route.maximum)])
        if not controls:
            raise ValueError('route requires controls')
        for kind, value in controls:
            if kind == 'fog' or (kind == 'raw' and route.channel is None):
                raise ValueError('invalid or hazardous route control')
            matches = [ch for f in targets for ch in self.patches[f].mode.channels
                       if (route.channel is None or ch.key == route.channel)
                       and (kind == 'raw' or any(c.kind == kind for c in ch.capabilities))]
            if not matches or any(ch.hazard == 'fog' for ch in matches):
                raise ValueError('route has no eligible non-hazard control')
            scratch = {f: {} for f in self.patches}
            self._control(scratch, route.target, kind, value, route.channel,
                          normalized=route.action != 'chase')
        state = _RouteState(route)
        if route.action == 'flash':
            self._check_flash_ownership([*self._routes, state], self.groups)
        self._routes.append(state)
        self.safety.output_enabled = True

    def _check_flash_ownership(self, states: Sequence[_RouteState],
                               groups: Mapping[str, tuple[str, ...]]) -> None:
        owned = set()
        for state in states:
            route = state.route
            if route.action != 'flash':
                continue
            targets = (route.target,) if route.target in self.patches else groups[route.target]
            scratch = {f: {} for f in self.patches}
            for fixture_id in targets:
                self._control(scratch, fixture_id, route.kind, route.maximum * route.depth,
                              route.channel, normalized=True)
                for channel in scratch[fixture_id]:
                    key = (fixture_id, channel)
                    if key in owned:
                        raise ValueError(f'overlapping flash routes on {fixture_id}/{channel}')
                    owned.add(key)

    def clear_routes(self) -> None:
        self._routes.clear()

    def follow_palette(self, target: str, index: int | None = 0) -> None:
        for fixture_id in self._targets(target):
            if index is None:
                self._palette.pop(fixture_id, None)
            else:
                self._palette[fixture_id] = int(bounded(index, 0, 2**31 - 1))
                self.safety.output_enabled = True

    def fire(self, fixture_id: str, *, now: float, duration: float | None = None,
             value: int = 255, client: str | None = None) -> bool:
        patch = self.patches[fixture_id]
        if not any(c.hazard == 'fog' for c in patch.mode.channels):
            raise ValueError('fixture has no fog channel')
        accepted = self.safety.fire(fixture_id, now, duration=duration, value=value, client=client)
        if accepted:
            self.safety.output_enabled = True
        return accepted

    def release(self, fixture_id: str, *, now: float) -> None:
        self.safety.release(fixture_id, now)

    def disconnect(self, client: str, *, now: float) -> None:
        self.safety.disconnect(client, now)

    @property
    def frame_expires_at(self) -> float | None:
        """Pass this deadline with the latest tick result to DMXOutput.set_frame."""
        return self.safety.frame_expires_at

    def tick(self, now: float, audio: Mapping[str, float] | None = None,
             palette: Sequence[Sequence[float]] = ()) -> bytes:
        """Return a frame on every call, including invalid input or evaluation failure.

        Publish it immediately with set_frame(frame, expires_at=frame_expires_at).
        Both clocks must use time.monotonic seconds. The sender enforces the fog
        deadline and its freshness watchdog independently of missed calls.
        last_error exposes failures without retaining hazard output.
        """
        clock_valid = False
        try:
            self.safety.prepare(now)
            clock_valid = True
            if self.safety.blackout:
                self.last_error = None
                return self.safety.zero_frame()
            frame = self._evaluate(now, audio, palette)
            self.last_error = None
            return frame
        except Exception as exc:
            self.last_error = f'{type(exc).__name__}: {exc}'
            return self.safety.zero_frame(credit_cooldown=clock_valid)

    def _evaluate(self, now: float, audio: Mapping[str, float] | None = None,
             palette: Sequence[Sequence[float]] = ()) -> bytes:
        bounded(now, 0, float('inf'))
        if self._last_tick is not None and now < self._last_tick:
            raise ValueError('tick clock must be monotonic')
        dt = 0 if self._last_tick is None else now - self._last_tick
        self._last_tick = now
        audio = audio or {}
        self._advance_fade(now)
        values = {f: dict(v) for f, v in self._values.items()}
        for fixture_id, index in self._palette.items():
            if palette:
                self._colour(values, fixture_id, palette[index % len(palette)])
        sequence = audio.get('beat_sequence')
        high = bool(audio.get('beat', False))
        beat = (sequence != self._beat_sequence if sequence is not None else high and not self._beat_high)
        # A fresh sequence counter at zero is not itself a beat.
        beat = beat and (high or (sequence is not None and self._beat_sequence is not None))
        self._beat_sequence, self._beat_high = sequence, high
        event = bool(beat and any(s.route.action != 'continuous' for s in self._routes)
                     and self.safety.allow_flash(now))
        for state in self._routes:
            route = state.route
            if route.action == 'continuous':
                feature = bounded(audio.get(route.feature, 0), 0, 1)
                desired = route.minimum + (route.maximum - route.minimum) * feature * route.depth
                tau = route.attack if desired > state.value else route.release
                state.value = desired if tau == 0 else state.value + (desired - state.value) * (-math.expm1(-dt / tau))
                self._control(values, route.target, route.kind, state.value, route.channel, normalized=True)
            elif route.action == 'flash':
                if event:
                    # Leave an off interval even at the configured maximum rate.
                    state.until = now + min(route.flash_duration, 0.5 / self.safety.settings.flash_cap_hz)
                if now < state.until:
                    self._control(values, route.target, route.kind, route.maximum * route.depth, route.channel,
                                  normalized=True)
            else:
                if event:
                    state.step = (state.step + 1) % len(route.steps)
                if state.step >= 0:
                    for kind, value in route.steps[state.step].items():
                        self._control(values, route.target, kind, value, route.channel)
        frame = bytearray(512)
        for fixture_id, patch in self.patches.items():
            for ch in patch.mode.channels:
                write_value(frame, patch.start_address - 1, ch, values[fixture_id].get(ch.key, 0))
        return self.safety.apply(frame, self.patches.values(), now)
