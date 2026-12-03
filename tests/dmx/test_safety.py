import pytest

from visualz.dmx.engine import Engine, Look, Patch, Route
from visualz.dmx.profiles import load_builtin_profiles
from visualz.dmx.safety import SafetySettings


@pytest.fixture
def engine():
    profiles = load_builtin_profiles()
    patches = []
    for n in (2, 3, 6):
        profile = next(p for k, p in profiles.items() if k.startswith(f'f{n}-'))
        patches.append(Patch(f'f{n}', profile, profile.modes[-1], (n - 2) * 20 + 1))
    return Engine(patches)


def test_fog_non_fire_paths(engine):
    engine.set_group('all', list(engine.patches))
    for target in ('f2', 'all'):
        engine.set_control(target, 'fog', 1)
        engine.set_control(target, 'raw', 255, channel='Fog')
        engine.set_colour(target, (255, 255, 255))
    engine.follow_palette('all')
    engine.snapshot('safe')
    # Even stale or externally loaded look data passes through the safety gate.
    engine.looks['hostile'] = Look('hostile', {'f2': {'Fog': 255}})
    engine.recall('hostile', now=0, fade=1)
    for kind in ('fog', 'raw'):
        engine.add_route(Route('all', 'level', kind=kind, channel='Fog'))
        engine.add_route(Route('all', 'beat', kind=kind, channel='Fog', action='flash'))
        engine.add_route(Route('all', 'beat', channel='Fog', action='chase', steps=({kind: 1},)))
    for i in range(200):
        assert engine.tick(i / 40, {'level': 1, 'beat': True, 'beat_sequence': i},
                           [(255, 0, 0)])[0] == 0


def test_fire_limits_release_disconnect_and_restart(engine):
    assert engine.tick(0)[0] == 0
    assert engine.fire('f2', now=0, client='phone')
    assert engine.tick(1)[0] == 255
    assert not engine.fire('f2', now=4)  # repeated hold cannot extend
    assert engine.tick(4.999)[0] == 255
    assert engine.tick(5)[0] == 0
    assert not engine.fire('f2', now=34.999)
    assert engine.fire('f2', now=35, duration=2, value=128, client='phone')
    assert engine.tick(35)[0] == 128
    engine.release('f2', now=36)
    assert engine.tick(36)[0] == 0
    assert not engine.fire('f2', now=65)
    assert engine.fire('f2', now=66, client='phone')
    engine.disconnect('other', now=66)
    assert engine.tick(66)[0] == 255
    engine.disconnect('phone', now=67)
    assert engine.tick(67)[0] == 0
    assert Engine(list(engine.patches.values())).tick(0) == bytes(512)
    with pytest.raises(ValueError):
        engine.fire('f2', now=100, duration=5.01)
    with pytest.raises(ValueError):
        engine.fire('f6', now=100)


def test_settings_override(engine):
    engine = Engine(list(engine.patches.values()), settings=SafetySettings(
        flash_cap_hz=1, smoke_max_burst=1, smoke_cooldown=2))
    assert engine.fire('f2', now=0)
    assert engine.tick(1)[0] == 0
    assert not engine.fire('f2', now=2.99)
    assert engine.fire('f2', now=3)


def test_strobe_locked_and_unlock_maximum(engine):
    engine.set_control('f6', 'strobe', 1)
    engine.set_control('f3', 'strobe', 1)
    engine.set_control('f2', 'raw', 255, channel='Strobe')
    frame = engine.tick(0)
    assert frame[5] == frame[25] == frame[87] == 0
    engine.safety.unlock_strobe('f6', 40)
    engine.safety.unlock_strobe('f3', 150)
    frame = engine.tick(1)
    assert frame[87] == 40
    assert frame[25] == 150
    engine.safety.unlock_strobe('f6', None)
    assert engine.tick(2)[87] == 0
    # Raw bypass attempts on the mixed channel are checked by selected range.
    engine.safety.unlock_strobe('f3', None)
    for value in range(135, 240):
        engine.set_control('f3', 'raw', value, channel='Dimmer/Strobe')
        assert engine.tick(3 + value)[25] == 0


def test_master_only_scales_intensity_and_blackout_all(engine):
    engine.set_control('f3', 'intensity', 1)
    engine.set_control('f3', 'pan', 0.5)
    engine.set_control('f6', 'intensity', 1)
    engine.set_colour('f6', (255, 128, 64))
    engine.fire('f2', now=0)
    engine.safety.grand_master = 0.5
    frame = engine.tick(0)
    assert frame[25] == 71  # mixed dimmer range 8..134
    assert frame[20:22] == bytes([128, 0])
    assert frame[80:84] == bytes([128, 255, 128, 64])
    assert frame[0] == 255
    engine.safety.blackout = True
    assert engine.tick(1) == bytes(512)
    engine.safety.blackout = False
    engine.safety.grand_master = 0
    frame = engine.tick(2)
    assert frame[25] == frame[80] == 0


def test_generated_flashes_capped_even_with_repeated_beats(engine):
    engine.add_route(Route('f6', 'beat', action='flash', flash_duration=1))
    rises = []
    previous = 0
    for i in range(1001):
        now = i / 1000
        frame = engine.tick(now, {'beat': True, 'beat_sequence': i})
        if frame[80] and not previous:
            rises.append(now)
        previous = frame[80]
    assert len(rises) == 3
    assert all(b - a >= 1 / 3 for a, b in zip(rises, rises[1:]))


@pytest.mark.parametrize('settings', [dict(flash_cap_hz=0), dict(flash_cap_hz=float('nan')),
    dict(smoke_max_burst=-1), dict(smoke_cooldown=-1)])
def test_invalid_safety_settings(settings):
    with pytest.raises(ValueError):
        SafetySettings(**settings)


def test_smoke_clock_cannot_extend_burst(engine):
    assert engine.fire('f2', now=100)
    with pytest.raises(ValueError, match='monotonic'):
        engine.tick(0)
    assert engine.tick(105)[0] == 0
    with pytest.raises(ValueError, match='monotonic'):
        engine.fire('f2', now=0)


def test_beat_cannot_use_uncapped_continuous_route():
    with pytest.raises(ValueError, match='capped'):
        Route('fixture', 'beat')
