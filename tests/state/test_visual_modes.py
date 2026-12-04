"""Catalog upgrades preserve show state and run once per stored version."""

from copy import deepcopy
import json

import pytest

from visualz.schema import defaults, validate
from visualz.schema.migrations import SCHEMA_VERSION, migrate
from visualz.state import Store


NEW_MODES = ("spectrum-grid", "oscilloscope", "star-tunnel", "ribbons", "beat-mosaic")


def test_fresh_catalog_keeps_active_mode_and_cycle():
    settings = defaults()["settings"]
    assert len(settings["modes"]) == 13
    assert set(NEW_MODES) <= settings["modes"].keys()
    assert settings["mode"] == "plasma"
    assert settings["auto_cycle"]["modes"] == ["plasma", "kaleido"]
    for mode in NEW_MODES:
        settings["mode"] = mode
        settings["auto_cycle"]["modes"] = [mode]
        validate("settings", settings)
        validate("scene", dict(id="saved", name="Saved", mode=mode,
                               modes={}, look=settings["look"]))


@pytest.mark.parametrize("version", [None, 1, 2])
def test_upgrade_preserves_show_state_and_backup(tmp_path, version):
    old = defaults()
    if version is None:
        old.pop("schema_version")
    else:
        old["schema_version"] = version
    for mode in NEW_MODES:
        del old["settings"]["modes"][mode]
    old["settings"]["mode"] = "liquid"
    old["settings"]["auto_cycle"].update(
        enabled=True, modes=["gallery", "liquid", "plasma", "opart"], shuffle=True,
    )
    old["settings"]["modes"]["liquid"]["params"] = {"speed": 0.72, "zoom": 1.4}
    old["settings"]["modes"]["ribbons"] = {"params": {"speed": 0.3}, "quality": "low"}
    old["settings"]["palettes"].pop("Ember")
    old["settings"]["palettes"]["Custom"] = ["#000011", "#001133", "#33aabb", "#ffffff"]
    old["settings"]["look"]["palette"] = "Custom"
    old["scenes"]["saved"] = dict(
        id="saved", name="Saved", mode="liquid", modes={},
        look=deepcopy(old["settings"]["look"]),
    )
    old["active_scene"] = "saved"
    (tmp_path / "state.json").write_text(json.dumps(old))
    expected = deepcopy(old)
    expected["schema_version"] = SCHEMA_VERSION
    for mode in NEW_MODES:
        expected["settings"]["modes"].setdefault(mode, {"params": {}, "quality": "auto"})
    if version != 2:
        expected["settings"]["palettes"]["Ember"] = defaults()["settings"]["palettes"]["Ember"]
    store = Store(tmp_path)
    try:
        assert not store.runtime.status()["stage"]["state_recovered"]
        assert store.get() == expected
    finally:
        store.close()
    assert json.loads((tmp_path / "state.json.bak").read_text()) == old
    for _ in range(2):
        store = Store(tmp_path)
        try:
            assert store.get() == expected
        finally:
            store.close()


def test_catalog_migration_is_one_time(tmp_path):
    store = Store(tmp_path)
    store.transaction(lambda s: s["settings"]["modes"].pop("ribbons"))
    store.patch({"settings": {"modes": {"spectrum-grid": {"params": {"speed": 0.25}}}}})
    expected = store.get()
    store.close()
    store = Store(tmp_path)
    try:
        assert store.get() == expected
        assert migrate(expected) == expected
    finally:
        store.close()


@pytest.mark.parametrize("mode", NEW_MODES)
def test_new_mode_settings_survive_restart(tmp_path, mode):
    store = Store(tmp_path)
    store.patch({"settings": {"mode": mode, "modes": {mode: {"params": {"speed": 0.5}}}}})
    expected = store.get()
    store.close()
    store = Store(tmp_path)
    try:
        assert store.get() == expected
    finally:
        store.close()
