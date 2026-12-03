import math
from time import perf_counter

import pytest

from visualz.dmx.engine import Engine, Patch, Route
from visualz.dmx.profiles import load_builtin_profiles, load_profile


@pytest.fixture
def profiles():
    return load_builtin_profiles()


def fixture(profiles, number, address=1, mode=-1):
    profile = next(p for k, p in profiles.items() if k.startswith(f'f{number}-'))
    return Patch(f'f{number}', profile, profile.modes[mode], address, f'Fixture {number}')


def qualify_test_rig(engine):
    # Explicit fake calibration for live-control tests; lock tests omit these.
    channels = {'f2': ('Strobe',), 'f3': ('XY speed', 'Jump speed'),
                'f4': ('Strobe',), 'f5': ('Strobe',), 'f6': ('Program speed',)}
    for fixture_id in engine.patches:
        for channel in channels.get(fixture_id, ()):
            engine.safety.qualify_channel(fixture_id, channel, (0, 255))


    joint = {
        'f3': {'XY speed': (0, 255), 'Jump speed': (0, 255), 'Macro': (0, 7), 'Programs': (0, 7)},
        'f6': {'Program speed': (0, 255), 'Programs': (0, 9)},
    }
    for fixture_id, intervals in joint.items():
        if fixture_id in engine.patches and set(intervals) <= {ch.key for ch in engine.patches[fixture_id].mode.channels}:
            engine.safety.qualify_joint(fixture_id, engine.patches[fixture_id].mode, intervals)


def test_patch_validation_and_startup(profiles):
    patch = fixture(profiles, 6)
    assert Engine([patch]).tick(0) == bytes(512)
    assert Patch('copy', patch.profile, '11ch', 502).mode == patch.mode
    for address in (0, 503, 1.5):
        with pytest.raises(ValueError):
            Patch('bad', patch.profile, patch.mode, address)
    with pytest.raises(ValueError, match='mode'):
        Patch('bad', patch.profile, 'nonexistent', 1)
    with pytest.raises(ValueError, match='overlap'):
        Engine([patch, fixture(profiles, 1, 5)])
    with pytest.raises(ValueError, match='duplicate'):
        Engine([patch, patch])


def test_six_profiles_exact_controls(profiles):
    engine = Engine([fixture(profiles, n, 1 + (n - 1) * 20) for n in range(1, 7)])
    qualify_test_rig(engine)
    engine.set_colour('f6', (255, 128, 32))
    engine.set_control('f6', 'colour', 0.5, channel='White')
    engine.set_control('f6', 'colour', 1, channel='UV')
    engine.set_control('f3', 'pan', 0.5)
    engine.set_control('f3', 'tilt', 0.25)
    engine.set_control('f3', 'intensity', 1)
    engine.safety.unlock_programs('f1', 'Programs', (201, 255))
    engine.set_control('f1', 'program', 1, channel='Programs')
    engine.safety.unlock_programs('f4', 'Programs', (11, 200))
    engine.set_control('f4', 'program', 0, channel='Programs')
    engine.set_control('f4', 'colour', 1, channel='Amber')
    engine.safety.unlock_programs('f5', 'Auto', (0, 255))
    engine.set_colour('f5', (10, 20, 30))
    engine.set_colour('f2', (100, 150, 200))
    frame = engine.tick(0)
    assert frame[100:107] == bytes([0, 255, 128, 32, 128, 0, 255])
    assert frame[40:46] == bytes([128, 0, 64, 0, 0, 134])
    assert frame[6] == 201  # F1 Sound program slot
    assert frame[63] == 255  # F4 Amber
    assert frame[82:85] == bytes([10, 20, 30])
    assert frame[20:25] == bytes([0, 0, 100, 150, 200])


def test_groups_looks_fades_and_slots(profiles):
    engine = Engine([fixture(profiles, 6), fixture(profiles, 5, 30), fixture(profiles, 1, 60)])
    qualify_test_rig(engine)
    engine.safety.unlock_programs('f5', 'Auto', (0, 255))
    engine.set_group('wash', ['f6', 'f5'])
    engine.set_colour('wash', (0, 0, 0))
    engine.set_control('wash', 'intensity', 0)
    engine.snapshot('dark')
    engine.set_colour('wash', (255, 128, 64))
    engine.set_control('wash', 'intensity', 1)
    engine.set_control('f1', 'program', 3, channel='Effect selection')
    engine.snapshot('bright')
    engine.recall('dark', now=0)
    engine.recall('bright', now=0, fade=2)
    frame = engine.tick(1)
    assert frame[:4] == bytes([128, 128, 64, 32])
    assert frame[62] == 111  # static Derby slot snaps immediately
    assert frame[29] == 128
    assert engine.tick(2)[0] == 255
    # Recalling another look halfway through starts at the current fade value.
    engine.recall('dark', now=2, fade=2)
    engine.recall('bright', now=3, fade=2)
    assert engine.tick(3)[0] == 128
    assert engine.tick(4)[0] == 192
    assert engine.tick(3) == bytes(512)
    assert 'monotonic' in engine.last_error


def test_audio_smoothing_and_palette(profiles):
    engine = Engine([fixture(profiles, 6)])
    qualify_test_rig(engine)
    engine.add_route(Route('f6', 'bass', minimum=0.2, maximum=0.8, depth=0.5,
                           attack=1, release=2))
    engine.tick(0, {'bass': 0})
    value = (0.2 + 0.6 * 0.5) * (1 - math.exp(-1))
    assert engine.tick(1, {'bass': 1})[0] == round(value * 255)
    value += (0.2 - value) * (1 - math.exp(-0.5))
    assert engine.tick(2, {'bass': 0})[0] == round(value * 255)
    engine.follow_palette('f6', 1)
    assert engine.tick(3, {}, [(255, 0, 0), (10, 20, 30)])[1:7] == bytes([10, 20, 30, 0, 0, 0])
    engine.follow_palette('f6', None)
    assert engine.tick(4)[1:7] == bytes(6)


def test_beat_chase_sequence_and_cap(profiles):
    engine = Engine([fixture(profiles, 1)])
    qualify_test_rig(engine)
    engine.add_route(Route('f1', 'beat', action='chase', kind='macro',
                           channel='Derby colours', steps=({'macro': 0}, {'macro': 1})))
    assert engine.tick(0, {'beat_sequence': 0})[2] == 0
    assert engine.tick(0.01, {'beat_sequence': 1, 'beat': True})[2] == 10
    assert engine.tick(0.02, {'beat_sequence': 2, 'beat': True})[2] == 10
    assert engine.tick(0.35, {'beat_sequence': 3, 'beat': True})[2] == 45
    assert engine.tick(0.7, {'beat_sequence': 3, 'beat': True})[2] == 45


def test_imported_fine_resolution_and_slot_kind(profiles):
    profile = load_profile({'name': 'Fine', 'availableChannels': {
        'Pan': {'fineChannelAliases': ['Pan fine'], 'dmxValueResolution': '16bit',
                'capability': {'type': 'Pan'}},
        'Wheel': {'capabilities': [
            {'type': 'WheelSlot', 'dmxRange': [0, 127]},
            {'type': 'WheelSlot', 'dmxRange': [128, 255]}]}},
        'modes': [{'name': 'fine', 'channels': ['Pan', 'Wheel', 'Pan fine']}]})
    engine = Engine([Patch('fine', profile, 'fine', 1)])
    qualify_test_rig(engine)
    engine.set_control('fine', 'pan', 0.5)
    engine.set_control('fine', 'wheel', 1)
    assert engine.tick(0)[:3] == bytes([128, 128, 0])


def test_tick_budget(profiles):
    engine = Engine([fixture(profiles, n, 1 + (n - 1) * 20) for n in range(1, 7)])
    qualify_test_rig(engine)
    engine.set_group('all', list(engine.patches))
    for feature in ('level', 'bass', 'mid', 'treble'):
        engine.add_route(Route('all', feature, attack=0.1, release=0.2))
    audio = {'level': 0.5, 'bass': 0.8, 'mid': 0.2, 'treble': 0.6}
    engine.tick(0, audio)
    start = perf_counter()
    for i in range(1, 2001):
        engine.tick(i / 40, audio)
    seconds = (perf_counter() - start) / 2000
    print(f'6 fixtures / 4 routes: {seconds * 1e6:.1f} us per tick')
    assert seconds < 0.001


@pytest.mark.parametrize('kwargs', [dict(feature='unknown'), dict(feature='level', depth=2),
    dict(feature='level', minimum=1, maximum=0), dict(feature='level', attack=-1),
    dict(feature='level', action='flash'), dict(feature='beat', action='chase')])
def test_invalid_routes(kwargs):
    with pytest.raises(ValueError):
        Route('target', **kwargs)


def test_routes_map_full_raw_and_slot_domains(profiles):
    engine = Engine([fixture(profiles, 6), fixture(profiles, 1, 30)])
    qualify_test_rig(engine)
    engine.add_route(Route('f1', 'level', kind='program', channel='Effect selection'))
    engine.add_route(Route('f6', 'bass', kind='raw', channel='White'))
    frame = engine.tick(0, {'level': 1, 'bass': 0.5})
    assert frame[32] == 222  # final static selector slot, not just slot one
    assert frame[4] == 128


def test_non_rgb_picker_palette_and_explicit_emitter_off(profiles):
    engine = Engine([fixture(profiles, 1), fixture(profiles, 6, 30)])
    qualify_test_rig(engine)
    engine.set_control('f1', 'colour', 1, channel='White')
    engine.set_control('f1', 'colour', 1, channel='UV')
    engine.set_colour('f1', (0, 0, 0))
    engine.follow_palette('f1')
    assert engine.tick(0, {}, [(0, 0, 0)])[:2] == bytes([255, 255])
    engine.set_control('f1', 'colour', 0, channel='White')
    engine.set_control('f1', 'colour', 0, channel='UV')
    assert engine.tick(1, {}, [(255, 255, 255)])[:2] == bytes(2)
    engine.follow_palette('f6')
    assert engine.tick(2, {}, [(1, 2, 3)])[30:33] == bytes([1, 2, 3])


@pytest.mark.parametrize('group_first', [False, True])
def test_overlapping_flashes_cannot_create_extra_emitted_edges(profiles, group_first):
    engine = Engine([fixture(profiles, 6, mode=0)])
    engine.set_group('wash', ['f6'])
    targets = ('wash', 'f6', 'wash') if group_first else ('f6', 'wash', 'f6')
    for index, (duration, maximum_) in enumerate(((0.15, 1), (0.10, 0), (0.05, 1))):
        route = Route(targets[index], 'beat', kind='colour', channel='Red', action='flash',
                      flash_duration=duration, maximum=maximum_)
        if index == 0:
            engine.add_route(route)
        else:
            with pytest.raises(ValueError, match='overlapping flash'):
                engine.add_route(route)
    rises = []
    previous = 0
    sequence = 0
    for i in range(41):
        beat = i in (1, 15, 29)
        sequence += beat
        frame = engine.tick(i / 40, {'beat': beat, 'beat_sequence': sequence})
        if frame[0] and not previous:
            rises.append(i / 40)
        previous = frame[0]
    assert rises == pytest.approx([0.025, 0.375, 0.725])
    assert all(b - a >= 1 / 3 for a, b in zip(rises, rises[1:]))


def test_group_changes_cannot_introduce_flash_ownership_conflicts(profiles):
    engine = Engine([fixture(profiles, 6, mode=0)])
    profile = engine.patches['f6'].profile
    engine.add_patch(Patch('second', profile, '6ch', 21))
    engine.set_group('wash', ['second'])
    engine.add_route(Route('f6', 'beat', kind='colour', channel='Red', action='flash'))
    # Raw and generated colour controls still refer to the same emitted byte.
    engine.add_route(Route('wash', 'beat', kind='raw', channel='Red', action='flash'))
    with pytest.raises(ValueError, match='overlapping flash'):
        engine.set_group('wash', ['f6', 'second'])
    assert engine.groups['wash'] == ('second',)
    frame = engine.tick(0, {'beat': True, 'beat_sequence': 1})
    assert frame[0] == frame[20] == 255


@pytest.mark.parametrize('new_level', [None, 0.25])
def test_adding_patch_during_fade_keeps_existing_fade_running(profiles, new_level):
    engine = Engine([fixture(profiles, 6, mode=0)])
    engine.set_colour('f6', (255, 0, 0))
    engine.snapshot('red')
    engine.set_colour('f6', (0, 0, 0))
    engine.recall('red', now=0, fade=2)
    assert engine.tick(0.5)[0] == 64
    engine.add_patch(Patch('wash2', engine.patches['f6'].profile, '6ch', 21))
    if new_level is not None:
        engine.add_route(Route('wash2', 'level', kind='colour', channel='Red',
                               minimum=new_level, maximum=new_level))
    assert engine.tick(1)[0] == 128
    assert engine.tick(2)[0] == 255
    assert engine.tick(3)[0] == 255
    expected = 0 if new_level is None else 64
    assert engine.tick(4)[20:26] == bytes([expected, 0, 0, 0, 0, 0])
    assert engine.last_error is None
    assert engine._fade is None


def test_removing_patch_during_fade_does_not_stop_remaining_fixture(profiles):
    engine = Engine([fixture(profiles, 6, mode=0)])
    engine.add_patch(Patch('wash2', engine.patches['f6'].profile, '6ch', 21))
    engine.set_group('wash', ['f6', 'wash2'])
    engine.set_colour('wash', (255, 0, 0))
    engine.snapshot('red')
    engine.set_colour('wash', (0, 0, 0))
    engine.recall('red', now=0, fade=2)
    assert engine.tick(0.5)[20] == 64
    # Patches are exposed as a mapping; no remove_patch API exists yet.
    del engine.patches['f6']
    frame = engine.tick(1)
    assert frame[:6] == bytes(6)
    assert frame[20] == 128
    assert engine.tick(2)[20] == 255
    assert engine.tick(3)[20] == 255
    assert engine.last_error is None
    assert engine._fade is None
