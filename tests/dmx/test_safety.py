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
    engine = Engine(patches)
    # Live safety tests assume these independent channels have been measured.
    for fixture_id, channels in {'f2': ('Strobe',), 'f3': ('XY speed', 'Jump speed'),
                                 'f6': ('Program speed',)}.items():
        for channel in channels:
            engine.safety.qualify_channel(fixture_id, channel, (0, 255))
    engine.safety.qualify_joint('f3', engine.patches['f3'].mode, {
        'XY speed': (0, 255), 'Jump speed': (0, 255), 'Macro': (0, 7), 'Programs': (0, 7)})
    engine.safety.qualify_joint('f6', engine.patches['f6'].mode, {
        'Program speed': (0, 255), 'Programs': (0, 9)})
    return engine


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
        for route in (Route('all', 'level', kind=kind, channel='Fog'),
                      Route('all', 'beat', kind=kind, channel='Fog', action='flash'),
                      Route('all', 'beat', channel='Fog', action='chase', steps=({kind: 1},))):
            with pytest.raises(ValueError):
                engine.add_route(route)
    for i in range(200):
        assert engine.tick(i / 40, {'level': 1, 'beat': True, 'beat_sequence': i},
                           [(255, 0, 0)])[0] == 0


def test_fire_limits_release_disconnect_and_restart(engine):
    assert engine.tick(0)[0] == 0
    assert engine.fire('f2', now=0, client='phone')
    assert engine.tick(1)[0] == 255
    assert not engine.fire('f2', now=4, client='phone')  # repeated hold cannot extend
    assert engine.tick(4.999)[0] == 255
    assert engine.tick(5)[0] == 0
    assert not engine.fire('f2', now=34.999, client='phone')
    assert engine.fire('f2', now=35, duration=2, value=128, client='phone')
    assert engine.tick(35)[0] == 128
    engine.release('f2', now=36)
    assert engine.tick(36)[0] == 0
    assert not engine.fire('f2', now=65, client='phone')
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
    assert engine.fire('f2', now=0, client='phone')
    assert engine.tick(1)[0] == 0
    assert not engine.fire('f2', now=2.99, client='phone')
    assert engine.fire('f2', now=3, client='phone')


def test_strobe_locked_and_unlock_interval(engine):
    engine.safety.unlock_strobe('f2', 'Strobe', None)
    engine.set_control('f6', 'strobe', 1)
    engine.set_control('f3', 'strobe', 1)
    engine.set_control('f2', 'raw', 255, channel='Strobe')
    frame = engine.tick(0)
    assert frame[5] == frame[25] == frame[87] == 0
    engine.safety.unlock_strobe('f6', 'Strobe', (13, 40))
    engine.safety.unlock_strobe('f3', 'Dimmer/Strobe', (135, 150))
    frame = engine.tick(1)
    assert frame[87] == 40
    assert frame[25] == 150
    engine.safety.unlock_strobe('f6', 'Strobe', None)
    assert engine.tick(2)[87] == 0
    # Raw bypass attempts on the mixed channel are checked by selected range.
    engine.safety.unlock_strobe('f3', 'Dimmer/Strobe', None)
    for value in range(135, 240):
        engine.set_control('f3', 'raw', value, channel='Dimmer/Strobe')
        assert engine.tick(3 + value)[25] == 0


def test_master_only_scales_intensity_and_blackout_all(engine):
    engine.set_control('f3', 'intensity', 1)
    engine.set_control('f3', 'pan', 0.5)
    engine.set_control('f6', 'intensity', 1)
    engine.set_colour('f6', (255, 128, 64))
    engine.fire('f2', now=0, client='phone')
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
    assert engine.fire('f2', now=100, client='phone')
    assert engine.tick(0) == bytes(512)
    assert 'monotonic' in engine.last_error
    assert engine.tick(105)[0] == 0
    with pytest.raises(ValueError, match='monotonic'):
        engine.fire('f2', now=0, client='phone')


def test_beat_cannot_use_uncapped_continuous_route():
    with pytest.raises(ValueError, match='capped'):
        Route('fixture', 'beat')


@pytest.mark.parametrize('source', ['audio', 'palette', 'chase'])
def test_runtime_error_replaces_published_fog_frame(engine, source):
    assert engine.fire('f2', now=0, client='phone')
    published = engine.tick(0)
    assert published[0] == 255
    audio, palette = {}, ()
    if source == 'audio':
        engine.add_route(Route('f6', 'level'))
        audio = {'level': float('nan')}
    elif source == 'palette':
        engine.follow_palette('f6')
        palette = [(1, 2)]
    else:
        step = {'intensity': 1}
        engine.add_route(Route('f6', 'beat', action='chase', steps=(step,)))
        step['intensity'] = float('nan')
        audio = {'beat': True, 'beat_sequence': 1}
    published = engine.tick(1, audio, palette)
    assert published == bytes(512)
    assert engine.last_error is not None
    # Error cancels the request; recovery cannot resume the previous fog action.
    engine.clear_routes()
    engine.follow_palette('f6', None)
    assert engine.tick(2)[0] == 0
    assert not engine.fire('f2', now=2, client='phone')


def test_blackout_precedes_fallible_evaluation(engine, monkeypatch):
    engine.fire('f2', now=0, client='phone')
    published = engine.tick(0)
    assert published[0] == 255
    engine.disconnect('phone', now=1)
    engine.safety.blackout = True
    monkeypatch.setattr(engine, '_evaluate', lambda *args: pytest.fail('blackout evaluated routes'))
    published = engine.tick(1, {'level': float('nan')}, [(1, 2)])
    assert published == bytes(512)


@pytest.mark.parametrize('route', [
    Route('f6', 'level', kind='raw'),
    Route('f6', 'level', kind='unknown'),
    Route('f6', 'level', kind='pan'),
    Route('f6', 'level', kind='raw', channel='missing'),
    Route('f6', 'beat', action='chase', steps=({'intensity': 2},)),
])
def test_reject_invalid_route_before_registration(engine, route):
    with pytest.raises(ValueError):
        engine.add_route(route)
    assert not engine._routes


def test_missed_ticks_cannot_credit_fog_cooldown(engine):
    engine.fire('f2', now=0, client='phone')
    assert engine.tick(0)[0] == 255
    # The sender could have repeated that frame throughout this gap.
    assert not engine.fire('f2', now=35, client='phone')
    assert engine.tick(35)[0] == 0
    assert not engine.fire('f2', now=64.999, client='phone')
    assert engine.fire('f2', now=65, client='phone')
    assert engine.tick(65)[0] == 255
    engine.disconnect('phone', now=66)
    assert not engine.fire('f2', now=100, client='phone')
    assert engine.tick(100)[0] == 0
    assert not engine.fire('f2', now=129.999, client='phone')
    assert engine.fire('f2', now=130, client='phone')


def test_hold_requires_owner_burst_may_be_unowned(engine):
    for client in (None, '', ' '):
        with pytest.raises(ValueError, match='client'):
            engine.fire('f2', now=0, client=client)
    assert engine.fire('f2', now=0, duration=1)
    assert engine.tick(0)[0] == 255
    assert engine.tick(1)[0] == 0


@pytest.mark.parametrize('number,channel,interval', [(1, 'Strobe', (100, 255)),
                                                   (5, 'Strobe', (100, 255))])
def test_reverse_strobe_clamps_both_ends(number, channel, interval):
    profiles = load_builtin_profiles()
    profile = next(p for k, p in profiles.items() if k.startswith(f'f{number}-'))
    patch = Patch('reverse', profile, profile.modes[-1], 1)
    engine = Engine([patch])
    offset = next(c.offset for c in patch.mode.channels if c.key == channel)
    engine.safety.unlock_strobe('reverse', channel, interval)
    if number == 5:
        engine.safety.unlock_programs('reverse', 'Auto', (0, 255))
    assert engine.tick(0) == bytes(512)
    for value in (10, 50, 100, 200, 255):
        engine.set_control('reverse', 'raw', value, channel=channel)
        assert engine.tick(value)[offset] == max(100, value)
    engine.safety.unlock_strobe('reverse', channel, None)
    assert engine.tick(256)[offset] == 0


@pytest.mark.parametrize('path', ['manual', 'raw', 'look', 'chase', 'flash', 'route'])
def test_autonomous_programs_require_range_qualification(path):
    profile = load_builtin_profiles()['f1-beamz-magic1']
    engine = Engine([Patch('derby', profile, profile.modes[0], 1)])
    if path == 'manual':
        engine.set_control('derby', 'program', 1)
    elif path == 'raw':
        engine.set_control('derby', 'raw', 201, channel='Programs')
    elif path == 'look':
        engine.looks['auto'] = Look('auto', {'derby': {'Programs': 201}})
        engine.recall('auto', now=0)
    elif path == 'chase':
        engine.add_route(Route('derby', 'beat', channel='Programs', action='chase',
                               steps=({'program': 1},)))
    elif path == 'flash':
        engine.add_route(Route('derby', 'beat', kind='program', channel='Programs', action='flash'))
    else:
        engine.add_route(Route('derby', 'level', kind='raw', channel='Programs'))
    audio = {'level': 1, 'beat': True, 'beat_sequence': 1}
    assert engine.tick(0, audio)[6] == 0
    engine.safety.unlock_programs('derby', 'Programs', (201, 255))
    assert engine.tick(0.01, audio)[6] >= 201
    # Qualification of the Sound range does not qualify Automatic.
    engine.clear_routes()
    engine.set_control('derby', 'program', 0)
    assert engine.tick(1)[6] == 0


@pytest.mark.parametrize('invalid', [float('nan'), float('inf'), -1])
def test_invalid_clock_does_not_credit_cooldown(engine, invalid):
    engine.fire('f2', now=0, client='phone')
    assert engine.tick(0)[0] == 255
    assert engine.frame_expires_at == 5
    assert engine.tick(invalid) == bytes(512)
    assert engine.frame_expires_at is None
    assert not engine.fire('f2', now=31, client='phone')
    assert engine.tick(31)[0] == 0
    assert not engine.fire('f2', now=60.999, client='phone')
    assert engine.fire('f2', now=61, client='phone')


def test_fog_deadline_is_earliest_active_fire(engine):
    patch = engine.patches['f2']
    engine.add_patch(Patch('fog2', patch.profile, patch.mode, 120))
    engine.safety.qualify_channel('fog2', 'Strobe', (0, 255))
    assert engine.fire('f2', now=0, duration=5)
    assert engine.fire('fog2', now=0, duration=2)
    assert engine.tick(0)[0] == 255
    assert engine.frame_expires_at == 2
    assert engine.tick(2)[119] == 0
    assert engine.frame_expires_at == 5
    assert engine.tick(5)[0] == 0
    assert engine.frame_expires_at is None


def test_unqualified_no_off_program_mode_keeps_entire_look_dark():
    profile = load_builtin_profiles()['f5-beamz-lcb803']
    engine = Engine([Patch('bar', profile, '6ch', 10)])
    engine.set_control('bar', 'intensity', 1)
    engine.set_colour('bar', (255, 128, 64))
    engine.snapshot('lit')
    engine.recall('lit', now=0)
    assert engine.tick(0) == bytes(512)
    engine.safety.qualify_channel('bar', 'Strobe', (0, 255))
    engine.safety.unlock_programs('bar', 'Auto', (100, 200))
    assert engine.tick(1)[9:15] == bytes([255, 0, 255, 128, 64, 100])
    engine.safety.unlock_programs('bar', 'Auto', None)
    assert engine.tick(2) == bytes(512)
    # The static three-channel mode has no autonomous channel to suppress.
    static = Engine([Patch('bar', profile, '3ch', 1)])
    static.set_colour('bar', (255, 128, 64))
    assert static.tick(0)[:3] == bytes([255, 128, 64])


def test_companion_program_speed_prevents_partial_qualification(engine):
    engine.set_colour('f6', (255, 128, 64))
    engine.safety.unlock_programs('f6', 'Programs', (40, 49))
    engine.set_control('f6', 'program', 3)
    assert engine.tick(0)[88:90] == bytes([0, 0])
    engine.add_route(Route('f6', 'level', kind='raw', channel='Program speed'))
    assert engine.tick(1, {'level': 1})[88:90] == bytes([0, 0])
    engine.looks['fast'] = Look('fast', {'f6': {'Programs': 40, 'Program speed': 255}})
    engine.recall('fast', now=2)
    assert engine.tick(2)[88] == 0


def test_static_selector_is_not_an_autonomous_program():
    profile = load_builtin_profiles()['f1-beamz-magic1']
    engine = Engine([Patch('derby', profile, '7ch', 1)])
    engine.set_control('derby', 'program', 3, channel='Effect selection')
    engine.set_control('derby', 'program', 1, channel='Programs')
    frame = engine.tick(0)
    assert frame[3] == 111  # Derby only, not All
    assert frame[6] == 0    # Sound remains locked


def test_undocumented_raw_program_values_do_not_establish_static_state():
    profile = load_builtin_profiles()['f4-beamz-multiradiant']
    engine = Engine([Patch('multi', profile, profile.modes[0], 1)])
    engine.set_control('multi', 'colour', 1, channel='Amber')
    assert engine.tick(0) == bytes(512)  # Programs 0..10 is undocumented raw.
    engine.safety.qualify_channel('multi', 'Strobe', (0, 255))
    engine.safety.unlock_programs('multi', 'Programs', (11, 200))
    engine.set_control('multi', 'program', 0, channel='Programs')
    frame = engine.tick(1)
    assert frame[3] == 255
    assert frame[7] == 11


def test_imported_static_fallback_never_selects_auto():
    from visualz.dmx.profiles import load_profile

    profile = load_profile({'name': 'Mixed static mode', 'availableChannels': {
        'Dimmer': {'capability': {'type': 'Intensity'}},
        'Mode': {'capabilities': [
            {'type': 'Effect', 'effectName': 'Auto', 'dmxRange': [0, 127]},
            {'type': 'ColorPreset', 'dmxRange': [128, 255]}]}},
        'modes': [{'name': '2ch', 'channels': ['Dimmer', 'Mode']}]})
    engine = Engine([Patch('mixed', profile, '2ch', 1)])
    assert engine.tick(0) == bytes(512)
    assert engine.tick(0.5) == bytes(512)
    engine.set_control('mixed', 'intensity', 1)
    assert engine.tick(0.5)[:2] == bytes([255, 128])
    engine.set_control('mixed', 'raw', 127, channel='Mode')
    assert engine.tick(1)[:2] == bytes([255, 128])
    engine.set_control('mixed', 'macro', 0, channel='Mode')
    assert engine.tick(2)[:2] == bytes([255, 128])
    engine.safety.unlock_programs('mixed', 'Mode', (0, 127))
    engine.set_control('mixed', 'raw', 0, channel='Mode')
    assert engine.tick(3)[:2] == bytes([255, 0])
    engine.safety.unlock_programs('mixed', 'Mode', None)
    assert engine.tick(4)[:2] == bytes([255, 128])


def test_f3_colour_jump_companion_speed_cannot_be_partially_qualified(engine):
    engine.safety.unlock_programs('f3', 'Macro', (232, 255))
    engine.set_control('f3', 'program', 0, channel='Macro')
    engine.set_control('f3', 'intensity', 1)
    assert engine.tick(0)[30:32] == bytes([0, 0])
    engine.add_route(Route('f3', 'level', kind='raw', channel='Jump speed'))
    assert engine.tick(1, {'level': 1})[30:32] == bytes([0, 0])
    # With mode-wide coupling, enabling that preset needs a whole-set measurement.
    engine.safety.qualify_joint('f3', engine.patches['f3'].mode, {
        'XY speed': (0, 255), 'Jump speed': (0, 255), 'Macro': (8, 231), 'Programs': (0, 7)})
    engine.set_control('f3', 'macro', 0, channel='Macro')
    assert engine.tick(2, {'level': 1})[30:32] == bytes([8, 255])


@pytest.mark.parametrize('type_', ['Effect', 'ColorPreset'])
def test_imported_companion_pair_comes_from_channel_metadata(type_):
    from visualz.dmx.profiles import load_profile

    profile = load_profile({'name': 'Imported animation', 'availableChannels': {
        'Mode': {'capabilities': [
            {'type': 'NoFunction', 'dmxRange': [0, 9]},
            {'type': type_, 'effectName': 'Rainbow cycle', 'dmxRange': [10, 255]}]},
        'Cycle rate': {'capability': {'type': 'Speed'}}},
        'modes': [{'name': '2ch', 'channels': ['Mode', 'Cycle rate']}]})
    engine = Engine([Patch('animation', profile, '2ch', 1)])
    engine.safety.qualify_channel('animation', 'Cycle rate', (0, 255))
    engine.safety.unlock_programs('animation', 'Mode', (10, 255))
    engine.set_control('animation', 'raw', 10, channel='Mode')
    engine.add_route(Route('animation', 'level', kind='raw', channel='Cycle rate'))
    assert engine.tick(0, {'level': 1})[:2] == bytes([0, 0])


def test_f5_lit_look_requires_strobe_qualification_even_at_zero():
    profile = load_builtin_profiles()['f5-beamz-lcb803']
    engine = Engine([Patch('bar', profile, '6ch', 1)])
    engine.safety.unlock_programs('bar', 'Auto', (100, 150))
    engine.set_control('bar', 'raw', 100, channel='Auto')
    engine.set_control('bar', 'intensity', 1)
    engine.set_colour('bar', (10, 20, 30))
    assert engine.tick(0) == bytes(512)
    engine.set_control('bar', 'raw', 1, channel='Strobe')
    assert engine.tick(1) == bytes(512)
    engine.safety.unlock_strobe('bar', 'Strobe', (100, 150))
    assert engine.tick(2)[:6] == bytes([255, 100, 10, 20, 30, 100])
    engine.safety.unlock_strobe('bar', 'Strobe', None)
    assert engine.tick(3) == bytes(512)


@pytest.mark.parametrize('type_', ['Effect', 'ColorPreset'])
@pytest.mark.parametrize('reference', ['Controls channel 1.', 'Unresolved companion.', 'Controls channel 99.'])
def test_numbered_and_unresolved_rate_metadata_cannot_unlock_program(type_, reference):
    from visualz.dmx.profiles import load_profile

    profile = load_profile({'name': 'Numbered animation', 'availableChannels': {
        'Mode': {'capabilities': [
            {'type': 'NoFunction', 'dmxRange': [0, 9]},
            {'type': type_, 'effectName': 'Rainbow cycle', 'dmxRange': [10, 255]}]},
        'Speed': {'capability': {'type': 'EffectSpeed', 'comment': reference}}},
        'modes': [{'name': '2ch', 'channels': ['Mode', 'Speed']}]})
    engine = Engine([Patch('animation', profile, '2ch', 1)])
    assert engine.tick(0) == bytes(512)
    engine.safety.qualify_channel('animation', 'Speed', (0, 255))
    engine.safety.unlock_programs('animation', 'Mode', (10, 255))
    # Settings qualification alone is not an output action.
    assert engine.tick(0) == bytes(512)
    engine.set_control('animation', 'raw', 10, channel='Mode')
    engine.add_route(Route('animation', 'level', kind='raw', channel='Speed'))
    assert engine.tick(1, {'level': 0})[:2] == bytes([0, 0])
    assert engine.tick(2, {'level': 1})[:2] == bytes([0, 0])


@pytest.mark.parametrize('action', ['control', 'look', 'route'])
def test_startup_gate_before_static_fallback(action):
    from visualz.dmx.profiles import load_profile

    profile = load_profile({'name': 'Startup mixed', 'availableChannels': {
        'Dimmer': {'capability': {'type': 'Intensity'}},
        'Mode': {'capabilities': [
            {'type': 'Effect', 'effectName': 'Auto', 'dmxRange': [0, 127]},
            {'type': 'ColorPreset', 'dmxRange': [128, 255]}]}},
        'modes': [{'name': '2ch', 'channels': ['Dimmer', 'Mode']}]})
    engine = Engine([Patch('mixed', profile, '2ch', 1)])
    assert engine.tick(0) == bytes(512)
    assert engine.tick(1) == bytes(512)
    if action == 'control':
        engine.set_control('mixed', 'intensity', 1)
    elif action == 'look':
        engine.looks['on'] = Look('on', {'mixed': {'Dimmer': 255}})
        engine.recall('on', now=1)
    else:
        engine.add_route(Route('mixed', 'level'))
    assert engine.tick(2, {'level': 1})[:2] == bytes([255, 128])


@pytest.mark.parametrize('type_', ['Effect', 'ColorPreset'])
@pytest.mark.parametrize('reference', ['Controls channel 1.', 'Unresolved companion.',
                                       'Controls channels 1 and 2.'])
def test_rate_metadata_never_narrows_coupling(type_, reference):
    from visualz.dmx.profiles import load_profile

    mode = {'capabilities': [{'type': 'NoFunction', 'dmxRange': [0, 9]},
                            {'type': type_, 'dmxRange': [10, 255]}]}
    profile = load_profile({'name': 'Multiple modes', 'availableChannels': {
        'First': mode, 'Second': mode,
        'Speed': {'capability': {'type': 'EffectSpeed', 'comment': reference}}},
        'modes': [{'name': '3ch', 'channels': ['First', 'Second', 'Speed']}]})
    engine = Engine([Patch('multi', profile, '3ch', 1)])
    for channel in ('First', 'Second', 'Speed'):
        engine.safety.qualify_channel('multi', channel, (10, 255) if channel != 'Speed' else (0, 255))
        engine.set_control('multi', 'raw', 10 if channel != 'Speed' else 255, channel=channel)
    assert engine.tick(0) == bytes(512)


def test_standalone_speed_without_declared_static_range_keeps_fixture_dark():
    from visualz.dmx.profiles import load_profile

    profile = load_profile({'name': 'Standalone speed', 'availableChannels': {
        'Dimmer': {'capability': {'type': 'Intensity'}},
        'Speed': {'capability': {'type': 'Speed'}}},
        'modes': [{'name': '2ch', 'channels': ['Dimmer', 'Speed']}]})
    engine = Engine([Patch('speed', profile, '2ch', 1)])
    engine.set_control('speed', 'intensity', 1)
    assert engine.tick(0) == bytes(512)
    engine.safety.qualify_channel('speed', 'Speed', (100, 150))
    assert engine.tick(1)[:2] == bytes([255, 100])
    engine.safety.qualify_channel('speed', 'Speed', None)
    assert engine.tick(2) == bytes(512)


@pytest.mark.parametrize('qualified', [False, True])
def test_grand_master_zero_bypasses_static_and_qualified_ranges(qualified):
    from visualz.dmx.profiles import load_profile

    profile = load_profile({'name': 'Mixed intensity', 'availableChannels': {
        'Mode': {'capabilities': [
            {'type': 'Effect', 'effectName': 'Auto', 'dmxRange': [0, 7]},
            {'type': 'Intensity', 'dmxRange': [8, 255]}]}},
        'modes': [{'name': '1ch', 'channels': ['Mode']}]})
    engine = Engine([Patch('mixed', profile, '1ch', 1)])
    engine.set_control('mixed', 'intensity', 1)
    if qualified:
        engine.safety.unlock_programs('mixed', 'Mode', (2, 7))
    assert engine.tick(0)[0] == 255
    engine.safety.grand_master = 0
    assert engine.tick(1) == bytes(512)


@pytest.mark.parametrize('comment', ['Controls channel 1 or 2.', 'Animation speed. Dimmer must be on.'])
@pytest.mark.parametrize('type_', ['Effect', 'ColorPreset'])
def test_incidental_text_cannot_enable_partial_qualification(comment, type_):
    from visualz.dmx.profiles import load_profile

    mode = {'capabilities': [{'type': 'NoFunction', 'dmxRange': [0, 9]},
                            {'type': type_, 'dmxRange': [10, 255]}]}
    profile = load_profile({'name': 'Ambiguous reference', 'availableChannels': {
        'First': mode, 'Second': mode, 'Dimmer': {'capability': {'type': 'Intensity'}},
        'Speed': {'capability': {'type': 'EffectSpeed', 'comment': comment}}},
        'modes': [{'name': '4ch', 'channels': ['First', 'Second', 'Dimmer', 'Speed']}]})
    engine = Engine([Patch('multi', profile, '4ch', 1)])
    engine.safety.qualify_channel('multi', 'Second', (10, 255))
    engine.safety.qualify_channel('multi', 'Speed', (0, 255))
    engine.set_control('multi', 'raw', 10, channel='Second')
    engine.set_control('multi', 'intensity', 1)
    engine.add_route(Route('multi', 'level', kind='raw', channel='Speed'))
    assert engine.tick(0, {'level': 0}) == bytes(512)
    assert engine.tick(1, {'level': 1}) == bytes(512)
    measured = {'First': (0, 9), 'Second': (10, 255), 'Speed': (0, 255)}
    with pytest.raises(ValueError, match='whole coupled set'):
        engine.safety.qualify_joint('multi', engine.patches['multi'].mode, {'Second': (10, 255)})
    engine.safety.qualify_joint('multi', engine.patches['multi'].mode, measured)
    assert engine.tick(2, {'level': 1})[:4] == bytes([0, 10, 255, 255])
    # Every member must remain in the same measured combination.
    engine.set_control('multi', 'raw', 10, channel='First')
    assert engine.tick(3, {'level': 1}) == bytes(512)
    engine.set_control('multi', 'raw', 0, channel='First')
    engine.safety.qualify_channel('multi', 'Second', None)
    assert engine.tick(4, {'level': 1}) == bytes(512)
    engine.safety.qualify_joint('multi', engine.patches['multi'].mode, measured)
    assert engine.tick(4, {'level': 1})[:4] == bytes([0, 10, 255, 255])
    engine.safety.qualify_joint('multi', engine.patches['multi'].mode, None)
    assert engine.tick(4, {'level': 1}) == bytes(512)


def test_coarse_only_16bit_ranges_exclude_ambiguous_static_byte():
    from visualz.dmx.profiles import load_profile

    profile = load_profile({'name': 'Projected mode', 'availableChannels': {
        'Dimmer': {'capability': {'type': 'Intensity'}},
        'Mode': {'dmxValueResolution': '16bit', 'fineChannelAliases': ['Mode fine'],
                 'capabilities': [
                     {'type': 'Effect', 'effectName': 'Auto', 'dmxRange': [0, 254]},
                     {'type': 'ColorPreset', 'dmxRange': [255, 65535]}]}},
        'modes': [{'name': 'coarse', 'channels': ['Dimmer', 'Mode']},
                  {'name': 'fine', 'channels': ['Dimmer', 'Mode', 'Mode fine']}]})
    engine = Engine([Patch('coarse', profile, 'coarse', 1)])
    engine.set_control('coarse', 'intensity', 1)
    assert engine.tick(0)[:2] == bytes([255, 1])
    engine.set_control('coarse', 'macro', 0, channel='Mode')
    assert engine.tick(1)[:2] == bytes([255, 1])
    # A static projection cannot qualify the overlapping autonomous byte.
    engine.safety.qualify_channel('coarse', 'Mode', (0, 255))
    assert engine.tick(2)[:2] == bytes([255, 1])
    engine.safety.qualify_channel('coarse', 'Mode', (0, 0))
    assert engine.tick(3)[:2] == bytes([255, 0])
    fine = Engine([Patch('fine', profile, 'fine', 1)])
    fine.set_control('fine', 'intensity', 1)
    assert fine.tick(0)[:3] == bytes([255, 0, 255])


@pytest.mark.parametrize('qualified', [False, True])
def test_master_zero_clears_complete_footprint_including_fog(engine, qualified):
    engine.set_control('f3', 'pan', 0.5)
    engine.set_colour('f6', (255, 128, 64))
    engine.fire('f2', now=0, client='phone')
    if qualified:
        engine.safety.unlock_strobe('f6', 'Strobe', (13, 40))
        engine.set_control('f6', 'strobe', 1)
    assert any(engine.tick(0))
    engine.safety.grand_master = 0
    assert engine.tick(1) == bytes(512)
    assert engine.frame_expires_at is None
