"""Profiles are checked against channel charts without connecting any hardware."""
from copy import deepcopy
import json

import pytest

from visualz.dmx.profiles import ProfileError, load_builtin_profiles, load_profile


def example():
    return {
        'name': 'Imported OFL fixture',
        'availableChannels': {
            'Pan': {'fineChannelAliases': ['Pan fine'], 'capability': {'type': 'Pan'}},
            'Tilt': {'fineChannelAliases': ['Tilt fine'], 'capability': {'type': 'Tilt'}},
            'Wheel': {'capabilities': [
                {'dmxRange': [0, 127], 'type': 'WheelSlot', 'slotNumber': 1},
                {'dmxRange': [128, 255], 'type': 'WheelSlot', 'slotNumber': 2},
            ]},
            'Unknown': {'capability': {'type': 'FutureOFLType', 'comment': 'preserve me'}},
        },
        'modes': [{'name': 'Fine', 'channels': [
            'Pan', 'Pan fine', 'Tilt', 'Tilt fine', None, 'Wheel', 'Unknown'
        ]}],
    }


def test_import_control_mapping_and_fine_offsets():
    profile = load_profile(example())
    mode = profile.modes[0]
    assert not profile.verified
    assert mode.channel_count == 7
    pan, tilt, wheel, raw = mode.channels
    assert (pan.offset, pan.fine_offsets) == (0, (1,))
    assert (tilt.offset, tilt.fine_offsets) == (2, (3,))
    assert [c.kind for c in [pan.capabilities[0], tilt.capabilities[0]]] == ['pan', 'tilt']
    assert [c.dmx_range for c in wheel.capabilities] == [(0, 127), (128, 255)]
    assert wheel.capabilities[0].kind == 'wheel'
    assert raw.offset == 6
    assert raw.capabilities[0].kind == 'raw'
    assert raw.capabilities[0].parameters['comment'] == 'preserve me'


def test_range_resolution_is_independent_of_fine_channel_placement():
    data = example()
    data['availableChannels']['Pan']['dmxValueResolution'] = '16bit'
    pan = load_profile(data).modes[0].channels[0]
    assert pan.resolution_bits == 16
    assert pan.capabilities[0].dmx_range == (0, 65535)


@pytest.mark.parametrize('channels', [
    ['Missing'], ['Pan fine'], ['Pan', 'Pan'], [{'insert': 'matrixChannels'}],
])
def test_reject_bad_mode_references(channels):
    data = example()
    data['modes'][0]['channels'] = channels
    with pytest.raises(ProfileError):
        load_profile(data)


@pytest.mark.parametrize('ranges', [
    [[0, 128], [128, 255]], [[1, 127], [128, 255]],
    [[0, 127], [129, 255]], [[0, 127], [128, 254]],
    [[0, 127], [128, 256]], [[0, 127], [255, 128]],
    [[0, 127], [128, True]], [[0, 127], [128]],
])
def test_reject_malformed_ranges(ranges):
    data = example()
    for capability, values in zip(data['availableChannels']['Wheel']['capabilities'], ranges):
        capability['dmxRange'] = values
    with pytest.raises(ProfileError):
        load_profile(data)


def test_reject_alias_collisions_and_skipped_fine_bytes():
    data = example()
    data['availableChannels']['Pan']['fineChannelAliases'] = ['Tilt']
    with pytest.raises(ProfileError, match='alias'):
        load_profile(data)
    data = example()
    data['availableChannels']['Pan']['fineChannelAliases'] = ['Pan fine', 'Pan finer']
    data['modes'][0]['channels'][1] = 'Pan finer'
    with pytest.raises(ProfileError, match='resolution order'):
        load_profile(data)


def test_reject_duplicate_modes_and_ambiguous_channel_definitions():
    data = example()
    data['modes'].append(deepcopy(data['modes'][0]))
    with pytest.raises(ProfileError, match='Duplicate mode'):
        load_profile(data)
    data = example()
    data['availableChannels']['Pan']['capabilities'] = [
        {'type': 'Pan', 'dmxRange': [0, 255]},
    ]
    with pytest.raises(ProfileError):
        load_profile(data)


def test_fog_hazard_is_inferred_on_unannotated_import():
    data = example()
    data['availableChannels']['Pan']['capability'] = {'type': 'Fog'}
    channel = load_profile(data).modes[0].channels[0]
    assert channel.hazard == 'fog'
    assert channel.capabilities[0].kind == 'fog'


def test_file_loading_and_invalid_json(tmp_path):
    path = tmp_path / 'profile.json'
    path.write_text('{bad json')
    with pytest.raises(ProfileError):
        load_profile(path)
    with pytest.raises(ProfileError):
        load_profile(tmp_path / 'absent.json')


@pytest.fixture
def catalogue():
    return {p.data['name']: p for p in load_builtin_profiles().values()}


def test_catalogue_sources_and_modes(catalogue):
    assert len(catalogue) == 6
    assert [sorted(m.channel_count for m in p.modes) for p in catalogue.values()] == [
        [7], [6], [9, 14], [8], [3, 6], [6, 11],
    ]
    for profile in catalogue.values():
        assert profile.data['verified'] is False
        source = profile.data['source']
        assert source['title'] and source['url'].startswith('https://')
        assert source['url'] in profile.data['links']['manual']


def test_rage_chart_and_hazard(catalogue):
    channels = catalogue['BeamZ Rage 1500LED 160.715'].modes[0].channels
    assert [c.key for c in channels] == ['Fog', 'Dimmer', 'Red', 'Green', 'Blue', 'Strobe']
    assert [c.hazard for c in channels] == ['fog', None, None, None, None, None]
    assert [c.capabilities[0].kind for c in channels] == [
        'fog', 'intensity', 'colour', 'colour', 'colour', 'strobe',
    ]


def test_magic_selector_is_not_an_intensity_slider(catalogue):
    channels = catalogue['BeamZ Magic1 UV Derby Strobe'].modes[0].channels
    assert channels[3].key == 'Effect selection'
    assert all(c.kind == 'program' for c in channels[3].capabilities)
    assert channels[4].capabilities[1].dmx_range == (10, 255)
    assert channels[4].capabilities[1].parameters['speedStart'] == 'fast'


def test_uking_combined_channel_and_14_channel_fine_axes(catalogue):
    mode9, mode14 = catalogue['U\u2019King Mini LED Moving Head'].modes
    assert [(c.key, c.offset, c.fine_offsets) for c in mode14.channels[:2]] == [
        ('Pan', 0, (1,)), ('Tilt', 2, (3,)),
    ]
    assert mode9.channels[2].key == mode14.channels[3].key == 'Dimmer/Strobe'
    assert [(c.kind, c.dmx_range) for c in mode9.channels[2].capabilities] == [
        ('strobe', (0, 7)), ('intensity', (8, 134)),
        ('strobe', (135, 239)), ('strobe', (240, 255)),
    ]
    assert mode14.channels[-1].offset == 13


def test_par_colour_order_and_strobe_off_boundary(catalogue):
    simple, extended = catalogue['Event Lighting Lite PAR12X12L'].modes
    assert [c.capabilities[0].parameters['color'] for c in simple.channels] == [
        'Red', 'Green', 'Blue', 'White', 'Amber', 'UV',
    ]
    assert extended.channels[7].capabilities[0].dmx_range == (0, 12)
    assert extended.channels[7].capabilities[1].dmx_range == (13, 255)


def test_multiradiant_unknown_program_range_is_raw(catalogue):
    channels = catalogue['BeamZ LED MultiRadiant 153.718'].modes[0].channels
    assert channels[3].capabilities[0].parameters['color'] == 'Amber'
    assert channels[7].capabilities[0].kind == 'raw'
    assert channels[7].capabilities[0].dmx_range == (0, 10)


def test_lcb803_whole_bar_modes(catalogue):
    simple, extended = catalogue['BeamZ LCB803 150.561'].modes
    assert [c.key for c in simple.channels] == ['Red', 'Green', 'Blue']
    assert [c.key for c in extended.channels] == ['Dimmer', 'Strobe', 'Red', 'Green', 'Blue', 'Auto']


@pytest.mark.parametrize('type_', ['Fog', 'FogOutput', 'FogType', 'Haze', 'HazeOutput', 'Smoke'])
@pytest.mark.parametrize('from_file', [False, True])
def test_related_fog_capabilities_are_hazards_from_any_source(type_, from_file, tmp_path):
    data = example()
    data['availableChannels']['Pan']['capability'] = {
        'type': type_, 'fogType': 'Haze', 'fogOutputStart': 'off', 'fogOutputEnd': 'strong',
    }
    source = data
    if from_file:
        source = tmp_path / 'fog.json'
        source.write_text(json.dumps(data))
    channel = load_profile(source).modes[0].channels[0]
    assert channel.hazard == 'fog'
    assert channel.capabilities[0].kind == 'fog'


@pytest.mark.parametrize('color', [[], {}, None, 12, True, ''])
def test_reject_malformed_colour_field(color):
    data = example()
    data['availableChannels']['Pan']['capability'] = {'type': 'ColorIntensity', 'color': color}
    with pytest.raises(ProfileError):
        load_profile(data)


def test_reject_missing_colour_field():
    data = example()
    data['availableChannels']['Pan']['capability'] = {'type': 'ColorIntensity'}
    with pytest.raises(ProfileError):
        load_profile(data)


@pytest.mark.parametrize('dmx_range', [[128, 255], [0, 255], [0.0, 255.0]])
def test_reject_singular_capability_range_instead_of_widening(dmx_range):
    data = example()
    data['availableChannels']['Pan']['capability']['dmxRange'] = dmx_range
    with pytest.raises(ProfileError):
        load_profile(data)


def test_integral_json_decimal_endpoints_are_normalized(tmp_path):
    data = example()
    caps = data['availableChannels']['Wheel']['capabilities']
    caps[0]['dmxRange'] = [0.0, 127.0]
    caps[1]['dmxRange'] = [128.0, 255.0]
    path = tmp_path / 'decimals.json'
    path.write_text(json.dumps(data))
    for source in [data, path]:
        wheel = load_profile(source).modes[0].channels[2]
        assert [cap.dmx_range for cap in wheel.capabilities] == [(0, 127), (128, 255)]
        assert all(type(n) is int for cap in wheel.capabilities for n in cap.dmx_range)


@pytest.mark.parametrize('value', [None, [], 1, 'Pan'])
def test_reject_malformed_channel_definitions(value):
    data = example()
    data['availableChannels']['Pan'] = value
    with pytest.raises(ProfileError):
        load_profile(data)


def test_non_json_mapping_content_raises_profile_error():
    data = example()
    data['name'] = object()
    with pytest.raises(ProfileError):
        load_profile(data)


@pytest.mark.parametrize('color', [['Red', 'Blue'], {'components': ['Red', 'Blue']}])
@pytest.mark.parametrize('from_file', [False, True])
def test_unknown_capability_preserves_structured_colour_as_raw(color, from_file, tmp_path):
    data = example()
    data['availableChannels']['Unknown']['capability'] = {
        'type': 'FutureColorEffect', 'color': color,
    }
    source = data
    if from_file:
        source = tmp_path / 'future-colour.json'
        source.write_text(json.dumps(data))
    capability = load_profile(source).modes[0].channels[-1].capabilities[0]
    assert capability.kind == 'raw'
    assert capability.parameters['color'] == color
