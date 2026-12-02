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
