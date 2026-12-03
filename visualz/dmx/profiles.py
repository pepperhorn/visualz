"""Validated OFL subset and control descriptions; no DMX output or safety policy.

Mode channel offsets are zero-based. Capability ranges use the channel's
``dmxValueResolution`` (8 bits by default), independently of fine aliases.
Unsupported OFL matrix/switching mode entries are rejected, not mispatched.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

from jsonschema import Draft7Validator

_ROOT = Path(__file__).parent


class ProfileError(ValueError):
    """A profile cannot be represented by the supported OFL subset."""


@dataclass(frozen=True)
class Capability:
    type: str
    kind: str
    dmx_range: tuple[int, int]
    parameters: Mapping[str, Any]


@dataclass(frozen=True)
class Channel:
    key: str
    offset: int
    fine_offsets: tuple[int, ...]
    resolution_bits: int
    capabilities: tuple[Capability, ...]
    hazard: str | None = None


@dataclass(frozen=True)
class Mode:
    name: str
    channels: tuple[Channel, ...]
    channel_count: int
    short_name: str | None = None


@dataclass(frozen=True)
class Profile:
    name: str
    modes: tuple[Mode, ...]
    verified: bool
    data: Mapping[str, Any]


def is_fog_capability(type_: str) -> bool:
    """Conservatively classify fog/haze types, including future extensions."""
    return type_.startswith(('Fog', 'Haze', 'Smoke'))


def control_kind(capability: Mapping[str, Any]) -> str:
    """Map known OFL types, retaining unknown capabilities as raw controls."""
    type_ = capability['type']
    if is_fog_capability(type_):
        return 'fog'
    if type_ == 'ColorIntensity':
        return 'colour' if capability.get('color') in {
            'Red', 'Green', 'Blue', 'White', 'Warm White', 'Cold White', 'Amber', 'UV'
        } else 'raw'
    return {
        'Intensity': 'intensity', 'Pan': 'pan', 'Tilt': 'tilt',
        'ShutterStrobe': 'strobe', 'StrobeSpeed': 'strobe',
        'WheelSlot': 'wheel', 'ColorPreset': 'macro', 'Effect': 'program',
    }.get(type_, 'raw')


def load_profile(source: str | Path | Mapping[str, Any]) -> Profile:
    """Load a file or JSON object, checking references, ranges and fine channels.

    Extra OFL metadata and capability parameters are preserved. Visualz's
    optional ``verified`` and ``hazard`` extensions are not required on imports.
    Fog hazards are derived from capabilities even without an explicit tag.
    """
    try:
        if isinstance(source, Mapping):
            data = json.loads(json.dumps(source))
        else:
            data = json.loads(Path(source).read_text(encoding='utf-8'))
    except (OSError, ValueError, TypeError, RecursionError) as exc:
        raise ProfileError(str(exc)) from exc
    schema = json.loads((_ROOT / 'ofl-subset.schema.json').read_text(encoding='utf-8'))
    errors = list(Draft7Validator(schema).iter_errors(data))
    if errors:
        error = errors[0]
        location = '.'.join(map(str, error.absolute_path)) or 'profile'
        raise ProfileError(f'{location}: {error.message}')

    available = data['availableChannels']
    aliases: dict[str, str] = {}
    capabilities: dict[str, tuple[Capability, ...]] = {}
    for key, definition in available.items():
        for alias in definition.get('fineChannelAliases', []):
            if alias in available or alias in aliases:
                raise ProfileError(f'Duplicate fine channel alias: {alias}')
            aliases[alias] = key
        bits = int(definition.get('dmxValueResolution', '8bit')[:-3])
        maximum = (1 << bits) - 1
        raw = definition.get('capabilities')
        if raw is None:
            raw = [dict(definition['capability'], dmxRange=[0, maximum])]
        previous_end = -1
        parsed = []
        for cap in raw:
            start, end = map(int, cap['dmxRange'])
            if start != previous_end + 1 or end < start or end > maximum:
                raise ProfileError(f'{key}: ranges must cover 0..{maximum} without gaps/overlap')
            previous_end = end
            parsed.append(Capability(cap['type'], control_kind(cap), (start, end), cap))
        if previous_end != maximum:
            raise ProfileError(f'{key}: incomplete capability ranges')
        capabilities[key] = tuple(parsed)

    modes = []
    names = set()
    for mode in data['modes']:
        if mode['name'] in names:
            raise ProfileError(f"Duplicate mode: {mode['name']}")
        names.add(mode['name'])
        keys = mode['channels']
        used = [key for key in keys if key is not None]
        if len(set(used)) != len(used):
            raise ProfileError(f"{mode['name']}: duplicate channel")
        for key in used:
            if key not in available and key not in aliases:
                raise ProfileError(f'Unknown channel: {key}')
            if key in aliases and aliases[key] not in used:
                raise ProfileError(f'Orphan fine channel: {key}')
        channels = []
        for offset, key in enumerate(keys):
            if key is None or key in aliases:
                continue
            definition = available[key]
            fine = definition.get('fineChannelAliases', [])
            present = [alias for alias in fine if alias in used]
            if present != fine[:len(present)]:
                raise ProfileError(f'{key}: fine aliases must be used in resolution order')
            hazard = definition.get('hazard')
            if any(is_fog_capability(cap.type) for cap in capabilities[key]):
                hazard = 'fog'
            channels.append(Channel(
                key, offset, tuple(keys.index(alias) for alias in present),
                int(definition.get('dmxValueResolution', '8bit')[:-3]),
                capabilities[key], hazard,
            ))
        modes.append(Mode(mode['name'], tuple(channels), len(keys), mode.get('shortName')))
    return Profile(data['name'], tuple(modes), data.get('verified', False), data)


def load_builtin_profiles() -> dict[str, Profile]:
    """Return shipped profiles keyed by their stable filename stem."""
    return {path.stem: load_profile(path) for path in sorted((_ROOT / 'fixtures').glob('*.json'))}
