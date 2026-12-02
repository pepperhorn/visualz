"""Feature-specific behaviour and actual ES 2 output for the new modes."""

import os

import numpy as np
import pytest

from visualz.audio.analysis import Features, neutral
from visualz.camera import Worker
from visualz.gl import Context, api
from visualz.render import Engine
from visualz.render.motion import Motion
from visualz.state import Store


MODES = ("spectrum-grid", "oscilloscope", "star-tunnel", "ribbons", "beat-mosaic")


@pytest.fixture
def stage(tmp_path):
    if not os.environ.get("DISPLAY"):
        pytest.skip("requires GL display")
    context = Context((160, 96), window=True)
    store = Store(tmp_path)
    engine = Engine(context, store, None, Worker(store))
    state = store.get()
    state["settings"].update(fade_seconds=0, hardware_profile="low")
    state["settings"]["stage"].update(render_width=160, render_height=96)
    state["settings"]["look"].update(style="none", colour_depth="full")
    try:
        yield engine, state
    finally:
        engine.close()
        store.close()
        context.close()


def draw(stage, mode, now=0.0, audio=None):
    engine, state = stage
    state["settings"]["mode"] = mode
    engine.draw(state, neutral() if audio is None else audio, now)
    data = np.empty((96, 160, 4), dtype=np.uint8)
    api().glReadPixels(0, 0, 160, 96, api().GL_RGBA, api().GL_UNSIGNED_BYTE, data)
    assert api().glGetError() == 0
    return data[:, :, :3].copy()


def tone(state, frequency=110):
    t = np.arange(2048) / 48000
    stereo = np.column_stack((np.sin(t * frequency * 2 * np.pi), np.cos(t * 880 * 2 * np.pi)))
    return Features().analyse(stereo * 0.6, 48000, state["settings"]["audio"], 0.0)


@pytest.mark.parametrize("mode", MODES)
def test_silence_and_analysed_stereo_audio(stage, mode):
    idle = draw(stage, mode)
    assert idle.std() > 2
    active = draw(stage, mode, now=1 / 30 if mode == "star-tunnel" else 0, audio=tone(stage[1]))
    assert np.abs(active.astype(float) - idle).mean() > 0.1
    assert active.mean() < 180  # Avoid a full-screen transient flash.


def test_grid_follows_fft_location_without_level_change(stage):
    idle = draw(stage, "spectrum-grid")
    low = draw(stage, "spectrum-grid", audio=dict(neutral(), spectrum=(1.0,) * 16 + (0.0,) * 48))
    high = draw(stage, "spectrum-grid", audio=dict(neutral(), spectrum=(0.0,) * 48 + (1.0,) * 16))
    assert np.abs(low[:, :40].astype(float) - idle[:, :40]).mean() > 10
    np.testing.assert_array_equal(low[:, 80:], idle[:, 80:])
    assert np.abs(high[:, 120:].astype(float) - idle[:, 120:]).mean() > 10
    np.testing.assert_array_equal(high[:, :80], idle[:, :80])


def test_scope_stereo_trace_and_fading_history(stage):
    idle = draw(stage, "oscilloscope")
    wave = tuple(np.sin(np.linspace(0, 4 * np.pi, 256)))
    active = draw(stage, "oscilloscope", audio=dict(neutral(), waveform_left=wave))
    # Only the left trace moves. GL readback is bottom-up.
    np.testing.assert_array_equal(active[:40], idle[:40])
    assert np.abs(active[48:].astype(float) - idle[48:]).mean() > 2
    held = draw(stage, "oscilloscope")
    np.testing.assert_array_equal(held, active)
    faded = draw(stage, "oscilloscope", now=0.4)
    trail = (active.astype(float) - idle).max(axis=2) > 80
    assert faded[trail].mean() < active[trail].mean() * 0.5


def test_mosaic_held_beat_does_not_rearrange_and_missed_onset_does(stage):
    draw(stage, "beat-mosaic")
    onset = dict(neutral(1), beat=True)
    first = draw(stage, "beat-mosaic", audio=onset)
    np.testing.assert_array_equal(draw(stage, "beat-mosaic", audio=onset), first)
    second = draw(stage, "beat-mosaic", audio=neutral(2))
    assert np.abs(second.astype(float) - first).mean() > 10
    np.testing.assert_array_equal(draw(stage, "beat-mosaic", audio=neutral(2)), second)


def test_motion_integrates_burst_without_phase_jump_and_is_frame_rate_independent():
    results = []
    for fps in (30, 60):
        motion = Motion()
        motion.tick(0, dict(neutral(1), bass=1), 1, 1)
        assert motion.travel == 0
        for _ in range(fps):
            motion.tick(1 / fps, neutral(1), 1, 1)
        results.append(motion.travel)
        assert motion.layout == 1
        assert 0.35 < motion.travel < 0.85
        before = motion.travel
        motion.tick(0, dict(neutral(2), bass=1), 1, 1)
        assert motion.travel == before
    assert results[0] == pytest.approx(results[1])


def test_motion_boolean_fallback_counts_edges_and_speed_zero_holds_travel():
    motion = Motion()
    held = dict(neutral(), beat=True, bass=1)
    held.pop("beat_sequence")
    for _ in range(30):
        motion.tick(1 / 30, held, 0, 1)
    assert motion.layout == 1
    assert motion.travel == 0
    motion.tick(0, dict(held, beat=False), 1, 1)
    motion.tick(0, held, 1, 1)
    assert motion.layout == 2


@pytest.mark.parametrize("mode", MODES)
def test_crossfade_uses_shared_stage_mix_and_palette(stage, mode):
    engine, state = stage
    draw(stage, "plasma")
    state["settings"]["fade_seconds"] = 1
    # Freeze animation so the exact fade weights can be checked.
    state["settings"]["look"]["speed"] = 0
    before = draw(stage, "plasma")
    np.testing.assert_array_equal(draw(stage, mode), before)
    halfway = draw(stage, mode, 0.5)
    final = draw(stage, mode, 1.0)
    np.testing.assert_allclose(halfway, (before.astype(float) + final) / 2, atol=2)
    state["settings"]["look"].update(colour_depth=4, palette="mono")
    # Use a custom two-stop palette to check shared post processing, even for trails.
    state["settings"]["palettes"]["mono"] = ["#000000", "#ffffff"]
    mono = draw(stage, mode, 1.0)
    np.testing.assert_array_equal(mono[:, :, 0], mono[:, :, 1])
    np.testing.assert_array_equal(mono[:, :, 1], mono[:, :, 2])
    state["settings"]["blackout"].update(enabled=True, fade_seconds=0)
    assert draw(stage, mode, 1.0).max() == 0


@pytest.mark.parametrize("band", ["bass", "mid", "treble"])
def test_ribbons_respond_to_each_frequency_band(stage, band):
    idle = draw(stage, "ribbons")
    active = draw(stage, "ribbons", audio=dict(neutral(), **{band: 1.0}))
    assert np.abs(active.astype(float) - idle).mean() > 2


def test_tunnel_onset_changes_speed_without_instantaneous_image_jump(stage):
    idle = draw(stage, "star-tunnel")
    onset = dict(neutral(1), bass=1)
    np.testing.assert_array_equal(draw(stage, "star-tunnel", audio=onset), idle)
    active = draw(stage, "star-tunnel", now=1 / 30, audio=neutral(1))
    assert stage[0].motion.travel > 0.35 / 30
    assert np.abs(active.astype(float) - idle).mean() > 0.1


def test_scope_reentry_drops_old_trails_and_resize_rebuilds_history(stage):
    engine, state = stage
    idle = draw(stage, "oscilloscope")
    draw(stage, "oscilloscope", audio=dict(neutral(), waveform_left=(1.0,) * 256))
    draw(stage, "plasma")
    np.testing.assert_array_equal(draw(stage, "oscilloscope"), idle)
    state["settings"]["stage"].update(render_width=80, render_height=64)
    assert draw(stage, "oscilloscope").std() > 2
    assert all(target.texture.size == (80, 64) for target in engine.scope_history)


def test_tunnel_mode_speed_is_integrated_instead_of_rescaling_phase(stage):
    engine, state = stage
    draw(stage, "star-tunnel")
    draw(stage, "star-tunnel", 1.0)
    travel = engine.motion.travel
    state["settings"]["modes"]["star-tunnel"] = {"params": {"speed": 0}}
    draw(stage, "star-tunnel", 1.1)
    assert engine.motion.travel == travel


def test_scope_intensity_does_not_amplify_history_each_frame(stage):
    _, state = stage
    state["settings"]["modes"]["oscilloscope"] = {"params": {"intensity": 2}}
    first = draw(stage, "oscilloscope")
    for _ in range(10):
        held = draw(stage, "oscilloscope")
    np.testing.assert_array_equal(held, first)


@pytest.mark.parametrize("zoom", [0.5, 2.0])
@pytest.mark.parametrize("fps", [30, 60])
def test_scope_history_stays_in_screen_space(stage, zoom, fps):
    _, state = stage
    state["settings"]["look"]["speed"] = 0
    params = dict(zoom=zoom, intensity=1)
    state["settings"]["modes"]["oscilloscope"] = dict(params=params)
    first = draw(stage, "oscilloscope", audio=dict(neutral(), waveform_left=(1.0,) * 256))
    params["intensity"] = 0
    for frame in range(1, 5):
        faded = draw(stage, "oscilloscope", frame / fps)
        # Decay can shrink the bright support, but must never move or enlarge it.
        assert not np.any((faded > 30) & (first <= 30))
        assert faded.max() > 50


@pytest.mark.parametrize("fps", [30, 60, 120])
def test_scope_low_trail_values_converge_to_idle(stage, fps):
    _, state = stage
    state["settings"]["look"]["speed"] = 0
    idle = draw(stage, "oscilloscope")
    draw(stage, "oscilloscope", audio=dict(neutral(), waveform_left=(1.0,) * 256))
    for frame in range(1, fps * 4 + 1):
        final = draw(stage, "oscilloscope", frame / fps)
    np.testing.assert_array_equal(final, idle)


@pytest.mark.parametrize(
    "sequences", [[0, 1, 2, 3], [0, 3], [3], [0, 1, 3], [0, 67], [0, 3, 3], [0, 3, 1]]
)
def test_mosaic_sequence_jumps_count_every_event(stage, sequences):
    engine, _ = stage
    for sequence in sequences:
        result = draw(stage, "beat-mosaic", audio=neutral(sequence))
    assert engine.motion.layout == 3
    engine.motion.layout = 0
    engine.motion.sequence = 0
    expected = draw(stage, "beat-mosaic", audio=neutral(3))
    np.testing.assert_array_equal(result, expected)


def test_mosaic_boolean_fallback_pixels_hold_until_next_rising_edge(stage):
    def audio(beat):
        frame = dict(neutral(), beat=beat)
        del frame["beat_sequence"]
        return frame

    first = draw(stage, "beat-mosaic", audio=audio(True))
    np.testing.assert_array_equal(draw(stage, "beat-mosaic", audio=audio(True)), first)
    np.testing.assert_array_equal(draw(stage, "beat-mosaic", audio=audio(False)), first)
    second = draw(stage, "beat-mosaic", audio=audio(True))
    assert np.abs(second.astype(float) - first).mean() > 10


@pytest.mark.parametrize("speed", [0.0, 0.25, 2.0])
def test_tunnel_speed_edit_has_pixel_continuity_at_same_timestamp(stage, speed):
    engine, state = stage
    draw(stage, "star-tunnel")
    for now in range(1, 41):
        before = draw(stage, "star-tunnel", now)
    travel = engine.motion.travel
    state["settings"]["modes"]["star-tunnel"] = dict(params=dict(speed=speed))
    after = draw(stage, "star-tunnel", 40.0)
    assert engine.motion.travel == travel
    np.testing.assert_array_equal(after, before)


def test_fft_upload_only_runs_for_active_or_outgoing_grid(stage, monkeypatch):
    engine, state = stage
    uploads = []
    original = engine.spectrum.update

    def upload(data):
        uploads.append(data)
        original(data)

    monkeypatch.setattr(engine.spectrum, "update", upload)
    draw(stage, "plasma")
    draw(stage, "ribbons", 1.0)
    assert uploads == []
    draw(stage, "spectrum-grid", 2.0, dict(neutral(), spectrum=(1.0,) * 64))
    assert len(uploads) == 1
    state["settings"]["fade_seconds"] = 1
    draw(stage, "plasma", 3.0)
    draw(stage, "plasma", 3.5)
    assert len(uploads) == 3
    draw(stage, "plasma", 4.1)
    assert len(uploads) == 3


def half_seed(x, y):
    """Simulate each small_seed operation at binary16 precision."""
    x = np.mod(np.asarray(x, dtype=np.float16), np.float16(16))
    y = np.mod(np.asarray(y, dtype=np.float16), np.float16(16))
    high = np.mod(x * np.float16(5) + y * np.float16(3), np.float16(16))
    low = np.mod(x * np.float16(2) + y * np.float16(5), np.float16(16))
    return (high * np.float16(16) + low) / np.float16(256)


def test_seed_variation_survives_binary16_for_tunnel_and_all_mosaic_layouts():
    x, y = np.meshgrid(np.arange(48), np.arange(64))
    seeds = half_seed(x, y)
    assert np.isfinite(seeds).all()
    assert len(np.unique(seeds)) == 256
    np.testing.assert_array_equal(seeds[:16, :16], seeds[16:32, 16:32])
    previous = None
    index = np.arange(60)
    layouts = []
    for layout in range(64):
        current = half_seed(index % 16 + layout % 16, index // 16 + layout // 16)
        assert len(np.unique(current)) == 60
        assert np.count_nonzero(current == 0) <= 1
        if previous is not None:
            assert np.all(previous != current)
        previous = current
        layouts.append(current)
    assert np.all(layouts[-1] != layouts[0])


def test_mediump_seed_shader_matches_half_precision_reference(stage):
    from visualz.gl import Program
    from visualz.render.shaders import HEADER

    engine, _ = stage
    program = Program(
        HEADER
        + """void main(){
        vec2 cell=floor(uv*16.);
        gl_FragColor=vec4(vec3(small_seed(cell)),1.);}"""
    )
    gl = api()
    try:
        gl.glBindFramebuffer(gl.GL_FRAMEBUFFER, 0)
        gl.glViewport(0, 0, 160, 96)
        program.use()
        engine.quad.draw(program)
        data = np.empty((96, 160, 4), dtype=np.uint8)
        gl.glReadPixels(0, 0, 160, 96, gl.GL_RGBA, gl.GL_UNSIGNED_BYTE, data)
        x, y = np.meshgrid(np.arange(16), np.arange(16))
        expected = half_seed(x, y).astype(float) * 255
        samples = data[::-1][3::6, 5::10, 0]
        np.testing.assert_allclose(samples, expected, atol=1)
        assert len(np.unique(samples)) >= 250
    finally:
        program.close()


def test_scope_history_is_one_lazy_reused_target_released_on_resize(stage):
    engine, state = stage
    draw(stage, "plasma")
    assert engine.scope_history == []
    draw(stage, "oscilloscope")
    assert len(engine.scope_history) == 1
    target = engine.scope_history[0]
    draw(stage, "oscilloscope", 0.1)
    assert engine.scope_history[0] is target
    draw(stage, "plasma", 0.2)
    state["settings"]["stage"].update(render_width=80, render_height=64)
    draw(stage, "plasma", 0.3)
    assert not api().glIsFramebuffer(target.id)
    assert engine.scope_history == []
    draw(stage, "oscilloscope", 0.4)
    assert len(engine.scope_history) == 1
    assert engine.scope_history[0].texture.size == (80, 64)
