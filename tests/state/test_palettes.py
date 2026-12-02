"""One-time palette installation on fresh, upgraded and restored state."""

from copy import deepcopy
import json

import pytest

from visualz.schema import PALETTE_PRESETS, defaults, validate
from visualz.schema.migrations import migrate
from visualz.state import Store


LEGACY_NAMES = {"neon", "sunset", "ice"}


def legacy_state():
    state = defaults()
    state["schema_version"] = 1
    state["settings"]["palettes"] = {
        k: v for k, v in state["settings"]["palettes"].items() if k in LEGACY_NAMES
    }
    return state


def test_twelve_distinct_valid_presets_on_fresh_install(tmp_path):
    assert len(PALETTE_PRESETS) == 12
    assert len({tuple(v) for v in PALETTE_PRESETS.values()}) == 12
    store = Store(tmp_path)
    try:
        settings = store.get()["settings"]
        assert set(settings["palettes"]) == LEGACY_NAMES | PALETTE_PRESETS.keys()
        validate("settings", settings)
        assert settings["look"]["palette"] == "neon"
        # Each ramp has a dark base and a light highlight, including monochrome.
        for colours in PALETTE_PRESETS.values():
            brightness = [sum(int(c[i : i + 2], 16) for i in (1, 3, 5)) / 3 for c in colours]
            assert brightness[0] < 40 and brightness[-1] > 180
    finally:
        store.close()


@pytest.mark.parametrize("version", [None, 1])
def test_upgrade_preserves_custom_collision_selection_and_all_other_state(tmp_path, version):
    old = legacy_state()
    if version is None:
        old.pop("schema_version")
    old["settings"]["palettes"].update(
        {
            "Custom": ["#112233", "#445566", "#aabbcc", "#fefefe"],
            "Amber Glow": ["#220000", "#773333", "#ddaaaa", "#ffeeee"],
        }
    )
    old["settings"]["look"]["palette"] = "Custom"
    old["now_playing"]["song"] = "Keep this song"
    old["scenes"]["saved"] = dict(
        id="saved",
        name="Saved",
        mode="plasma",
        modes={},
        look=deepcopy(old["settings"]["look"]),
    )
    (tmp_path / "state.json").write_text(json.dumps(old))
    store = Store(tmp_path)
    upgraded = store.get()
    try:
        assert store.runtime.status()["stage"]["state_recovered"] is False
        assert (
            upgraded["settings"]["palettes"]["Amber Glow"]
            == old["settings"]["palettes"]["Amber Glow"]
        )
        assert PALETTE_PRESETS.keys() <= upgraded["settings"]["palettes"].keys()
        preserved = deepcopy(upgraded)
        preserved["settings"]["palettes"] = old["settings"]["palettes"]
        preserved.pop("schema_version")
        expected = deepcopy(old)
        expected.pop("schema_version", None)
        assert preserved == expected
    finally:
        store.close()
    assert json.loads((tmp_path / "state.json.bak").read_text()) == old
    restarted = Store(tmp_path)
    try:
        assert restarted.get() == upgraded
    finally:
        restarted.close()


def test_removed_and_edited_presets_stay_changed_after_restarts(tmp_path):
    store = Store(tmp_path)
    store.transaction(lambda s: s["settings"]["palettes"].pop("Ember"))
    store.patch(
        {"settings": {"palettes": {"Deep Ocean": ["#000000", "#555555", "#aaaaaa", "#ffffff"]}}}
    )
    expected = store.get()
    store.close()
    for _ in range(2):
        store = Store(tmp_path)
        try:
            assert store.get() == expected
            assert migrate(expected) == expected
        finally:
            store.close()
